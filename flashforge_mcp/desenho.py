"""Imagem de um modelo 3D em quatro vistas, sem depender de placa de vídeo."""

import io
import os
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFont

LADO = 480
FUNDO = (244, 246, 248)
COR = np.array([64, 150, 140.0])
COR_BALANCO = np.array([240, 140, 40.0])
# (título, giro em torno de Z, inclinação da câmera), em graus
VISTAS = [
    ("Frente e direita", 35, 25),
    ("Trás e esquerda", 215, 25),
    ("De cima", 0, 90),
    ("De baixo (laranja: balanço)", 35, -35),
]


def fonte_do_windows() -> Path | None:
    pasta = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    nomes = ("arialbd.ttf", "segoeuib.ttf", "arial.ttf")
    return next((pasta / n for n in nomes if (pasta / n).is_file()), None)


def _eixos(giro: float, inclinacao: float) -> np.ndarray:
    """Linhas: direita, cima e direção do modelo para a câmera."""
    g, i = np.radians((giro, inclinacao))
    direita = np.array([np.cos(g), np.sin(g), 0])
    camera = np.array([np.sin(g) * np.cos(i), -np.cos(g) * np.cos(i), np.sin(i)])
    return np.array([direita, np.cross(camera, direita), camera])


def _vista(malha: trimesh.Trimesh, balanco: np.ndarray, giro: float, inclinacao: float):
    eixos = _eixos(giro, inclinacao)
    centro = malha.bounds.mean(axis=0)
    escala = LADO * 0.84 / max(float(np.linalg.norm(malha.extents)), 1e-9)
    tri = (malha.triangles - centro) @ eixos.T * escala
    tri[:, :, 0] += LADO / 2
    tri[:, :, 1] = LADO / 2 - tri[:, :, 1]
    normais = malha.face_normals @ eixos.T
    visiveis = np.flatnonzero(normais[:, 2] > 1e-6)

    fundo = np.full(LADO * LADO, -np.inf)
    dono = np.full(LADO * LADO, -1)
    canto = np.floor(tri[:, :, :2].min(axis=1)).astype(int)
    tamanho = (np.ceil(tri[:, :, :2].max(axis=1)).astype(int) - canto + 1).max(axis=1)
    classe = np.ceil(np.log2(np.maximum(tamanho, 1))).astype(int)
    # Triângulos de tamanho parecido são pintados juntos, o que evita um laço por triângulo.
    for c in np.unique(classe[visiveis]):
        k = 2 ** int(c)
        grade = np.stack(np.meshgrid(np.arange(k), np.arange(k)), axis=-1).reshape(-1, 2)
        grupo = visiveis[classe[visiveis] == c]
        passo = max(1, 1_000_000 // (k * k))
        for inicio in range(0, len(grupo), passo):
            ids = grupo[inicio : inicio + passo]
            t = tri[ids]
            p = canto[ids][:, None] + grade[None]
            a, b, d = t[:, None, 0], t[:, None, 1], t[:, None, 2]
            det = (b[..., 0] - a[..., 0]) * (d[..., 1] - a[..., 1]) - (
                b[..., 1] - a[..., 1]
            ) * (d[..., 0] - a[..., 0])
            det = np.where(np.abs(det) < 1e-12, np.nan, det)
            x, y = p[..., 0] + 0.5 - a[..., 0], p[..., 1] + 0.5 - a[..., 1]
            u = (x * (d[..., 1] - a[..., 1]) - y * (d[..., 0] - a[..., 0])) / det
            v = (y * (b[..., 0] - a[..., 0]) - x * (b[..., 1] - a[..., 1])) / det
            dentro = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
            dentro &= ((p >= 0) & (p < LADO)).all(axis=-1)
            linha, coluna = np.nonzero(dentro)
            z = (a[..., 2] + u * (b[..., 2] - a[..., 2]) + v * (d[..., 2] - a[..., 2]))[
                linha, coluna
            ]
            pixel = p[linha, coluna, 1] * LADO + p[linha, coluna, 0]
            ordem = np.lexsort((z, pixel))
            ultimo = np.r_[pixel[ordem][1:] != pixel[ordem][:-1], True][: len(ordem)]
            ordem = ordem[ultimo]
            melhor = z[ordem] > fundo[pixel[ordem]]
            ordem = ordem[melhor]
            fundo[pixel[ordem]] = z[ordem]
            dono[pixel[ordem]] = ids[linha[ordem]]

    imagem = np.tile(np.array(FUNDO, float), (LADO * LADO, 1))
    pintado = dono >= 0
    luz = 0.35 + 0.65 * np.clip(normais @ (np.array([-0.35, 0.5, 0.8]) / 1.006), 0, 1)
    cores = np.where(balanco[:, None], COR_BALANCO, COR) * luz[:, None] + 25
    imagem[pintado] = cores[dono[pintado]]
    # Contorno onde a profundidade ou a direção da face muda de repente.
    prof = np.where(pintado, fundo, -1e6).reshape(LADO, LADO)
    face = np.where(pintado[:, None], normais[dono], 0).reshape(LADO, LADO, 3)
    borda = np.zeros((LADO, LADO), bool)
    for eixo in (0, 1):
        salto = np.abs(np.diff(prof, axis=eixo)) > 6
        quina = (np.abs(np.diff(face, axis=eixo)) ** 2).sum(axis=2) > 0.35
        borda[(slice(1, None), slice(None)) if eixo == 0 else (slice(None), slice(1, None))] |= (
            salto | quina
        )
    imagem = imagem.reshape(LADO, LADO, 3)
    imagem[borda] *= 0.45
    return Image.fromarray(imagem.clip(0, 255).astype(np.uint8))


def desenhar(malha: trimesh.Trimesh, balanco: np.ndarray) -> bytes:
    """PNG com quatro vistas e as medidas. `balanco` marca as faces pintadas de laranja."""
    rodape = 40
    quadro = Image.new("RGB", (LADO * 2, LADO * 2 + rodape), FUNDO)
    lapis = ImageDraw.Draw(quadro)
    arquivo = fonte_do_windows()
    # A fonte embutida no Pillow não tem acentos.
    fonte = ImageFont.truetype(str(arquivo), 17) if arquivo else ImageFont.load_default(18)
    for i, (titulo, giro, inclinacao) in enumerate(VISTAS):
        x, y = (i % 2) * LADO, (i // 2) * LADO
        quadro.paste(_vista(malha, balanco, giro, inclinacao), (x, y))
        lapis.text((x + 12, y + 10), titulo, fill=(50, 60, 70), font=fonte)
        lapis.rectangle((x, y, x + LADO, y + LADO), outline=(205, 210, 215))
    x, y, z = malha.extents
    lapis.text(
        (12, LADO * 2 + 10),
        f"X {x:.1f} mm  ·  Y {y:.1f} mm  ·  Z {z:.1f} mm",
        fill=(50, 60, 70),
        font=fonte,
    )
    saida = io.BytesIO()
    quadro.save(saida, "PNG", optimize=True)
    return saida.getvalue()
