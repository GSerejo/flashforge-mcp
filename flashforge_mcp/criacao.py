"""Peças montadas a partir de formas simples. Só aceita medidas: nenhum código é executado."""

import math
from typing import Annotated, Literal

import manifold3d
import numpy as np
import trimesh
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont
from manifold3d import CrossSection, Manifold
from pydantic import BaseModel, ConfigDict, Field

from .desenho import fonte_do_windows
from .perfis import ErroFatiamento

LIMITE_COPIAS = 1000
Medida = Annotated[float, Field(gt=0, le=1000)]
Posicao = Annotated[float, Field(ge=-1000, le=1000)]
Ponto = tuple[Posicao, Posicao]


class _Forma(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    operacao: Literal["somar", "subtrair", "intersectar"] = "somar"
    rotacao: tuple[float, float, float] = Field(
        (0, 0, 0), description="Graus em X, Y e Z, nessa ordem, em torno do centro da base"
    )
    posicao: tuple[Posicao, Posicao, Posicao] = Field(
        (0, 0, 0), description="Onde fica o centro da base, em mm, depois da rotação"
    )
    copias: int = Field(1, ge=1, le=500, description="Total de formas, contando a primeira")
    passo: tuple[Posicao, Posicao, Posicao] = Field(
        (0, 0, 0), description="Distância em mm entre uma cópia e a seguinte"
    )
    giro: float = Field(
        0, ge=-360, le=360, description="Graus em torno do eixo Z da origem entre as cópias"
    )


class Caixa(_Forma):
    tipo: Literal["caixa"]
    tamanho: tuple[Medida, Medida, Medida]
    raio_cantos: float = Field(0, ge=0, le=500, description="Arredonda os 4 cantos verticais")


class Cilindro(_Forma):
    """Cilindro em pé. Com diametro_topo vira cone; com lados=6, um prisma sextavado."""

    tipo: Literal["cilindro"]
    diametro: Medida
    altura: Medida
    diametro_topo: float | None = Field(None, ge=0, le=1000)
    lados: int | None = Field(None, ge=3, le=360)


class Esfera(_Forma):
    """Esfera apoiada na posição: o centro fica um raio acima dela."""

    tipo: Literal["esfera"]
    diametro: Medida


class Extrusao(_Forma):
    """Contorno desenhado em X e Y e levantado em Z. Os pontos valem como coordenadas."""

    tipo: Literal["extrusao"]
    pontos: list[Ponto] = Field(min_length=3, max_length=500)
    altura: Medida


class Revolucao(_Forma):
    """Perfil girado em torno de Z. Cada ponto é (raio, altura)."""

    tipo: Literal["revolucao"]
    pontos: list[tuple[Annotated[float, Field(ge=0, le=1000)], Posicao]] = Field(
        min_length=3, max_length=500
    )


class Texto(_Forma):
    """Texto em relevo, em uma linha, centralizado."""

    tipo: Literal["texto"]
    texto: str = Field(min_length=1, max_length=60)
    altura_letra: Medida = Field(description="Altura das letras maiúsculas, em mm")
    espessura: Medida


Forma = Annotated[
    Caixa | Cilindro | Esfera | Extrusao | Revolucao | Texto, Field(discriminator="tipo")
]


def _segmentos(diametro: float) -> int:
    """Lados suficientes para o desvio da curva ficar perto de 0,01 mm."""
    raio = diametro / 2
    if raio <= 0.02:
        return 16
    n = math.pi / math.acos(1 - 0.01 / raio)
    return min(max(4 * math.ceil(n / 4), 24), 256)


class _Contorno(BasePen):
    """Transforma as curvas da fonte em polígonos."""

    def __init__(self, letras):
        super().__init__(letras)
        self.contornos: list[list[tuple[float, float]]] = []

    def _moveTo(self, p):
        self.contornos.append([p])

    def _lineTo(self, p):
        self.contornos[-1].append(p)

    def _curveToOne(self, p1, p2, p3):
        p0 = self._getCurrentPoint()
        for t in np.linspace(0, 1, 9)[1:]:
            pesos = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t**2 * (1 - t), t**3)
            self.contornos[-1].append(
                tuple(sum(w * p[k] for w, p in zip(pesos, (p0, p1, p2, p3))) for k in (0, 1))
            )


def _letras(forma: Texto) -> CrossSection:
    arquivo = fonte_do_windows()
    if arquivo is None:
        raise ErroFatiamento("Não achei uma fonte do Windows para escrever o texto.")
    with TTFont(arquivo) as fonte:
        mapa, letras = fonte.getBestCmap(), fonte.getGlyphSet()
        faltam = sorted({c for c in forma.texto if ord(c) not in mapa})
        if faltam:
            raise ErroFatiamento("A fonte não tem estes caracteres: " + " ".join(faltam))
        contornos, x = [], 0.0
        for c in forma.texto:
            caneta = _Contorno(letras)
            letras[mapa[ord(c)]].draw(caneta)
            contornos += [[(px + x, py) for px, py in k] for k in caneta.contornos if len(k) > 2]
            x += letras[mapa[ord(c)]].width
        maiuscula = getattr(fonte["OS/2"], "sCapHeight", 0) or fonte["head"].unitsPerEm * 0.7
    if not contornos:
        raise ErroFatiamento("O texto está em branco.")
    escala = forma.altura_letra / maiuscula
    desenho = CrossSection.non_zero([np.array(k) * escala for k in contornos])
    x0, _, x1, _ = desenho.bounds()
    return desenho.translate((-(x0 + x1) / 2, -forma.altura_letra / 2))


def _solido(forma: _Forma) -> Manifold:
    if isinstance(forma, Caixa):
        x, y, z = forma.tamanho
        r = forma.raio_cantos
        if 2 * r > min(x, y):
            raise ErroFatiamento("O raio dos cantos passa da metade do lado menor.")
        if min(x, y) - 2 * r < 1e-6:
            r -= 1e-4
        if r <= 0:
            return Manifold.cube((x, y, z), True).translate((0, 0, z / 2))
        n = _segmentos(2 * r)
        canto = CrossSection.circle(r, n)
        dx, dy = x / 2 - r, y / 2 - r
        base = CrossSection.batch_hull(
            [canto.translate((i * dx, j * dy)) for i in (-1, 1) for j in (-1, 1)]
        )
        return Manifold.extrude(base, z)
    if isinstance(forma, Cilindro):
        topo = forma.diametro if forma.diametro_topo is None else forma.diametro_topo
        lados = forma.lados or _segmentos(max(forma.diametro, topo))
        return Manifold.cylinder(forma.altura, forma.diametro / 2, topo / 2, lados)
    if isinstance(forma, Esfera):
        raio = forma.diametro / 2
        return Manifold.sphere(raio, min(_segmentos(forma.diametro), 128)).translate((0, 0, raio))
    if isinstance(forma, Extrusao):
        return Manifold.extrude(CrossSection.non_zero(np.array(forma.pontos, float)), forma.altura)
    if isinstance(forma, Revolucao):
        perfil = CrossSection.non_zero(np.array(forma.pontos, float))
        return Manifold.revolve(perfil, _segmentos(2 * max(p[0] for p in forma.pontos)))
    return Manifold.extrude(_letras(forma), forma.espessura)


def _posicionar(forma: _Forma) -> Manifold:
    peca = _solido(forma).rotate(forma.rotacao).translate(forma.posicao)
    if forma.copias == 1:
        return peca
    if not any(forma.passo) and not forma.giro:
        raise ErroFatiamento("Para fazer cópias, informe o passo ou o giro.")
    return Manifold.batch_boolean(
        [
            peca.translate(tuple(i * p for p in forma.passo)).rotate((0, 0, i * forma.giro))
            for i in range(forma.copias)
        ],
        manifold3d.OpType.Add,
    )


def criar(formas: list[_Forma]) -> tuple[trimesh.Trimesh, list[str]]:
    """Aplica as formas na ordem da lista e devolve a peça encostada na mesa."""
    if formas[0].operacao != "somar":
        raise ErroFatiamento("A primeira forma precisa ser somada.")
    if sum(f.copias for f in formas) > LIMITE_COPIAS:
        raise ErroFatiamento(f"A peça passa de {LIMITE_COPIAS} formas, contando as cópias.")
    total = Manifold()
    avisos = []
    for i, forma in enumerate(formas, 1):
        try:
            nova = _posicionar(forma)
            if nova.is_empty():
                raise ErroFatiamento("as medidas não formam um sólido.")
            antes = total.volume()
            if forma.operacao == "somar":
                total = total + nova
            elif forma.operacao == "subtrair":
                total = total - nova
            else:
                total = total ^ nova
            depois = total.volume()
        except ErroFatiamento as erro:
            raise ErroFatiamento(f"Forma {i} ({forma.tipo}): {erro}") from erro
        except (manifold3d.ManifoldError, ValueError) as erro:
            raise ErroFatiamento(f"Forma {i} ({forma.tipo}): medidas inválidas.") from erro
        if total.is_empty():
            raise ErroFatiamento(f"A forma {i} ({forma.tipo}) apagou a peça inteira.")
        if abs(depois - antes) < 1e-6 * max(antes, 1):
            avisos.append(f"A forma {i} ({forma.tipo}) não mudou a peça. Confira a posição.")
    pecas = len(total.decompose())
    if pecas > 1:
        avisos.append(f"O resultado tem {pecas} partes soltas. Confira se era isso.")
    m = total.to_mesh64()
    malha = trimesh.Trimesh(m.vert_properties[:, :3], m.tri_verts.astype(np.int64), process=False)
    malha.apply_translation([0, 0, -malha.bounds[0][2]])
    return malha, avisos
