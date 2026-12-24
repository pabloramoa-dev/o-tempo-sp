"""Visual padrão dos boletins diários SP, adaptado do piloto aprovado 47594486843."""
from __future__ import annotations
import copy, datetime as dt, html, json, math, sys, time
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
from PIL import Image
from io import BytesIO
from shapely.geometry import shape, box, mapping
from src.otemposp.geo import sectors
from scripts import met_forecast, produce

ROOT=Path(__file__).resolve().parents[1]
HERE=ROOT/"hyperframes"
OUT=ROOT/"output"
TZ=ZoneInfo("America/Sao_Paulo")
CAPITAL={"norte_1","norte_2","centro","oeste","leste_1","leste_2","sul_1","sul_2"}
TITLE={k:v for k,v in produce.REGIOES}

def get(url,**kw):
    r=requests.get(url,timeout=40,**kw); r.raise_for_status(); return r

def number(x):
    return round(float(x))
def fmt(x): return f"{x:g}".replace(".",",")
def esc(x): return html.escape(str(x),quote=True)

def collect(offset):
    # Preserve production selection and full-day validation. Capture the same
    # hourly responses used by MET; no additional weather request is necessary.
    original=met_forecast.summarize
    def enriched(hours,start_hour):
        row=original(hours,start_hour)
        row["hourly"]=[]
        for h in range(start_hour,24):
            d=hours[h]
            v=d["instant"]["details"]
            next1=d["next_1_hours"]
            row["hourly"].append(dict(hour=h,temp=v["air_temperature"],
                rain=next1["details"]["precipitation_amount"],
                cloud=v.get("cloud_area_fraction"),wind=v.get("wind_speed"),
                direction=v.get("wind_from_direction"),humidity=v.get("relative_humidity"),
                apparent=v.get("apparent_air_temperature"),uv=v.get("ultraviolet_index_clear_sky"),
                symbol=next1.get("summary",{}).get("symbol_code")))
        return row
    met_forecast.summarize=enriched
    try: snap=met_forecast.collect(offset)
    finally: met_forecast.summarize=original
    assert not snap.get("is_fixture") and len(snap["points"])==len(sectors())==15
    assert len({p["start_hour"] for p in snap["points"]})==1
    if offset: assert all(p["start_hour"]==0 for p in snap["points"])
    assert all(-10<=p["min_c"]<=p["max_c"]<=50 and 0<=p["rain_mm"]<=500 for p in snap["points"])
    return snap

def geometry():
    cache=ROOT/".cache"/"mapa_ibge_sp.json"
    if cache.exists():
        try:
            rows=json.loads(cache.read_text())
            if len(rows)>100: return rows
        except (OSError,ValueError,TypeError): pass
    # Municipal boundaries, not invented neighborhood boundaries.
    url="https://servicodados.ibge.gov.br/api/v3/malhas/estados/35"
    params={"formato":"application/vnd.geo+json","qualidade":"intermediaria","intrarregiao":"municipio"}
    raw=get(url,params=params).json()
    result=[]
    for f in raw["features"]:
        g=shape(f["geometry"]).simplify(.002,preserve_topology=True)
        if not g.is_empty: result.append(dict(code=str(f["properties"].get("codarea","")),geometry=mapping(g)))
    assert len(result)>100,"Malha municipal incompleta"
    cache.parent.mkdir(parents=True,exist_ok=True)
    cache.write_text(json.dumps(result))
    return result

def satellite():
    # Optional observation, not a forecast/radar. Historical daily image must
    # have its actual date on screen; no fabricated replacement if unavailable.
    day=(dt.datetime.now(TZ).date()-dt.timedelta(days=1)).isoformat()
    url="https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"
    try:
        r=get(url,params={"SERVICE":"WMS","VERSION":"1.1.1","REQUEST":"GetMap",
            "LAYERS":"MODIS_Terra_CorrectedReflectance_TrueColor","STYLES":"",
            "SRS":"EPSG:4326","BBOX":"-49.0,-25.6,-44.0,-22.0","WIDTH":900,"HEIGHT":650,
            "FORMAT":"image/jpeg","TIME":day})
        im=Image.open(BytesIO(r.content)).convert("RGB")
        assert im.width>=600 and max(b-a for a,b in im.getextrema())>15
        path=HERE/"assets"/"sp_piloto_satellite.jpg"
        im.save(path,quality=88)
        return {"day":day,"asset":"assets/sp_piloto_satellite.jpg","layer":"MODIS Terra True Color"}
    except Exception as exc:
        print("Imagem observada omitida:",type(exc).__name__,flush=True)
        return None

def _periodo(h):
    return "de madrugada" if h<6 else "pela manhã" if h<12 else "à tarde" if h<18 else "à noite"


def _pico_chuva(city):
    """Hora de maior chuva (>= 0,2 mm/h) no ponto mais chuvoso, ou None."""
    hours=city.get("hourly") or []
    if not hours or (city.get("chuva_mm") or 0)<1:
        return None
    peak=max(hours,key=lambda h:h.get("rain") or 0)
    return int(peak["hour"]) if (peak.get("rain") or 0)>=.2 else None


def render_standard(brief,snap,destination):
    """Use live data from the existing collection and isolate renderer overrides."""
    OUT.mkdir(parents=True,exist_ok=True)
    from hyperframes import gerar_dupla as D
    try:
        features=geometry()
    except (requests.RequestException,ValueError,KeyError,TypeError,RuntimeError,OSError,AssertionError) as exc:
        print("::warning::IBGE indisponivel; usando visual de reserva: "+type(exc).__name__,flush=True)
        (OUT/"recursos.json").write_text(json.dumps({"visual":"reserva","motivo":type(exc).__name__}))
        return D.render_brief_dupla(brief,destination)
    sat=satellite()
    (OUT/"recursos.json").write_text(json.dumps({"visual":"mapas_avancados","satellite":sat,"map":"IBGE municipal","wind":"MET hourly if available","rain":"forecast point estimates"}))
    points={p["name"]:p for p in snap["points"]}
    from hyperframes import gerar_dupla as D
    C=D.C; HF=D.HF
    # Keep the exact original dual character rig, Kokoro voices and QA.
    old_pauta=produce.pauta
    old_scenes=HF.agrupar_cenas
    old_fab=C.FAB["frase"]
    def pauta(b):
        beats,cities=old_pauta(b)
        for c in cities:
            source=points[c["nome"]]
            c.update(lat=source["latitude"],lon=source["longitude"],hourly=source.get("hourly",[]),sector_id=source["sector"])
        hot=max(cities,key=lambda c:c["max"])
        # MET complete (10/12/2026): sensação térmica e UV de céu claro por cidade
        def _mx(c,k):
            xs=[h.get(k) for h in c.get("hourly",[]) if isinstance(h.get(k),(int,float))]
            return max(xs) if xs else None
        sens_rows=[(round(_mx(c,"apparent")),c["nome"]) for c in cities if _mx(c,"apparent") is not None]
        sens_max,sens_city=max(sens_rows) if sens_rows else (None,None)
        uvs=[_mx(c,"uv") for c in cities if _mx(c,"uv") is not None]
        uv_max=max(uvs) if uvs else None
        cold=min(cities,key=lambda c:c["min"])
        wet=max(cities,key=lambda c:c["chuva_mm"])
        first=beats[0]
        when=b["when"]
        start=b.get("hora_inicio",0)
        if start:
            first["fala"]=first["legenda"]=first["fala"].replace("em 24 horas",f"das {start} horas até o fim do dia")
        if wet["chuva_mm"]>=50:
            first["dados"]["focus"]=[wet["nome"]]
            first["dados"]["metric"]="rain"
            first["dados"]["title"]="MAIOR VOLUME PREVISTO"
        else:
            # Boletim útil (10/12/2026): abre com o fato do dia — calor e hora da chuva.
            partes=[]
            if sens_max is not None and sens_max>=32 and sens_max-hot["max"]>=3:
                partes.append(f"sensação de até {sens_max} graus em {sens_city}")
            elif hot["max"]>=35:
                partes.append(f"calor forte, com até {hot['max']} graus em {hot['nome']}")
            else:
                partes.append(f"máximas até {hot['max']} graus")
            pico_h=_pico_chuva(wet)
            if pico_h is not None:
                partes.append("chuva "+_periodo(pico_h))
            elif wet["chuva_mm"]<1:
                partes.append("sem chuva significativa")
            first["fala"]=first["legenda"]=f"{when.capitalize()} em São Paulo: "+" e ".join(partes)+"."
            first["dados"].update(focus=[hot["nome"]],metric="temp",title="MAIOR MÁXIMA PREVISTA")
        if when=="amanhã":
            try:
                from scripts import comparacao_inmet
                amanha=dt.date.fromisoformat(str(b["date"])[:10])
                comp=comparacao_inmet.frase(amanha-dt.timedelta(days=1),amanha)
            except Exception as exc:
                print("comparação com hoje:",repr(exc)); comp=""
            if comp:
                first["fala"]=first["legenda"]=first["fala"]+" "+comp
        if start:
            first["dados"]["title"] += f" • A PARTIR DAS {start:02d}H"
        for beat in beats[1:-1]:
            d=beat["dados"]
            if beat["tipo"]=="resumo":
                group=d["cidades"]; d.update(focus=[c["nome"] for c in group],metric="temp",title=d["titulo"])
                # Keep temperature only per location; rainfall summary at end.
            else:
                d.update(focus=[wet["nome"]],metric="rain",title="MAIOR CHUVA PREVISTA")
        # Boletim útil: a imagem de satélite de ONTEM saiu da fala (não é previsão).
        # Add hourly rain window only if actual one-hour model values exist.
        hours=wet.get("hourly",[])
        if hours and wet["chuva_mm"]>=1:
            peak=max(hours,key=lambda h:h["rain"])
            if peak["rain"]>=.2:
                fala=f"Em {wet['nome']}, o maior volume por hora está previsto por volta das {peak['hour']} horas."
                beats.insert(-1,dict(tipo="frase",fala=fala,legenda=fala,dados=dict(focus=[wet["nome"]],metric="hourly",title="CHUVA AO LONGO DO DIA")))
        # Boletim útil: uma dica prática falada e CTA curto.
        dicas=[]
        if hot["max"]>=32 or (sens_max or 0)>=32:
            dicas.append("beba água")
        if uv_max is not None and uv_max>=8:
            dicas.append("use protetor")
        pico_h=_pico_chuva(wet)
        if pico_h is not None:
            dicas.append("leve guarda-chuva se for sair "+_periodo(pico_h))
        elif wet["chuva_mm"]>=1:
            dicas.append("leve guarda-chuva")
        if dicas:
            fala=((", ".join(dicas[:-1])+" e "+dicas[-1]) if len(dicas)>1 else dicas[0])+"."
            fala=fala[0].upper()+fala[1:]
            beats.insert(-1,dict(tipo="frase",fala=fala,legenda=fala,dados=dict(focus=[hot["nome"]],metric="temp",title="DICA DO DIA")))
        from fala_final import FALA_FINAL
        beats[-1]["fala"]=beats[-1]["legenda"]=FALA_FINAL
        return beats,cities
    produce.pauta=pauta
    def scenes(beats):
        return [dict(tipo="cta" if b["tipo"]=="cta" else "frase",batidas=[i],
            id=f"s{i}-"+("cta" if b["tipo"]=="cta" else "frase")) for i,b in enumerate(beats)]
    HF.agrupar_cenas=scenes
    old_legend=C.legenda_html
    def legend(p):
        q=dict(p,batidas=[dict(b,tipo="frase") if b["tipo"]=="resumo" else b for b in p["batidas"]])
        return old_legend(q)
    C.legenda_html=legend
    C.FAB["frase"]=lambda p,c,bat: map_scene(C,p,c,bat,features)
    old_html=D.html_dupla
    def animated_html(p, falante, boca_outro, extras, outro):
        h=old_html(p,falante,boca_outro,extras,outro)
        # HyperFrames rejects layout-property motion. Use composited transform,
        # constant 30 px/s, without integer snapping or forced layout reflow.
        before='tl.fromTo(trilho, { left: 0 }, { left: -tickerDistancia, duration: tickerDistancia / tickerMaxPxPorSegundo, ease: "none", snap: { left: 1 } }, 0);'
        after='tl.fromTo(trilho, { x: 0 }, { x: -tickerDistancia, duration: tickerDistancia / tickerMaxPxPorSegundo, ease: "none", force3D: true }, 0);'
        if before in h: h=h.replace(before,after,1)
        elif "x: -tickerDistancia" not in h: raise RuntimeError("Ticker original mudou; revisar antes de renderizar")
        # Avoid a duplicate track index in the original duet overlay.
        h=h.replace('id="bp-wrap" class="clip" data-start="0"','id="bp-wrap" class="clip" data-start="0"',1)
        h=h.replace('data-track-index="12"><div id="bp-mov">','data-track-index="14"><div id="bp-mov">',1)
        h=h.replace('</style>', '\n#legenda{left:36px!important;right:110px!important;} .lg-t{font-size:50px!important;} .wm-map{overflow:hidden;} .wm-panel{font-family:BarlowCB,sans-serif;} #lt2{right:100px!important;}\n</style>',1)
        js=r"""
        D.cenas.forEach(function(c){
          if(c.tipo!=="frase")return;
          var root=document.getElementById(c.id), dur=Math.max(.3,c.fim-c.ini-.2);
          var map=root.querySelector(".wm-geography");
          if(map)tl.fromTo(map,{scale:1.06,transformOrigin:"50% 50%"},{scale:1,duration:Math.min(1.4,dur),ease:"power2.out"},c.ini+.1);
          var ring=root.querySelectorAll(".wm-halo");
          if(ring.length)tl.fromTo(ring,{opacity:.75,scale:.7,transformOrigin:"50% 50%"},{opacity:.15,scale:1.25,duration:Math.min(.8,dur/2),repeat:Math.max(0,Math.floor(dur/.8)-1),yoyo:true,ease:"sine.inOut"},c.ini+.1);
          var rain=root.querySelector(".wm-rain");
          if(rain)tl.fromTo(rain,{y:-28,x:12},{y:35,x:-12,duration:Math.min(1.1,dur),repeat:Math.max(0,Math.floor(dur/1.1)-1),ease:"none"},c.ini+.1);
          var wind=root.querySelectorAll(".wm-wind");
          wind.forEach(function(el){var dx=Number(el.dataset.dx),dy=Number(el.dataset.dy);tl.fromTo(el,{x:-dx,y:-dy,opacity:0},{x:dx,y:dy,opacity:.72,duration:Math.min(1.1,dur),repeat:Math.max(0,Math.floor(dur/1.1)-1),ease:"none"},c.ini+.15);});
          var bars=root.querySelectorAll(".wm-bar");
          if(bars.length)tl.fromTo(bars,{scaleY:0,transformOrigin:"50% 100%"},{scaleY:1,duration:.35,stagger:.025,ease:"power2.out"},c.ini+.1);
        });
        """
        needle='  window.__timelines["main"] = tl;'
        assert needle in h
        return h.replace(needle,js+"\n"+needle,1)
    D.html_dupla=animated_html
    try:
        return D.render_brief_dupla(brief,destination)
    finally:
        produce.pauta=old_pauta
        HF.agrupar_cenas=old_scenes
        C.legenda_html=old_legend
        C.FAB["frase"]=old_fab
        D.html_dupla=old_html

def map_scene(C,p,cena,bat,features):
    b=bat[cena["batidas"][0]]; d=b["dados"]; idx=cena["batidas"][0]
    panel_start=f'<div class="fr-texto wm-panel" data-b="{idx}" style="top:235px;left:32px;right:100px;height:645px;display:flex;flex-direction:column;align-items:stretch;justify-content:start;text-shadow:none;background:#081b2c;border:2px solid #446078;border-radius:24px;padding:12px 16px;text-align:left;overflow:hidden">'
    title=f'<div style="font-size:43px;line-height:1.1;color:#f6e5aa;text-align:center;padding:3px 0 8px">{esc(d.get("title","PREVISÃO SP"))}</div>'
    if d.get("satellite"):
        s=d["satellite"]
        body=f'<img src="{s["asset"]}" style="width:100%;height:470px;object-fit:contain;background:#101e2c"><div style="font-size:30px;text-align:center;color:#fff">Observação: {esc(s["day"])} · NASA GIBS / MODIS Terra</div><div style="font-size:25px;text-align:center;color:#b4cde1">Imagem do dia anterior — não é radar nem previsão</div>'
        return C._scene(cena,p,"#081525",panel_start+title+body+"</div>")
    cs=p["cidades"]; names=set(d.get("focus",[])); focus=[c for c in cs if c["nome"] in names] or cs[:1]
    cap=all(c["sector_id"] in CAPITAL for c in focus)
    if cap: bounds=(-46.88,-24.00,-46.32,-23.32)
    elif any(c["sector_id"].startswith("litoral") for c in focus): bounds=(-48.4,-25.35,-44.65,-23.05)
    else: bounds=(-46.45,-23.85,-43.8,-22.25)
    left,bottom,right,top=bounds
    H=365; W=900
    sc=min(830/((right-left)*.917),330/(top-bottom))
    def xy(lon,lat): return (450+(lon-(left+right)/2)*.917*sc,H/2-(lat-(bottom+top)/2)*sc)
    def path(g):
        co=mapping(g)["coordinates"]; polys=co if g.geom_type=="MultiPolygon" else [co]
        return " ".join("M"+" L".join(f"{x:.1f},{y:.1f}" for x,y in (xy(*v[:2]) for v in ring))+"Z" for poly in polys for ring in poly)
    region=box(left-.1,bottom-.1,right+.1,top+.1)
    paths=[]
    for feature in features:
        g=shape(feature["geometry"])
        if not g.intersects(region): continue
        g=g.intersection(region)
        if g.is_empty or g.geom_type not in ("Polygon","MultiPolygon"): continue
        paths.append(f'<path d="{path(g)}" fill="#23475b" stroke="#7795a8" stroke-width="1.1" fill-rule="evenodd"/>')
    def temp_color(v): return "#5fbcff" if v<20 else "#8ee5cb" if v<26 else "#fdd86b" if v<32 else "#ff9566"
    def rain_color(v): return "#91a1af" if v<1 else "#79daf5" if v<10 else "#428eff" if v<30 else "#b395f9" if v<50 else "#f476bc"
    def color(c): return rain_color(c["chuva_mm"]) if d.get("metric") in ("rain","hourly") else temp_color(c["max"])
    markers=[]; arrows=[]; weather=[]
    for c in cs:
        x,y=xy(c["lon"],c["lat"])
        if not(20<x<880 and 20<y<H-20): continue
        active=c in focus; col=color(c)
        if active:
            k=focus.index(c)+1
            markers.append(f'<circle class="wm-halo" cx="{x:.1f}" cy="{y:.1f}" r="23" fill="{col}" opacity=".35"/><circle cx="{x:.1f}" cy="{y:.1f}" r="15" fill="{col}" stroke="#fff" stroke-width="2"/><text x="{x:.1f}" y="{y+5:.1f}" text-anchor="middle" fill="#071524" font-size="16" font-weight="bold">{k}</text>')
            h=next((h for h in c["hourly"] if h["hour"]==12),None)
            if h and h.get("cloud") is not None:
                # Small cloud/sun glyphs reflect the actual model cloud fraction at noon.
                if h["cloud"]>=60:
                    weather.append(f'<g transform="translate({x+22:.1f},{y-26:.1f})" fill="#d3e8f5" opacity=".92"><circle cx="-6" cy="0" r="6"/><circle cx="2" cy="-4" r="8"/><circle cx="9" cy="1" r="5"/><rect x="-10" y="0" width="24" height="6" rx="3"/></g>')
                elif h["cloud"]<=25:
                    weather.append(f'<circle cx="{x+22:.1f}" cy="{y-26:.1f}" r="7" fill="#ffdc76" stroke="#fff4c6" stroke-width="1.5"/>')
            if h and h["wind"] is not None and h["direction"] is not None:
                rad=math.radians(h["direction"]+180); dx=math.sin(rad)*11; dy=-math.cos(rad)*11
                arrows.append(f'<g class="wm-wind" data-dx="{dx:.1f}" data-dy="{dy:.1f}"><path d="M{x-2*dx:.1f} {y-2*dy:.1f} L{x-dx:.1f} {y-dy:.1f}" stroke="#ecf8ff" stroke-width="3" stroke-linecap="round"/></g>')
        else: markers.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#9eb7c8" opacity=".8"/>')
    wet=any(c["chuva_mm"]>=1 for c in focus)
    rain=''.join(f'<path d="M{(j*73)%900} {(j*41)%H} l-8 20" stroke="#b7dcff" stroke-width="1.6" opacity=".20"/>' for j in range(44)) if wet else ""
    # Use local representative points and hourly wind vectors, never paint an
    # unobserved gridded field or claim the particles are radar.
    map_svg=f'<svg class="wm-map" viewBox="0 0 {W} {H}" style="width:100%;height:345px;flex-shrink:0"><rect width="{W}" height="{H}" rx="16" fill="#102b42"/><g class="wm-geography">{"".join(paths)}{"".join(markers)}{"".join(arrows)}{"".join(weather)}</g><g class="wm-rain">{rain}</g><text x="18" y="29" fill="#d8ebf9" font-size="20">{"CAPITAL" if cap else "LITORAL" if any(c["sector_id"].startswith("litoral") for c in focus) else "VALE / SERRA"}</text><path d="M865 50 l0 -25 l-6 11 m6 -11 l6 11" stroke="#dbeeff" fill="none" stroke-width="2"/><text x="860" y="17" fill="#dbeeff" font-size="16">N</text></svg>'
    rows=[]
    metric=d.get("metric","temp")
    for k,c in enumerate(focus[:3],1):
        if metric in ("rain","hourly"): val=fmt(c["chuva_mm"])+" mm"
        else: val=f'{c["min"]}° / {c["max"]}°'
        rows.append(f'<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:36px;line-height:1.15"><span style="min-width:0;white-space:nowrap;font-size:{31 if len(c["nome"])>21 else 36}px"><span style="color:{color(c)}">{k:02d}</span> {esc(c["nome"])}</span><b style="color:{color(c)};white-space:nowrap">{val}</b></div>')
    if metric=="hourly":
        hours=focus[0]["hourly"]; maxv=max(.1,max(h["rain"] for h in hours)); bars=[]
        for h in hours:
            x=15+h["hour"]*36; height=max(1,65*h["rain"]/maxv)
            bars.append(f'<rect class="wm-bar" x="{x}" y="{71-height:.1f}" width="28" height="{height:.1f}" rx="3" fill="#70cfff"/>')
        chart=f'<svg viewBox="0 0 900 92" style="width:100%;height:82px"><path d="M10 72H890" stroke="#94b1c5"/>{"".join(bars)}<text x="15" y="88" fill="white" font-size="16">00h</text><text x="445" y="88" fill="white" font-size="16">12h</text><text x="840" y="88" fill="white" font-size="16">23h</text></svg>'
    else: chart=""
    # Compact real wind panel only where actual noon speed exists; no inferred gusts.
    vals=[h["wind"] for c in focus for h in c["hourly"] if h["hour"]==12 and h["wind"] is not None]
    windnote=f' · vento às 12h até {round(max(vals)*3.6)} km/h' if vals else ""
    note=f'<div style="font-size:21px;line-height:1.15;color:#b9d0e1;margin-top:5px">{"Chuva prevista no período" if metric in ("rain","hourly") else "Mínima / máxima prevista"}{windnote}</div><div style="font-size:19px;line-height:1.15;color:#a8bacb">IBGE • pontos de previsão • efeitos ilustrativos, não radar</div>'
    return C._scene(cena,p,"#081525",panel_start+title+map_svg+"".join(rows)+chart+note+"</div>")


