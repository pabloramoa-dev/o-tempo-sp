"""Mapa guiado: nunca pode derrubar o boletim e só entra quando preparado."""
import requests
from src.otemposp import mapa_guiado as MG


def _brief():
    from datetime import date
    from src.otemposp.geo import daily_locations, sectors
    cards = [dict(point=p["name"], sector=p["sector"], short=sectors()[p["sector"]]["short"],
                  min_c=16.0, max_c=28.0, rain_mm=2.0, rain_pct=None)
             for p in daily_locations(date(2026, 12, 4), "amanhã")]
    return dict(when="amanhã", date="2026-12-05", hora_inicio=0, cards=cards)


def test_falha_de_rede_desliga_mapa(monkeypatch):
    def falha(*a, **k):
        raise requests.ConnectionError("sem rede")
    monkeypatch.setenv("SP_MAPA", "1")
    MG.malha_municipal.cache_clear()
    monkeypatch.setattr(MG, "get_json", falha)
    assert MG.preparar(_brief()) is None
    assert not MG.pronto()


def test_variavel_desliga_mapa(monkeypatch):
    monkeypatch.setenv("SP_MAPA", "0")
    assert MG.preparar(_brief()) is None


def test_alerta_e_eventos_ficam_sem_mapa(monkeypatch):
    monkeypatch.setenv("SP_MAPA", "1")
    assert MG.preparar(dict(_brief(), especial_alerta=True)) is None
    assert MG.preparar(dict(_brief(), especial_eventos=True)) is None


def test_sem_mapa_cena_chuva_segue_padrao():
    assert MG.chuva_html({"sub": "MAIOR CHUVA PREVISTA"}) == ""


def test_regioes_iguais_ao_roteiro():
    from scripts.produce import REGIOES
    assert MG.REGIOES == REGIOES


def test_default_desligado(monkeypatch):
    monkeypatch.delenv("SP_MAPA", raising=False)
    assert not MG.ativo()


def test_estado_isolado():
    assert not MG.pronto()
    with MG.usar_estado({"paths": {"norte": "M0,0Z"}}):
        assert MG.pronto()
        with MG.usar_estado({}):
            assert not MG.pronto()
        assert MG.pronto()
    assert not MG.pronto()


def test_quadro_agrupado_nao_inventa_cidade():
    with MG.usar_estado({"paths": {"norte": "M0,0Z"}}):
        assert MG.quadro_html({"dados": {"cidades": [{"regiao": "norte"}, {"regiao": "sul"}]}}) == ""


def test_quadro_usa_cidade_do_roteiro(monkeypatch):
    monkeypatch.setattr(MG, "mini_mapa", lambda chave, cidades, falada, todas: falada["nome"])
    cidades = [{"regiao": "norte", "nome": "A", "max": 20}, {"regiao": "norte", "nome": "B", "max": 30}]
    with MG.usar_estado({"paths": {"norte": "M0,0Z"}, "coord": {"A": (0, 0), "B": (1, 1)}}):
        assert MG.quadro_html({"dados": {"cidades": cidades, "cidade_falada": "A"}}) == "A"
        assert MG.quadro_html({"dados": {"cidades": cidades}}) == ""


def test_chuva_nao_troca_local():
    with MG.usar_estado({"paths": {"norte": "M0,0Z"}, "wet": {"name": "A"}, "models": {}}):
        assert MG.chuva_html({"sub": "MAIOR CHUVA PREVISTA", "local": "B"}) == ""


def test_comparacao_janela_incompleta(monkeypatch):
    hourly = {"time": [f"2026-12-05T{h:02d}:00" for h in range(24)],
              "precipitation_icon_seamless": [1] * 24,
              "precipitation_gfs_seamless": [None] * 24}
    monkeypatch.setattr(MG, "get_json", lambda *a, **kw: {"hourly": hourly})
    assert MG.comparacao(-23, -46, "2026-12-05", 18) == {"icon_seamless": 6.0}


def test_preparacao_com_geometria_e_painel(monkeypatch):
    from shapely.geometry import box
    from src.otemposp.geo import locations
    import json
    monkeypatch.setenv("SP_MAPA", "1")
    g = box(-54, -26, -44, -19)
    monkeypatch.setattr(MG, "malha_municipal", lambda: ([], "fixture"))
    monkeypatch.setattr(MG, "regioes_editoriais",
                        lambda feats: ({k: g for k, _ in MG.REGIOES}, g, g, []))
    brief = dict(_brief(), is_fixture=True)
    monkeypatch.setattr(MG, "comparacao", lambda *a: (_ for _ in ()).throw(AssertionError("rede em fixture")))
    mapa = MG.preparar(brief)
    assert mapa and mapa["ativo"]
    assert not MG.pronto()
    mapa = json.loads(json.dumps(mapa))
    with MG.usar_estado(mapa["estado"]):
        assert MG.pronto()
        local = mapa["maior_chuva"]["ponto"]
        assert "ch-painel" in MG.chuva_html({"sub": "MAIOR CHUVA PREVISTA", "local": local})
        c = brief["cards"][0]
        from src.otemposp.geo import sectors
        cidade = {"regiao": sectors()[c["sector"]]["group"], "nome": c["point"], "max": 28}
        assert "mg-box" in MG.quadro_html({"dados": {"cidades": [cidade], "cidade_falada": cidade["nome"]}})
    assert not MG.pronto()
