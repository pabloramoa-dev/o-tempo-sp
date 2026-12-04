"""Plantão SP: preserva o estúdio em dupla, personagens e vozes do canal."""
import json
from pathlib import Path
from tools.alerta_14h import validar
from tools.alerta_14h_roteiro import batidas, texto_para_arquivo

def main():
    rel=validar(json.loads(Path("output/alertas/consulta.json").read_text()))
    out=Path("output/alertas/ALERTA.mp4")
    out.parent.mkdir(parents=True,exist_ok=True)
    legenda=texto_para_arquivo(rel,out.parent/"LEGENDA.txt")
    import hyperframes.gerar_dupla as dupla
    beats=batidas(rel)
    # Preservar orientações como cena própria; acrescentar CTA separado.
    if not beats:
        raise ValueError('Roteiro de alerta vazio')
    if beats[-1]['tipo'] != 'cta':
        fala = "Compartilhe com quem mora na região. Tem fotos ou vídeos? Envie pelo direct com sua cidade e bairro, sem se colocar em risco."
        beats.append(dict(tipo='cta', quem='bira' if beats[-1].get('quem')=='bia' else 'bia',
                          fala=fala, legenda=fala,
                          dados={'chamada':'COMPARTILHE','sub':rel['canal']}))
    assert beats[-1]['tipo'] == 'cta', 'Alerta sem CTA final'
    fecho = beats[-1]
    fecho["fala"] += " Digite aqui o nome da sua cidade que eu te falo a previsão atualizada."
    fecho["legenda"] = fecho["fala"]
    beats[-1]['dados']['chamada'] = 'COMENTE SUA CIDADE'
    for b in beats:
        b["plantao_alerta"] = True
    falantes=[b.get('quem') or ('bira' if i % 2 == 0 else 'bia') for i,b in enumerate(beats)]
    nome=rel["eventos"][0]["local"]
    temps=rel["temperaturas_reais"].get(nome)
    cidades=[{"nome":nome,"min":temps["min"],"max":temps["max"],
              "chuva_mm":temps["chuva_mm"]}] if temps else [{"nome":nome,"min":None,"max":None,"chuva_mm":None}]
    dupla.roteiro_dupla=lambda _: (beats,falantes,cidades,"bira","bia")
    dupla.C.TITULOS["eventos_fim_de_semana"]="PLANTÃO TEMPO SEVERO"
    brief={"when":"hoje","date":rel["data"],"is_fixture":False,
           "especial_eventos":True,"especial_alerta":True,"caption":legenda,
           "wettest":{"rain_pct":None,"rain_mm":None}}
    dupla.render_brief_dupla(brief,out)
    if out.stat().st_size<100000:
        raise RuntimeError("MP4 de alerta pequeno demais")
    print("ALERTA SP:",out, out.stat().st_size)

if __name__=="__main__": main()
