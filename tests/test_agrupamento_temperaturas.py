"""Máximas regionais agrupadas na fala, mantendo todo o quadro."""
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
    assert len(pares)==len(pontos)==15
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
    "Litoral Paulista", "Vale do Paraíba Oeste", "Vale do Paraíba Leste",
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
def test_equal_displayed_maxima_pair_nonadjacent_regions(pauta, quando):
    data = regioes_com_maximas(28.1, 29, 30, 28.9, 31, 32, 33, 34, 35, 36)
    data["when"] = quando
    old = deepcopy(data["cards"])
    beats, cities = pauta(data)
    chunks = resumos(beats)
    assert len(chunks) == 9
    b = chunks[0]
    assert b["fala"] == b["legenda"] == "Zona Norte e Zona Leste: máxima de 28 graus."
    assert b["dados"]["regioes"] == ["Zona Norte", "Zona Leste"]
    assert len(b["dados"]["cidades"]) == 4
    assert len({x["min"] for x in b["dados"]["cidades"]}) > 1
    assert all(x["nome"] not in b["fala"] for x in b["dados"]["cidades"])
    assert sorted(linhas(beats), key=lambda c: c["nome"]) == sorted(cities, key=lambda c: c["nome"])
    assert len(cities) == 15 and {x["nome"] for x in cities} == {x["point"] for x in old}
    assert data["cards"] == old


@pytest.mark.parametrize("pauta", [pauta_producao, pauta_live])
def test_all_equal_keeps_four_readable_boards(pauta):
    beats, cities = pauta(regioes_com_maximas(*([28] * 10)))
    chunks = resumos(beats)
    assert len(chunks) == 4 and len(cities) == 15
    assert [reg for b in chunks for reg in b["dados"]["regioes"]] == REGION_LABELS
    assert [len(b["dados"]["cidades"]) for b in chunks] == [4, 4, 5, 2]
    assert all(b["fala"].count("28 graus") == 1 for b in chunks)
    assert all(c["nome"] not in b["fala"] for b in chunks for c in b["dados"]["cidades"])
    from hyperframes.compor import cena_quadro
    html = cena_quadro({"ceu": "sol", "dur": 30}, {"id": "s0-quadro", "batidas": [0]}, [chunks[2]])
    assert 'class="qd-painel qd-compacto"' in html
    assert all(f'data-cidade="{c["nome"]}"' in html for c in chunks[2]["dados"]["cidades"])
    assert html.count("28°") == 5


@pytest.mark.parametrize("pauta", [pauta_producao, pauta_live])
def test_distinct_maxima_keep_one_city_narrated_per_region(pauta):
    beats, _ = pauta(regioes_com_maximas(*range(25, 35)))
    chunks = resumos(beats)
    assert [b["dados"]["regioes"][0] for b in chunks] == REGION_LABELS
    assert [len(b["dados"]["cidades"]) for b in chunks] == [2, 1, 1, 2, 2, 3, 1, 1, 1, 1]
    for b in chunks:
        assert b["fala"].count("graus") == 1
        assert [c["nome"] for c in b["dados"]["cidades"] if c["nome"] in b["fala"]] == [b["dados"]["cidade_falada"]]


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

def test_group_capacity_leaves_singleton_and_rain_keeps_own_highlight():
    data = regioes_com_maximas(28, 29, 28, 28, 28, 31, 32, 33, 34, 35)
    wet = next(c for c in data["cards"] if c["point"] == "Pirituba")
    wet.update(rain_mm=14, max_c=26)
    beats, _ = pauta_producao(data)
    chunks = resumos(beats)
    assert chunks[0]["fala"] == "Zona Norte, Zona Oeste e Zona Leste: máxima de 28 graus."
    assert chunks[1]["dados"]["regioes"] == ["Zona Sul"]
    assert chunks[1]["dados"]["cidade_falada"] in chunks[1]["fala"]
    assert any(c["nome"] == "Pirituba" and c["max"] == 26 for c in chunks[0]["dados"]["cidades"])
    chuva = next(b for b in beats if b["dados"].get("sub") == "MAIOR CHUVA PREVISTA")
    assert "Pirituba" in chuva["fala"]


def test_heavy_rain_still_opens_grouped_bulletin():
    data = regioes_com_maximas(*([28] * 10))
    data["cards"][0]["rain_mm"] = 61
    beats, _ = pauta_producao(data)
    assert "61 milímetros" in beats[0]["fala"]
    assert "alagamentos" in beats[0]["fala"]
    assert len(resumos(beats)) == 4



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
