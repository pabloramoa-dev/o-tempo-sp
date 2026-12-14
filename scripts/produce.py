"""Roteiro paulista e exportação com o estúdio de produção HyperFrames."""
import json
import sys
from pathlib import Path
from src.otemposp.editorial import summarise
from src.otemposp.chuva import maior_chuva
from src.otemposp.temperatura import graus_inteiros, juntar_nomes

# Ordem editorial das regiões; máximas iguais podem compartilhar um quadro.
REGIOES = [
    ("norte", "Zona Norte"), ("centro", "Centro"),
    ("oeste", "Zona Oeste"), ("leste", "Zona Leste"),
    ("sul", "Zona Sul"), ("litoral", "Litoral Paulista"),
    ("vale_oeste", "Vale do Paraíba Oeste"),
    ("vale_leste", "Vale do Paraíba Leste"),
    ("mantiqueira", "Serra da Mantiqueira"),
    ("vale_historico", "Vale Histórico e Bocaina"),
]

def numero_extenso(n):
    return {8: "oito", 11: "onze", 15: "quinze"}.get(n, str(n))


def gancho_info(locs, data, quando, *, ancora=None, canal=""):
    """Seleciona fatos por impacto; calendário só varia alternativas igualmente úteis."""
    from datetime import date
    from math import isfinite
    def v(c, *keys):
        return next((c[k] for k in keys if isinstance(c.get(k), (int, float))
                     and not isinstance(c[k], bool) and isfinite(c[k])), None)
    def nome(c):
        return c.get("name") or c.get("nome") or c.get("point")
    def fmt(x):
        return f"{x:g}".replace(".", ",")
    try:
        alvo = date.fromisoformat(str(data)[:10]).toordinal()
        noite = int(quando == "amanhã")
        slot = (alvo - noite) * 2 + noite + sum(map(ord, canal))
    except (TypeError, ValueError):
        slot = 0
    fatos = []
    def add(score, c, texto, numero, tema, sub):
        fatos.append((score, c is ancora, {"fala": texto, "numero": numero,
                      "tema": tema, "sub": sub, "local": nome(c)}))
    for c in locs:
        n = nome(c)
        if not n:
            continue
        mx, mn = v(c, "max_c", "max"), v(c, "min_c", "min")
        mm = v(c, "rain_mm", "chuva_mm")
        prob = v(c, "rain_probability_pct", "rain_pct", "prob_chuva")
        raj = v(c, "wind_gust_max_kmh", "gust_kmh", "wind_gust_kmh", "rajada_kmh")
        um = v(c, "relative_humidity_min", "humidity_min_pct", "relative_humidity_min_pct", "umidade_min")
        # Em SP, volume de chuva comum permanece no final; risco tem prioridade.
        if mm is not None and mm >= 50:
            add(95, c, f"{n}: até {fmt(mm)} milímetros de chuva {quando}.", f"{fmt(mm)} mm", "chuva", "GRANDE VOLUME DE CHUVA")
        if raj is not None and raj >= 60 and canal != "sp":
            add(90, c, f"{n}: rajadas de até {fmt(raj)} quilômetros por hora {quando}.", f"{fmt(raj)} km/h", "vento", "RAJADAS PREVISTAS")
        if mm is not None and 10 < mm < 50 and canal != "sp":
            add(78, c, f"{n}: previsão de {fmt(mm)} milímetros de chuva {quando}.", f"{fmt(mm)} mm", "chuva", "CHUVA PREVISTA")
        if prob is not None and 70 <= prob <= 100 and canal != "sp":
            add(70, c, f"{n}: {fmt(prob)} por cento de chance de chuva {quando}.", f"{fmt(prob)}%", "chuva", "CHANCE DE CHUVA")
        if um is not None and 0 <= um <= 30 and canal != "sp":
            add(80, c, f"{n}: umidade pode cair a {fmt(um)} por cento {quando}.", f"{fmt(um)}%", "umidade", "UMIDADE MÍNIMA")
        if mx is not None and mx >= 35:
            add(75, c, f"{n}: máxima de {round(mx)} graus {quando}.", f"{round(mx)}°", "calor", "CALOR PREVISTO")
        if mn is not None and mn <= 8:
            add(76, c, f"{n}: mínima de {round(mn)} graus {quando}.", f"{round(mn)}°", "frio", "MÍNIMA PREVISTA")
        if mx is not None and mn is not None and mx - mn >= 12:
            lo, hi = round(mn), round(mx)
            faixas = (
                f"{n}: de {lo} a {hi} graus {quando}.",
                f"{n}, espere {lo} a {hi} graus {quando}.",
                f"Planeje {quando}: {n}, de {lo} a {hi} graus.",
                f"{n}, mínima de {lo} e máxima de {hi} graus {quando}.",
                f"{quando.capitalize()}: {n}, entre {lo} e {hi} graus.",
                f"{n}: {hi} graus de máxima {quando}; mínima de {lo}.",
                f"Vai sair em {n}? {lo} a {hi} graus {quando}.",
                f"{n}, faixa de {lo} a {hi} graus {quando}.",
                f"{n}: {lo} graus de mínima, {hi} de máxima {quando}.",
                f"Antes de sair: {n}, {lo} a {hi} graus {quando}.",
                f"{n}, temperatura prevista {quando}: {lo} a {hi} graus.",
                f"{n}: diferença de {hi-lo} graus entre mínima e máxima {quando}.",
                f"Organize {quando}: {n}, {lo} a {hi} graus.",
                f"Confira {n}: de {lo} a {hi} graus {quando}.",
                f"{n}, máxima de {hi} graus e mínima de {lo} {quando}.",
                f"Para {quando}, {n}: {lo} a {hi} graus.",
                f"{n}: temperatura entre {lo} e {hi} graus {quando}.",
                f"{n}, de {lo} graus até {hi} {quando}.",
                f"Em {n}, {quando}: de {lo} a {hi} graus.",
                f"{n}, previsão de {lo} a {hi} graus {quando}.",
            )
            add(65, c, faixas[slot % len(faixas)], f"{hi}°", "temperatura", "MÁXIMA PREVISTA")
        if mx is not None:
            hi = round(mx)
            frases = (
                f"{n}: máxima de {hi} graus {quando}.",
                f"{n}, prepare-se para {hi} graus {quando}.",
                f"Vai sair em {n}? Máxima de {hi} graus {quando}.",
                f"{n}: até {hi} graus {quando}.",
                f"Planeje {quando}: {n}, máxima de {hi} graus.",
                f"{quando.capitalize()}, {n} pode chegar a {hi} graus.",
                f"{n}, previsão de até {hi} graus {quando}.",
                f"Antes de sair: {n}, {hi} graus de máxima {quando}.",
                f"{n}: a máxima chega a {hi} graus {quando}.",
                f"Quanto faz em {n} {quando}? Até {hi} graus.",
                f"{n}, máxima prevista {quando}: {hi} graus.",
                f"Em {n}, {quando}, máxima de {hi} graus.",
                f"{n}: prepare o dia para até {hi} graus {quando}.",
                f"Confira {n}: {hi} graus de máxima {quando}.",
                f"{n}, o termômetro pode chegar a {hi} graus {quando}.",
                f"{n}: temperatura máxima prevista de {hi} graus {quando}.",
                f"Para {quando}, {n}: máxima de {hi} graus.",
                f"{n}, até {hi} graus na previsão de {quando}.",
                f"{n}: o dia pode chegar a {hi} graus {quando}.",
                f"Organize {quando}: {n}, até {hi} graus.",
            )
            add(40, c, frases[slot % len(frases)], f"{round(mx)}°", "temperatura", "MÁXIMA PREVISTA")
    if not fatos:
        return {"fala": f"Confira a previsão {quando}.", "tema": "tempo", "numero": "", "sub": "", "local": ""}
    melhor = max(f[0] for f in fatos)
    empatados = [f for f in fatos if f[0] == melhor]
    preferidos = [f for f in empatados if f[1]]
    escolhido = (preferidos or empatados)[(slot // 3) % len(preferidos or empatados)][2]
    return escolhido


def gancho_rotativo(locs, data, quando, *, ancora=None, canal=""):
    return gancho_info(locs, data, quando, ancora=ancora, canal=canal)["fala"]


def engajamento_rotativo(data, quando, local="", canal=""):
    """Um pedido útil por edição, com rodízio independente do gancho."""
    from datetime import date, timedelta
    try:
        dia = date.fromisoformat(str(data)[:10])
    except (ValueError, TypeError):
        dia = date.today()
    noite = quando == "amanhã"
    # Retenção: um CTA contextual; preserva o pedido de compartilhamento noturno.
    if noite:
        return "Manda pra quem vai sair amanhã."

    pub = dia - timedelta(days=int(noite))
    slot = pub.toordinal() * 2 + int(noite) + sum(ord(ch) for ch in canal)
    familias = (
        ("Envie a previsão a quem vai sair.", "Compartilhe com quem mora na região.", "Manda pra quem precisa dessa previsão.", "Envie para quem vai viajar."),
        ("Qual sua cidade? Comente aqui.", "Como está o tempo aí? Comente.", "De qual bairro você nos acompanha?", "Qual cidade quer ver por aqui?"),
        ("Salve para consultar antes de sair.", "Guarde esta previsão para seu dia.", "Salve o boletim para planejar.", "Salve para conferir mais tarde."),
        ("Siga para acompanhar a previsão diária.", "Siga e acompanhe o tempo na região.", "Acompanhe o perfil para novos boletins.", "Siga para conferir a próxima previsão."),
    )
    if local and slot % len(familias) == 0:
        return (f"Envie a previsão para alguém de {local}.",
                f"Manda pra quem mora em {local} conferir a previsão.",
                f"Compartilhe com quem vai sair em {local}.",
                f"Envie para quem conhece alguém de {local}.")[(slot // len(familias)) % 4]
    return familias[slot % len(familias)][(slot // len(familias)) % 4]


def pauta(brief):
    from src.otemposp.geo import sectors
    cards = brief["cards"]
    conf = sectors()
    if len(cards) != len(conf) or {c.get("sector") for c in cards} != set(conf):
        raise ValueError("Boletim incompleto: uma cidade de cada setor da capital, litoral e interior é obrigatória")
    cities = [dict(nome=c["point"], setor=c["short"], regiao=conf[c["sector"]]["group"],
                   min=graus_inteiros(c["min_c"]), max=graus_inteiros(c["max_c"]),
                   prob_chuva=c.get("rain_pct"), chuva_mm=c.get("rain_mm")) for c in cards]
    when = brief["when"]
    hot = brief["hottest"]
    def beat(tipo, fala, **dados):
        return dict(tipo=tipo, fala=fala, legenda=fala, dados=dados)
    chuva = maior_chuva(cards, when)
    # A primeira fala é um fato local verificável, e não uma apresentação genérica.
    # O destaque de chuva continua reservado à parte final do vídeo.
    cards_gancho = [dict(c, max_c=graus_inteiros(c["max_c"]), min_c=graus_inteiros(c["min_c"])) for c in cards]
    ancora = next((c for c in cards_gancho if c["point"] == hot["point"]), None)
    info = gancho_info(cards_gancho, brief.get("date"), when, ancora=ancora, canal="sp")
    beats = [beat("gancho", info["fala"], numero=info["numero"],
                  sub=info["sub"], local=info["local"], tema=info["tema"])]
    # Alerta de acumulado diário tem prioridade absoluta sobre temperatura.
    from math import isfinite
    fortes = sorted((c for c in cards if isinstance(c.get("rain_mm"), (int, float))
                     and not isinstance(c["rain_mm"], bool) and isfinite(c["rain_mm"])
                     and c["rain_mm"] >= 50), key=lambda c: -c["rain_mm"])
    if fortes:
        pico = fortes[0]
        nomes = ", ".join(c["point"] for c in fortes[:3])
        if len(fortes) > 3:
            nomes += " e outras localidades"
        mm = f'{pico["rain_mm"]:g}'.replace(".", ",")
        fala = (f"Se você mora em {nomes}, preste atenção! Grande volume de chuva previsto "
                f"{when}: até {mm} milímetros em 24 horas, com risco de alagamentos.")
        beats[0] = beat("gancho", fala, numero=f"{mm} mm",
                        sub="GRANDE VOLUME DE CHUVA · 24H", local=pico["point"])
    if not fortes:
        frio = min(cities, key=lambda c: c["min"])
        pico = max(cities, key=lambda c: c["max"])
        beats[0]["fala"] = f"São Paulo {when}: temperaturas entre {frio['min']} e {pico['max']} graus nos pontos acompanhados."
        beats[0]["legenda"] = beats[0]["fala"]
    por_maxima = {}
    for chave, titulo in REGIOES:
        locais = [c for c in cities if c["regiao"] == chave]
        if not locais:
            raise ValueError(f"Região ausente do roteiro: {titulo}")
        maxima = max(c["max"] for c in locais)
        por_maxima.setdefault(maxima, []).append((titulo, locais))

    for maxima, regioes in por_maxima.items():
        # Até cinco linhas no quadro atual, sem apagar nenhuma localidade.
        # Compara a máxima exibida, não a mínima ou o destaque de chuva.
        quadros = []
        for titulo, locais in regioes:
            if not quadros or sum(len(linhas) for _, linhas in quadros[-1]) + len(locais) > 5:
                quadros.append([])
            quadros[-1].append((titulo, locais))
        for grupo in quadros:
            if len(grupo) > 1:
                nomes = [titulo for titulo, _ in grupo]
                fala = f"{juntar_nomes(nomes)}: máxima de {maxima} graus."
                beats.append(beat("resumo", fala,
                                  cidades=[c for _, locais in grupo for c in locais],
                                  regioes=nomes, titulo="MÁXIMAS POR REGIÃO"))
                continue
            titulo, locais = grupo[0]
            destaque = next((c for c in locais if chuva and c["nome"] == chuva["point"]), None)
            destaque = destaque or max(locais, key=lambda c: c["max"])
            fala = f"{titulo}: {destaque['nome']}, {destaque['max']} graus."
            beats.append(beat("resumo", fala, cidades=locais, cidade_falada=destaque["nome"],
                              regioes=[titulo], titulo=titulo.upper()))
    if chuva is not None:
        beats.append(beat("gancho", chuva["fala"], numero=f'{chuva["mm_fala"]} mm',
                          sub="MAIOR CHUVA PREVISTA", local=chuva["point"]))
    elif all(c.get("rain_mm") is not None for c in cards):
        n = len(cards)
        beats.append(beat("gancho",
                          f"Nos {numero_extenso(n)} locais acompanhados, não há chuva prevista {when}.",
                          numero="0 mm", sub="SEM CHUVA PREVISTA",
                          local=f"{n} LOCAIS MONITORADOS"))
    # Depois da informação útil, apenas um convite de compartilhamento.
    destino = chuva["point"] if chuva else hot["point"]
    chamada = "Qual é a sua região? Comente para receber a previsão atualizada. Siga O Tempo SP e envie para quem mora em São Paulo."
    beats.append(beat("cta", chamada, chamada="COMENTE SUA CIDADE",
                      sub=f"@otemposp • {destino}"))
    return beats,cities

def render_brief(brief,destination):
    # Formato padrão desde 18/11/2026: Bira e Bia em DUPLA (hyperframes/gerar_dupla.py).
    # Reversão sem editar código: variável SP_FORMATO=solo.
    import os
    if os.environ.get("SP_FORMATO", "dupla").strip().lower() != "solo":
        from hyperframes.gerar_dupla import render_brief_dupla
        return render_brief_dupla(brief, destination)
    from hyperframes.gerar_hf import preparar, renderizar
    name="bira" if brief["when"]=="hoje" else "bia"
    out=Path(destination)
    out.parent.mkdir(parents=True,exist_ok=True)
    package,beats,_,_=preparar(name,out,brief)
    out.with_suffix(".json").write_text(json.dumps(beats,ensure_ascii=False,indent=2))
    out.with_suffix(".txt").write_text(brief["caption"])
    return renderizar(out,package)

def produce(snapshot,when):
    brief=summarise(json.loads(Path(snapshot).read_text()),when)
    return render_brief(brief,"output/bira.mp4" if when=="hoje" else "output/bia.mp4")

if __name__ == "__main__":
    produce(*sys.argv[1:])
