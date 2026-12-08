"""Piloto nacional de 12–13/12/2026: mapa real, ECMWF e elenco original. Sem publicar."""
import datetime as dt, io, json, math, subprocess, wave
from pathlib import Path
import numpy as np
import requests, cairosvg
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from scipy.spatial import cKDTree
from PIL import Image, ImageDraw, ImageFont
from kokoro_onnx import Kokoro
from src.otemposp.characters.kokoro import garantir_modelo, estilo, normalizar_horario_para_voz, resample_44100
from hyperframes.compor import apresentador_svg

OUT=Path("output/brasil_weekend"); OUT.mkdir(parents=True,exist_ok=True)
DAYS=["2026-12-12","2026-12-13"]
W,H,FPS,SR=1080,1920,30,44100
S=requests.Session()
S.mount("https://",HTTPAdapter(max_retries=Retry(total=4,backoff_factor=3,status_forcelist=[429,500,502,503,504],allowed_methods=["GET"])))
def get(url,p):
    r=S.get(url,params=p,timeout=100); r.raise_for_status(); return r.json()
geo=get("https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR",{"formato":"application/vnd.geo+json","qualidade":"intermediaria","intrarregiao":"UF"})
UF={"11":"RO","12":"AC","13":"AM","14":"RR","15":"PA","16":"AP","17":"TO","21":"MA","22":"PI","23":"CE","24":"RN","25":"PB","26":"PE","27":"AL","28":"SE","29":"BA","31":"MG","32":"ES","33":"RJ","35":"SP","41":"PR","42":"SC","43":"RS","50":"MS","51":"MT","52":"GO","53":"DF"}
FULL={"RO":"Rondônia","AC":"Acre","AM":"Amazonas","RR":"Roraima","PA":"Pará","AP":"Amapá","TO":"Tocantins","MA":"Maranhão","PI":"Piauí","CE":"Ceará","RN":"Rio Grande do Norte","PB":"Paraíba","PE":"Pernambuco","AL":"Alagoas","SE":"Sergipe","BA":"Bahia","MG":"Minas Gerais","ES":"Espírito Santo","RJ":"Rio de Janeiro","SP":"São Paulo","PR":"Paraná","SC":"Santa Catarina","RS":"Rio Grande do Sul","MS":"Mato Grosso do Sul","MT":"Mato Grosso","GO":"Goiás","DF":"Distrito Federal"}
# True geographic outline, equal scale in lon/lat; map panel 1000x1100.
MW,MH=1000,1100; LON0,LAT0=-75,6; SCALE=25
def proj(lon,lat):return ((lon-LON0)*SCALE,(LAT0-lat)*SCALE)
def inv(x,y):return (LAT0-y/SCALE,LON0+x/SCALE)
mask=Image.new("I",(MW,MH)); md=ImageDraw.Draw(mask)
rings=[]; labels={}
for f in geo["features"]:
    props=f.get("properties",{})
    code=str(props.get("codarea",props.get("codArea",f.get("id",""))))
    assert code in UF,(code,props)
    n=int(code); geom=f["geometry"]
    pp=[geom["coordinates"]] if geom["type"]=="Polygon" else geom["coordinates"]
    for poly in pp:
        xy=[proj(*v[:2]) for v in poly[0]]
        md.polygon(xy,fill=n); rings.append(xy)
        for hole in poly[1:]:md.polygon([proj(*v[:2]) for v in hole],fill=0)
assert len(geo["features"])==27
maskarr=np.asarray(mask); points=[]; state=[]
for lat in np.arange(-34,6,1.5):
    for lon in np.arange(-74,-34,1.5):
        x,y=map(int,proj(lon,lat))
        if 0<=x<MW and 0<=y<MH and maskarr[y,x]:
            points.append((float(lat),float(lon)));state.append(int(maskarr[y,x]))
for code in UF:
    n=int(code); yy,xx=np.where(maskarr==n)
    if len(xx)==0:continue
    ii=int(np.argmin((xx-xx.mean())**2+(yy-yy.mean())**2))
    labels[n]=(int(xx[ii]),int(yy[ii]))
    if n not in state:points.append(inv(xx[ii],yy[ii]));state.append(n)
assert len(set(state))==27 and len(points)>200
rows=[]
for i in range(0,len(points),25):
    chunk=points[i:i+25]
    data=get("https://api.open-meteo.com/v1/forecast",dict(latitude=",".join(str(y) for y,x in chunk),longitude=",".join(str(x) for y,x in chunk),hourly="precipitation,cloud_cover,weather_code,wind_gusts_10m",daily="precipitation_sum",timezone="America/Sao_Paulo",start_date=DAYS[0],end_date=DAYS[1],models="ecmwf_ifs025"))
    rows.extend(data if isinstance(data,list) else [data])
assert len(rows)==len(points)
assert all(r["daily"]["time"]==DAYS and len(r["hourly"]["time"])==48 for r in rows)
def hourly(key):return np.array([r["hourly"][key] for r in rows],float).reshape(-1,2,24)
rain=hourly("precipitation"); cloud=hourly("cloud_cover"); codes=hourly("weather_code"); gust=hourly("wind_gusts_10m")
daily=np.array([r["daily"]["precipitation_sum"] for r in rows],float)
assert all(np.isfinite(x).all() for x in (rain,cloud,codes,gust,daily))
sun=((rain[:,:,8:18]<.1)&(cloud[:,:,8:18]<=35)).sum(axis=2)
# Model signal only, not an official warning. Rain intensity thresholds are editorial.
heavy=(daily>=40)|(rain.max(axis=2)>=15)
storm=np.isin(codes,[95,96,99]).any(axis=2)
cat=np.zeros(daily.shape,dtype=int)
cat[daily>=3]=2
cat[(daily<3)&(sun>=4)]=1
cat[heavy]=3
cat[storm]=4
cat[heavy&storm]=5
# Separate Saturday / Sunday; weekend combines strongest rain signal, sun if both sunny.
week=np.maximum(cat[:,0],cat[:,1]); week[(week==1)&~((cat[:,0]==1)&(cat[:,1]==1))]=0
state=np.array(state)
# Editorial: speak by state, keeping local differences when warranted.
ART={"AC":"no","AL":"em","AP":"no","AM":"no","BA":"na","CE":"no","DF":"no","ES":"no","GO":"em","MA":"no","MT":"em","MS":"em","MG":"em","PA":"no","PB":"na","PR":"no","PE":"em","PI":"no","RJ":"no","RN":"no","RS":"no","RO":"em","RR":"em","SC":"em","SP":"em","SE":"em","TO":"no"}
def ranked(flag):
    vals=[]
    for n in sorted(set(state)):
        sel=state==n; count=int((flag&sel).sum())
        if count: vals.append((count/sel.sum(),count,UF[str(n)]))
    return sorted(vals,reverse=True)
def names(flag,limit=3):
    return [FULL[x[2]] for x in ranked(flag)[:limit]]
def joined(xs):
    return ", ".join(xs[:-1])+(" e " if len(xs)>1 else "")+xs[-1] if xs else ""
def where(code):
    return ART[code]+" "+FULL[code]
def daytext(j):
    severe=weather_sentence(cat[:,j]>=3,"há risco de chuva forte ou temporais",3)
    wet=weather_sentence(cat[:,j]==2,"a previsão é de chuva",3,.30)
    clear=weather_sentence(cat[:,j]==1,"o sol aparece com mais força",3,.50)
    return " ".join([("No sábado," if j==0 else "No domingo,")+" o cenário é o seguinte.",severe,wet,clear]).strip()
# Preserve state proper names.
def firstupper(t):return t[:1].upper()+t[1:]
def weather_sentence(flag,condition,limit=3,minimum=0):
    entries=[x for x in ranked(flag) if x[0]>=minimum][:limit]
    if not entries:return ""
    broad=[where(c) for f,_,c in entries if f>=.55]
    local=[where(c) for f,_,c in entries if f<.55]
    return " ".join(([firstupper(joined(broad))+", "+condition+"."] if broad else [])+([firstupper(joined(local))+", "+condition+" de forma localizada."] if local else []))
def heavytext():
    entries=ranked(heavy.any(axis=1))[:3]
    if not entries:return "Não há indicação de volumes elevados nesta previsão."
    vals=[]
    for frac,_,code in entries:
        sel=state==int(next(k for k,v in UF.items() if v==code))
        peak=int(round(daily[sel].max()))
        vals.append(where(code)+f", a chuva pode alcançar {peak} milímetros em um dia")
    return firstupper("; ".join(vals))+"."
phrases=[
    "Confira agora a previsão do tempo para todo o Brasil neste fim de semana, dias doze e treze de dezembro. Veja onde a chuva ganha força e onde o sol favorece as atividades ao ar livre.",
    daytext(0),daytext(1),
    weather_sentence((cat==1).all(axis=1),"o sol deve aparecer nos dois dias",4,.35) or "O tempo varia entre sábado e domingo. Consulte a previsão da sua cidade antes de planejar atividades ao ar livre.",
    "Atenção aos maiores acumulados de chuva. "+heavytext()+" "+(weather_sentence(storm.any(axis=1),"há possibilidade de temporais",3) or "")+" Acompanhe os avisos da Defesa Civil.",
    "A previsão está sujeita a mudanças. Siga o perfil e digite aqui o nome da sua cidade que eu te falo a previsão atualizada. Compartilhe com quem vai viajar neste fim de semana."
]
(OUT/"dados.json").write_text(json.dumps({"dates":DAYS,"source":"ECMWF IFS via Open-Meteo","collected_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"points":points,"uf":[UF[str(n)] for n in state],"rows":rows,"categories":cat.tolist(),"heavy":heavy.tolist(),"storm":storm.tolist(),"script":phrases},ensure_ascii=False))
(OUT/"roteiro.txt").write_text("\n".join(phrases),encoding="utf-8")
model=Kokoro(*garantir_modelo()); aud=[]; bounds=[0]
voices=["pf_dora:0.85+af_heart:0.15","pm_alex:0.82+pm_santa:0.18"]
for i,t in enumerate(phrases):
    v,sr=model.create(normalizar_horario_para_voz(t),voice=estilo(model,voices[i%2]),speed=1.00,lang="pt-br")
    v=resample_44100(np.asarray(v,dtype=np.float32),sr)
    nf=max(5*FPS,math.ceil((len(v)/SR+.35)*FPS))
    aud.append(np.pad(v,(0,nf*(SR//FPS)-len(v))));bounds.append(bounds[-1]+nf)
audio=np.concatenate(aud)
assert all(float(np.sqrt(np.mean(v*v)))>.005 for v in aud), "Narração silenciosa"
peak=float(np.max(np.abs(audio))); audio=audio*min(3.0,.90/max(peak,.001))
aud=[v*min(3.0,.90/max(peak,.001)) for v in aud]
assert bounds[-1]/FPS<=120
with wave.open(str(OUT/"narracao.wav"),"wb") as w:
    w.setnchannels(1);w.setsampwidth(2);w.setframerate(SR);w.writeframes((np.clip(audio,-1,1)*30000).astype(np.int16).tobytes())
F="/usr/share/fonts/truetype/dejavu/DejaVuSans"
def font(n):return ImageFont.truetype(F+"-Bold.ttf",n)
fonts={n:font(n) for n in (24,26,30,32,36,40,46,54,64)}
def txt(d,xy,s,n=30,fill="#f2f7fb",anchor=None):d.text(xy,s,font=fonts[n],fill=fill,anchor=anchor,stroke_width=0)
cast={}
for name in ("bia","bira"):
    source=apresentador_svg(name).strip()
    for k in range(9):
        svg=source.replace('id="ap-boca-abre"','id="ap-boca-abre" opacity="0"' if k==0 else 'id="ap-boca-abre" transform="scale(1,'+str(.12+.12*k)+')"')
        cast[name,k]=Image.open(io.BytesIO(cairosvg.svg2png(bytestring=svg.encode(),output_width=300,output_height=390))).convert("RGBA")
# Nearest sampled model classification within IBGE land mask. Gray = mixed/uncertain.
yy,xx=np.indices((MH,MW)); tree=cKDTree(np.array([proj(x,y) for y,x in points]))
dist,idx=tree.query(np.column_stack([xx.ravel(),yy.ravel()]))
idx=idx.reshape(MH,MW); dist=dist.reshape(MH,MW)
colors=np.array([[86,107,125],[248,201,76],[52,152,222],[242,143,56],[172,110,226],[225,77,100]],dtype=np.uint8)
def mapimage(vals,focus=None):
    arr=colors[vals[idx]].copy()
    if focus is not None:arr[~np.isin(vals[idx],focus)]=[49,66,80]
    arr[(maskarr==0)]=[13,32,48]
    arr[(maskarr>0)&(dist>65)]=[86,107,125]
    m=Image.fromarray(arr); d=ImageDraw.Draw(m)
    for r in rings:d.line(r+[r[0]],fill="#dbe7ef",width=2)
    for n,(x,y) in labels.items():
        d.text((x,y),UF[str(n)],font=fonts[24],fill="#ffffff",anchor="mm",stroke_width=2,stroke_fill="#243645")
    return m
maps=[mapimage(week),mapimage(cat[:,0]),mapimage(cat[:,1]),mapimage(week,[1]),mapimage(week,[3,4,5]),mapimage(week)]
titles=["BRASIL NO FIM DE SEMANA","SÁBADO • 12/12","DOMINGO • 13/12","ONDE O TEMPO FIRME PREDOMINA","ATENÇÃO À CHUVA FORTE","PLANEJE SEU FIM DE SEMANA"]
legends=[("Sol nos dois dias",1),("Chuva",2),("Chuva intensa",3),("Trovoadas",4),("Ambos",5),("Variável",0)]
def wrap(s,width=50):
    import textwrap
    return textwrap.wrap(s,width=width,break_long_words=False)
video=OUT/"PREVISAO_BRASIL_FIM_DE_SEMANA_V2.mp4"
proc=subprocess.Popen(["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-i",str(OUT/"narracao.wav"),"-c:v","libx264","-threads","2","-preset","veryfast","-crf","22","-pix_fmt","yuv420p","-af","loudnorm=I=-16:TP=-1.5:LRA=7","-c:a","aac","-b:a","160k","-movflags","+faststart",str(video)],stdin=subprocess.PIPE)
for frame in range(bounds[-1]):
    seg=min(5,int(np.searchsorted(bounds,frame,side="right")-1))
    t=frame/FPS; local=(frame-bounds[seg])/FPS
    im=Image.new("RGB",(W,H),"#091824");d=ImageDraw.Draw(im)
    txt(d,(42,36),"O TEMPO SP  /  ESPECIAL BRASIL",36,"#81d9ef")
    txt(d,(42,94),"12 A 13 DE DEZEMBRO",54)
    txt(d,(42,174),titles[seg],36,"#ffdc85")
    m=maps[seg]
    if seg and local<.6:m=Image.blend(maps[seg-1],m,local/.6)
    im.paste(m,(40,255))
    d=ImageDraw.Draw(im)
    # Pulse sampled highlights in the group currently discussed.
    val=cat[:,seg-1] if seg in (1,2) else week
    target=1 if seg==3 else 3
    valid=np.where(val==1 if seg==3 else val>=target)[0] if seg in (3,4) else []
    for k in list(valid)[::max(1,len(valid)//12)]:
        y,x=points[k]; px,py=proj(x,y); r=7+4*(1+math.sin(t*5+k))
        d.ellipse((40+px-r,255+py-r,40+px+r,255+py+r),outline="#ffffff",width=2)
    d.rounded_rectangle((34,1320,1046,1465),radius=18,fill="#152e40")
    for k,(label,c) in enumerate(legends):
        if c==1 and seg in (1,2):label="Janelas de sol"
        x=52+(k%3)*332;y=1338+(k//3)*60
        d.rounded_rectangle((x,y,x+31,y+31),radius=6,fill=tuple(colors[c]))
        txt(d,(x+40,y+1),label,26)
    d.rectangle((0,1475,W,H),fill="#101f2d")
    speaker="bia" if seg%2==0 else "bira"
    txt(d,(40,1492),speaker.upper()+"  •  PREVISÃO NACIONAL",30,"#81d9ef")
    caption=["Compare sábado e domingo","Sol, chuva e instabilidade","Sol, chuva e instabilidade","Boas janelas para passear","Chuva forte e temporais","Siga @otemposp • Comente sua cidade"][seg]
    for i,line in enumerate(wrap(caption,27)):txt(d,(40,1540+i*43),line,36,"#ffdc85")
    if seg in (1,2,3,4):
        flg=(cat[:,seg-1]>=3) if seg in (1,2) else ((cat==1).all(axis=1) if seg==3 else (heavy|storm).any(axis=1))
        ns=names(flg,3)
        for i,line in enumerate(wrap("Destaques: "+(", ".join(ns) if ns else "sem sinal no modelo"),34)):
            txt(d,(40,1640+i*34),line,26)
    # One clearly visible active presenter, mouth follows frame-level speech amplitude.
    i=int(t*SR)
    a=audio[max(0,i-480):min(len(audio),i+480)]
    rms=float(np.sqrt(np.mean(a*a))) if len(a) else 0
    mouth=0 if rms<.006 else min(8,max(1,int((rms/.10)**.65*7)))
    img=cast[speaker,mouth]
    im.paste(img,(770,1430+int(2*math.sin(t*3))),img)
    txt(d,(40,1800),"ECMWF / Open-Meteo • limites IBGE",26)
    txt(d,(40,1835),"Grade amostral de 1,5° • horários de Brasília",24,"#b8c9d6")
    txt(d,(40,1870),"Tendência, não alerta oficial • consulte INMET",24,"#b8c9d6")
    if frame==0:im.save(OUT/"CAPA.png")
    if frame in bounds[:-1]:im.save(OUT/f"cena-{seg}.png")
    proc.stdin.write(im.tobytes())
proc.stdin.close()
assert proc.wait()==0 and video.stat().st_size>100000
probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration:stream=codec_type,width,height","-of","json",str(video)]))
assert any(s["codec_type"]=="audio" for s in probe["streams"])
assert any(s["codec_type"]=="video" and s["width"]==W and s["height"]==H for s in probe["streams"])
assert abs(float(probe["format"]["duration"])-bounds[-1]/FPS)<.2
check=subprocess.run(["ffmpeg","-hide_banner","-i",str(video),"-af","volumedetect","-vn","-f","null","-"],capture_output=True,text=True,check=True)
assert "mean_volume: -inf" not in check.stderr, "Áudio inaudível"
(OUT/"audio_check.txt").write_text(check.stderr)
(OUT/"validacao.json").write_text(json.dumps(probe))
print("Piloto concluído",video,probe)
