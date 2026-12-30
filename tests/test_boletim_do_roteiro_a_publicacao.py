"""O boletim diário tem de atravessar TODAS as travas, da coleta ao envio.

Em 26/12/2026 o quadro passou de 15 para 50 localidades e as travas de qualidade e de
publicação continuaram exigindo 15: os testes passavam e nenhum Reel saía.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from hyperframes import gerar_dupla as G
from scripts.met_forecast import ENDPOINT
from scripts.publicar_via_url import conferir_previsao
from src.otemposp.characters import quality_direction as QA
from src.otemposp.geo import cobertura_completa, display_locations, locations, sectors


def boletim(quando):
    agora = datetime.now(timezone.utc)
    hoje = agora.astimezone(ZoneInfo('America/Sao_Paulo')).date()
    dia = (hoje + timedelta(days=int(quando == 'amanhã'))).isoformat()
    pontos = [dict(p, min_c=19, max_c=25 + i % 7, rain_mm=0) for i, p in enumerate(display_locations(hoje, quando))]
    cards = [dict(point=p['name'], sector=p['sector'], short=sectors()[p['sector']]['short'],
                  min_c=p['min_c'], max_c=p['max_c'], rain_mm=0, rain_pct=None) for p in pontos]
    brief = dict(when=quando, date=dia, is_fixture=False, cards=cards, caption='x', hora_inicio=6,
                 hottest=max(cards, key=lambda c: c['max_c']), wettest=cards[0])
    snap = dict(forecast_date=dia, fetched_at=agora.isoformat(), source_url=ENDPOINT, is_fixture=False, points=pontos)
    return snap, brief


def erros_qa(brief):
    bat, falante, cidades, lider, outro = G.roteiro_dupla(brief)
    batidas = [dict(b, ini=k * 3.3, fim=k * 3.3 + 3.0) for k, b in enumerate(bat)]
    dur = len(bat) * 3.3
    pacote = dict(demo=False, personagem=lider, cidades=cidades, batidas=batidas, direcao=[], dur=dur,
                  dupla=dict(apresenta=lider, acompanha=outro, falantes=falante))
    probe = {'streams': [{'codec_type': 'video', 'width': 1080, 'height': 1920, 'avg_frame_rate': '30/1'},
                         {'codec_type': 'audio'}], 'format': {'duration': str(dur)}}
    return QA.verificar(pacote, probe)['erros'], pacote, probe


@pytest.mark.parametrize('quando', ['hoje', 'amanhã'])
def test_boletim_real_passa_na_qualidade_e_na_publicacao(quando):
    snap, brief = boletim(quando)
    assert erros_qa(brief)[0] == []
    conferir_previsao(snap, brief)


def test_cidade_faltando_continua_bloqueada():
    snap, brief = boletim('hoje')
    _, pacote, probe = erros_qa(brief)
    pacote['cidades'] = pacote['cidades'][:-1]
    assert any('cinco localidades' in e for e in QA.verificar(pacote, probe)['erros'])
    snap['points'] = snap['points'][:-1]
    with pytest.raises(ValueError):
        conferir_previsao(snap, brief)
    assert not cobertura_completa(locations(1))


def _com_alerta(monkeypatch, estado):
    import alerta_completo as AC
    novas = [dict(tipo='alerta', fala=f, legenda=f, dados=dict(estado_aviso=estado, destaque_local=True))
             for f in ('Amanhã tem alerta vermelho de onda de calor.', 'Vale até o fim do dia.')]
    monkeypatch.setattr(AC, 'batidas_noite', lambda snapshot: [dict(b) for b in novas])
    _, brief = boletim('amanhã')
    return dict(brief, aviso_amanha={'alerta_amanha': {}})


def test_reel_das_18h_abrindo_com_aviso_do_inmet_passa(monkeypatch):
    """28 e 29/12/2026: a trava só aceitava 'gancho' e barrou o Reel com alerta vermelho."""
    erros, pacote, _ = erros_qa(_com_alerta(monkeypatch, 'AMANHÃ'))
    assert pacote['batidas'][0]['tipo'] == 'alerta'
    assert erros == []


def test_alerta_que_nao_e_de_amanha_nao_abre_o_boletim(monkeypatch):
    erros, _, _ = erros_qa(_com_alerta(monkeypatch, 'VIGENTE'))
    assert any('sem gancho' in e for e in erros)
