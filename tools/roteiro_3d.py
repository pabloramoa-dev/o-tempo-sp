"""Exporta as falas do alerta para o vídeo 3D da rede (previsao-modelo, ação alerta-3d).

As falas e a legenda são as mesmas do vídeo normal; aqui só se escreve o JSON
que o motor lê. Sem aviso oficial, o vídeo e a capa dizem "RISCO PREVISTO" e
nunca uma cor de alerta.
"""
import json
from datetime import datetime
from pathlib import Path

from tools.alerta_14h import TZ, validar
from tools.alerta_14h_roteiro import ROTULOS, batidas, texto_para_arquivo

OUT = Path("output/alertas")


def montar(rel, legenda):
    e, oficial = rel["eventos"][0], rel["modo"].startswith("aviso_oficial_")
    beats = [dict(b, dados=dict(b.get("dados") or {})) for b in batidas(rel)]
    r = {"oficial": oficial, "legenda": legenda, "validade": min(x["fim"] for x in rel["eventos"]) if oficial else e["fim"]}
    if not oficial:
        ini, fim = (datetime.fromisoformat(e[k]).astimezone(TZ) for k in ("inicio", "fim"))
        janela = f"De {ini:%d/%m} {ini.hour}h até {fim:%d/%m} {fim.hour}h"
        numero = f"{e['valor']:g} {e['unidade']}" if e["tipo"] in ("chuva", "vento") else e["local"]
        titulo = ROTULOS[e["tipo"]].upper()
        beats[0]["dados"] = {"titulo": titulo, "detalhe": e["local"], "janela": janela}
        beats[1]["dados"] = {"titulo": titulo, "detalhe": numero, "janela": janela}
        from fontes_reserva import rotulo_modelos
        r.update(titulo=titulo, fonte=rotulo_modelos())
    if beats[-1].get("tipo") != "cta" and CTA:
        beats.append({"tipo": "cta", "quem": "bira" if beats[-1].get("quem") == "bia" else "bia", "fala": CTA, "dados": {"chamada": "COMENTE SUA CIDADE"}})
    r["beats"] = beats
    return r


CTA = "Digite o nome da sua cidade aqui embaixo que eu te envio a previsão atualizada."   # mesma despedida do vídeo normal deste canal


def main():
    rel = validar(json.loads((OUT / "consulta.json").read_text(encoding="utf-8")))
    legenda = texto_para_arquivo(rel, OUT / "LEGENDA.txt")
    r = montar(rel, legenda)
    (OUT / "roteiro_3d.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    # cidades e texto oficial só quando o vídeo é sobre o aviso oficial
    avisos = rel.get("avisos_oficiais_correspondentes") or [] if r["oficial"] else []
    (OUT / "consulta_3d.json").write_text(json.dumps({"avisos_oficiais": avisos}, ensure_ascii=False), encoding="utf-8")
    print("roteiro 3D:", len(r["beats"]), "falas | oficial:", r["oficial"])


if __name__ == "__main__":
    main()
