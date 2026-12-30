"""Publicador de fim de semana exclusivo @otemposp; estado persistido antes de media_publish."""
import datetime as dt, json, os, re, subprocess, time
import localizacao_capital
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

OUT=Path("output/weekend")
STATE=Path("data/fim_semana_publicacoes.json")
now=dt.datetime.now(ZoneInfo("America/Sao_Paulo"))
week=(now.date()+dt.timedelta(days=1)).isoformat()
if now.weekday()!=4 or not ((18,40)<=(now.hour,now.minute)<(23,0)):
    raise SystemExit("Fora da janela de sexta 18h40–23h")
if (OUT/"week.txt").read_text().strip()!=week:
    raise SystemExit("Datas do vídeo não correspondem ao próximo sábado e domingo")
caption=(OUT/"LEGENDA.txt").read_text().strip()
if "@otemposp" not in caption.casefold() or len(caption)>2200:
    raise SystemExit("Legenda inválida")
uid=os.environ.get("IG_USER_ID","").strip()
token=os.environ.get("IG_ACCESS_TOKEN","").strip()
version=os.environ.get("META_GRAPH_VERSION") or "v26.0"
if not uid.isdecimal() or not token or not re.fullmatch(r"v\d+\.\d+",version):
    raise SystemExit("Credenciais Meta ausentes ou inválidas")
host="graph.facebook.com" if token.startswith("EAA") else "graph.instagram.com"
base=f"https://{host}/{version}"
header={"Authorization":"Bearer "+token}
def call(method,path,**kw):
    response=requests.request(method,f"{base}/{path}",headers=header,timeout=90,**kw)
    try: result=response.json()
    except ValueError: raise RuntimeError("Meta não retornou JSON")
    if not response.ok or "error" in result:
        raise RuntimeError(f"Meta: HTTP {response.status_code}, código {result.get('error',{}).get('code')}")
    return result
def get(path,fields):return call("GET",path,params={"fields":fields})
def post(path,data):return call("POST",path,data=data)
account=get(uid,"id,username")
if str(account.get("id"))!=uid or account.get("username","").casefold()!="otemposp":
    raise SystemExit("Destino inesperado: publicação bloqueada")
state=json.loads(STATE.read_text()) if STATE.exists() else {}
rec=state.setdefault(week,{})
def git(*args):subprocess.run(["git",*args],check=True)
def save():
    STATE.parent.mkdir(parents=True,exist_ok=True)
    tmp=STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n")
    tmp.replace(STATE)
    git("add",str(STATE))
    if subprocess.run(["git","diff","--cached","--quiet"]).returncode==0:return
    git("commit","-m",f"Recibo fim de semana SP {week} [skip ci]")
    for _ in range(3):
        if subprocess.run(["git","pull","--rebase","origin","main"]).returncode==0 and subprocess.run(["git","push","origin","HEAD:main"]).returncode==0:return
        time.sleep(5)
    raise RuntimeError("Não foi possível persistir estado; envio bloqueado")
if rec.get("media_id"):
    print("Fim de semana já publicado:",rec["media_id"]);raise SystemExit(0)
# Also reconcile existing posts using the fixed date range in the caption.
media=call("GET",uid+"/media",params={"fields":"id,caption,timestamp","limit":50})
marker=f"{dt.date.fromisoformat(week):%d/%m/%Y} a {(dt.date.fromisoformat(week)+dt.timedelta(days=1)):%d/%m/%Y}"
for item in media.get("data",[]):
    old=item.get("caption") or ""
    if marker in old and "Previsão de sábado e domingo" in old and "@otemposp" in old:
        rec.update(media_id=str(item["id"]),status="published");save();print("Publicação reconciliada");raise SystemExit(0)
if rec.get("status")=="publishing":
    cid=rec.get("container")
    if cid and get(cid,"status_code").get("status_code")=="PUBLISHED":
        rec.update(media_id="container:"+cid,status="published");save();raise SystemExit(0)
    raise SystemExit("Publicação anterior incerta: revisar Meta antes de repetir")
video_url=os.environ["WEEKEND_VIDEO_URL"]
cover_url=os.environ["WEEKEND_COVER_URL"]
prefix="https://github.com/"+os.environ["GITHUB_REPOSITORY"]+"/releases/download/"
if not video_url.startswith(prefix) or not cover_url.startswith(prefix):
    raise SystemExit("URL de mídia inesperada")
for attempt in range(3):
    if not rec.get("container"):
        cid=str(localizacao_capital.criar(lambda c: post(uid+"/media",c),{"media_type":"REELS","video_url":video_url,"cover_url":cover_url,"caption":caption,"share_to_feed":"true","is_ai_generated":"true"})["id"])
        if not cid.isdecimal():raise RuntimeError("Container inválido")
        rec.update(container=cid,status="processing");save()
    cid=rec["container"]
    for _ in range(70):
        status=get(cid,"status_code").get("status_code")
        if status in ("FINISHED","ERROR","EXPIRED","PUBLISHED"):break
        time.sleep(5)
    else:raise TimeoutError("Meta não terminou de processar")
    if status=="PUBLISHED":
        rec.update(media_id="container:"+cid,status="published");save();raise SystemExit(0)
    if status in ("ERROR","EXPIRED"):
        rec.setdefault("rejected",[]).append(cid);rec.pop("container");rec["status"]="ready";save();continue
    # A gravação remota ANTES do POST impede duplicata em quedas da conexão.
    rec["status"]="publishing";save()
    try:
        result=post(uid+"/media_publish",{"creation_id":cid})
        if not result.get("id"):raise RuntimeError("Meta não confirmou ID")
        rec.update(media_id=str(result["id"]),status="published");save()
    except (RuntimeError,requests.RequestException):
        if get(cid,"status_code").get("status_code")=="PUBLISHED":
            rec.update(media_id="container:"+cid,status="published");save()
        else:raise
    print("Reel de fim de semana confirmado:",rec["media_id"]);raise SystemExit(0)
raise RuntimeError("Meta rejeitou os três contêineres")
