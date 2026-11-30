"""Roteiro do plantão com fonte e janela verificadas; jamais afirma ocorrência certa."""
from datetime import datetime
from pathlib import Path
from tools.alerta_14h import validar, TZ

ROTULOS = {"tornado":"risco de tornado","alagamento":"risco de alagamento","inundacao":"risco de inundação","enxurrada":"risco de enxurrada","deslizamento":"risco de deslizamento","granizo":"possibilidade de granizo", "temporal":"risco de temporal",
           "chuva":"chuva intensa", "vento":"ventos fortes", "ciclone":"risco associado a ciclone"}

def montar(rel):
    validar(rel)
    e=rel["eventos"][0]
    inicio,fim=datetime.fromisoformat(e["inicio"]),datetime.fromisoformat(e["fim"])
    data_alvo=inicio.astimezone(TZ).date()
    quando="hoje" if data_alvo.isoformat()==rel["data"] else "amanhã" if (
        data_alvo-rel_date(rel)).days==1 else data_alvo.strftime("%d/%m")
    local=e["local"]
    tipo=ROTULOS[e["tipo"]]
    oficiais=rel.get("avisos_oficiais_correspondentes") or []
    if rel["modo"]=="aviso_oficial_defesa_civil":
        aviso=next((a for a in oficiais if a["id"]==e.get("aviso_id")),None)
        if not aviso or not aviso.get("cidades"): raise ValueError("Aviso Defesa Civil sem localidades")
        nivel={"Moderate":"moderado","Severe":"severo","Extreme":"extremo","Minor":"menor"}.get(aviso.get("severidade"),"")
        abertura=f"Atenção, {rel['local']}! A Defesa Civil emitiu aviso {nivel} de {aviso['evento'].lower()}, válido até {fim:%Hh%M} do dia {fim.day} do {fim.month}."
        cidades=aviso["cidades"]
        detalhe="Áreas sob aviso: "+", ".join(cidades[:6])+(f", entre outros {len(cidades)-6} municípios." if len(cidades)>6 else ".")
        if aviso.get("descricao"): detalhe+=" "+aviso["descricao"][:450].rsplit(" ",1)[0]+ "." if len(aviso["descricao"])>450 else " "+aviso["descricao"]
        atrib="Fonte: Defesa Civil, plataforma oficial IDAP."
    elif rel["modo"]=="aviso_oficial_inmet":
        aviso=next((a for a in oficiais if a["id"]==e.get("aviso_id")),None)
        if aviso is None: raise ValueError("Aviso oficial não corresponde ao relatório")
        nivel={"Moderate":"amarelo", "Severe":"laranja", "Extreme":"vermelho"}.get(
            aviso.get("severidade"),"meteorológico")
        abertura=(f"Atenção, {rel['local']}! O INMET mantém alerta {nivel} de "
                  f"{aviso['evento'].lower()} válido até {fim:%Hh%M} do dia {fim.day} do {fim.month}.")
        detalhe=(("O aviso oficial menciona um ciclone. Consulte a trajetória e as orientações do órgão emissor. "
                  "A intensidade dos efeitos varia conforme a região.") if e["tipo"]=="ciclone" else
                 ("O aviso indica risco potencial de chuva forte, rajadas de vento e, "
                  "dependendo da área, possibilidade de granizo. "
                  "Isso não significa que a tempestade ocorrerá em todas as cidades."))
        cidades = aviso.get("cidades") or []
        if not cidades:
            raise ValueError("Aviso sem localidades confirmadas")
        exemplos = ", ".join(cidades[:4])
        detalhe = f"Áreas sob aviso: {exemplos}" + (f", entre outros {len(cidades)-4} municípios." if len(cidades)>4 else ".") + " " + detalhe
        atrib="Fonte: aviso oficial do INMET."
    else:
        abertura=(f"Atenção, {rel['local']}! Dois modelos indicam {tipo} "
                  f"{quando}, com início previsto por volta das {inicio:%Hh}. "
                  f"Destaque para {local}.")
        unidade=e["unidade"]
        if e["tipo"]=="vento":
            detalhe=f"Os dois modelos apontam rajadas de pelo menos {e['valor']:g} quilômetros por hora."
        elif e["tipo"]=="chuva":
            detalhe=f"Os dois modelos apontam acumulado de pelo menos {e['valor']:g} {unidade}."
        else:
            detalhe="ICON e GFS concordam com essa possibilidade, mas ela não é certeza de ocorrência."
        atrib="Fontes: ICON e GFS via Open-Meteo."
    oficial=""
    if oficiais and not rel["modo"].startswith("aviso_oficial_"):
        a=oficiais[0]
        oficial=f" O INMET também possui aviso de {a['evento'].lower()} para " + ", ".join(a.get("cidades", [])[:4]) + ". "
    orientacao=("É uma previsão de risco, não certeza. Evite ficar debaixo de árvores "
                "durante rajadas e acompanhe os canais da Defesa Civil.")
    if rel["modo"]=="aviso_oficial_defesa_civil":
        orientacao=aviso.get("instrucoes") or "Acompanhe a Defesa Civil local. Em emergência, ligue 199 ou 193."
        if len(orientacao)>350: orientacao="Acompanhe as instruções completas da Defesa Civil no aviso oficial. Em emergência, ligue 199 ou 193."
    encerrar=f"Compartilhe com quem mora em {rel['local']}."
    textos=[abertura,detalhe+oficial,orientacao,encerrar]
    import os
    edicao = " — ATUALIZAÇÃO DA NOITE" if os.environ.get("ALERTA_EDICAO") == "noite" else ""
    cabecalho=f"PLANTÃO DO TEMPO{edicao} — {rel['local'].upper()} | {rel['data']}"
    legenda=(cabecalho+"\n\n"+"\n\n".join(textos)+
             "\n\n"+atrib+" Consulta: "+rel["emitido_em"]+
             "\nINMET: https://avisos.inmet.gov.br/ "
             "\nDefesa Civil: 199 | Bombeiros: 193 "
             "\n"+rel["canal"]+" #AlertaDoTempo #Tempestade")
    if oficiais:
        a = aviso if rel["modo"].startswith("aviso_oficial_") else oficiais[0]
        lista = ", ".join(a.get("cidades") or [])
        url = a.get("url") or "https://avisos.inmet.gov.br/"
        bloco = "\n\nMunicípios sob aviso: " + lista + "\nLista oficial: " + url
        if len(legenda + bloco) > 2200:
            bloco = "\n\nConsulte a lista completa de municípios no aviso oficial: " + url
        legenda += bloco
    return textos, legenda

def rel_date(rel):
    from datetime import date
    return date.fromisoformat(rel["data"])

def batidas(rel):
    textos, _=montar(rel)
    return [
      {"tipo":"alerta","fala":textos[0],"legenda":textos[0],
       "dados":{"titulo":"ALERTA DO TEMPO",
                "detalhe":ROTULOS[rel["eventos"][0]["tipo"]].upper()}},
      {"tipo":"alerta","fala":textos[1],"legenda":textos[1],
       "dados":{"titulo":"PREVISÃO DE RISCO","detalhe":rel["eventos"][0]["local"]}},
      {"tipo":"frase","fala":textos[2],"legenda":textos[2],"dados":{}},
      {"tipo":"cta","fala":textos[3],"legenda":textos[3],
       "dados":{"chamada":"COMPARTILHE","sub":rel["canal"]}},
    ]

def texto_para_arquivo(rel, path):
    _, legenda=montar(rel)
    p=Path(path)
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(legenda,encoding="utf-8")
    return legenda
