"""Publicador de plantão com recibos independentes de Reel e Story.
Para canais privados usa upload resumível, sem exposição do vídeo no GitHub.
"""
import argparse, json, os, re, time
from pathlib import Path
from urllib.parse import urlparse
import localizacao_capital
import requests
from tools.alerta_14h import validar

EXPECTED="otemposp"
STATE=Path("data/alertas_14h_publicados.json")

def publicar_midias(rec, salvar, get, post, criar, uid, espera=time.sleep, story_urls=None):
    """Só descarta contêiner quando a Meta confirma ERROR/EXPIRED.
    Receitas confirmadas são imutáveis; erros ambíguos não criam outra mídia.
    """
    def publicar(tipo, slot, url=None):
        if rec.get(slot):
            print(slot, "já registrado:", rec[slot])
            return
        key=slot+"_container"
        for tentativa in range(3):
            if not rec.get(key):
                rec[key]=criar(tipo,url,slot)
                salvar()
            container=rec[key]
            for _ in range(70):
                code=get(container,"status_code").get("status_code")
                if code=="PUBLISHED":
                    rec[slot]={"container_publicado":container}
                    salvar()
                    return
                if code in ("FINISHED","ERROR","EXPIRED"):
                    break
                espera(5)
            else:
                raise TimeoutError(slot+": vídeo não processado na Meta")
            if code in ("ERROR","EXPIRED"):
                print(slot, "contêiner rejeitado:", code, "tentativa", tentativa+1)
                rec.setdefault(slot+"_rejeitados",[]).append({"id":container,"status":code})
                rec.pop(key,None)
                salvar()
                if tentativa<2:
                    espera(15*(tentativa+1))
                    continue
                raise RuntimeError(slot+": contêiner rejeitado após 3 tentativas")
            try:
                item=post(uid+"/media_publish",{"creation_id":container})
            except (RuntimeError, requests.RequestException):
                # Um erro no POST pode esconder uma publicação bem-sucedida.
                status=get(container,"status_code").get("status_code")
                if status=="PUBLISHED":
                    rec[slot]={"container_publicado":container}
                    salvar()
                    return
                if status in ("ERROR","EXPIRED"):
                    rec.setdefault(slot+"_rejeitados",[]).append({"id":container,"status":status})
                    rec.pop(key,None)
                    salvar()
                    if tentativa<2:
                        espera(15*(tentativa+1))
                        continue
                raise
            if not item.get("id"):
                raise RuntimeError("Meta não confirmou publicação")
            rec[slot]=str(item["id"])
            salvar()
            print(slot,"publicado com ID",rec[slot])
            return
    publicar("REELS","REELS")
    if rec.get("STORIES"):
        print("STORIES já registrado:",rec["STORIES"])
        return
    urls=story_urls or [None]
    if len(urls)==1 and not rec.get("STORIES_partes_total"):
        publicar("STORIES","STORIES",urls[0])
        return
    # Migração de uma tentativa antiga: nunca abandona um contêiner de
    # estado ambíguo ou já publicado só para trocar o formato.
    if rec.get("STORIES_container"):
        antigo=rec["STORIES_container"]
        status=get(antigo,"status_code").get("status_code")
        if status=="PUBLISHED":
            rec["STORIES"]={"container_publicado":antigo}
            salvar()
            return
        if status not in ("ERROR","EXPIRED"):
            publicar("STORIES","STORIES",urls[0])
            return
        rec.setdefault("STORIES_rejeitados",[]).append({"id":antigo,"status":status})
        rec.pop("STORIES_container")
        salvar()
    total=rec.setdefault("STORIES_partes_total",len(urls))
    if total!=len(urls):
        raise RuntimeError("Quantidade de partes mudou; recuperar o vídeo original antes de continuar")
    salvar()
    for i,url in enumerate(urls,1):
        publicar("STORIES",f"STORIES_parte_{i}",url)
    rec["STORIES"]=[rec[f"STORIES_parte_{i}"] for i in range(1,total+1)]
    salvar()

def main():
    parser=argparse.ArgumentParser()
    m=parser.add_mutually_exclusive_group(required=True)
    m.add_argument("--video-url")
    m.add_argument("--video-file")
    parser.add_argument("--capa-url", help="JPG da capa do alerta (mesmo release)")
    parser.add_argument("--story-url", action="append", default=[])
    parser.add_argument("--consulta",default="output/alertas/consulta.json")
    parser.add_argument("--legenda",default="output/alertas/LEGENDA.txt")
    args=parser.parse_args()
    rel=validar(json.loads(Path(args.consulta).read_text()))
    caption=Path(args.legenda).read_text().strip()
    if rel["canal"].lower() not in caption.lower(): raise ValueError("Canal não está na legenda")
    if not caption or len(caption)>2200: raise ValueError("Legenda ausente ou extensa")
    uid=os.environ.get("IG_USER_ID","").strip()
    token=os.environ.get("IG_ACCESS_TOKEN","").strip()
    if not uid.isdecimal() or not token: raise ValueError("Meta: credenciais não disponíveis")
    version=os.environ.get("META_GRAPH_VERSION","v26.0")
    if not re.fullmatch(r"v\d+\.\d+",version): raise ValueError("Versão Graph API inválida")
    host="graph.facebook.com" if token.startswith("EAA") else "graph.instagram.com"
    base=f"https://{host}/{version}"
    header={"Authorization":"Bearer "+token}
    for media_url in ([args.video_url] if args.video_url else [])+args.story_url+([args.capa_url] if args.capa_url else []):
        u=urlparse(media_url)
        if u.scheme!="https" or u.netloc!="github.com" or not u.path.startswith(
            "/"+os.environ["GITHUB_REPOSITORY"]+"/releases/download/"):
            raise ValueError("URL deve ser release temporário do próprio canal")
    if args.video_file:
        f=Path(args.video_file)
        if not f.is_file() or f.stat().st_size<100000: raise ValueError("MP4 ausente ou pequeno")
    def obj(resp):
        try: d=resp.json()
        except ValueError: raise RuntimeError("Meta não retornou JSON")
        if not resp.ok or "error" in d:
            raise RuntimeError("Meta: "+str(d.get("error",{}).get("message",resp.status_code))[:180])
        return d
    def post(path,params):
        return obj(requests.post(f"{base}/{path}",data=params,headers=header,timeout=90))
    def get(path,fields):
        return obj(requests.get(f"{base}/{path}",params={"fields":fields},headers=header,timeout=35))
    conta=get(uid,"id,username")
    if str(conta.get("id"))!=uid or conta.get("username","").lower()!=EXPECTED:
        raise ValueError("Conta de Instagram inesperada: publicação BLOQUEADA")
    estado=json.loads(STATE.read_text()) if STATE.exists() else {}
    edicao = os.environ.get("ALERTA_EDICAO", "")
    if edicao not in ("", "noite", "revisao"): raise ValueError("Edição inválida")
    chave = rel["data"] + ("-"+edicao if edicao else "")
    rec=estado.setdefault(chave,{})
    def salvar():
        STATE.parent.mkdir(parents=True,exist_ok=True)
        tmp=STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(estado,ensure_ascii=False,indent=2))
        tmp.replace(STATE)
    def criar(tipo, url=None, slot=None):
        pedido={"media_type":tipo}
        if tipo=="REELS": pedido.update(caption=caption,share_to_feed="true",is_ai_generated="true")
        if tipo=="REELS" and args.capa_url: pedido["cover_url"]=args.capa_url
        if url or args.video_url: pedido["video_url"]=url or args.video_url
        else: pedido["upload_type"]="resumable"
        container=str(localizacao_capital.criar(lambda c: post(uid+"/media",c),pedido)["id"])
        if not container.isdecimal(): raise ValueError("Container inválido")
        if not (url or args.video_url):
            rec[slot+"_container"]=container
            salvar()
            with Path(args.video_file).open("rb") as arquivo:
                up=requests.post(f"https://rupload.facebook.com/ig-api-upload/{version}/{container}",
                    headers={"Authorization":"OAuth "+token,"offset":"0",
                             "file_size":str(Path(args.video_file).stat().st_size)},
                    data=arquivo,timeout=(10,180))
            if obj(up).get("success") is not True:
                raise RuntimeError("Meta não confirmou upload resumível")
        return container
    publicar_midias(rec,salvar,get,post,criar,uid,story_urls=args.story_url)
    print("RECIBOS",json.dumps(rec,ensure_ascii=False))

if __name__=="__main__": main()
