"""Piloto privado de publicação: renderiza somente artifact; não chama Meta."""
import json
import math
from pathlib import Path
from html import escape
import requests
from scripts import live, produce
from hyperframes import gerar_dupla as dupla

OUT = Path("output")
STATE = {}
BASE_COLLECT = live.collect
BASE_PAUTA = produce.pauta
C = dupla.C
BASE_NUMBER = C.FAB["numero"]
BASE_COMPOR = C.compor

def request_json(url, params):
    r = requests.get(url, params=params, timeout=60, headers={"User-Agent":"OTempoSP/1.0 (https://www.instagram.com/otemposp/)"})
    r.raise_for_status()
    return r.json()

def municipal_mesh():
    url = "https://servicodados.ibge.gov.br/api/v3/malhas/estados/35"
    data = request_json(url, {"formato":"application/vnd.geo+json","qualidade":"minima","intrarregiao":"municipio"})
    if data.get("type") != "FeatureCollection" or len(data.get("features", [])) < 600:
        raise ValueError("Malha municipal do IBGE incompleta")
    return data

def comparison(p, day):
    # Uso exclusivo de avaliação/prototipagem, sem publicação ou assinatura.
    url = "https://api.open-meteo.com/v1/forecast"
    data = request_json(url, {"latitude":p["latitude"], "longitude":p["longitude"],
        "daily":"precipitation_sum", "models":"icon_seamless,gfs_seamless",
        "timezone":"America/Sao_Paulo", "start_date":day, "end_date":day})
    daily = data["daily"]
    assert daily["time"] == [day]
    vals = {}
    for model in ("icon_seamless","gfs_seamless"):
        value = daily["precipitation_sum_"+model][0]
        if isinstance(value,(int,float)) and math.isfinite(value) and value >= 0:
            vals[model] = round(value,1)
    return vals

def rings(geometry):
    typ, coords = geometry["type"], geometry["coordinates"]
    if typ == "Polygon":
        return coords
    if typ == "MultiPolygon":
        return [r for polygon in coords for r in polygon]
    return []

def make_svg(mesh, points, wet):
    def xy(lon,lat):
        return ((lon+54.0)*72+25,(-lat-19.6)*82+12)
    def path(ring):
        return "M" + " L".join(f"{x:.1f},{y:.1f}" for x,y in (xy(*p[:2]) for p in ring)) + " Z"
    polygons = []
    for f in mesh["features"]:
        rs = rings(f["geometry"])
        if rs:
            polygons.append('<path d="'+ " ".join(path(r) for r in rs if len(r)>2) +'" fill="#28485f" fill-rule="evenodd" stroke="#8faabd" stroke-width=".65"/>')
    # Representação pontual: não extrapolar valores para polígonos ou municípios vizinhos.
    def color(v):
        return "#a5c7e1" if v < 1 else "#65c7ab" if v < 10 else "#ffd166" if v < 30 else "#ff8c60" if v < 50 else "#ff5757"
    dots = []
    for p in sorted(points,key=lambda p:p["rain_mm"]):
        x,y=xy(p["longitude"],p["latitude"])
        dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="{color(p["rain_mm"])}" stroke="#fff" stroke-width="1.4"/>')
    x,y=xy(wet["longitude"],wet["latitude"])
    dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="12" fill="none" stroke="#fff" stroke-width="2.3"/>')
    return '<svg viewBox="0 0 735 455" width="100%" height="100%" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Limites municipais e pontos de chuva prevista">'+''.join(polygons+dots)+'</svg>'

def collect(offset):
    snap = BASE_COLLECT(offset)
    assert snap["is_fixture"] is False
    assert offset == 1 and all(p["start_hour"] == 0 for p in snap["points"])
    points = snap["points"]
    wet = max(points,key=lambda p:p["rain_mm"])
    OUT.mkdir(exist_ok=True)
    mesh = municipal_mesh()
    STATE.update(svg=make_svg(mesh,points,wet), wet=wet, date=snap["forecast_date"])
    try:
        models = comparison(wet,snap["forecast_date"])
    except (requests.RequestException,ValueError,KeyError,IndexError,AssertionError) as exc:
        models = {}
        print("Comparação indisponível; omitida:",type(exc).__name__)
    STATE["models"] = models
    report = {"pilot_only":True,"date":STATE["date"],"forecast_source":snap["source"],
              "mesh_source":"IBGE API v3","municipal_features":len(mesh["features"]),
              "point_count":len(points),"wettest_point":wet["name"],"met_mm":wet["rain_mm"],
              "model_mm":models,"comparison_source":"Open-Meteo (avaliação sem publicação)",
              "note":"Pontos representam locais consultados; não são polígonos de previsão nem alertas oficiais."}
    (OUT/"piloto_mapa.svg").write_text(STATE["svg"],encoding="utf-8")
    (OUT/"piloto_modelos.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    return snap

def pauta(brief):
    beats,cities = BASE_PAUTA(brief)
    rain = beats[-2]
    if rain["tipo"]=="gancho" and "CHUVA" in rain["dados"].get("sub",""):
        rain["dados"]["mapa_piloto"] = True
        extra = " No mapa, cada ponto mostra a chuva prevista na localidade consultada."
        if len(STATE.get("models",{})) == 2:
            extra += " Veja também a comparação dos modelos para o mesmo local."
        rain["fala"] += extra
        rain["legenda"] = rain["fala"]
    return beats,cities

def numero(p,cena,bat):
    b=bat[cena["batidas"][0]]
    d=b["dados"]
    if not d.get("mapa_piloto"):
        return BASE_NUMBER(p,cena,bat)
    wet=STATE["wet"]
    models=STATE["models"]
    def fmt(v): return f"{v:g}".replace(".",",")
    source_rows = [("MET",fmt(wet["rain_mm"]))]
    for label,key in (("ICON","icon_seamless"),("GFS","gfs_seamless")):
        if key in models:
            source_rows.append((label,fmt(models[key])))
    comparison_html="".join(f'<span style="background:#28485f;border-radius:12px;padding:7px 20px">{name} <b>{value} mm</b></span>' for name,value in source_rows)
    legend="".join(f'<span><b style="color:{color}">●</b> {label}</span>' for color,label in
        (("#a5c7e1","<1"),("#65c7ab","1–9"),("#ffd166","10–29"),("#ff8c60","30–49"),("#ff5757","50+")))
    panel=f'''<div style="position:absolute;top:245px;left:50px;right:50px;height:630px;background:#10283c;border-radius:22px;border:3px solid #8faabd;text-align:center;padding:12px 22px">
    <div style="font:700 43px BarlowCB,sans-serif;color:#fff">CHUVA PREVISTA · {escape(STATE["date"][8:10]+"/"+STATE["date"][5:7])}</div>
    <div class="nu-icone" style="position:relative;top:auto;left:auto;right:auto;height:375px">{STATE["svg"]}</div>
    <div style="display:flex;justify-content:center;gap:20px;font:700 31px BarlowCB,sans-serif">{legend.replace("<1","&lt;1")} mm</div>
    <div style="font:700 34px BarlowCB,sans-serif;color:#fff;margin-top:6px">{escape(wet["name"])} · maior ponto consultado: <span class="nu-dig" data-alvo="{fmt(wet["rain_mm"])}">{fmt(wet["rain_mm"])}</span> mm</div>
    <div style="display:flex;justify-content:center;gap:10px;font:700 30px BarlowCB,sans-serif;margin-top:7px">{comparison_html}</div>
    <div style="font:700 23px BarlowCB,sans-serif;color:#c3dbea;margin-top:8px">Pontos, não áreas de alerta · IBGE / MET Norway{ " / Open-Meteo" if models else ""}</div>
    </div>'''
    return C._scene(cena,p,"#0c2031",panel)

def compor(p):
    h=BASE_COMPOR(p)
    return h.replace('>PREVISÃO</div>', '>PILOTO</div>',1).replace('>PREVISÃO<br>DO TEMPO<br>SÃO PAULO<','>PILOTO<br>DO TEMPO<br>SÃO PAULO<',1)

if __name__ == "__main__":
    live.collect=collect
    live.pauta_de_producao=pauta
    produce.pauta=pauta
    C.FAB["numero"]=numero
    C.compor=compor
    live.run("amanhã")
