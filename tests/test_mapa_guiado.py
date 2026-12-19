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
    monkeypatch.setattr(MG, "get_json", falha)
    assert MG.preparar(_brief()) is None
    assert not MG.pronto()


def test_variavel_desliga_mapa(monkeypatch):
    monkeypatch.setenv("SP_MAPA", "0")
    assert MG.preparar(_brief()) is None


def test_alerta_e_eventos_ficam_sem_mapa():
    assert MG.preparar(dict(_brief(), especial_alerta=True)) is None
    assert MG.preparar(dict(_brief(), especial_eventos=True)) is None


def test_sem_mapa_cena_chuva_segue_padrao():
    MG.STATE.clear()
    assert MG.chuva_html({"sub": "MAIOR CHUVA PREVISTA"}) == ""


def test_regioes_iguais_ao_roteiro():
    from scripts.produce import REGIOES
    assert MG.REGIOES == REGIOES
