"""Piloto 2 — mapa guiado pela narração (O Tempo SP). SOMENTE ARTIFACT.

Renderiza o boletim REAL de amanhã com Bia e Bira, igual à produção, mas:
  * cada cena "quadro" (uma por região) ganha um mini mapa fixo, com a região
    falada acesa, a cidade citada pulsando e a lista das 10 regiões;
  * o zoom é só visual: estado -> capital -> litoral -> vale/serra;
  * o bloco da maior chuva mostra o mapa do estado com os pontos consultados
    e a comparação simples MET / ICON / GFS (só nesse bloco).

Nada aqui altera o pipeline de produção: tudo entra por monkeypatch local
(live.collect, live.render_brief, compor.FAB, compor.compor). Não há nenhuma
chamada à Meta/Instagram neste script.
"""
from __future__ import annotations

import json
import math
import shutil
import unicodedata
from html import escape
from pathlib import Path

import requests
from shapely.geometry import MultiPoint, Point, shape
from shapely.ops import unary_union, voronoi_diagram

from scripts import live, produce
from hyperframes import gerar_dupla as dupla
from src.otemposp.geo import locations

OUT = Path("output")
C = dupla.C
STATE: dict = {}
BASE_COLLECT = live.collect
BASE_RENDER = live.render_brief
BASE_NUMERO = C.FAB["numero"]
BASE_COMPOR = C.compor
UA = {"User-Agent": "OTempoSP/1.0 piloto (https://www.instagram.com/otemposp/)"}

# Ordem e nomes das macro-regiões editoriais (iguais a scripts/produce.py).
REGIOES = produce.REGIOES
CURTO = {"norte": "Zona Norte", "centro": "Centro", "oeste": "Zona Oeste", "leste": "Zona Leste",
         "sul": "Zona Sul", "litoral": "Litoral", "vale_oeste": "Vale Oeste", "vale_leste": "Vale Leste",
         "mantiqueira": "Mantiqueira", "vale_historico": "Vale Histórico"}
CAPITAL = ("norte", "centro", "oeste", "leste", "sul")
INTERIOR = ("vale_oeste", "vale_leste", "mantiqueira", "vale_historico")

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


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return "".join(ch for ch in s.casefold() if ch.isalnum())


def get_json(url, params=None):
    r = requests.get(url, params=params, timeout=90, headers=UA)
    r.raise_for_status()
    return r.json()


# ------------------------------------------------------------------ base ---
def malha_municipal():
    """Malha municipal de SP: API do IBGE; espelho público (geodata-br, dados IBGE) como reserva."""
    try:
        mesh = get_json("https://servicodados.ibge.gov.br/api/v3/malhas/estados/35",
                        {"formato": "application/vnd.geo+json", "qualidade": "intermediaria",
                         "intrarregiao": "municipio"})
        nomes = {str(m["id"]): m["nome"] for m in
                 get_json("https://servicodados.ibge.gov.br/api/v1/localidades/estados/35/municipios")}
        feats = [(nomes.get(str(f["properties"]["codarea"]), ""), shape(f["geometry"])) for f in mesh["features"]]
        fonte = "IBGE — API de malhas v3 e localidades"
    except (requests.RequestException, KeyError, ValueError) as exc:
        print("IBGE indisponível, usando espelho geodata-br:", type(exc).__name__)
        mesh = get_json("https://raw.githubusercontent.com/tbrugz/geodata-br/master/geojson/geojs-35-mun.json")
        feats = [(f["properties"]["name"], shape(f["geometry"])) for f in mesh["features"]]
        fonte = "geodata-br (malha municipal IBGE)"
    if len(feats) < 600:
        raise ValueError("Malha municipal de SP incompleta")
    return [(n, g if g.is_valid else g.buffer(0)) for n, g in feats], fonte


def regioes_editoriais(feats):
    por_nome = {norm(n): g for n, g in feats}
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
    capital = por_nome[norm("São Paulo")]
    # Zonas da capital: Voronoi de TODOS os pontos do rodízio, unido por zona e
    # recortado no limite do município. É uma divisão editorial simplificada.
    setores = {k: v["group"] for k, v in __import__("src.otemposp.geo", fromlist=["sectors"]).sectors().items()}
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


def preparar_mapa(points):
    feats, fonte = malha_municipal()
    geoms, capital, estado, avisos = regioes_editoriais(feats)
    coord = {p["name"]: (p["longitude"], p["latitude"]) for p in locations(2)}
    coord.update({p["name"]: (p["longitude"], p["latitude"]) for p in points})
    # Cada ponto consultado precisa cair dentro da sua região desenhada.
    from src.otemposp.geo import sectors
    for p in points:
        grupo = sectors()[p["sector"]]["group"]
        if not geoms[grupo].buffer(0.01).covers(Point(p["longitude"], p["latitude"])):
            avisos.append(f"ponto {p['name']} fora do desenho da região {grupo}")
    paths = {k: svg_path(g, 0.0012 if k in CAPITAL else 0.004) for k, g in geoms.items()}
    vistas = {
        "estado": caixa([estado], pad=0.03),
        "estado_nat": caixa([estado], pad=0.02, aspecto=None),
        "capital": caixa([capital], pad=0.06),
        "litoral": caixa([geoms["litoral"], capital], pad=0.04),
        "interior": caixa([geoms[k] for k in INTERIOR], pad=0.08),
    }
    STATE.update(paths=paths, estado=svg_path(estado, 0.01), capital=svg_path(capital, 0.0012),
                 estado_detalhe=svg_path(estado, 0.006), vistas=vistas, coord=coord,
                 fonte_malha=fonte, avisos=avisos,
                 area_km2={k: round(g.area * 111.32 ** 2 * COSL, 1) for k, g in geoms.items()})
    for a in avisos:
        print("AVISO mapa:", a)


def vista_da_regiao(chave):
    return "capital" if chave in CAPITAL else "litoral" if chave == "litoral" else "interior"


def regioes_svg(ativa=None, ppu=1.0):
    borda = 1.1
    out = [f'<path d="{STATE["estado_detalhe"]}" fill="{COR["estado"]}" stroke="{COR["estado_borda"]}" '
           f'stroke-width="{borda}" vector-effect="non-scaling-stroke"/>']
    for n, (chave, _) in enumerate(REGIOES):
        if chave == ativa:
            continue
        tom = COR["reg"] if n % 2 == 0 else "#33536b"
        out.append(f'<path class="mg-reg" data-regiao="{chave}" d="{STATE["paths"][chave]}" fill="{tom}" '
                   f'stroke="{COR["reg_borda"]}" stroke-width="{borda}" vector-effect="non-scaling-stroke"/>')
    if ativa:  # por último, para ficar por cima das vizinhas
        out.append(f'<path class="mg-reg mg-ativa" data-regiao="{ativa}" d="{STATE["paths"][ativa]}" '
                   f'fill="{COR["ativa"]}" fill-opacity="0.88" stroke="{COR["ativa_borda"]}" stroke-width="2.6" '
                   f'vector-effect="non-scaling-stroke"/>')
    return "".join(out)


def mini_mapa(cena_idx, chave, cidades, falada, todas):
    """Mini mapa fixo de uma cena quadro: região ativa, cidade citada e localizador."""
    seq = [k for k, _ in REGIOES]
    vista = vista_da_regiao(chave)
    anterior = "estado" if seq.index(chave) == 0 else vista_da_regiao(seq[seq.index(chave) - 1])
    vb = STATE["vistas"][vista]
    vb_de = STATE["vistas"][anterior]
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
    ve = STATE["vistas"]["estado_nat"]
    loc = (f'<svg class="mg-loc" viewBox="{vb_str(ve)}" width="150" height="{150*ve[3]/ve[2]:.0f}" '
           f'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
           f'<path d="{STATE["estado"]}" fill="#22394c" stroke="#7d9bb2" stroke-width="1.2" vector-effect="non-scaling-stroke"/>'
           f'<path d="{STATE["paths"][chave]}" fill="{COR["ativa"]}"/>'
           f'<rect x="{vb[0]:.1f}" y="{vb[1]:.1f}" width="{vb[2]:.1f}" height="{vb[3]:.1f}" fill="none" '
           f'stroke="{COR["cidade"]}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>')
    itens = []
    pos = seq.index(chave)
    for k, (chv, _) in enumerate(REGIOES):
        estado = "mg-atual" if k == pos else "mg-feita" if k < pos else "mg-futura"
        marca = "▶" if k == pos else "✓" if k < pos else "·"
        itens.append(f'<div class="mg-item {estado}"><span class="mg-marca">{marca}</span>{escape(CURTO[chv].upper())}</div>')
    barra = f'<div class="mg-prog"><div class="mg-prog-fill" style="width:{(pos + 1) / len(seq) * 100:.1f}%"></div></div>'
    return (f'<div class="mg-box" data-qa-bounds="true" data-layout-allow-overlap="true" data-cidade="{escape(falada["nome"])}">'
            f'<div class="mg-lista">{"".join(itens)}{barra}</div>'
            f'<div class="mg-col"><div class="mg-mapa">{mapa}<div class="mg-loc-wrap">{loc}</div></div>'
            f'<div class="mg-leg"><span><i class="mg-sw-reg"></i>REGIÃO ATUAL</span>'
            f'<span><i class="mg-sw-cid"></i>CIDADE CITADA</span><span><i class="mg-sw-pt"></i>PONTO CONSULTADO</span></div>'
            f'<div class="mg-nota">Previsão vale para o ponto consultado, não para a região inteira</div>'
            f'</div></div>')


# ----------------------------------------------------------- cenas novas ---
def cena_quadro_mapa(p, cena, bat):
    """Cópia local de compor.cena_quadro em modo compacto + mini mapa guiado."""
    res = bat[cena["batidas"][0]]
    cidades = res["dados"]["cidades"]

    def metric(c, key, unit, decimals=0):
        v = c.get(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            return "—"
        return f"{v:.{decimals}f}".replace(".", ",") + unit
    linhas, volumes = [], []
    for indice, c in enumerate(cidades):
        volume = metric(c, "chuva_mm", " mm", decimals=1)
        volumes.append(f'<text class="qd-chuva-valor" x="458" y="{92 + indice * 62}" text-anchor="middle" '
                       f'dominant-baseline="middle" font-family="BarlowC, sans-serif" font-size="34" '
                       f'font-weight="800" fill="#ffffff">VOLUME {C.esc(volume)}</text>')
        linhas.append(f'''
  <div class="qd-linha" data-cidade="{C.esc(c["nome"])}">
   <div class="qd-barra"></div>
   <div class="qd-main"><div class="qd-cidade" style="font-size:35px">{C.icone_local(c)} {C.esc(c["nome"].upper())}</div>
   <div class="qd-cels"><span class="qd-min">{metric(c, "min", "°")}</span><span class="qd-max">{metric(c, "max", "°")}</span></div></div>
  </div>''')
    chave = cidades[0]["regiao"]
    titulo = dict(REGIOES)[chave]
    # cidade citada = a que está na fala ("Região: Cidade, N graus."); reserva: maior máxima
    fala = res["fala"]
    falada = next((c for c in cidades if fala.startswith(f"{titulo}: {c['nome']},")), None) \
        or max(cidades, key=lambda item: item["max"])
    todas = {n: STATE["coord"][n] for n in STATE["todas"]}
    mapa = mini_mapa(cena["id"], chave, cidades, falada, todas)
    STATE.setdefault("cenas_mapa", {})[cena["id"]] = (
        dict(cena=cena["id"], regiao=chave, titulo=titulo, fala=fala, cidade_citada=falada["nome"],
             coord=todas[falada["nome"]], vista=vista_da_regiao(chave), pontos_regiao=[c["nome"] for c in cidades]))
    miolo = f'''{C.paisagem(p["ceu"], "qd" + cena["id"])}
 <div class="qd-veu"></div>
 <div class="qd-topo"><span class="qd-check">✓</span><span class="qd-titulo">{C.esc(res["dados"].get("titulo", "NA REGIÃO"))}</span></div>
 <div class="qd-painel qd-compacto">
  <div class="qd-head"><span>POR SETOR</span><span class="qd-chuva-titulo">CHUVA</span><span class="qd-cols"><b>MÍN</b><b>MÁX</b></span></div>
  {"".join(linhas)}
  <svg class="qd-chuva-sobreposta" viewBox="0 0 992 700" width="992" height="700" xmlns="http://www.w3.org/2000/svg" aria-label="Volume de chuva em milímetros">{"".join(volumes)}</svg>
  <div class="qd-dicas" data-qa-bounds="true">{C.esc(" · ".join(p.get("dicas_praticas", [])))}</div>
 </div>
 {mapa}'''
    return C._scene(cena, p, C.NAVY2, miolo)


def fmt(v):
    return f"{v:g}".replace(".", ",")


def numero_chuva(p, cena, bat):
    b = bat[cena["batidas"][0]]
    d = b["dados"]
    if d.get("sub") != "MAIOR CHUVA PREVISTA" or "wet" not in STATE:
        return BASE_NUMERO(p, cena, bat)
    wet, models = STATE["wet"], STATE["models"]
    ve = STATE["vistas"]["estado_nat"]
    u = ve[2] / 940
    def cor(v):
        return "#a5c7e1" if v < 1 else "#65c7ab" if v < 10 else "#ffd166" if v < 30 else "#ff8c60" if v < 50 else "#ff5757"
    dots = []
    for pt in sorted(STATE["points"], key=lambda q: q["rain_mm"]):
        x, y = xy(pt["longitude"], pt["latitude"])
        dots.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{7*u:.3f}" fill="{cor(pt["rain_mm"])}" stroke="#fff" stroke-width="{1.6*u:.3f}"/>')
    wx, wy = xy(wet["longitude"], wet["latitude"])
    dots.append(f'<circle class="mg-pulso" cx="{wx:.2f}" cy="{wy:.2f}" r="{13*u:.3f}" fill="none" stroke="#fff" '
                f'stroke-width="{3*u:.3f}" data-r0="{13*u:.3f}" data-r1="{36*u:.3f}"/>')
    # inserto da capital+leste: o estado inteiro deixa os pontos colados
    vi = STATE["vistas"]["litoral"]
    mapa = (f'<svg viewBox="{vb_str(ve)}" width="940" height="{940*ve[3]/ve[2]:.0f}" xmlns="http://www.w3.org/2000/svg" role="img" '
            f'aria-label="Pontos consultados e chuva prevista">{regioes_svg(None)}'
            f'<rect x="{vi[0]:.1f}" y="{vi[1]:.1f}" width="{vi[2]:.1f}" height="{vi[3]:.1f}" fill="none" stroke="#ffd166" '
            f'stroke-width="1.5" stroke-dasharray="6 5" vector-effect="non-scaling-stroke"/>{"".join(dots)}</svg>')
    zoom = (f'<svg viewBox="{vb_str(vi)}" width="430" height="{430*vi[3]/vi[2]:.0f}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
            f'{regioes_svg(None)}' + "".join(
                f'<circle cx="{xy(q["longitude"], q["latitude"])[0]:.2f}" cy="{xy(q["longitude"], q["latitude"])[1]:.2f}" '
                f'r="{7*vi[2]/430:.3f}" fill="{cor(q["rain_mm"])}" stroke="#fff" stroke-width="{1.5*vi[2]/430:.3f}"/>'
                for q in sorted(STATE["points"], key=lambda q: q["rain_mm"]))
            + f'<circle cx="{wx:.2f}" cy="{wy:.2f}" r="{13*vi[2]/430:.3f}" fill="none" stroke="#fff" stroke-width="{3*vi[2]/430:.3f}"/></svg>')
    linhas = [("MET", wet["rain_mm"])] + [(rot, models[k]) for rot, k in (("ICON", "icon_seamless"), ("GFS", "gfs_seamless")) if k in models]
    comp = "".join(f'<span class="ch-mod"><b>{n}</b> {fmt(v)} mm</span>' for n, v in linhas)
    legenda = "".join(f'<span><b style="color:{c}">●</b> {t}</span>' for c, t in
                      (("#a5c7e1", "&lt;1"), ("#65c7ab", "1–9"), ("#ffd166", "10–29"), ("#ff8c60", "30–49"), ("#ff5757", "50+")))
    painel = f'''<div class="ch-painel" data-qa-bounds="true">
  <div class="ch-tit">MAIOR CHUVA PREVISTA · {escape(STATE["date"][8:10] + "/" + STATE["date"][5:7])}</div>
  <div class="ch-mapa">{mapa}<div class="ch-zoom">{zoom}<span>CAPITAL · LITORAL · VALE</span></div></div>
  <div class="ch-leg">{legenda} <span>mm</span></div>
  <div class="ch-local">{escape(wet["name"].upper())} · <span class="nu-dig" data-alvo="{fmt(wet["rain_mm"])}">{fmt(wet["rain_mm"])}</span> MM</div>
  <div class="ch-comp"><span class="ch-comp-rot">MESMO PONTO, 3 MODELOS:</span>{comp}</div>
  <div class="ch-fonte">Pontos consultados, não áreas de alerta · MET Norway{" · ICON/GFS via Open-Meteo" if models else ""} · malha IBGE</div>
 </div>'''
    return C._scene(cena, p, "#0c2031", painel)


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
        return w[0];
      }
      return c.ini + 0.9;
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
        var t0 = Math.min(c.fim - 0.4, Math.max(c.ini + 1.1, quandoFala(c, box.getAttribute("data-cidade"))));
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


def compor(p):
    h = BASE_COMPOR(p)
    ancora = '  window.__timelines["main"] = tl;'
    if ancora not in h or "</style>" not in h:
        raise RuntimeError("compor.py mudou: ponto de injeção do piloto não encontrado")
    h = h.replace("</style>", CSS + "</style>", 1).replace(ancora, JS + ancora, 1)
    return (h.replace('>PREVISÃO</div>', '>PILOTO</div>', 1)
             .replace('>PREVISÃO<br>DO TEMPO<br>SÃO PAULO<', '>PILOTO<br>DO TEMPO<br>SÃO PAULO<', 1))


# ------------------------------------------------------------- dados ---
def comparacao(p, day):
    """ICON e GFS no mesmo ponto (Open-Meteo, uso gratuito não comercial, só avaliação)."""
    data = get_json("https://api.open-meteo.com/v1/forecast",
                    {"latitude": p["latitude"], "longitude": p["longitude"], "daily": "precipitation_sum",
                     "models": "icon_seamless,gfs_seamless", "timezone": "America/Sao_Paulo",
                     "start_date": day, "end_date": day})
    daily = data["daily"]
    assert daily["time"] == [day]
    vals = {}
    for model in ("icon_seamless", "gfs_seamless"):
        v = daily["precipitation_sum_" + model][0]
        if isinstance(v, (int, float)) and math.isfinite(v) and v >= 0:
            vals[model] = round(v, 1)
    return vals


def collect(offset):
    snap = BASE_COLLECT(offset)
    assert snap["is_fixture"] is False, "piloto exige dados reais"
    assert offset == 1, "piloto é sempre a previsão de amanhã"
    points = snap["points"]
    STATE.update(points=points, todas=[p["name"] for p in points], date=snap["forecast_date"])
    preparar_mapa(points)
    wet = max(points, key=lambda p: p["rain_mm"])
    if wet["rain_mm"] > 0:
        STATE["wet"] = wet
        try:
            STATE["models"] = comparacao(wet, snap["forecast_date"])
        except (requests.RequestException, ValueError, KeyError, IndexError, AssertionError) as exc:
            STATE["models"] = {}
            print("Comparação de modelos indisponível; bloco mostra só MET:", type(exc).__name__)
    return snap


def render_brief(brief, destination):
    brief = dict(brief, caption="PILOTO 2 — MAPA GUIADO — NÃO PUBLICAR\n\n" + brief["caption"])
    return BASE_RENDER(brief, destination)


def mapa_completo_svg():
    ve = STATE["vistas"]["estado_nat"]
    dots = "".join(
        f'<circle cx="{xy(p["longitude"], p["latitude"])[0]:.2f}" cy="{xy(p["longitude"], p["latitude"])[1]:.2f}" r="2.2" '
        f'fill="#FFD166" stroke="#10202e" stroke-width=".6"><title>{escape(p["name"])}</title></circle>' for p in STATE["points"])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb_str(ve)}" width="{ve[2]*2:.0f}" height="{ve[3]*2:.0f}" '
            f'style="background:#0a1724">{regioes_svg(None)}{dots}</svg>')


def main():
    live.collect = collect
    live.render_brief = render_brief
    C.FAB["quadro"] = cena_quadro_mapa
    C.FAB["numero"] = numero_chuva
    C.compor = compor
    live.run("amanhã")
    OUT.mkdir(exist_ok=True)
    (OUT / "piloto_mapa_guiado.svg").write_text(mapa_completo_svg(), encoding="utf-8")
    origem = OUT / "bia.mp4"
    destino = OUT / "piloto_mapa_guiado.mp4"
    shutil.copy(origem, destino)
    relatorio = {
        "piloto": "Piloto 2 — mapa guiado pela narração", "publicar": False, "data_previsao": STATE["date"],
        "malha": STATE["fonte_malha"], "regioes": [k for k, _ in REGIOES],
        "nota_capital": "Zonas da capital simplificadas: Voronoi dos pontos do rodízio, recortado no município.",
        "area_aprox_km2": STATE["area_km2"], "vistas_viewbox": STATE["vistas"],
        "cenas_mapa": list(STATE.get("cenas_mapa", {}).values()),
        "maior_chuva": ({"ponto": STATE["wet"]["name"], "met_mm": STATE["wet"]["rain_mm"],
                         "modelos_mm": STATE.get("models", {}),
                         "fonte_modelos": "Open-Meteo (ICON/GFS), avaliação sem publicação"} if "wet" in STATE else None),
        "avisos": STATE["avisos"], "mp4": str(destino),
        "nota": "Pontos representam locais consultados; não são áreas inteiras nem alertas oficiais.",
    }
    (OUT / "piloto_mapa_guiado.json").write_text(json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8")
    if len(relatorio["cenas_mapa"]) != len(REGIOES):
        raise RuntimeError(f"Esperadas {len(REGIOES)} cenas com mapa; geradas {len(relatorio['cenas_mapa'])}")
    print(f"Piloto pronto: {destino} ({destino.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
