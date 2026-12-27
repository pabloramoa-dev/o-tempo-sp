"""Mapa guiado pela narração para os Reels do @otemposp (produção).

Em cada cena "quadro" (uma por macro-região) entra um mini mapa fixo: região
falada acesa, cidade citada pulsando, lista das 10 regiões e localizador do
estado. No bloco da maior chuva, mapa do estado com os pontos consultados e a
comparação simples MET / ICON / GFS (só nesse bloco).

Robustez: qualquer falha (malha, rede, shapely) desliga o mapa e o boletim sai
no formato anterior. Ativar explicitamente: SP_MAPA=1. Desligado por padrão.
Validado no Piloto 2 (branch piloto-mapa-guiado-20261204), aprovado em 04/12/2026.
"""
from __future__ import annotations

import math
import os
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from time import monotonic
from html import escape

import requests

from src.otemposp.geo import locations, sectors

UA = {"User-Agent": "OTempoSP/1.0 (https://www.instagram.com/otemposp/)"}
REGIOES = [
    ("norte", "Zona Norte"), ("centro", "Centro"), ("oeste", "Zona Oeste"), ("leste", "Zona Leste"),
    ("sul", "Zona Sul"), ("litoral", "Litoral Paulista"), ("vale_oeste", "Vale do Paraíba Oeste"),
    ("vale_leste", "Vale do Paraíba Leste"), ("mantiqueira", "Serra da Mantiqueira"),
    ("vale_historico", "Vale Histórico e Bocaina"),
]
CURTO = {"norte": "Zona Norte", "centro": "Centro", "oeste": "Zona Oeste", "leste": "Zona Leste",
         "sul": "Zona Sul", "litoral": "Litoral", "vale_oeste": "Vale Oeste", "vale_leste": "Vale Leste",
         "mantiqueira": "Mantiqueira", "vale_historico": "Vale Histórico"}
CAPITAL = ("norte", "centro", "oeste", "leste", "sul")
INTERIOR = ("vale_oeste", "vale_leste", "mantiqueira", "vale_historico")
# Geometria e dados da edição atual (preenchidos por preparar()).
_STATE = ContextVar("mapa_estado", default=None)
_DEADLINE = ContextVar("mapa_deadline", default=None)


def estado_atual():
    return _STATE.get() or {}


@contextmanager
def usar_estado(estado):
    token = _STATE.set(estado)
    try:
        yield
    finally:
        _STATE.reset(token)


def ativo() -> bool:
    return os.environ.get("SP_MAPA", "0").strip().lower() in ("1", "true", "sim", "on")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return "".join(ch for ch in s.casefold() if ch.isalnum())


def get_json(url, params=None):
    prazo = _DEADLINE.get()
    restante = prazo - monotonic() if prazo is not None else 10.0
    if restante <= 0:
        raise TimeoutError("Orçamento de rede do mapa esgotado")
    r = requests.get(url, params=params, timeout=(min(3.0, restante), min(6.0, restante)), headers=UA)
    r.raise_for_status()
    return r.json()


@lru_cache(maxsize=1)
def malha_municipal():
    """Malha municipal de SP: API do IBGE; espelho público (geodata-br, dados IBGE) como reserva."""
    from shapely.geometry import shape
    try:
        mesh = get_json("https://servicodados.ibge.gov.br/api/v3/malhas/estados/35",
                        {"formato": "application/vnd.geo+json", "qualidade": "intermediaria",
                         "intrarregiao": "municipio"})
        nomes = {str(m["id"]): m["nome"] for m in
                 get_json("https://servicodados.ibge.gov.br/api/v1/localidades/estados/35/municipios")}
        feats = [(nomes.get(str(f["properties"]["codarea"]), ""), shape(f["geometry"])) for f in mesh["features"]]
        fonte = "IBGE"
    except (requests.RequestException, KeyError, ValueError) as exc:
        print("Mapa: IBGE indisponível, usando espelho geodata-br:", type(exc).__name__)
        mesh = get_json("https://raw.githubusercontent.com/tbrugz/geodata-br/master/geojson/geojs-35-mun.json")
        feats = [(f["properties"]["name"], shape(f["geometry"])) for f in mesh["features"]]
        fonte = "IBGE (espelho geodata-br)"
    if len(feats) < 600:
        raise ValueError("Malha municipal de SP incompleta")
    return [(n, g if g.is_valid else g.buffer(0)) for n, g in feats], fonte


# Regiões editoriais SIMPLIFICADAS fora da capital: conjuntos de municípios.
MUNICIPIOS = {
    "litoral": ["Ubatuba", "Caraguatatuba", "São Sebastião", "Ilhabela", "Bertioga", "Guarujá", "Santos",
                "São Vicente", "Cubatão", "Praia Grande", "Mongaguá", "Itanhaém", "Peruíbe", "Iguape",
                "Ilha Comprida", "Cananéia"],
    "vale_oeste": ["São José dos Campos", "Jacareí", "Caçapava", "Igaratá", "Santa Branca", "Jambeiro",
                   "Paraibuna"],
    "vale_leste": ["Taubaté", "Tremembé", "Pindamonhangaba", "Roseira", "Aparecida", "Potim", "Guaratinguetá",
                   "Lorena", "Canas", "Cachoeira Paulista", "Cruzeiro", "Lavrinhas", "Piquete",
                   "Redenção da Serra", "Natividade da Serra", "São Luiz do Paraitinga|São Luís do Paraitinga", "Lagoinha"],
    "mantiqueira": ["Campos do Jordão", "Santo Antônio do Pinhal", "São Bento do Sapucaí", "Monteiro Lobato"],
    "vale_historico": ["Bananal", "Arapeí", "São José do Barreiro", "Areias", "Silveiras", "Queluz", "Cunha"],
}

# Projeção simples (equirretangular corrigida na latitude média do estado).
LON0, LAT0, K = -53.25, -19.65, 100.0
COSL = math.cos(math.radians(23.0))
# Área útil do mini mapa (px) dentro da cena quadro.
MAP_W, MAP_H = 690, 250
# Cores discretas, compatíveis com o telão do O Tempo SP.
COR = dict(fundo="#0a1724", estado="#1b2d3d", estado_borda="#3a5469", reg="#284459", reg_borda="#5d7d96",
           ativa="#12a5a3", ativa_borda="#9ff3ea", cidade="#FFD166", ponto="#ffffff", apagado="#8fa6b8")


def regioes_editoriais(feats):
    por_nome = {norm(n): g for n, g in feats}
    from shapely.ops import unary_union
    geoms, avisos = {}, []
    for chave, lista in MUNICIPIOS.items():
        achados = []
        for nome in lista:
            g = next((por_nome[norm(n)] for n in nome.split("|") if norm(n) in por_nome), None)
            if g is None:
                avisos.append(f"{chave}: município não encontrado na malha: {nome}")
            else:
                achados.append(g)
        if not achados:
            raise ValueError(f"Região {chave} sem municípios na malha")
        geoms[chave] = unary_union(achados)
    from shapely.geometry import MultiPoint, Point
    from shapely.ops import unary_union, voronoi_diagram
    capital = por_nome[norm("São Paulo")]
    # Zonas da capital: Voronoi de TODOS os pontos do rodízio, unido por zona e
    # recortado no limite do município. É uma divisão editorial simplificada.
    setores = {k: v["group"] for k, v in sectors().items()}
    sementes = [(Point(p["longitude"], p["latitude"]), setores[p["sector"]]) for p in locations(2)
                if setores[p["sector"]] in CAPITAL]
    celulas = voronoi_diagram(MultiPoint([s for s, _ in sementes]), envelope=capital.envelope.buffer(0.3))
    partes = {k: [] for k in CAPITAL}
    for cel in celulas.geoms:
        dono = next((grupo for pt, grupo in sementes if cel.covers(pt)), None)
        if dono:
            partes[dono].append(cel)
    for k in CAPITAL:
        geoms[k] = unary_union(partes[k]).intersection(capital).buffer(0)
    estado = unary_union([g for _, g in feats]).buffer(0)
    return geoms, capital, estado, avisos


# ------------------------------------------------------------- desenho ---
def xy(lon, lat):
    return (lon - LON0) * K * COSL, (LAT0 - lat) * K


def svg_path(geom, tol):
    if geom.is_empty:
        return ""
    g = geom.simplify(tol, preserve_topology=True)
    polys = [g] if g.geom_type == "Polygon" else [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]
    partes = []
    for poly in polys:
        for anel in [poly.exterior, *poly.interiors]:
            pts = [xy(x, y) for x, y in anel.coords]
            if len(pts) > 3:
                partes.append("M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in pts) + "Z")
    return " ".join(partes)


def caixa(geoms_ou_pts, pad=0.12, aspecto=MAP_W / MAP_H, minimo=40.0):
    xs, ys = [], []
    for g in geoms_ou_pts:
        if isinstance(g, tuple):
            x, y = xy(*g)
            xs.append(x), ys.append(y)
        else:
            a, b, c, d = g.bounds
            for lon, lat in ((a, b), (c, d)):
                x, y = xy(lon, lat)
                xs.append(x), ys.append(y)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    w, h = max(x1 - x0, minimo), max(y1 - y0, minimo / (aspecto or 1))
    w, h = w * (1 + 2 * pad), h * (1 + 2 * pad)
    if aspecto is None:
        pass
    elif w / h < aspecto:
        w = h * aspecto
    else:
        h = w / aspecto
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return (round(cx - w / 2, 2), round(cy - h / 2, 2), round(w, 2), round(h, 2))


def vb_str(v):
    return " ".join(f"{n:g}" for n in v)


def comparacao(lat, lon, day, start_hour=0):
    """ICON e GFS no mesmo ponto e na mesma janela horária da MET (Open-Meteo)."""
    data = get_json("https://api.open-meteo.com/v1/forecast",
                    {"latitude": lat, "longitude": lon, "hourly": "precipitation",
                     "models": "icon_seamless,gfs_seamless", "timezone": "America/Sao_Paulo",
                     "start_date": day, "end_date": day})
    h = data["hourly"]
    horas = [int(t[11:13]) for t in h["time"]]
    vals = {}
    for model in ("icon_seamless", "gfs_seamless"):
        serie = h.get("precipitation_" + model) or []
        janela = [v for hr, v in zip(horas, serie) if hr >= start_hour]
        if len(janela) == 24 - start_hour and all(isinstance(v, (int, float)) and math.isfinite(v) and v >= 0 for v in janela):
            vals[model] = round(sum(janela), 1)
    return vals


def preparar(brief) -> dict | None:
    """Prepara o mapa da edição. Devolve None (sem mapa) em qualquer falha."""
    if not ativo() or brief.get("especial_alerta") or brief.get("especial_eventos"):
        return None
    estado = {}
    token = _STATE.set(estado)
    prazo = _DEADLINE.set(monotonic() + 20.0)
    try:
        from shapely.geometry import Point
        cat = {p["name"]: p for p in locations(2)}
        conf = sectors()
        cards = brief["cards"]
        if {c.get("sector") for c in cards} != set(conf) or any(c["point"] not in cat for c in cards):
            return None
        points = [dict(name=c["point"], sector=c["sector"], latitude=cat[c["point"]]["latitude"],
                       longitude=cat[c["point"]]["longitude"], rain_mm=c.get("rain_mm")) for c in cards]
        feats, fonte = malha_municipal()
        geoms, capital, geom_estado, avisos = regioes_editoriais(feats)
        for p in points:
            grupo = conf[p["sector"]]["group"]
            if not geoms[grupo].buffer(0.01).covers(Point(p["longitude"], p["latitude"])):
                avisos.append(f"ponto {p['name']} fora do desenho da região {grupo}")
        estado.update(
            paths={k: svg_path(g, 0.0012 if k in CAPITAL else 0.004) for k, g in geoms.items()},
            estado=svg_path(geom_estado, 0.01), estado_detalhe=svg_path(geom_estado, 0.006),
            vistas={"estado": caixa([geom_estado], pad=0.03), "estado_nat": caixa([geom_estado], pad=0.02, aspecto=None),
                    "capital": caixa([capital], pad=0.06),
                    "litoral": caixa([geoms["litoral"], capital], pad=0.04),
                    "interior": caixa([geoms[k] for k in INTERIOR], pad=0.08)},
            coord={p["name"]: (p["longitude"], p["latitude"]) for p in points},
            points=points, date=brief["date"])
        chuvas = [p for p in points if isinstance(p["rain_mm"], (int, float)) and not isinstance(p["rain_mm"], bool) and math.isfinite(p["rain_mm"]) and p["rain_mm"] > 0]
        if chuvas:
            wet = max(chuvas, key=lambda p: p["rain_mm"])
            try:
                models = {} if brief.get("is_fixture") else comparacao(wet["latitude"], wet["longitude"], brief["date"], int(brief.get("hora_inicio") or 0))
            except (requests.RequestException, ValueError, KeyError, TypeError, TimeoutError) as exc:
                models = {}
                print("Mapa: comparação de modelos indisponível; só MET:", type(exc).__name__)
            estado.update(wet=wet, models=models)
        for a in avisos:
            print("AVISO mapa:", a)
        return {"ativo": True, "malha": fonte, "avisos": avisos, "estado": estado,
                "maior_chuva": ({"ponto": estado_atual()["wet"]["name"], "met_mm": estado_atual()["wet"]["rain_mm"],
                                 "modelos_mm": estado_atual()["models"]} if "wet" in estado_atual() else None)}
    except Exception as exc:  # o mapa nunca pode derrubar a publicação
        print("Mapa desligado nesta edição:", type(exc).__name__, exc)
        return None
    finally:
        _DEADLINE.reset(prazo)
        _STATE.reset(token)


def pronto() -> bool:
    return bool(estado_atual().get("paths"))


def vista_da_regiao(chave):
    return "capital" if chave in CAPITAL else "litoral" if chave == "litoral" else "interior"


def regioes_svg(ativa=None, ppu=1.0):
    borda = 1.1
    out = [f'<path d="{estado_atual()["estado_detalhe"]}" fill="{COR["estado"]}" stroke="{COR["estado_borda"]}" '
           f'stroke-width="{borda}" vector-effect="non-scaling-stroke"/>']
    for n, (chave, _) in enumerate(REGIOES):
        if chave == ativa:
            continue
        tom = COR["reg"] if n % 2 == 0 else "#33536b"
        out.append(f'<path class="mg-reg" data-regiao="{chave}" d="{estado_atual()["paths"][chave]}" fill="{tom}" '
                   f'stroke="{COR["reg_borda"]}" stroke-width="{borda}" vector-effect="non-scaling-stroke"/>')
    if ativa:  # por último, para ficar por cima das vizinhas
        out.append(f'<path class="mg-reg mg-ativa" data-regiao="{ativa}" d="{estado_atual()["paths"][ativa]}" '
                   f'fill="{COR["ativa"]}" fill-opacity="0.88" stroke="{COR["ativa_borda"]}" stroke-width="2.6" '
                   f'vector-effect="non-scaling-stroke"/>')
    return "".join(out)


def mini_mapa(chave, cidades, falada, todas):
    """Mini mapa fixo de uma cena quadro: região ativa, cidade citada e localizador."""
    seq = [k for k, _ in REGIOES]
    vista = vista_da_regiao(chave)
    anterior = "estado"
    vb = estado_atual()["vistas"][vista]
    vb_de = estado_atual()["vistas"][anterior]
    ppu = MAP_W / vb[2]           # px por unidade do mapa na vista final
    u = 1 / ppu                   # 1 px em unidades do mapa
    pontos = []
    for nome, (lon, lat) in todas.items():   # todos os pontos consultados no boletim
        x, y = xy(lon, lat)
        pontos.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{3.6*u:.3f}" fill="{COR["apagado"]}" opacity="0.75"/>')
    for c in cidades:            # pontos da região ativa
        if c["nome"] == falada["nome"] or c["nome"] not in todas:
            continue
        x, y = xy(*todas[c["nome"]])
        pontos.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{6.5*u:.3f}" fill="#0a1724" stroke="{COR["ponto"]}" '
                      f'stroke-width="{3*u:.3f}"/>')
    fx, fy = xy(*todas[falada["nome"]])
    rotulo = f'{falada["nome"].upper()} · {falada["max"]}°'
    # rótulo à direita, ou à esquerda se faltar espaço
    px_x = (fx - vb[0]) * ppu
    larg = len(rotulo) * 13.5 + 20
    esquerda = px_x + 22 + larg > MAP_W - 6
    tx = fx - 20 * u if esquerda else fx + 20 * u
    ty = fy - 14 * u if (fy - vb[1]) * ppu > 40 else fy + 34 * u
    ancora = "end" if esquerda else "start"
    cidade = (f'<g class="mg-cidade" opacity="0">'
              f'<circle class="mg-pulso" cx="{fx:.2f}" cy="{fy:.2f}" r="{11*u:.3f}" fill="none" '
              f'stroke="{COR["cidade"]}" stroke-width="{4*u:.3f}" data-r0="{11*u:.3f}" data-r1="{38*u:.3f}"/>'
              f'<circle cx="{fx:.2f}" cy="{fy:.2f}" r="{11*u:.3f}" fill="{COR["cidade"]}" stroke="#10202e" '
              f'stroke-width="{3.5*u:.3f}"/>'
              f'<text x="{tx:.2f}" y="{ty:.2f}" text-anchor="{ancora}" font-family="BarlowCB, sans-serif" '
              f'font-size="{27*u:.3f}" font-weight="700" fill="#ffffff" stroke="#0a1724" stroke-width="{7*u:.3f}" '
              f'paint-order="stroke" stroke-linejoin="round">{escape(rotulo)}</text></g>')
    mapa = (f'<svg class="mg-svg" viewBox="{vb_str(vb)}" data-de="{vb_str(vb_de)}" data-para="{vb_str(vb)}" '
            f'width="{MAP_W}" height="{MAP_H}" preserveAspectRatio="xMidYMid meet" '
            f'xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Mapa: {escape(dict(REGIOES)[chave])}">'
            f'{regioes_svg(chave, ppu)}{"".join(pontos)}{cidade}</svg>')
    # Localizador: estado inteiro + retângulo da área mostrada.
    ve = estado_atual()["vistas"]["estado_nat"]
    loc = (f'<svg class="mg-loc" viewBox="{vb_str(ve)}" width="150" height="{150*ve[3]/ve[2]:.0f}" '
           f'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
           f'<path d="{estado_atual()["estado"]}" fill="#22394c" stroke="#7d9bb2" stroke-width="1.2" vector-effect="non-scaling-stroke"/>'
           f'<path d="{estado_atual()["paths"][chave]}" fill="{COR["ativa"]}"/>'
           f'<rect x="{vb[0]:.1f}" y="{vb[1]:.1f}" width="{vb[2]:.1f}" height="{vb[3]:.1f}" fill="none" '
           f'stroke="{COR["cidade"]}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>')
    itens = []
    pos = seq.index(chave)
    for k, (chv, _) in enumerate(REGIOES):
        estado = "mg-atual" if k == pos else "mg-futura"
        marca = "▶" if k == pos else "·"
        itens.append(f'<div class="mg-item {estado}"><span class="mg-marca">{marca}</span>{escape(CURTO[chv].upper())}</div>')
    barra = ""  # ordem editorial variável
    return (f'<div class="mg-box" data-qa-bounds="true" data-layout-allow-overlap="true" data-cidade="{escape(falada["nome"])}">'
            f'<div class="mg-lista">{"".join(itens)}{barra}</div>'
            f'<div class="mg-col"><div class="mg-mapa">{mapa}<div class="mg-loc-wrap">{loc}</div></div>'
            f'<div class="mg-leg"><span><i class="mg-sw-reg"></i>REGIÃO ATUAL</span>'
            f'<span><i class="mg-sw-cid"></i>CIDADE CITADA</span><span><i class="mg-sw-pt"></i>PONTO CONSULTADO</span></div>'
            f'<div class="mg-nota">Previsão vale para o ponto consultado, não para a região inteira</div>'
            f'</div></div>')


def quadro_html(res):
    """Mini mapa da cena quadro desta região (texto do beat regional)."""
    dados = res["dados"]
    cidades = dados["cidades"]
    if not cidades or len({c["regiao"] for c in cidades}) != 1:
        return ""
    chave = cidades[0]["regiao"]
    falada = next((c for c in cidades if c["nome"] == dados.get("cidade_falada")), None)
    if falada is None or not pronto():
        return ""
    todas = dict(estado_atual()["coord"])
    if falada["nome"] not in todas:
        return ""
    return mini_mapa(chave, cidades, falada, todas)


def fmt(v):
    return f"{v:g}".replace(".", ",")


def chuva_html(d):
    """Painel do bloco de maior chuva, ou "" para manter a cena padrão."""
    if d.get("sub") != "MAIOR CHUVA PREVISTA" or "wet" not in estado_atual() or not pronto():
        return ""
    wet, models = estado_atual()["wet"], estado_atual()["models"]
    if d.get("local") != wet["name"]:
        return ""
    ve = estado_atual()["vistas"]["estado_nat"]
    u = ve[2] / 940
    def cor(v):
        return "#a5c7e1" if v < 1 else "#65c7ab" if v < 10 else "#ffd166" if v < 30 else "#ff8c60" if v < 50 else "#ff5757"
    dots = []
    for pt in sorted(estado_atual()["points"], key=lambda q: q["rain_mm"] or 0):
        x, y = xy(pt["longitude"], pt["latitude"])
        dots.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{7*u:.3f}" fill="{cor(pt["rain_mm"] or 0)}" stroke="#fff" stroke-width="{1.6*u:.3f}"/>')
    wx, wy = xy(wet["longitude"], wet["latitude"])
    dots.append(f'<circle class="mg-pulso" cx="{wx:.2f}" cy="{wy:.2f}" r="{13*u:.3f}" fill="none" stroke="#fff" '
                f'stroke-width="{3*u:.3f}" data-r0="{13*u:.3f}" data-r1="{36*u:.3f}"/>')
    # inserto da capital+leste: o estado inteiro deixa os pontos colados
    vi = estado_atual()["vistas"]["litoral"]
    mapa = (f'<svg viewBox="{vb_str(ve)}" width="940" height="{940*ve[3]/ve[2]:.0f}" xmlns="http://www.w3.org/2000/svg" role="img" '
            f'aria-label="Pontos consultados e chuva prevista">{regioes_svg(None)}'
            f'<rect x="{vi[0]:.1f}" y="{vi[1]:.1f}" width="{vi[2]:.1f}" height="{vi[3]:.1f}" fill="none" stroke="#ffd166" '
            f'stroke-width="1.5" stroke-dasharray="6 5" vector-effect="non-scaling-stroke"/>{"".join(dots)}</svg>')
    zoom = (f'<svg viewBox="{vb_str(vi)}" width="430" height="{430*vi[3]/vi[2]:.0f}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
            f'{regioes_svg(None)}' + "".join(
                f'<circle cx="{xy(q["longitude"], q["latitude"])[0]:.2f}" cy="{xy(q["longitude"], q["latitude"])[1]:.2f}" '
                f'r="{7*vi[2]/430:.3f}" fill="{cor(q["rain_mm"] or 0)}" stroke="#fff" stroke-width="{1.5*vi[2]/430:.3f}"/>'
                for q in sorted(estado_atual()["points"], key=lambda q: q["rain_mm"] or 0))
            + f'<circle cx="{wx:.2f}" cy="{wy:.2f}" r="{13*vi[2]/430:.3f}" fill="none" stroke="#fff" stroke-width="{3*vi[2]/430:.3f}"/></svg>')
    linhas = [("MET", wet["rain_mm"])] + [(rot, models[k]) for rot, k in (("ICON", "icon_seamless"), ("GFS", "gfs_seamless")) if k in models]
    comp = "".join(f'<span class="ch-mod"><b>{n}</b> {fmt(v)} mm</span>' for n, v in linhas)
    legenda = "".join(f'<span><b style="color:{c}">●</b> {t}</span>' for c, t in
                      (("#a5c7e1", "&lt;1"), ("#65c7ab", "1–9"), ("#ffd166", "10–29"), ("#ff8c60", "30–49"), ("#ff5757", "50+")))
    painel = f'''<div class="ch-painel" data-qa-bounds="true">
  <div class="ch-tit">MAIOR CHUVA PREVISTA · {escape(estado_atual()["date"][8:10] + "/" + estado_atual()["date"][5:7])}</div>
  <div class="ch-mapa">{mapa}<div class="ch-zoom">{zoom}<span>CAPITAL · LITORAL · VALE</span></div></div>
  <div class="ch-leg">{legenda} <span>mm</span></div>
  <div class="ch-local">{escape(wet["name"].upper())} · <span class="nu-dig" data-alvo="{fmt(wet["rain_mm"])}">{fmt(wet["rain_mm"])}</span> MM</div>
  <div class="ch-comp"><span class="ch-comp-rot">{"MESMO PONTO, " + str(len(linhas)) + " MODELOS:" if len(linhas) > 1 else "FONTE:"}</span>{comp}</div>
  <div class="ch-fonte">Pontos consultados, não áreas de alerta · MET Norway{" · ICON/GFS via Open-Meteo" if models else ""} · malha IBGE</div>
 </div>'''
    return painel


CSS = r'''
/* ===== PILOTO 2: mini mapa guiado pela narração ===== */
.mg-box { position:absolute; top:640px; left:44px; right:44px; height:352px; display:flex; gap:14px;
  padding:12px 14px; background:rgba(10,23,36,.94); border:5px solid #10202e; border-radius:22px; box-shadow:0 10px 0 #10202e; opacity:0; }
.mg-lista { width:226px; flex:0 0 226px; display:flex; flex-direction:column; gap:1px; }
.mg-item { font-family:"BarlowCB",sans-serif; font-size:24px; line-height:29px; color:#6f8799; padding:0 8px; border-radius:7px; white-space:nowrap; }
.mg-marca { display:inline-block; width:22px; }
.mg-feita { color:#a9bccb; }
.mg-feita .mg-marca { color:#65c7ab; }
.mg-atual { background:#12a5a3; color:#ffffff; box-shadow:inset 5px 0 0 #FFD166; }
.mg-atual .mg-marca { color:#FFD166; }
.mg-prog { margin-top:6px; height:8px; border-radius:4px; background:#22364a; overflow:hidden; }
.mg-prog-fill { height:100%; background:#FFD166; border-radius:4px; }
.mg-col { flex:1; min-width:0; display:flex; flex-direction:column; }
.mg-mapa { position:relative; width:690px; height:250px; border-radius:12px; overflow:hidden; background:#0a1724; }
.mg-svg { display:block; }
.mg-loc-wrap { position:absolute; right:6px; bottom:6px; padding:4px; background:rgba(10,23,36,.86); border:2px solid #3a5469; border-radius:8px; line-height:0; }
.mg-leg { display:flex; justify-content:center; gap:18px; margin-top:7px; font-family:"BarlowCB",sans-serif; font-size:22px; color:#d6e4ee; white-space:nowrap; }
.mg-leg i { display:inline-block; vertical-align:-2px; margin-right:6px; }
.mg-sw-reg { width:22px; height:16px; background:#12a5a3; border:2px solid #9ff3ea; border-radius:3px; }
.mg-sw-cid { width:16px; height:16px; background:#FFD166; border:2px solid #10202e; border-radius:50%; box-shadow:0 0 0 3px rgba(255,209,102,.45); }
.mg-sw-pt { width:12px; height:12px; background:#0a1724; border:3px solid #fff; border-radius:50%; }
.mg-nota { margin-top:3px; text-align:center; font-family:"BarlowCB",sans-serif; font-size:20px; color:#FFD166; white-space:nowrap; }
/* ===== PILOTO 2: bloco da maior chuva ===== */
.ch-painel { position:absolute; top:245px; left:44px; right:44px; height:628px; background:#10283c; border-radius:22px;
  border:5px solid #10202e; box-shadow:0 12px 0 #10202e; text-align:center; padding:10px 18px; }
.ch-tit { font:700 44px "BarlowC",sans-serif; color:#fff; }
.ch-mapa { position:relative; height:330px; display:flex; justify-content:flex-start; overflow:hidden; border-radius:12px; background:#0a1724; }
.ch-mapa > svg { height:330px; width:auto; }
.ch-zoom { position:absolute; right:6px; top:6px; background:#0a1724; border:3px solid #ffd166; border-radius:10px; line-height:0; padding:3px; }
.ch-zoom svg { width:330px; height:auto; }
.ch-zoom span { display:block; font:700 18px "BarlowCB",sans-serif; color:#ffd166; line-height:22px; }
.ch-leg { display:flex; justify-content:center; gap:18px; font:700 28px "BarlowCB",sans-serif; margin-top:6px; }
.ch-local { font:700 40px "BarlowC",sans-serif; color:#fff; margin-top:4px; }
.ch-comp { display:flex; justify-content:center; align-items:center; gap:10px; margin-top:8px; font:700 30px "BarlowCB",sans-serif; }
.ch-comp-rot { font-size:24px; color:#c3dbea; }
.ch-mod { background:#28485f; border-radius:12px; padding:5px 16px; }
.ch-mod b { color:#ffd166; }
.ch-fonte { font:700 21px "BarlowCB",sans-serif; color:#c3dbea; margin-top:8px; }
'''

JS = r'''
  // ===== PILOTO 2: mapa guiado pela narração =====
  (function () {
    var nrm = function (s) { return (s || "").toUpperCase().replace(/[^A-ZÁÉÍÓÚÂÊÔÃÕÇÀ]/g, ""); };
    function quandoFala(c, nome) {
      var tk = nome.split(/\s+/).map(nrm).filter(Boolean);
      for (var i = 0; i < D.palavras.length; i++) {
        var w = D.palavras[i];
        if (w[0] < c.ini || w[0] >= c.fim || nrm(w[2]) !== tk[0]) continue;
        var igual = tk.every(function (t, j) { var p = D.palavras[i+j]; return p && p[0] < c.fim && nrm(p[2]) === t; });
        if (igual) return w[0];
      }
      return null;
    }
    function pulsar(ring, t0, tf) {
      var r0 = parseFloat(ring.getAttribute("data-r0")), r1 = parseFloat(ring.getAttribute("data-r1"));
      var n = Math.max(0, Math.floor((tf - t0) / 0.9) - 1);
      tl.fromTo(ring, { attr: { r: r0 }, opacity: 0.95 }, { attr: { r: r1 }, opacity: 0, duration: 0.9, repeat: n, ease: "power1.out" }, t0);
    }
    D.cenas.forEach(function (c) {
      var id = c.id;
      if (c.tipo === "quadro") {
        var box = q(id, ".mg-box");
        if (!box) return;
        tl.fromTo(box, { opacity: 0 }, { opacity: 1, duration: 0.25, ease: "none" }, c.ini + 0.18);
        var svg = q(id, ".mg-svg"), de = svg.getAttribute("data-de"), para = svg.getAttribute("data-para");
        if (de !== para) tl.fromTo(svg, { attr: { viewBox: de } }, { attr: { viewBox: para }, duration: 0.85, ease: "power2.inOut" }, c.ini + 0.25);
        tl.fromTo(qa(id, ".mg-ativa"), { opacity: 0.2 }, { opacity: 1, duration: 0.35, ease: "power1.out" }, c.ini + 0.3);
        tl.fromTo(q(id, ".mg-atual"), { scale: 0.85 }, { scale: 1, duration: 0.3, ease: "back.out(2)", transformOrigin: "0% 50%" }, c.ini + 0.3);
        var inicio = quandoFala(c, box.getAttribute("data-cidade"));
        if (inicio === null || inicio >= c.fim - 0.2) return;
        var t0 = Math.max(c.ini, inicio);
        tl.fromTo(q(id, ".mg-cidade"), { opacity: 0 }, { opacity: 1, duration: 0.2, ease: "none" }, t0);
        pulsar(q(id, ".mg-cidade .mg-pulso"), t0, c.fim);
      }
      if (c.tipo === "numero") {
        var anel = q(id, ".ch-painel .mg-pulso");
        if (anel) pulsar(anel, c.ini + 0.4, c.fim);
      }
    });
  })();
'''
