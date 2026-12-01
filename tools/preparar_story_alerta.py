"""Prepara Stories leves sem cortar conteúdo; pequeno ajuste de duração ou divisão."""
import argparse
import math
import subprocess
from pathlib import Path

def duracao(path):
    return float(subprocess.check_output(["ffprobe","-v","error","-show_entries",
        "format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)],text=True).strip())

def plano(segundos):
    if not math.isfinite(segundos) or segundos<=0: raise ValueError("Duração inválida")
    # Até 5% de ajuste; acima disso, dividir em partes equilibradas.
    if segundos<=59.0*1.05:
        return [(0.0,segundos,max(1.0,segundos/59.0))]
    n=math.ceil(segundos/59.0)
    return [(i*segundos/n,segundos/n,1.0) for i in range(n)]

def preparar(origem,pasta):
    pasta=Path(pasta)
    for p in pasta.glob("STORY-*.mp4"): p.unlink()
    for i,(inicio,dur,ritmo) in enumerate(plano(duracao(origem)),1):
        saida=pasta/f"STORY-{i:02d}.mp4"
        subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y",
            "-ss",f"{inicio:.6f}","-i",str(origem),"-t",f"{dur/ritmo:.6f}",
            "-vf",f"setpts=PTS/{ritmo:.9f},scale=1080:1920,setsar=1",
            "-af",f"atempo={ritmo:.9f}","-c:v","libx264","-preset","fast",
            "-pix_fmt","yuv420p","-r","30","-b:v","4M","-maxrate","5M","-bufsize","10M",
            "-c:a","aac","-b:a","128k","-ar","48000","-movflags","+faststart",str(saida)],check=True)
        real=duracao(saida)
        if not 3<=real<60: raise ValueError(f"Story fora da duração preventiva: {real}")
        print(saida,real,saida.stat().st_size)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("origem")
    p.add_argument("pasta")
    a=p.parse_args()
    preparar(a.origem,a.pasta)
