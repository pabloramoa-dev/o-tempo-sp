"""Roteiro do plantão com fonte e janela verificadas; jamais afirma ocorrência certa."""
from datetime import datetime
from pathlib import Path
from tools.alerta_14h import validar, TZ

ROTULOS = {"calor":"onda de calor", "tornado":"risco de tornado","alagamento":"risco de alagamento","inundacao":"risco de inundação","enxurrada":"risco de enxurrada","deslizamento":"risco de deslizamento","granizo":"possibilidade de granizo", "temporal":"risco de temporal",
           "chuva":"chuva intensa", "vento":"ventos fortes", "ciclone":"risco associado a ciclone"}

def area_oficial(nomes):
    nomes=list(dict.fromkeys(nomes))
    return ", ".join(nomes) if len(nomes)<=10 else f"{len(nomes)} municípios"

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
        abertura=f"Atenção, {rel['local']}! A Defesa Civil emitiu aviso {nivel} de {aviso['evento'].lower()}, válido até dia {fim.day} do {fim.month}."
        cidades=aviso["cidades"]
        detalhe="Áreas sob aviso: "+area_oficial(cidades)+"."
        atrib="Fonte: Defesa Civil, plataforma oficial IDAP."
    elif rel["modo"]=="aviso_oficial_inmet":
        aviso=next((a for a in oficiais if a["id"]==e.get("aviso_id")),None)
        if aviso is None: raise ValueError("Aviso oficial não corresponde ao relatório")
        nivel={"Moderate":"amarelo", "Severe":"laranja", "Extreme":"vermelho"}.get(
            aviso.get("severidade"),"meteorológico")
        abertura=(f"Atenção, {rel['local']}! O INMET mantém alerta {nivel} de "
                  f"{aviso['evento'].lower()} válido até dia {fim.day} do {fim.month}.")
        detalhe=(("O aviso oficial menciona um ciclone. Consulte a trajetória e as orientações do órgão emissor. "
                  "A intensidade dos efeitos varia conforme a região.") if e["tipo"]=="ciclone" else
                 ("O aviso indica risco potencial de chuva forte, rajadas de vento e, "
                  "dependendo da área, possibilidade de granizo. "
                  "Isso não significa que a tempestade ocorrerá em todas as cidades."))
        cidades = aviso.get("cidades") or []
        if not cidades:
            raise ValueError("Aviso sem localidades confirmadas")
        detalhe = "Áreas sob aviso: " + area_oficial(cidades) + "."
        atrib="Fonte: aviso oficial do INMET."
    else:
        abertura=(f"Atenção, {rel['local']}! A previsão indica {tipo} "
                  f"{quando}, com início previsto por volta das {inicio:%Hh}. "
                  f"Destaque para {local}.")
        unidade=e["unidade"]
        if e["tipo"]=="vento":
            detalhe=f"Podem ocorrer rajadas de pelo menos {e['valor']:g} quilômetros por hora."
        elif e["tipo"]=="chuva":
            detalhe=f"Pode chover pelo menos {e['valor']:g} {unidade.replace('mm em 1h','milímetros em uma hora').replace('mm em 3h','milímetros em três horas').replace('mm em 24h','milímetros em vinte e quatro horas')}."
        else:
            detalhe="É uma possibilidade, não uma certeza."
        from fontes_reserva import rotulo_modelos
        atrib=rotulo_modelos("Fontes: ICON e GFS via Open-Meteo", "; reserva: MET Norway")+"."
    oficial=""
    if oficiais and not rel["modo"].startswith("aviso_oficial_"):
        a=oficiais[0]
        oficial=f" O INMET também possui aviso de {a['evento'].lower()} para " + area_oficial(a.get("cidades", [])) + ". "
    orientacao=("É previsão, não certeza. Evite ficar debaixo de árvores durante a chuva forte.")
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
        lista = area_oficial(a.get("cidades") or [])
        url = a.get("url") or "https://avisos.inmet.gov.br/"
        bloco = "\n\nMunicípios sob aviso: " + lista + "\nLista oficial: " + url
        if len(legenda + bloco) > 2200:
            bloco = "\n\nConsulte a lista completa de municípios no aviso oficial: " + url
        legenda += bloco
    return textos, legenda

def rel_date(rel):
    from datetime import date
    return date.fromisoformat(rel["data"])

def painel_oficial(rel):
    from padrao_alertas import montar as padrao
    validar(rel)
    avisos=rel.get("avisos_oficiais_correspondentes") or []
    if avisos and len(avisos)==1 and avisos[0].get("abrangencia") == "regional_estadual":
        a = avisos[0]
        fim = datetime.fromisoformat(a["fim"]).astimezone(TZ)
        validade = f"Até dia {fim.day} do {fim.month}"
        regioes = ", ".join(a["cidades"])
        falas = [
            ("bia", "A Defesa Civil de São Paulo mantém aviso de chuva persistente em todo o estado. O solo encharcado aumenta o risco de alagamentos e deslizamentos.", "CHUVAS PERSISTENTES", "Todo o estado de São Paulo"),
            ("bira", f"Atenção especial às regiões de {regioes}.", "REGIÕES PRIORITÁRIAS", regioes),
            ("bia", f"{validade}. Não atravesse áreas alagadas e afaste-se de encostas instáveis. Emergência: Defesa Civil um nove nove e Bombeiros um nove três. Compartilhe.", "ORIENTAÇÕES", "DEFESA CIVIL 199 · BOMBEIROS 193"),
        ]
        beats = [dict(tipo="alerta", quem=q, fala=f, legenda=f, dados=dict(titulo=t, detalhe=d, grau_alerta="OFICIAL", fonte_painel="Defesa Civil de SP", validade_painel=validade, estado_aviso="VIGENTE", tema="chuva", extras_painel=[])) for q,f,t,d in falas]
        legenda = f"PLANTÃO — SÃO PAULO | {rel['data']}\n\n" + "\n\n".join(f for _,f,_,_ in falas) + "\n\nFonte oficial: " + a["url"] + "\n" + rel["canal"]
        return beats, legenda, "Abrangência estadual; regiões prioritárias: " + regioes
    return horarios_por_cidade(avisos,padrao(avisos,rel["local"],rel["canal"],datetime.fromisoformat(rel["emitido_em"]),TZ))

def horarios_por_cidade(avisos, pronto):
    """Avisos com términos diferentes: o vídeo não pode dizer um horário só para todas as cidades."""
    import re
    from collections import defaultdict
    beats, legenda, lista = pronto
    if "\nValidade: de " in legenda: return pronto   # alerta completo: cada aviso já traz o seu horário
    ordem={"Extreme":3,"Severe":2,"Moderate":1}
    maior=max((ordem.get(a.get("severidade"),0) for a in avisos),default=0)
    fins=defaultdict(set)
    for a in avisos:
        if ordem.get(a.get("severidade"),0)==maior:
            fins[datetime.fromisoformat(a["fim"]).astimezone(TZ).replace(second=0,microsecond=0)].update(a.get("cidades") or [])
    if len(fins)<2: return pronto
    # Cidade em mais de um aviso: vale o término mais tarde.
    vistas,por_fim=set(),{}
    for f in sorted(fins,reverse=True):
        por_fim[f]=sorted(fins[f]-vistas); vistas|=fins[f]
    por_fim={f:c for f,c in por_fim.items() if c}
    if len(por_fim)<2: return pronto
    hora=lambda f:f"{f.day}/{f.month} às {f.hour}h"+(f"{f.minute:02d}" if f.minute else "")
    for b in beats:
        for campo in ("fala","legenda"):
            if isinstance(b.get(campo),str):
                b[campo]=re.sub(r"Válido[^.]*? até [^.]*\.","O horário de término muda conforme a cidade e está na descrição.",b[campo],count=1)
        if (b.get("dados") or {}).get("validade_painel"):
            b["dados"]["validade_painel"]="Término conforme a cidade: veja a descrição"
    linhas="\n".join(f"Até {hora(f)}: "+", ".join(por_fim[f]) for f in sorted(por_fim))
    nova=legenda.replace("\nDefesa Civil 199","\n\nTérmino por cidade:\n"+linhas+"\n\nDefesa Civil 199",1)
    if len(nova)>2200 or nova==legenda: return pronto
    return beats, nova, lista

def batidas(rel):
    from fala_final import encerrar   # todo vídeo termina com a mesma fala
    return encerrar(_batidas(rel), manter_texto=True)


def _batidas(rel):
    if rel.get('modo','').startswith('aviso_oficial_') and rel.get('avisos_oficiais_correspondentes'):
        return painel_oficial(rel)[0]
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
    if rel.get('modo','').startswith('aviso_oficial_') and rel.get('avisos_oficiais_correspondentes'):
        _, legenda, lista=painel_oficial(rel)
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        Path(path).with_name('LISTA_COMPLETA.txt').write_text(lista,encoding='utf-8')
    else:
        _, legenda=montar(rel)
    p=Path(path)
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(legenda,encoding="utf-8")
    return legenda
