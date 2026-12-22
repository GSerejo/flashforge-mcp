"""Análise, reparo e orientação de modelos STL e OBJ. O arquivo original nunca é alterado."""

import re
from datetime import datetime
from pathlib import Path
from typing import Any

import manifold3d
import numpy as np
import trimesh

from .fatiador import arestas_abertas, validar_modelo
from .perfis import ErroFatiamento

MESA_MM = 220.0
LIMITE_FACES = 1_500_000
BALANCO = np.cos(np.radians(40))
DENSIDADE_PLA = 1.24


def carregar(caminho: str) -> tuple[Path, trimesh.Trimesh]:
    modelo = validar_modelo(caminho)
    try:
        malha = trimesh.load(modelo, force="mesh", skip_materials=True)
        if not len(malha.faces) or not np.isfinite(malha.vertices).all():
            raise ValueError
    except Exception as erro:
        raise ErroFatiamento("Não consegui ler o modelo. O arquivo pode estar corrompido.") from erro
    if len(malha.faces) > LIMITE_FACES:
        raise ErroFatiamento(
            f"O modelo tem {len(malha.faces)} faces. O limite aqui é {LIMITE_FACES}. "
            "Simplifique a malha antes."
        )
    return modelo, malha


def salvar(malha: trimesh.Trimesh, nome: str, sufixo: str) -> Path:
    destino = novo_arquivo(nome, sufixo, "stl")
    malha.export(destino)
    return destino


def novo_arquivo(nome: str, sufixo: str, extensao: str) -> Path:
    pasta = Path.home() / "Flashforge MCP"
    pasta.mkdir(exist_ok=True)
    limpo = re.sub(r"[^A-Za-z0-9_-]+", "_", nome).strip("_")[:40] or "modelo"
    momento = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    return pasta / f"{limpo}_{sufixo}_{momento}.{extensao}"


def faces_em_balanco(malha: trimesh.Trimesh) -> np.ndarray:
    """Faces viradas para baixo, a menos de 40° da horizontal, que não encostam na mesa."""
    altura = malha.triangles[:, :, 2].min(axis=1) - malha.bounds[0][2]
    return (malha.face_normals[:, 2] < -BALANCO) & (altura > 0.5)


def cabe(malha: trimesh.Trimesh) -> bool:
    return bool((malha.extents <= MESA_MM).all())


def _espessura(malha: trimesh.Trimesh) -> dict[str, Any] | None:
    """Mede a parede em pontos da superfície, com um raio para dentro. Exige malha fechada."""
    try:
        solido = manifold3d.Manifold(
            manifold3d.Mesh64(
                np.asarray(malha.vertices, np.float64), np.asarray(malha.faces, np.uint64)
            )
        )
    except manifold3d.ManifoldError:
        return None
    if solido.is_empty():
        return None
    pontos, faces = trimesh.sample.sample_surface(malha, 1500, seed=1)
    alcance = float(np.linalg.norm(malha.extents)) + 1
    medidas = []
    for ponto, normal in zip(pontos, malha.face_normals[faces], strict=True):
        toques = solido.ray_cast(tuple(ponto - normal * 1e-3), tuple(ponto - normal * alcance))
        if toques:
            medidas.append(min(np.linalg.norm(np.array(t.position) - ponto) for t in toques))
    if not medidas:
        return None
    medidas = np.array(medidas)
    return {
        "tipica_mm": round(float(np.median(medidas)), 2),
        "superficie_com_menos_de_0_8_mm_pct": round(float((medidas < 0.79).mean() * 100), 1),
    }


def medir(malha: trimesh.Trimesh) -> dict[str, Any]:
    balanco = faces_em_balanco(malha)
    base = malha.bounds[0][2]
    apoio = (malha.face_normals[:, 2] < -0.99) & (
        malha.triangles[:, :, 2].max(axis=1) < base + 0.1
    )
    return {
        "medidas_mm": [round(float(x), 2) for x in malha.extents],
        "cabe_na_mesa": cabe(malha),
        "balanco_cm2": round(float(malha.area_faces[balanco].sum()) / 100, 2),
        "apoio_na_mesa_cm2": round(float(malha.area_faces[apoio].sum()) / 100, 2),
    }


def analisar(malha: trimesh.Trimesh) -> dict[str, Any]:
    abertas = len(arestas_abertas(malha.faces))
    fechada = not abertas
    dados = medir(malha) | {
        "faces": len(malha.faces),
        "partes_separadas": int(malha.body_count),
        "malha_fechada": fechada,
        "arestas_abertas": abertas,
    }
    avisos = []
    espessura = None
    if fechada and malha.volume > 0:
        dados["volume_cm3"] = round(float(malha.volume) / 1000, 2)
        dados["peso_macico_em_pla_g"] = round(float(malha.volume) / 1000 * DENSIDADE_PLA, 1)
        espessura = _espessura(malha)
        dados["espessura"] = espessura
    else:
        avisos.append(
            "A malha tem furos, faces invertidas ou arestas ruins. Tente reparar_modelo."
        )
    if not dados["cabe_na_mesa"]:
        avisos.append("Não cabe na AD5X (220 × 220 × 220 mm) nesta posição e tamanho.")
    if max(dados["medidas_mm"]) < 2:
        avisos.append("Tem menos de 2 mm. Pode estar em metros ou polegadas.")
    if dados["balanco_cm2"] > 0.5:
        avisos.append("Há partes em balanço. Veja orientar_modelo ou use suportes.")
    if dados["apoio_na_mesa_cm2"] < 0.5:
        avisos.append("Pouca área encosta na mesa. A peça pode soltar; use aba ou reoriente.")
    if espessura and espessura["superficie_com_menos_de_0_8_mm_pct"] > 2:
        avisos.append("Há paredes com menos de 0,8 mm, finas para o bico 0.4.")
    return dados | {"avisos": avisos}


def _contornos(bordas: np.ndarray) -> list[list[int]]:
    """Liga as bordas em voltas fechadas. Trechos que não fecham são ignorados."""
    seguinte: dict[int, list[int]] = {}
    for a, b in bordas:
        seguinte.setdefault(int(a), []).append(int(b))
    voltas = []
    while seguinte:
        inicio = next(iter(seguinte))
        caminho, posicao = [inicio], {inicio: 0}
        while True:
            saidas = seguinte.get(caminho[-1])
            if not saidas:
                break
            proximo = saidas.pop()
            if not saidas:
                del seguinte[caminho[-1]]
            if proximo in posicao:
                corte = posicao[proximo]
                voltas.append(caminho[corte:])
                for v in caminho[corte + 1 :]:
                    del posicao[v]
                caminho = caminho[: corte + 1]
                if corte == 0:
                    break
            else:
                posicao[proximo] = len(caminho)
                caminho.append(proximo)
    return [v for v in voltas if len(v) >= 3]


def _normal(pontos: np.ndarray) -> np.ndarray:
    """Normal de Newell. O comprimento é o dobro da área."""
    centrados = pontos - pontos.mean(axis=0)
    return np.cross(centrados, np.roll(centrados, -1, axis=0)).sum(axis=0)


def _dentro(ponto: np.ndarray, poligono: np.ndarray) -> bool:
    a, b = poligono, np.roll(poligono, -1, axis=0)
    cruza = (a[:, 1] > ponto[1]) != (b[:, 1] > ponto[1])
    a, b = a[cruza], b[cruza]
    x = a[:, 0] + (ponto[1] - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1])
    return bool((x > ponto[0]).sum() % 2)


def _tampar(malha: trimesh.Trimesh) -> tuple[np.ndarray, int]:
    """Faces que fecham os buracos. Contornos no mesmo plano viram uma tampa com furos."""
    # A tampa percorre cada borda no sentido contrário ao da face vizinha.
    voltas = _contornos(arestas_abertas(malha.faces)[:, ::-1])
    pontos = [np.asarray(malha.vertices[v]) for v in voltas]
    normais = [_normal(p) for p in pontos]
    ordem = sorted(range(len(voltas)), key=lambda i: -np.linalg.norm(normais[i]))
    folga = max(1e-4 * float(np.linalg.norm(malha.extents)), 1e-5)
    novas, usadas = [], set()
    for i in ordem:
        if i in usadas:
            continue
        usadas.add(i)
        comprimento = np.linalg.norm(normais[i])
        n = normais[i] / comprimento if comprimento > 1e-12 else np.array([0, 0, 1.0])
        u = np.cross(n, [1.0, 0, 0] if abs(n[0]) < 0.9 else [0, 1.0, 0])
        u /= np.linalg.norm(u)
        base = np.stack([u, np.cross(n, u)], axis=1)
        origem = pontos[i].mean(axis=0)
        grupo = [i]
        plano = (np.abs((pontos[i] - origem) @ n) < folga).all()
        for j in ordem:
            if j in usadas or not plano or normais[j] @ n >= 0:
                continue
            no_plano = (np.abs((pontos[j] - origem) @ n) < folga).all()
            if no_plano and _dentro(pontos[j][0] @ base, pontos[i] @ base):
                grupo.append(j)
                usadas.add(j)
        indices = np.concatenate([voltas[j] for j in grupo])
        faces = manifold3d.triangulate([pontos[j] @ base for j in grupo])
        novas.append(indices[np.asarray(faces, int)])
    return (np.concatenate(novas) if novas else np.empty((0, 3), int)), len(novas)


def _limpar(malha: trimesh.Trimesh, tirar_copias: bool) -> None:
    """Tira pares de faces coladas costas com costas, o que nunca abre a malha.

    Tirar também as cópias no mesmo sentido pode abrir, então isso só serve antes de tampar.
    """
    f = malha.faces
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    if not len(f):
        raise ErroFatiamento("Não sobrou nenhuma face válida no modelo.")
    # Com o menor vértice na frente, o sentido da face aparece na ordem dos outros dois.
    giradas = np.take_along_axis(f, (f.argmin(axis=1)[:, None] + np.arange(3)) % 3, axis=1)
    sentido = np.where(giradas[:, 1] < giradas[:, 2], 1, -1)
    _, primeira, grupo = np.unique(
        np.sort(f, axis=1), axis=0, return_index=True, return_inverse=True
    )
    saldo = np.bincount(grupo.ravel(), sentido, minlength=len(primeira))
    unicas = giradas[primeira]
    virar = np.sign(saldo) != sentido[primeira]
    unicas[virar] = unicas[virar][:, ::-1]
    vezes = np.abs(saldo).astype(int)
    vezes = np.minimum(vezes, 1) if tirar_copias else vezes
    if not vezes.any():
        raise ErroFatiamento("O modelo não tem volume: as faces se anulam.")
    malha.faces = np.repeat(unicas, vezes, axis=0)
    malha.remove_unreferenced_vertices()


def _desvirar(malha: trimesh.Trimesh) -> None:
    """Vira as partes do avesso, menos as que ficam dentro de outra: essas são cavidades."""
    grupos = trimesh.graph.connected_components(
        malha.face_adjacency, nodes=np.arange(len(malha.faces))
    )
    tri = malha.triangles
    partes, sobras = [], []
    # Virar só um pedaço de uma superfície abriria a malha, então os pedaços ficam juntos.
    for g in grupos:
        if len(arestas_abertas(malha.faces[g])):
            sobras.append(g)
        else:
            partes.append(g)
    if sobras:
        partes.append(np.concatenate(sobras))
    dados = []
    for g in partes:
        t = tri[g]
        volume = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum()
        dados.append((g, volume, t.min(axis=(0, 1)), t.max(axis=(0, 1))))
    faces = malha.faces.copy()
    for g, volume, menor, maior in dados:
        interna = any((menor > o[2]).all() and (maior < o[3]).all() for o in dados)
        if volume < 0 and not interna:
            faces[g] = faces[g][:, ::-1]
    malha.faces = faces


def reparar(malha: trimesh.Trimesh) -> tuple[trimesh.Trimesh, dict[str, Any]]:
    antes = medir(malha) | {
        "faces": len(malha.faces),
        "arestas_abertas": len(arestas_abertas(malha.faces)),
    }
    nova = malha.copy()
    nova.merge_vertices()
    _limpar(nova, tirar_copias=False)
    tampados = 0
    if len(arestas_abertas(nova.faces)):
        _limpar(nova, tirar_copias=True)
        trimesh.repair.fix_winding(nova)
        tampas, tampados = _tampar(nova)
    if tampados:
        nova = trimesh.Trimesh(
            nova.vertices, np.concatenate([nova.faces, tampas]), process=False
        )
        _limpar(nova, tirar_copias=False)
    _desvirar(nova)
    fechada = not len(arestas_abertas(nova.faces))
    return nova, {
        "malha_fechada": fechada,
        "buracos_tampados": tampados,
        "antes": antes,
        "depois": medir(nova)
        | {"faces": len(nova.faces), "arestas_abertas": len(arestas_abertas(nova.faces))},
        "avisos": (
            ["Tampas são superfícies retas. Confira a imagem: um buraco pode ter sido proposital."]
            if tampados
            else []
        )
        + (
            []
            if fechada
            else ["Ainda restam erros na malha. O reparo do Flash Studio ou do Blender pode ajudar."]
        ),
    }


def _apoiar(malha: trimesh.Trimesh) -> trimesh.Trimesh:
    """Centraliza em X e Y e encosta na mesa."""
    centro = malha.bounds.mean(axis=0)
    malha.apply_translation([-centro[0], -centro[1], -malha.bounds[0][2]])
    return malha


def _custo(area: np.ndarray, normais: np.ndarray, tri: np.ndarray, baixo: np.ndarray) -> float:
    """Quanto menor, melhor: menos balanço, mais apoio e menos altura."""
    lado = normais @ baixo
    alturas = -(tri @ baixo)
    minimo, maximo = alturas.min(), alturas.max()
    perto = alturas.max(axis=1) < minimo + 0.1
    balanco = area[(lado > BALANCO) & (alturas.min(axis=1) > minimo + 0.5)].sum()
    apoio = area[(lado > 0.99) & perto].sum()
    altura = maximo - minimo
    # Peças altas com pouca base tombam ou soltam.
    instavel = max(0.0, altura / max(np.sqrt(apoio), 0.5) - 3) * area.sum() * 0.02
    return float(balanco - 0.3 * apoio + altura * np.sqrt(area.sum()) * 0.05 + instavel)


def orientar(
    malha: trimesh.Trimesh, rotacao: tuple[float, float, float] | None, escala_pct: float
) -> tuple[trimesh.Trimesh, dict[str, Any]]:
    antes = medir(malha)
    nova = malha.copy()
    nova.apply_scale(escala_pct / 100)
    if rotacao is not None:
        nova.apply_transform(trimesh.transformations.euler_matrix(*np.radians(rotacao), "sxyz"))
        escolha = "rotação pedida"
    else:
        # Uma peça só se apoia nas faces do seu casco convexo.
        casco = nova.convex_hull
        grupos: dict[tuple, float] = {}
        for n, a in zip(np.round(casco.face_normals, 2), casco.area_faces, strict=True):
            grupos[tuple(n + 0.0)] = grupos.get(tuple(n + 0.0), 0) + a
        maiores = sorted(grupos, key=grupos.get, reverse=True)[:24]
        atual = np.array([0, 0, -1.0])
        candidatos = [atual] + [np.array(n) / np.linalg.norm(n) for n in maiores]
        tri, normais, area = nova.triangles, nova.face_normals, nova.area_faces
        custos = [_custo(area, normais, tri, c) for c in candidatos]
        for i, c in enumerate(candidatos):
            girada = nova.vertices @ trimesh.geometry.align_vectors(c, atual)[:3, :3].T
            if (np.ptp(girada, axis=0) > MESA_MM).any():
                custos[i] += 1e12
        melhor = int(np.argmin(custos))
        # Só vira a peça quando há ganho de verdade.
        if custos[0] - custos[melhor] < 0.01 * float(area.sum()):
            melhor = 0
        nova.apply_transform(trimesh.geometry.align_vectors(candidatos[melhor], atual))
        escolha = "posição original mantida" if melhor == 0 else "nova face apoiada na mesa"
    _apoiar(nova)
    return nova, {"escolha": escolha, "antes": antes, "depois": medir(nova)}
