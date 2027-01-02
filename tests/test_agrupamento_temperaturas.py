"""Cidades na fala e região no quadro, com temperaturas individuais."""
from copy import deepcopy
import pytest
from scripts.produce import pauta as pauta_producao
from scripts.live import pauta as pauta_live
from src.otemposp.geo import locations, sectors
from src.otemposp.temperatura import (
    agrupar_cidades_por_faixa, frase_faixa, graus_inteiros, juntar_nomes)

def brief_com_faixas(pares):
    pontos=locations(1)
    pares = list(pares) + [(17,28)] * (len(pontos) - len(pares))
    assert len(pares)==len(pontos)==16
    cards=[dict(point=p["name"],sector=p["sector"],short=sectors()[p["sector"]]["short"],
                min_c=float(a),max_c=float(b),rain_pct=None,rain_mm=0)
           for p,(a,b) in zip(pontos,pares)]
    return dict(cards=cards,when="hoje",hottest=max(cards,key=lambda c:c["max_c"]),
                wettest=cards[0],is_fixture=True)

def resumos(beats):
    return [b for b in beats if b["tipo"]=="resumo"]

def linhas(beats):
    return [cidade for b in resumos(beats) for cidade in b["dados"]["cidades"]]

REGION_LABELS = [
    "Zona Norte", "Centro", "Zona Oeste", "Zona Leste", "Zona Sul",
    "ABC Paulista", "Litoral Paulista", "Vale do Paraíba",
    "Serra da Mantiqueira", "Vale Histórico e Bocaina",
]


def regioes_com_maximas(*maximas):
    from scripts.produce import REGIOES
    por_regiao = dict(zip((chave for chave, _ in REGIOES), maximas, strict=True))
    pares = [(10 + i, por_regiao[sectors()[p["sector"]]["group"]])
             for i, p in enumerate(locations(1))]
    return brief_com_faixas(pares)


@pytest.mark.parametrize("pauta", [pauta_producao, pauta_live])
@pytest.mark.parametrize("quando", ["hoje", "amanhã"])
def test_cities_narrated_with_their_region_on_screen(pauta, quando):
    data = regioes_com_maximas(*([28] * 10))
    data["when"] = quando
    # Exemplo solicitado: Areias na região Vale Histórico e Bocaina.
    next(c for c in data["cards"] if c["sector"] == "vale_historico")["point"] = "Areias"
    old = deepcopy(data["cards"])
    beats, cities = pauta(data)
    chunks = resumos(beats)
    assert len(chunks) == 10
    assert [b["dados"]["regioes"][0] for b in chunks] == REGION_LABELS
    assert sorted(linhas(beats), key=lambda c: c["nome"]) == sorted(cities, key=lambda c: c["nome"])
    from hyperframes.compor import cena_quadro
    for b in chunks:
        assert b["fala"] == b["legenda"]
        assert b["fala"].count("28 graus") == 1
        assert len(b["dados"]["cidades_faladas"]) == 1
        assert b["fala"].startswith(b["dados"]["cidades_faladas"][0] + ":")
        assert b["dados"]["regioes"][0] not in b["fala"]
        html = cena_quadro({"ceu": "sol", "dur": 30}, {"id": "s0-quadro", "batidas": [0]}, [b])
        assert b["dados"]["titulo"] in html
        assert all(f'data-cidade="{c["nome"]}"' in html for c in b["dados"]["cidades"])
    assert chunks[-1]["fala"] == "Areias: máxima de 28 graus."
    assert chunks[-1]["dados"]["titulo"] == "VALE HISTÓRICO E BOCAINA"
    assert data["cards"] == old


@pytest.mark.parametrize("pauta", [pauta_producao, pauta_live])
def test_different_city_temperatures_are_not_replaced_by_regional_maximum(pauta):
    data = regioes_com_maximas(*([28] * 10))
    data["cards"][1]["max_c"] = 26
    beats, _ = pauta(data)
    b = resumos(beats)[0]
    assert b["fala"] == "Santana: máxima de 28 graus."
    assert b["dados"]["titulo"] == "ZONA NORTE"


@pytest.mark.parametrize("pauta",[pauta_producao,pauta_live])
def test_missing_coast_blocks_video_instead_of_publishing_partial(pauta):
    data=brief_com_faixas([(17,28)]*11)
    data["cards"]=[c for c in data["cards"] if c["sector"]!="litoral_sul"]
    with pytest.raises(ValueError,match="Boletim incompleto"):
        pauta(data)

def test_visual_separate_city_rows_and_attribute_for_highlights():
    from hyperframes.compor import cena_quadro
    p={"ceu":"sol","dur":30}
    scene={"id":"s2-quadro","batidas":[0]}
    beats=[{"dados":{"cidades":[{"nome":"Pirituba","min":17,"max":28,"chuva_mm":0.0},
                                  {"nome":"Santo Amaro","min":17,"max":28,"chuva_mm":6.3}],
                     "titulo":"TEMPERATURAS POR REGIÃO"}}]
    html=cena_quadro(p,scene,beats)
    assert 'data-cidade="Pirituba"' in html
    assert 'data-cidade="Santo Amaro"' in html
    assert 'class="qd-linha"' in html and html.count('class="qd-linha"')==2
    assert html.count("17°")==2 and html.count("28°")==2
    assert html.count('class="qd-chuva-valor"')==2
    assert 'class="qd-chuva-titulo">CHUVA</span>' in html
    assert 'class="qd-cols"><b>MÍN</b><b>MÁX</b></span>' in html
    assert "VOLUME 0,0 mm" in html
    assert "VOLUME 6,3 mm" in html
    assert 'class="qd-chuva-sobreposta"' in html

def test_volume_chuva_ausente_nao_e_convertido_em_zero_e_painel_compacto():
    from hyperframes.compor import cena_quadro
    p={"ceu":"sol","dur":30}
    scene={"id":"s3-quadro","batidas":[0]}
    cidades=[{"nome":f"Bairro {i}","min":15,"max":22,"chuva_mm":None if i==0 else 1.4}
             for i in range(5)]
    beats=[{"dados":{"cidades":cidades,"titulo":"ZONA NORTE"}}]
    html=cena_quadro(p,scene,beats)
    assert 'class="qd-painel qd-compacto"' in html
    assert html.count('class="qd-chuva-valor"')==5
    assert "VOLUME —" in html
    assert html.count("VOLUME 1,4 mm")==4


def test_volume_chuva_fica_no_grid_sem_saltos_entre_regioes():
    """Chuva no fluxo da linha e cabecalho na mesma coluna evita deslocamento de cenas."""
    from pathlib import Path
    source=(Path(__file__).resolve().parents[1]/"hyperframes"/"compor.py").read_text()
    grid="grid-template-columns:270px 310px minmax(0,1fr) 190px"
    assert source.count(grid)==2
    assert 'class="qd-chuva-sobreposta"' in source
    assert 'class="qd-chuva-valor"' in source
    assert ".qd-chuva-titulo {{ grid-column:2;" in source
    assert ".qd-chuva {{ grid-column:2;" not in source
    assert 'tl.fromTo(qa(id, ".qd-linha"), {{ opacity: 0 }}' in source


def test_helpers():
    assert juntar_nomes(["Sé"])=="Sé"
    assert juntar_nomes(["Sé","Pirituba"])=="Sé e Pirituba"
    with pytest.raises(ValueError): juntar_nomes([])
    g=agrupar_cidades_por_faixa([dict(nome="Sé",min=17.6,max=28.9),
                                  dict(nome="Pirituba",min=17.1,max=28.3)])
    assert frase_faixa(g[0])=="Sé e Pirituba, de 17 a 28 graus."
    assert graus_inteiros(17.9)==17

def test_heavy_rain_still_opens_grouped_bulletin():
    data = regioes_com_maximas(*([28] * 10))
    data["cards"][0]["rain_mm"] = 61
    beats, _ = pauta_producao(data)
    assert "61 milímetros" in beats[0]["fala"]
    assert "alagamentos" in beats[0]["fala"]
    assert len(resumos(beats)) == 10



def test_voice_speed_only_in_city_summaries():
    from hyperframes.gerar_hf import fator_velocidade
    assert fator_velocidade({"tipo": "resumo"}) == 1.08
    for tipo in ("gancho", "alerta", "cta"):
        assert fator_velocidade({"tipo": tipo}) == 1.0
    assert fator_velocidade({"tipo": "resumo", "plantao_alerta": True}) == 0.90


def test_daily_default_uses_classic_collector(monkeypatch):
    from scripts import live
    monkeypatch.delenv("SP_VISUAL", raising=False)
    monkeypatch.delenv("SP_FORMATO", raising=False)
    def classic(day):
        assert day == 1
        raise RuntimeError("classic collector selected")
    monkeypatch.setattr(live, "collect", classic)
    with pytest.raises(RuntimeError, match="classic collector selected"):
        live.run("amanhã")


def test_solo_passes_city_speeds_to_synthesizer(tmp_path, monkeypatch):
    import json
    from hyperframes import gerar_hf as hf
    beats = [{"tipo": "gancho", "fala": "Calor."},
             {"tipo": "resumo", "fala": "Cidade A e Cidade B, de 17 a 28 graus."},
             {"tipo": "cta", "fala": "Siga."}]
    def fake_run(command, **kwargs):
        speeds_path = command[command.index("--speeds-json") + 1]
        assert json.loads(speeds_path.read_text()) == pytest.approx([1.04, 1.04 * 1.08, 1.04])
        (tmp_path / "segs.json").write_text("[]")
    monkeypatch.setattr(hf, "run", fake_run)
    hf.narrar(beats, "bira", tmp_path)


@pytest.mark.parametrize('quando', ['hoje', 'amanhã'])
def test_five_visible_one_spoken_per_region(quando):
    from datetime import date
    from src.otemposp.geo import display_locations, daily_locations
    from hyperframes.gerar_dupla import roteiro_dupla
    points = display_locations(date(2026, 12, 26), quando)
    assert len(points) == len({p['id'] for p in points}) == 50
    assert {p['id'] for p in daily_locations(date(2026, 12, 26), quando)} <= {p['id'] for p in points}
    assert points == display_locations(date(2026, 12, 26), quando)
    cards = [dict(point=p['name'], sector=p['sector'], short=sectors()[p['sector']]['short'],
                  min_c=19, max_c=25+i%7, rain_mm=0, rain_pct=None)
             for i, p in enumerate(points)]
    # Chuva relevante vence uma máxima maior na escolha da cidade narrada.
    cards[1]['rain_mm'] = 61
    data = dict(cards=cards, when=quando, date='2026-12-26',
                hottest=max(cards, key=lambda c:c['max_c']), wettest=cards[1])
    beats, _, visible, _, _ = roteiro_dupla(data)
    assert len(visible) == 50
    chunks = resumos(beats)
    assert len(chunks) == 10
    assert chunks[0]['dados']['cidades_faladas'] == [cards[1]['point']]
    full_speech = ' '.join(b['fala'] for b in beats)
    for b in chunks:
        rows = b['dados']['cidades']
        spoken = b['dados']['cidades_faladas']
        assert len(rows) == 5 and len(spoken) == 1
        assert len({c['regiao'] for c in rows}) == 1
        for c in rows:
            assert (c['nome'] in full_speech) == (c['nome'] in spoken)
        from hyperframes.compor import cena_quadro
        html = cena_quadro({'ceu':'sol','dur':60}, {'id':'s0-quadro','batidas':[0]}, [b])
        assert html.count('class="qd-linha"') == 5
        assert 'qd-compacto' in html
