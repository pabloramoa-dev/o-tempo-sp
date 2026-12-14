"""Uma localidade narrada por região, mantendo todo o quadro."""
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

@pytest.mark.parametrize("pauta",[pauta_producao,pauta_live])
def test_ten_regions_spoken_separately_with_all_fifteen_visible(pauta):
    pares=[(17,28),(17.6,28.9),(17.1,28.2),(17.9,28.1),
           (19,30),(19.5,30.8),(21,32),(21,32),
           (23,29),(24,30),(25,31)]
    data=brief_com_faixas(pares)
    old=deepcopy(data["cards"])
    beats,cities=pauta(data)
    chunks=resumos(beats)
    assert len(chunks)==10
    titles=[b["dados"]["titulo"] for b in chunks]
    assert titles==["ZONA NORTE","CENTRO","ZONA OESTE","ZONA LESTE","ZONA SUL","LITORAL PAULISTA","VALE DO PARAÍBA OESTE","VALE DO PARAÍBA LESTE","SERRA DA MANTIQUEIRA","VALE HISTÓRICO E BOCAINA"]
    assert [len(b["dados"]["cidades"]) for b in chunks]==[2,1,1,2,2,3,1,1,1,1]
    assert chunks[0]["fala"]=="Zona Norte: Santana, 28 graus."
    assert chunks[1]["fala"].startswith("Centro: Sé, ")
    assert chunks[5]["fala"].startswith("Litoral Paulista: ")
    assert len(linhas(beats))==len(cities)==15
    assert {x["nome"] for x in linhas(beats)}=={x["point"] for x in old}
    assert data["cards"]==old

@pytest.mark.parametrize("pauta",[pauta_producao,pauta_live])
def test_even_same_temperatures_never_merge_different_regions(pauta):
    beats,cities=pauta(brief_com_faixas([(17,28)]*11))
    chunks=resumos(beats)
    assert len(chunks)==10 and len(cities)==15
    assert sum(len(x["dados"]["cidades"]) for x in chunks)==15
    assert all("28 graus" in x["fala"] for x in chunks)
    assert "Santana" in chunks[0]["fala"] and "Pirituba" not in chunks[0]["fala"]
    assert "Tatuapé" in chunks[3]["fala"]
    assert "Caraguatatuba" in chunks[5]["fala"]

@pytest.mark.parametrize("pauta",[pauta_producao,pauta_live])
def test_different_temperatures_remain_visible_in_each_region(pauta):
    pares=[(10+i,20+i) for i in range(11)]
    beats,_=pauta(brief_com_faixas(pares))
    chunks=resumos(beats)
    assert [len(b["dados"]["cidades"]) for b in chunks]==[2,1,1,2,2,3,1,1,1,1]
    assert chunks[0]["fala"].count("graus")==1
    assert chunks[-1]["fala"].count("graus")==1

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

@pytest.mark.parametrize("pauta", [pauta_producao, pauta_live])
def test_only_one_name_spoken_per_region_even_if_temperatures_match(pauta):
    beats, cities = pauta(brief_com_faixas([(17, 28)] * 15))
    for b in resumos(beats):
        assert b["fala"].count("28 graus") == 1
        spoken = [c["nome"] for c in b["dados"]["cidades"] if c["nome"] in b["fala"]]
        assert spoken == [b["dados"]["cidade_falada"]]
    assert len(cities) == 15
    coast = resumos(beats)[5]
    assert len(coast["dados"]["cidades"]) == 3
    assert coast["fala"] == "Litoral Paulista: Caraguatatuba, 28 graus."


def test_rain_reuses_the_only_spoken_city_from_its_region():
    data = brief_com_faixas([(17, 28)] * 15)
    wet = next(c for c in data["cards"] if c["point"] == "Pirituba")
    wet["rain_mm"] = 14
    beats, _ = pauta_producao(data)
    assert resumos(beats)[0]["dados"]["cidade_falada"] == "Pirituba"
    assert "Santana" not in resumos(beats)[0]["fala"]
    chuva = next(b for b in beats if b["dados"].get("sub") == "MAIOR CHUVA PREVISTA")
    assert "Pirituba" in chuva["fala"]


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
