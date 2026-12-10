"""Vídeo das 18h: comparar amanhã com hoje (regra do canal, 10/12/2026).

Às 18h a MET só tem as horas que faltam de hoje, então a referência honesta do
dia inteiro é a previsão oficial do INMET para a capital (IBGE 3550308), que
traz hoje e amanhã. Sem INMET, nada é comparado (nada inventado).
"""
from __future__ import annotations
import datetime as dt, re, unicodedata
import requests

URL = "https://apiprevmet3.inmet.gov.br/previsao/{ibge}"


def _dia(dias, d):
    bruto = dias.get(d.strftime("%d/%m/%Y")) or {}
    blocos = [bruto[p] for p in ("manha", "tarde", "noite") if isinstance(bruto.get(p), dict)] or (
        [bruto] if "resumo" in bruto else [])
    def num(b, k):
        try: return int(float(b.get(k)))
        except (TypeError, ValueError): return None
    maxs = [x for x in (num(b, "temp_max") for b in blocos) if x is not None]
    mins = [x for x in (num(b, "temp_min") for b in blocos) if x is not None]
    txt = " ".join(unicodedata.normalize("NFD", str(b.get("resumo", ""))).lower() for b in blocos)
    return (max(maxs) if maxs else None, min(mins) if mins else None,
            bool(re.search(r"chuv|pancad|trovoad", txt)))


def frase(hoje: dt.date, amanha: dt.date, ibge: str = "3550308", dados=None) -> str:
    if dados is None:
        try:
            r = requests.get(URL.format(ibge=ibge), timeout=20, headers={"User-Agent": "otemposp"})
            r.raise_for_status(); dados = r.json()
        except Exception as exc:
            print("comparação com hoje indisponível (INMET):", repr(exc))
            return ""
    dias = dados.get(ibge) or {}
    (hx, hn, hc), (ax, an, ac) = _dia(dias, hoje), _dia(dias, amanha)
    if hx is None or ax is None:
        return ""
    d = ax - hx
    if d >= 2:
        out = f"Em relação a hoje, fica mais quente: a máxima sobe cerca de {d} graus."
    elif d <= -2:
        out = f"Em relação a hoje, fica menos quente: a máxima cai cerca de {abs(d)} graus."
    else:
        out = "A temperatura fica parecida com a de hoje."
    if hn is not None and an is not None and an - hn <= -3:
        out += " A madrugada fica mais fria."
    if ac and not hc:
        out += " E, diferente de hoje, amanhã tem chuva."
    elif hc and not ac:
        out += " E a chuva de hoje dá uma trégua."
    return out
