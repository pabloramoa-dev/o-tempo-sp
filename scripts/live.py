import json
import os
import sys
from pathlib import Path
from scripts.met_forecast import collect
from src.otemposp.geo import sectors
from scripts.produce import render_brief, pauta as pauta_de_producao
from src.otemposp.temperatura import graus_inteiros

def pauta(brief):
    """Usa a mesma pauta agrupada do renderizador para evitar narrações divergentes."""
    return pauta_de_producao(brief)


def aviso_de_amanha(brief):
    """Aviso do INMET já consultado (alerta_amanha.py). Sem arquivo ou com erro: edição normal."""
    try:
        import alerta_amanha as am
        from datetime import datetime, timedelta
        dados=json.loads(Path("output/alerta_amanha.json").read_text(encoding="utf-8")).get("alerta_amanha") or {}
        if not dados.get("data") or dados["data"]!=str(brief["date"])[:10]:
            return None
        # Pico só com a chuva de amanhã (o aviso pode começar hoje).
        ini=datetime.fromisoformat(dados["data"]).replace(tzinfo=am.TZ)
        locais=[{"name":n,"latitude":x,"longitude":y} for n,x,y in _cidades_do_plantao()]
        for a in dados.get("graves") or []:
            recorte=dict(a,inicio=max(datetime.fromisoformat(a["inicio"]),ini).isoformat(),
                         fim=min(datetime.fromisoformat(a["fim"]),ini+timedelta(days=1)).isoformat())
            pico=am.pico_dos_modelos([recorte],datetime.now(am.TZ),locais)[0].get("pico")
            if pico: a["pico"]=pico
        return {"forecast":{"tomorrow":{"date":brief["date"]}},"alerta_amanha":dados}
    except Exception as exc:
        print("[alerta_amanha] edição sem o bloco de alerta:",repr(exc))
        return None


def _cidades_do_plantao():
    from tools.alerta_14h import CONFIG
    return CONFIG["cidades"]


def run(when):
    advanced=(os.environ.get("SP_FORMATO","dupla").strip().lower()!="solo"
              and os.environ.get("SP_VISUAL","classico").strip().lower()!="classico")
    if advanced:
        from scripts import mapa_avancado
        snap=mapa_avancado.collect(int(when=="amanhã"))
    else:
        snap=collect(int(when=="amanhã"))
    points=snap["points"]
    source=snap["source"]
    cards=[dict(point=p["name"],sector=p["sector"],short=sectors()[p["sector"]]["short"], min_c=p["min_c"],
                max_c=p["max_c"],rain_mm=p["rain_mm"],rain_pct=None) for p in points]
    hour=points[0]["start_hour"]
    caption=f"O TEMPO SP • {when} ({snap['forecast_date']})\nPrevisão das {hour:02d}h às 24h, horário de São Paulo.\n"
    brief=dict(when=when,date=snap["forecast_date"],is_fixture=False,hora_inicio=hour,cards=cards,caption=caption,
               hottest=max(cards,key=lambda c:c["max_c"]),wettest=max(cards,key=lambda c:c["rain_mm"]))
    # Primeira linha local para busca e identificação, sem alterar dados da MET.
    principal = brief["hottest"]
    brief["caption"] = (f"{principal['point']}: {graus_inteiros(principal['max_c'])} graus {when}!\n"
                        + brief["caption"])
    batidas, _ = pauta_de_producao(brief)
    narrated = {name for b in batidas for name in b.get("dados", {}).get("cidades_faladas", [])}
    for c in cards:
        if c["point"] in narrated:
            brief["caption"] += f"\n{c['point']}: {c['min_c']:.0f}° a {c['max_c']:.0f}° · {c['rain_mm']:g} mm"
    brief["caption"] += f"\n\nVeja cinco localidades por região no vídeo. Fonte: {source}. Qual a sua cidade?"

    # Aviso do INMET para amanhã: abre o vídeo das 18h e a legenda (que sai sem emojis).
    from alerta_completo import legenda_noite, sem_emoji
    brief["aviso_amanha"] = aviso_de_amanha(brief) if when == "amanhã" else None
    try:
        brief["caption"] = legenda_noite(brief["caption"], brief["aviso_amanha"])
    except Exception as exc:
        print("[alerta_amanha] legenda sem o bloco de alerta:", repr(exc))
        brief["caption"] = sem_emoji(brief["caption"])
    # O alerta que abriu as 18h aconteceu? O vídeo diz depois dos quadros (previsto_confirmado.py).
    import previsto_confirmado as pc
    brief["confirmacao"] = pc.tentar("manha" if when == "hoje" else "noite")
    brief["caption"] = pc.na_legenda(brief["caption"], brief["confirmacao"])

    editorial = {
        "previsao": brief["date"], "turno": when,
        "fonte": source, "local_abertura": principal["point"],
        "gancho": batidas[0]["fala"], "cta": batidas[-1]["fala"],
        "maior_chuva": (batidas[-2]["fala"] if batidas[-2]["tipo"] == "gancho" else None),
        "cidades_visiveis": len(cards),
        "regioes": len({sectors()[c["sector"]]["group"] for c in cards}),
        "criterio": "maior_maxima_verificada; um destaque de chuva; CTA unico"
    }
    out=Path("output");out.mkdir(exist_ok=True)
    for name,value in (("snapshot",snap),("brief",brief),("editorial",editorial)):
        (out/f"{name}.json").write_text(json.dumps(value,ensure_ascii=False))
    destination=out/("bira.mp4" if when=="hoje" else "bia.mp4")
    if advanced:
        mapa_avancado.render_standard(brief,snap,destination)
        # The final narrated script is emitted by the actual duet renderer.
        actual=json.loads(destination.with_suffix(".json").read_text(encoding="utf-8"))
        editorial["gancho"]=actual[0]["fala"]
        editorial["cta"]=actual[-1]["fala"]
        chuva=next((b["fala"] for b in actual if b.get("dados",{}).get("title")=="MAIOR CHUVA PREVISTA"),None)
        if chuva: editorial["maior_chuva"]=chuva
        editorial["visual"]=json.loads((out/"recursos.json").read_text())["visual"]
        (out/"editorial.json").write_text(json.dumps(editorial,ensure_ascii=False))
    else:
        render_brief(brief,destination)

if __name__=="__main__":
    run(sys.argv[1])
