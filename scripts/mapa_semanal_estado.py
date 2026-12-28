"""Boletim semanal oficial: dados reais, mapas animados e vozes originais."""
import json, math, subprocess, os, datetime, wave
from pathlib import Path
from zoneinfo import ZoneInfo
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import numpy as np
import requests
from scipy.interpolate import griddata
from PIL import Image, ImageDraw, ImageFont
from kokoro_onnx import Kokoro
from src.otemposp.characters.kokoro import garantir_modelo, estilo, normalizar_horario_para_voz, resample_44100
from hyperframes.compor import apresentador_svg
import cairosvg, io, re
OUT=Path("output/weekly"); OUT.mkdir(parents=True,exist_ok=True)
VIDEO=OUT/"PREVISAO_SP_SEMANA.mp4"
W,H=1080,1920; FPS=30; SR=44100
today=datetime.datetime.now(ZoneInfo("America/Sao_Paulo")).date()
monday=today+datetime.timedelta(days=(7-today.weekday())%7)
dates=[monday+datetime.timedelta(days=i) for i in range(5)]
DAYS=[x.isoformat() for x in dates]
DATE_LABEL=f"{dates[0]:%d/%m} A {dates[-1]:%d/%m/%Y}"
(OUT/"week.txt").write_text(DAYS[0],encoding="utf-8")
NAMES=["SEGUNDA","TERÇA","QUARTA","QUINTA","SEXTA"]
CITIES=[("São Paulo",-23.55,-46.63),("Campinas",-22.91,-47.06),("Santos",-23.96,-46.33),("São José dos Campos",-23.19,-45.88),("Ribeirão Preto",-21.17,-47.81),("São José do Rio Preto",-20.81,-49.38),("Presidente Prudente",-22.12,-51.39),("Bauru",-22.31,-49.06),("Marília",-22.22,-49.95),("Sorocaba",-23.50,-47.46),("Registro",-24.49,-47.84),("Itapeva",-23.98,-48.88),("Araçatuba",-21.21,-50.43),("Franca",-20.54,-47.40),("Ubatuba",-23.43,-45.07),("Campos do Jordão",-22.74,-45.59),("Araraquara",-21.79,-48.18),("Botucatu",-22.89,-48.44)]
grid=[(float(y),float(x)) for y in np.linspace(-25.6,-19.5,9) for x in np.linspace(-53.6,-43.5,13)]
points=grid+[(y,x) for _,y,x in CITIES]
S=requests.Session()
S.mount("https://",HTTPAdapter(max_retries=Retry(total=3,backoff_factor=2,status_forcelist=[429,500,502,503,504],allowed_methods=["GET"])))
def get(url,params=None):
    r=S.get(url,params=params,timeout=80); r.raise_for_status(); return r.json()
data=[]
for i in range(0,len(points),25):
    chunk=points[i:i+25]
    p=dict(latitude=",".join(str(y) for y,x in chunk),longitude=",".join(str(x) for y,x in chunk),hourly="precipitation,wind_speed_10m,wind_direction_10m,temperature_2m,relative_humidity_2m,wind_gusts_10m,cloud_cover",daily="temperature_2m_min,temperature_2m_max,precipitation_sum",timezone="America/Sao_Paulo",start_date=DAYS[0],end_date=DAYS[-1],models="ecmwf_ifs025")
    rows=get("https://api.open-meteo.com/v1/forecast",p)
    data.extend(rows if isinstance(rows,list) else [rows])
assert len(data)==len(points)
assert all(r["daily"]["time"]==DAYS and len(r["hourly"]["time"])==120 for r in data)
assert all(all(v is not None for v in r["hourly"]["precipitation"]) for r in data)
(OUT/"dados_ecmwf.json").write_text(json.dumps({"points":points,"forecast":data,"source":"ECMWF IFS via Open-Meteo","collected_utc":datetime.datetime.now(datetime.timezone.utc).isoformat()},ensure_ascii=False))
geo=get("https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR",{"formato":"application/vnd.geo+json","qualidade":"intermediaria","intrarregiao":"UF"})
rj=get("https://servicodados.ibge.gov.br/api/v3/malhas/estados/35",{"formato":"application/vnd.geo+json","qualidade":"intermediaria","intrarregiao":"municipio"})
def rings(g):
    for f in g["features"]:
        geom=f["geometry"]; co=geom["coordinates"]
        if geom["type"]=="Polygon": yield co[0]
        elif geom["type"]=="MultiPolygon":
            for p in co: yield p[0]
polys=list(rings(geo)); mun=list(rings(rj))
state=get("https://servicodados.ibge.gov.br/api/v3/malhas/estados/35",{"formato":"application/vnd.geo+json","qualidade":"intermediaria"})
outline=list(rings(state))
cities=data[len(grid):]
daily=np.array([r["daily"]["precipitation_sum"] for r in cities],float)
mins=np.array([r["daily"]["temperature_2m_min"] for r in cities],float); maxs=np.array([r["daily"]["temperature_2m_max"] for r in cities],float)
assert np.isfinite(daily).all() and np.isfinite(mins).all() and np.isfinite(maxs).all()
wet=np.argmax(daily,axis=0); peak=int(np.argmax(daily.max(axis=0)))
# Compare like with like: capital temperatures and rainfall, plus statewide sampled hotspots.
cityhour=np.array([r["hourly"]["precipitation"] for r in cities],float).reshape(len(CITIES),5,24)
ctemp=np.array([r["hourly"]["temperature_2m"] for r in cities],float).reshape(len(CITIES),5,24)
gust=np.array([r["hourly"]["wind_gusts_10m"] for r in cities],float).reshape(len(CITIES),5,24)
cloud=np.array([r["hourly"]["cloud_cover"] for r in cities],float).reshape(len(CITIES),5,24)
assert np.isfinite(cityhour).all() and np.isfinite(ctemp).all() and np.isfinite(cloud).all()
periods=[("madrugada",0,6),("manhã",6,12),("tarde",12,18),("noite",18,24)]
short=["MADRUGADA","MANHÃ","TARDE","NOITE"]
dayname=["segunda","terça","quarta","quinta","sexta"]
cap=cityhour[0]
hot=int(np.argmax(maxs[0])); peak=int(np.argmax(daily.max(axis=0)))
best=int(np.argmin(daily[0]))
notes=[]
for j in range(5):
    i=int(wet[j]); rr=cityhour[i,j]; cr=cap[j]
    p=np.array([rr[l:z].sum() for _,l,z in periods])
    cp=np.array([cr[l:z].sum() for _,l,z in periods])
    q=int(np.argmax(p)); cq=int(np.argmax(cp)); l,z=periods[q][1:]
    peakhr=l+int(np.argmax(rr[l:z]))
    # Hourly values represent the preceding hour. Show a broad window, not a promise of timing.
    rain=float(daily[i,j]); caprain=float(daily[0,j]); delta=round(maxs[0,j]-maxs[0,j-1]) if j else 0
    capchange=caprain-float(daily[0,j-1]) if j else 0
    trend=("SEMANA COMEÇA" if j==0 else f"ESQUENTA {delta}°" if delta>=2 else f"REFRESCA {abs(delta)}°" if delta<=-2 else "TEMPERATURA ESTÁVEL")
    raintrend=(("COM CHUVA" if caprain>=2 else "POUCA CHUVA") if j==0 else "MAIS CHUVA" if capchange>=2 else "MENOS CHUVA" if capchange<=-2 else "CHUVA PARECIDA")
    morning=float(ctemp[0,j,6:10].min())
    tip="LEVE GUARDA-CHUVA" if caprain>=2 else "ROUPA LEVE E ÁGUA" if maxs[0,j]>=30 else "CASACO LEVE CEDO" if morning<=19 else "CONFIRA ANTES DE SAIR"
    clothing="casaco leve cedo" if morning<=19 else "roupa leve e água" if maxs[0,j]>=30 else ""
    if caprain>=2 and clothing: tip="GUARDA-CHUVA + "+("CASACO LEVE" if morning<=19 else "ROUPA LEVE")
    bestp=min([1,2],key=lambda k:cp[k])
    driest=periods[bestp][0] if cp[bestp]<=.5 and caprain>=1 else ""
    sunny=[h for h in range(7,18) if cloud[0,j,h]<=35 and cr[h]<.1]
    sunperiod="pela manhã" if sum(h<12 for h in sunny)>=sum(h>=12 for h in sunny) else "à tarde"
    notes.append(dict(sunperiod=sunperiod if len(sunny)>=3 else "",i=i,p=p.tolist(),cp=cp.tolist(),q=q,cq=cq,peakhr=peakhr,rain=rain,caprain=caprain,delta=delta,trend=trend,raintrend=raintrend,tip=tip,clothing=clothing,driest=driest))
# Compare equal Monday–Friday windows at the same 18 locations. Previous days are
# model archive/reanalysis, never rain-gauge observations or a blanket statewide claim.
prevdates=[monday-datetime.timedelta(days=7-i) for i in range(5)]
prevdays=[x.isoformat() for x in prevdates]
prior=None; prior_source=""
for endpoint,model_name,label in [
    ("https://api.open-meteo.com/v1/forecast","ecmwf_ifs025","ECMWF: histórico do modelo"),
    ("https://archive-api.open-meteo.com/v1/archive",None,"Open-Meteo: reanálise")]:
    try:
        p=dict(latitude=",".join(str(y) for _,y,x in CITIES),longitude=",".join(str(x) for _,y,x in CITIES),daily="temperature_2m_max,precipitation_sum",timezone="America/Sao_Paulo",start_date=prevdays[0],end_date=prevdays[-1])
        if model_name:p["models"]=model_name
        old=get(endpoint,p); old=old if isinstance(old,list) else [old]
        assert len(old)==len(CITIES) and all(z["daily"]["time"]==prevdays for z in old)
        pr=np.array([z["daily"]["precipitation_sum"] for z in old],float)
        pt=np.array([z["daily"]["temperature_2m_max"] for z in old],float)
        assert pr.shape==(len(CITIES),5) and np.isfinite(pr).all() and np.isfinite(pt).all()
        prior=(pr,pt);prior_source=label
        break
    except Exception as exc:
        print("Histórico indisponível nesta fonte:",type(exc).__name__,flush=True)
if prior is not None:
    pr,pt=prior
    past_r=float(pr.sum(axis=1).mean()); next_r=float(daily.sum(axis=1).mean())
    past_t=float(pt.mean());next_t=float(maxs.mean())
    delta_r=next_r-past_r; delta_t=next_t-past_t
    rainword="menos chuva" if delta_r < -max(3,past_r*.15) else "mais chuva" if delta_r > max(3,past_r*.15) else "chuva parecida"
    tempword="mais calor" if delta_t>=1 else "temperaturas menores" if delta_t<=-1 else "temperaturas semelhantes"
    intro=f"Vai melhorar ou piorar em São Paulo? Comparando as duas semanas nos dezoito pontos analisados, a previsão indica {rainword} e {tempword}. Veja onde e quando."
else:
    intro="Vai melhorar ou piorar em São Paulo? O histórico da semana anterior não está completo. Veja como o tempo deve evoluir nos próximos cinco dias."
phrases=[intro]
for j,n in enumerate(notes):
    i=n["i"]; delta=n["delta"]
    change=("começa com" if j==0 else "esquenta, chegando a" if delta>=2 else "refresca, com" if delta<=-2 else "segue com")
    # "na capital" é dito uma única vez, na segunda-feira; o quadro já traz "CAPITAL PAULISTA".
    base=f"{dayname[j].capitalize()}{', na capital,' if j==0 else ''} {change} {round(maxs[0,j])} graus."
    # Explicit location for rainfall and advice. Keep voice short enough for the 9.6s scene.
    captext=(f" chuva mais provável à {periods[n['cq']][0]}." if n["caprain"]>=2 else (" Pouca chuva prevista." if j%2==0 else " A chuva deve ser pouca."))
    # correct grammar and avoid calling modeled amount a probability
    captext=captext.replace("chuva mais provável à manhã","Mais chuva pela manhã").replace("chuva mais provável à madrugada","Mais chuva de madrugada").replace("chuva mais provável à tarde","Mais chuva à tarde").replace("chuva mais provável à noite","Mais chuva à noite")
    if n["caprain"]>=2: advice=" Leve guarda-chuva."
    elif n["clothing"]: advice=" "+("Use casaco leve cedo." if n["clothing"].startswith("casaco") else "Use roupa leve e beba água.")
    else: advice=""
    if n["sunperiod"]: captext+=" Sol "+n["sunperiod"]+"."
    phrases.append(base+captext+advice+((" No dia," if i==0 else f" Já em {CITIES[i][0]},")+f" {round(n['rain'])} milímetro{'s' if round(n['rain'])!=1 else ''}, com maior volume "+("pela manhã" if n["q"]==1 else "à tarde" if n["q"]==2 else "à noite" if n["q"]==3 else "de madrugada")+"." if n["rain"]>=1 else " Nas outras cidades analisadas, também chove pouco."))
resumo=f"{dayname[hot].capitalize()} é o dia mais quente e "+("também o de menos chuva prevista." if hot==best else f"{dayname[best]} tem menos chuva prevista.")
phrases.append(resumo+" Digite o nome da sua cidade aqui embaixo que eu te envio a previsão atualizada.")
(OUT/"analise.json").write_text(json.dumps({"notes":notes,"phrases":phrases},ensure_ascii=False,indent=2))
model=Kokoro(*garantir_modelo())
voices=["pf_dora:0.85+af_heart:0.15","pm_alex:0.82+pm_santa:0.18"]
# A duração acompanha as vozes naturais; 60s é meta editorial, não limite.
bounds=[0.0]
aud=[]
for i,txt in enumerate(phrases):
    v,sr=model.create(normalizar_horario_para_voz(txt),voice=estilo(model,voices[i%2]),speed=1.02 if i%2==0 else 1.04,lang="pt-br")
    v=resample_44100(np.asarray(v,dtype=np.float32),sr)
    # Respiro natural e tempo mínimo de leitura do mapa, sem cortar ou acelerar a fala.
    frames=max(int(math.ceil((len(v)/SR+.35)*FPS)),int((4.5 if i in (0,len(phrases)-1) else 7)*FPS))
    n=frames*(SR//FPS)
    aud.append(np.pad(v,(0,n-len(v))))
    bounds.append(bounds[-1]+frames/FPS)
TOTAL_FRAMES=sum(len(v) for v in aud)//(SR//FPS)
DURATION=TOTAL_FRAMES/FPS
print(f"Duração natural: {DURATION:.2f}s (referência editorial: 60s)")
with wave.open(str(OUT/"narracao.wav"),"wb") as w:
    w.setnchannels(1);w.setsampwidth(2);w.setframerate(SR);w.writeframes((np.clip(np.concatenate(aud),-1,1)*30000).astype(np.int16).tobytes())
(OUT/"roteiro.txt").write_text("\n".join(phrases),encoding="utf-8")
# Mapa georreferenciado: acumulado previsto por hora, interpolado entre pontos ECMWF.
# Não é radar nem observação de raios.
F="/usr/share/fonts/truetype/dejavu/DejaVuSans"
def font(n,b=True):return ImageFont.truetype(F+("-Bold.ttf" if b else ".ttf"),n)
fonts={n:font(n) for n in (22,25,28,30,34,38,42,48,52,58,66,76)}
def txt(d,xy,s,n=30,fill="#edf5fb",anchor=None):d.text(xy,s,font=fonts[n],fill=fill,anchor=anchor,stroke_width=0)
# Pictograms drawn as vectors, with a subtle animated pulse; no external asset.
# Use the actual SVG cast from the SP HyperFrames compositor; mouth motion
# follows the speech envelope, keeping the map large and presenters in the footer.
cast={}
for name in ("bia","bira"):
    source=apresentador_svg(name).strip()
    for k in range(5):
        scale=.06+.23*k
        svg=source.replace('id="ap-boca-abre"','id="ap-boca-abre" transform="scale(1,'+str(scale)+')"')
        cast[name,k]=Image.open(io.BytesIO(cairosvg.svg2png(bytestring=svg.encode(),output_width=128,output_height=172))).convert("RGBA")
audio_wave=np.concatenate(aud)
def draw_cast(im,d,seg,t):
    for name,x in (("bia",790),("bira",930)):
        speaker=("bia" if seg%2==0 else "bira")==name
        a=audio_wave[max(0,int(t*SR)-550):min(len(audio_wave),int(t*SR)+550)]
        mouth=min(4,int(np.sqrt(np.mean(a*a))*28)) if speaker and len(a) else 0
        img=cast[name,mouth]
        y=1428+int(3*math.sin(t*4)) if speaker else 1432
        im.paste(img,(x,y),img)
        txt(d,(x+64,1594),name.upper(),22,"#81d9ef" if speaker else "#a0b0bb",anchor="mt")
def pictogram(d,x,y,kind,t):
    d.rounded_rectangle((x-49,y-49,x+49,y+49),radius=20,fill="#183344",outline="#456678",width=2)
    if kind=="sol":
        r=17+1.5*math.sin(t*3)
        d.ellipse((x-r,y-r,x+r,y+r),fill="#ffd365")
        for k in range(8):
            a=k*math.pi/4+t*.2
            d.line((x+24*math.cos(a),y+24*math.sin(a),x+34*math.cos(a),y+34*math.sin(a)),fill="#ffd365",width=4)
    elif kind=="chuva":
        for dx,dy,rr in [(-20,-8,12),(0,-17,19),(21,-6,13)]:
            d.ellipse((x+dx-rr,y+dy-rr,x+dx+rr,y+dy+rr),fill="#d4e7f1")
        d.rounded_rectangle((x-32,y-10,x+33,y+9),radius=8,fill="#d4e7f1")
        for k in range(3):
            dy=(t*25+k*5)%10
            d.line((x-19+k*19,y+16+dy,x-24+k*19,y+28+dy),fill="#61d3ff",width=5)
    elif kind in ("quente","frio"):
        col="#ffb65f" if kind=="quente" else "#7cdbff"
        d.rounded_rectangle((x-24,y-31,x-8,y+20),radius=8,outline="#edf5fb",width=3)
        d.ellipse((x-28,y+12,x-4,y+36),fill=col)
        dy= -22+int(4*math.sin(t*3)) if kind=="quente" else 5+int(3*math.sin(t*3))
        d.line((x-16,y+20,x-16,y+dy),fill=col,width=7)
        sign=-1 if kind=="quente" else 1
        d.line((x+20,y-22,x+20,y+22),fill=col,width=6)
        end=y+sign*22
        d.line((x+7,end-sign*13,x+20,end,x+33,end-sign*13),fill=col,width=5)
    else:
        for dx,dy,rr in [(-20,-2,12),(0,-13,19),(21,0,13)]:
            d.ellipse((x+dx-rr,y+dy-rr,x+dx+rr,y+dy+rr),fill="#c0d5e0")
        d.rounded_rectangle((x-32,y-5,x+33,y+15),radius=8,fill="#c0d5e0")
M=840; MW=1080; MH=1190
xx=np.linspace(-53.6,-43.5,320); yy=np.linspace(-19.5,-25.6,230); X,Y=np.meshgrid(xx,yy)
G=np.array([(x,y) for y,x in grid])
hour=np.array([r["hourly"]["precipitation"] for r in data[:len(grid)]],float)
levels=np.array([0,.15,.5,1,2,5,10,20,40]); colors=np.array([[12,28,40],[20,57,85],[27,108,166],[36,170,196],[42,180,114],[198,207,62],[255,170,52],[228,67,68],[184,58,168]],float)
field=[]
for h in range(120):
    a=griddata(G,hour[:,h],(X,Y),method="linear",fill_value=0)
    rgb=np.stack([np.interp(a,levels,colors[:,c]) for c in range(3)],axis=-1)
    field.append(Image.fromarray(rgb.astype(np.uint8)))
# prepare base map at full geographic extent; animated camera crops actual map
BW,BH=1800,1500
def proj(lon,lat):return ((lon+53.6)/10.1*BW,(-19.5-lat)/6.1*BH)
base=Image.new("RGB",(BW,BH),"#102330"); bd=ImageDraw.Draw(base)
for ring in polys:
    if any(-55<x<-42 and -27<y<-18 for x,y,*_ in ring):
        bd.polygon([proj(p[0],p[1]) for p in ring],fill="#34434c",outline="#8396a5",width=3)
for ring in mun:bd.line([proj(p[0],p[1]) for p in ring],fill="#536674",width=2)
for ring in outline:bd.line([proj(p[0],p[1]) for p in ring],fill="#d9e7ef",width=5)
mask=Image.new("L",(BW,BH),0);md=ImageDraw.Draw(mask)
for ring in outline:md.polygon([proj(p[0],p[1]) for p in ring],fill=255)
def rain_layer(h):
    f=field[h].resize((BW,BH),Image.Resampling.BILINEAR)
    # Color low rain is subdued; outlines remain visible over forecast layer.
    a=np.array(f); b=np.array(base); alpha=np.clip((a.astype(float).max(axis=2)-40)/130,0,.78)[...,None]
    img=Image.fromarray((a*alpha+b*(1-alpha)).astype(np.uint8));d=ImageDraw.Draw(img)
    for ring in outline:d.line([proj(p[0],p[1]) for p in ring],fill="#eef6f8",width=5)
    return img
cache={}
def layer(h):
    if h not in cache:
        cache[h]=rain_layer(h)
        if len(cache)>5:del cache[next(iter(cache))]
    return cache[h]
cmd=["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-i",str(OUT/"narracao.wav"),"-c:v","libx264","-threads","2","-preset","veryfast","-crf","21","-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-t",f"{DURATION:.6f}","-movflags","+faststart",str(VIDEO)]
proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
rng=np.random.default_rng(27); particles=rng.random((85,2))
for frame in range(TOTAL_FRAMES):
    t=frame/FPS; seg=min(6,int(np.searchsorted(bounds,t,side="right")-1));j=max(0,min(4,seg-1)); frac=np.clip((t-bounds[seg])/(bounds[seg+1]-bounds[seg]),0,1)
    hourpos=j*24+min(23,frac*23) if 1<=seg<=5 else (0 if seg==0 else 119)
    h=int(hourpos); nxt=min(119,h+1)
    m=Image.blend(layer(h),layer(nxt),hourpos-h) if nxt!=h else layer(h)
    # Pan and zoom are deterministic and synchronize with voice scene.
    ci=int(wet[j]); cx,cy=proj(CITIES[ci][2],CITIES[ci][1])
    z=1+(.68*math.sin(math.pi*frac)**2 if 1<=seg<=5 else 0)
    cw=BW/z;ch=BH/z; a=(z-1)/.68
    centerx=BW/2+(cx-BW/2)*a;centery=BH/2+(cy-BH/2)*a
    left=np.clip(centerx-cw/2,0,BW-cw);top=np.clip(centery-ch/2,0,BH-ch)
    m=m.crop((int(left),int(top),int(left+cw),int(top+ch))).resize((MW,MH),Image.Resampling.BILINEAR)
    im=Image.new("RGB",(W,H),"#091824");im.paste(m,(0,220));d=ImageDraw.Draw(im)
    d.rectangle((0,0,W,220),fill="#101f2d");txt(d,(54,24),"O TEMPO SP  /  SEMANA",42,"#81d9ef")
    txt(d,(54,78),DATE_LABEL,58)
    txt(d,(54,155),("VISÃO GERAL" if seg==0 else "RESUMO SEMANAL" if seg==6 else f"{NAMES[j]}  •  {dates[j]:%d/%m}  •  {h%24:02d}h"),38,"#ffdc85")
    def screen(x,y):return ((x-left)/cw*MW,(y-top)/ch*MH+220)
    # Partículas seguem vetor do ponto de grade mais próximo; não representam raios.
    for k,(px,py) in enumerate(particles):
        gi=min(len(grid)-1,int(py*9)*13+int(px*13));row=data[gi]["hourly"]
        sp=row["wind_speed_10m"][h] or 0; dr=math.radians((row["wind_direction_10m"][h] or 0)+180)
        vx=math.sin(dr);vy=-math.cos(dr); f=t*sp*.0006
        x=((px+vx*f)%1)*MW;y=220+((py+vy*f)%1)*MH
        d.line((x,y,x+vx*19,y+vy*19),fill="#a8b9c1",width=2)
    for idx,(name,lat,lon) in enumerate(CITIES):
        x,y=screen(*proj(lon,lat))
        if 45<x<1030 and 295<y<1370:
            # draw a subset to avoid overlaps, keep wettest always.
            if idx not in [0,1,2,3,4,5,6,7,9,10,ci]:continue
            if idx==ci and 1<=seg<=5 and notes[j]["rain"]>=1:
                ring=15+8*(1+math.sin(t*5))
                d.ellipse((x-ring,y-ring,x+ring,y+ring),outline="#ffd17c",width=3)
            d.ellipse((x-5,y-5,x+5,y+5),fill="#ffdb81" if idx==ci else "#f5f9ff")
            d.text((x+9,y-7),name,font=fonts[22],fill="#ffffff",stroke_width=3,stroke_fill="#11212f")
    # Map annotation tied to the actual modeled peak; distinguish city and capital.
    if 1<=seg<=5:
        n=notes[j]
        d.rounded_rectangle((35,248,1045,345),radius=19,fill="#142b39")
        txt(d,(55,263),n["trend"]+"  |  "+n["raintrend"],30,"#ffdc85")
        txt(d,(55,305),f'{CITIES[ci][0]}: {round(n["rain"])} mm/dia',25)
        # Weather at the capital in the map's current hour, with separate thermal trend.
        hh=h%24
        condition="chuva" if cap[j,hh]>=.2 else "sol" if 7<=hh<18 and cloud[0,j,hh]<=35 else "nuvem"
        # Do not imply sun at night or confuse warming with clear sky.
        if condition=="chuva" or 7<=hh<18:
            pictogram(d,977,405,condition,t)
            txt(d,(977,465),{"chuva":"CHUVA","sol":"SOL","nuvem":"NUVENS"}[condition],22,anchor="mt")
        if n["delta"]>=2 or n["delta"]<=-2:
            pictogram(d,860,405,"quente" if n["delta"]>=2 else "frio",t)
            txt(d,(860,465),"AQUECE" if n["delta"]>=2 else "REFRESCA",22,anchor="mt")
        # Time strip with current forecast hour and broad rain period.
        d.rounded_rectangle((35,1232,1045,1315),radius=17,fill="#112331")
        for k,(_,lo,hi) in enumerate(periods):
            x=51+k*250
            active=lo<=h%24<hi
            d.rounded_rectangle((x,1244,x+237,1303),radius=10,fill="#28657d" if active else "#203b4a")
            txt(d,(x+118,1250),short[k],22,anchor="mt")
            txt(d,(x+118,1277),f'{n["p"][k]:.1f} mm',22,"#b9e7f1",anchor="mt")
    d.rounded_rectangle((35,1324,1045,1400),radius=17,fill="#112331")
    txt(d,(55,1341),"CHUVA PREVISTA (mm/h)",25)
    for k,val in enumerate([.5,1,2,5,10,20]):
        x=410+k*98;co=tuple(int(q) for q in colors[np.where(levels==val)[0][0]])
        d.rectangle((x,1340,x+80,1357),fill=co);txt(d,(x+40,1363),str(val),22,anchor="mt")
    d.rectangle((0,1410,W,H),fill="#101f2d")
    txt(d,(42,1424),("BIA" if seg%2==0 else "BIRA")+"  •  CAPITAL PAULISTA",28,"#81d9ef")
    if 1<=seg<=5:
        n=notes[j]
        txt(d,(42,1470),f'{round(mins[0,j])}° / {round(maxs[0,j])}°',58)
        txt(d,(42,1537),f'{n["caprain"]:.1f} mm no dia',28,"#bde8ff")
        txt(d,(42,1572),n["tip"],30,"#ffdc85")
        if n["caprain"]>=2:
            extra="Mais chuva: "+periods[n["cq"]][0]
            if n["driest"]:extra+="  |  Menos chuva: "+n["driest"]
        else:extra="Pouca chuva prevista"
        txt(d,(42,1610),extra,25)
    elif seg==0:
        if prior is not None:
            txt(d,(42,1468),f"{rainword.upper()} • {tempword.upper()}",30,"#ffdc85")
            txt(d,(42,1510),f"Chuva média: {past_r:.0f} → {next_r:.0f} mm",30,"#bde8ff")
            txt(d,(42,1550),f"Máximas médias: {past_t:.1f} → {next_t:.1f}°",28)
            txt(d,(42,1590),"18 cidades • seg–sex das duas semanas",22)
        else:
            txt(d,(42,1470),"HISTÓRICO INCOMPLETO",34,"#ffdc85")
            txt(d,(42,1520),"Veja a tendência dos próximos dias",28)
    else:
        txt(d,(42,1470),f"MAIS QUENTE: {NAMES[hot]}  {round(maxs[0,hot])}°",38,"#ffdc85")
        txt(d,(42,1525),f"MENOS CHUVA: {NAMES[best]}",34,"#bde8ff")
        txt(d,(42,1580),f"PICO REGIONAL: {NAMES[peak]}  {round(daily.max(axis=0)[peak])} mm",30)
    draw_cast(im,d,seg,t)
    # Compact animated trend graph and temperatures; does not cover the map.
    gx=[115+210*k for k in range(5)]
    low=float(min(mins[0]))-1; high=float(max(maxs[0]))+1
    gy=lambda v:1747-(v-low)/(high-low)*77
    for series,col in [(maxs[0],"#ffca75"),(mins[0],"#77caed")]:
        pts=[(gx[k],gy(series[k])) for k in range(5)]
        count=5 if seg in (0,6) else j+1
        if count>1:d.line(pts[:count],fill=col,width=4)
        for k,(x,y) in enumerate(pts):
            d.ellipse((x-5,y-5,x+5,y+5),fill=col if k<count else "#50616e")
            if series is not None and k<count:txt(d,(x,y-23),f'{round(series[k])}°',22,col,anchor="mt")
    for k,n in enumerate(NAMES):
        txt(d,(gx[k],1766),n[:3],22,"#81d9ef" if k==j and 1<=seg<=5 else "#dce9f0",anchor="mt")
    txt(d,(42,1810),"ECMWF via Open-Meteo • limites IBGE",25)
    if seg==0 and prior is not None:txt(d,(42,1840),prior_source,22,"#a9c2cf")
    txt(d,(42,1870),"Tendência sujeita a mudanças • consulte INMET",22,"#a9c2cf")
    if frame==0 or frame==420:im.save(OUT/"preview.png")
    proc.stdin.write(im.tobytes())
proc.stdin.close()
if proc.wait()!=0:raise RuntimeError("ffmpeg falhou")
assert VIDEO.is_file() and VIDEO.stat().st_size>100000, f"Arquivo ausente ou incompleto: {VIDEO}"
probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration:stream=codec_type,width,height","-of","json",str(VIDEO)]))
assert abs(float(probe["format"]["duration"])-DURATION)<0.15, "Duração inválida"
assert any(x["codec_type"]=="video" and x["width"]==1080 and x["height"]==1920 for x in probe["streams"]), "Resolução inválida"
assert any(x["codec_type"]=="audio" for x in probe["streams"]), "Áudio ausente"
print(json.dumps({"video":str(VIDEO),"bytes":VIDEO.stat().st_size,"probe":probe},ensure_ascii=False))

# Legenda estável por semana: reexecuções não podem gerar outra publicação.
(OUT/"LEGENDA.txt").write_text(f"Como vai ficar o tempo na sua cidade nesta semana? ☔☀️\n\nPrevisão de segunda a sexta, {dates[0]:%d/%m/%Y} a {dates[-1]:%d/%m/%Y}, para o estado de São Paulo. Confira os períodos de chuva, mudanças de temperatura e dicas para planejar a rotina.\n\nDados ECMWF via Open-Meteo; tendência sujeita a atualização. Consulte os alertas oficiais do INMET e da Defesa Civil.\n\nSiga @otemposp e comente sua cidade para receber a previsão atualizada. Compartilhe com quem precisa planejar a semana!\n#PrevisaoDoTempo #SaoPaulo #TempoDaSemana",encoding="utf-8")
