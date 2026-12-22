"""Modelos 3D: análise, reparo, orientação, criação e imagem."""

import asyncio
import io
import json
import math

import numpy as np
import pytest
import trimesh
from PIL import Image
from pydantic import TypeAdapter, ValidationError

from flashforge_mcp import criacao, desenho, modelos, servidor
from flashforge_mcp.perfis import ErroFatiamento

FORMAS = TypeAdapter(list[criacao.Forma])


def criar(*formas):
    return criacao.criar(FORMAS.validate_python(list(formas)))


def sem_faces(malha, tirar):
    malha = malha.copy()
    malha.update_faces(~tirar)
    return malha


def test_analisa_cubo():
    dados = modelos.analisar(trimesh.creation.box((20, 20, 20)))
    assert dados["malha_fechada"] and dados["cabe_na_mesa"] and not dados["avisos"]
    assert dados["volume_cm3"] == 8 and dados["apoio_na_mesa_cm2"] == 4
    assert dados["espessura"]["tipica_mm"] == pytest.approx(20, abs=0.01)


@pytest.mark.parametrize("medidas,trecho", [
    ((60, 60, 0.4), "finas"), ((300, 20, 20), "Não cabe"), ((1, 1, 1), "polegadas")])
def test_avisos(medidas, trecho):
    avisos = modelos.analisar(trimesh.creation.box(medidas))["avisos"]
    assert any(trecho in a for a in avisos)


def test_repara_cubo_sem_tampa():
    cubo = trimesh.creation.box((20, 20, 20))
    nova, dados = modelos.reparar(sem_faces(cubo, cubo.face_normals[:, 2] > 0.9))
    assert dados["malha_fechada"] and dados["buracos_tampados"] == 1
    assert nova.volume == pytest.approx(8000)


def test_reparo_nao_fecha_o_furo_do_tubo():
    tubo = trimesh.creation.annulus(5, 10, 20)
    nova, dados = modelos.reparar(sem_faces(tubo, tubo.face_normals[:, 2] > 0.9))
    assert dados["malha_fechada"] and dados["buracos_tampados"] == 1
    assert nova.volume == pytest.approx(tubo.volume, rel=1e-6)


def test_repara_varios_buracos_em_superficie_curva():
    bola = trimesh.creation.icosphere(subdivisions=4, radius=20)
    tirar = np.zeros(len(bola.faces), bool)
    tirar[[5, 900, 2500, 4000]] = True
    nova, dados = modelos.reparar(sem_faces(bola, tirar))
    assert dados["malha_fechada"] and dados["buracos_tampados"] == 4
    assert nova.volume == pytest.approx(bola.volume, rel=1e-3)


def test_repara_faces_do_avesso_e_repetidas():
    cubo = trimesh.creation.box((20, 20, 20))
    faces = cubo.faces.copy()
    faces[3] = faces[3][::-1]
    ruim = trimesh.Trimesh(cubo.vertices, np.vstack([faces, faces[:2]]), process=False)
    nova, dados = modelos.reparar(ruim)
    assert dados["malha_fechada"] and nova.volume == pytest.approx(8000)


def test_reparo_preserva_cavidade_e_desvira_parte_solta():
    fora, dentro = trimesh.creation.box((20, 20, 20)), trimesh.creation.box((10, 10, 10))
    dentro.invert()
    solta = trimesh.creation.box((5, 5, 5)).apply_translation((40, 0, 0))
    solta.invert()
    nova, _ = modelos.reparar(trimesh.util.concatenate([fora, dentro, solta]))
    assert nova.volume == pytest.approx(8000 - 1000 + 125)


def test_pecas_encostadas_numa_aresta_sao_validas():
    a = trimesh.creation.box((10, 10, 10))
    b = trimesh.creation.box((10, 10, 10)).apply_translation((10, 10, 0))
    junta = trimesh.util.concatenate([a, b])
    junta.merge_vertices()
    assert modelos.analisar(junta)["malha_fechada"]
    nova, dados = modelos.reparar(junta)
    assert dados["buracos_tampados"] == 0 and nova.volume == pytest.approx(2000)


def test_reparo_nunca_abre_malha_fechada():
    # Duas cópias iguais no mesmo lugar: cada face aparece repetida, mas nada está aberto.
    cubo = trimesh.creation.box((20, 20, 20))
    dobrado = trimesh.Trimesh(cubo.vertices, np.vstack([cubo.faces] * 2), process=False)
    _, dados = modelos.reparar(dobrado)
    assert dados["malha_fechada"] and dados["depois"]["arestas_abertas"] == 0


def test_reparo_remove_aba_solta():
    cubo = trimesh.creation.box((20, 20, 20))
    pontos = np.vstack([cubo.vertices, [[30, 30, 30]]])
    aresta = cubo.faces[0][:2]
    ruim = trimesh.Trimesh(pontos, np.vstack([cubo.faces, [*aresta, 8]]), process=False)
    nova, dados = modelos.reparar(ruim)
    assert dados["malha_fechada"] and nova.volume == pytest.approx(8000)
    assert nova.extents == pytest.approx([20, 20, 20])


def test_orienta_t_de_cabeca_para_baixo():
    peca, _ = criar(
        {"tipo": "caixa", "tamanho": (10, 10, 30)},
        {"tipo": "caixa", "tamanho": (60, 60, 5), "posicao": (0, 0, 29)},
    )
    assert modelos.medir(peca)["balanco_cm2"] == 35
    nova, dados = modelos.orientar(peca, None, 100)
    assert dados["depois"]["balanco_cm2"] == 0 and dados["depois"]["apoio_na_mesa_cm2"] == 36
    assert nova.bounds[0][2] == pytest.approx(0) and nova.volume == pytest.approx(peca.volume)


def test_orientacao_mantem_o_que_ja_esta_bom():
    _, dados = modelos.orientar(trimesh.creation.box((50, 50, 10)), None, 100)
    assert "mantida" in dados["escolha"]


def test_rotacao_e_escala_pedidas():
    nova, _ = modelos.orientar(trimesh.creation.box((1, 2, 3)), (90, 0, 0), 2540)
    assert nova.extents == pytest.approx([25.4, 76.2, 50.8])


def test_cria_caixa_com_furos():
    malha, avisos = criar(
        {"tipo": "caixa", "tamanho": (60, 40, 5), "raio_cantos": 4},
        {"tipo": "cilindro", "diametro": 4, "altura": 10, "posicao": (-20, 0, -1),
         "operacao": "subtrair", "copias": 3, "passo": (20, 0, 0)},
    )
    esperado = (60 * 40 - (4 - math.pi) * 16 - 3 * math.pi * 4) * 5
    assert malha.is_watertight and not avisos
    assert malha.volume == pytest.approx(esperado, rel=2e-3)
    assert malha.extents == pytest.approx([60, 40, 5], abs=1e-3)


@pytest.mark.parametrize("forma,volume", [
    ({"tipo": "esfera", "diametro": 20}, 4 / 3 * math.pi * 1000),
    ({"tipo": "cilindro", "diametro": 20, "altura": 30, "diametro_topo": 0}, math.pi * 1000),
    ({"tipo": "extrusao", "pontos": [(0, 0), (0, 10), (10, 0)], "altura": 4}, 200),
    ({"tipo": "revolucao", "pontos": [(5, 0), (10, 0), (10, 8), (5, 8)]}, math.pi * 600),
])
def test_volume_das_formas(forma, volume):
    malha, _ = criar(forma)
    assert malha.is_watertight and malha.volume == pytest.approx(volume, rel=5e-3)


def test_texto_com_acento_mantem_o_miolo_das_letras():
    malha, _ = criar({"tipo": "texto", "texto": "Ação O", "altura_letra": 10, "espessura": 2})
    assert malha.is_watertight and malha.extents[2] == pytest.approx(2)
    o, _ = criar({"tipo": "texto", "texto": "O", "altura_letra": 10, "espessura": 2})
    assert o.euler_number == 0  # um furo só


def test_copias_em_circulo():
    malha, avisos = criar({"tipo": "cilindro", "diametro": 4, "altura": 5, "posicao": (20, 0, 0),
                           "copias": 6, "giro": 60})
    assert malha.body_count == 6 and "6 partes" in avisos[0]


def test_avisa_forma_sem_efeito():
    _, avisos = criar(
        {"tipo": "caixa", "tamanho": (10, 10, 10)},
        {"tipo": "esfera", "diametro": 5, "posicao": (50, 0, 0), "operacao": "subtrair"})
    assert "não mudou" in avisos[0]


@pytest.mark.parametrize("formas", [
    [{"tipo": "caixa", "tamanho": (1, 1, 1), "operacao": "subtrair"}],
    [{"tipo": "caixa", "tamanho": (10, 10, 1), "raio_cantos": 6}],
    [{"tipo": "extrusao", "pontos": [(0, 0), (1, 1), (2, 2)], "altura": 1}],
    [{"tipo": "caixa", "tamanho": (9, 9, 9)},
     {"tipo": "caixa", "tamanho": (20, 20, 20), "posicao": (0, 0, -1), "operacao": "subtrair"}],
    [{"tipo": "esfera", "diametro": 1, "copias": 3}],
    [{"tipo": "esfera", "diametro": 1, "copias": 500, "passo": (2, 0, 0)}] * 3,
])
def test_recusa_pecas_impossiveis(formas):
    with pytest.raises(ErroFatiamento):
        criar(*formas)


@pytest.mark.parametrize("forma", [
    {"tipo": "caixa", "tamanho": (0, 1, 1)}, {"tipo": "esfera", "diametro": float("nan")},
    {"tipo": "python", "codigo": "1"}, {"tipo": "esfera", "diametro": 1, "extra": 1}])
def test_recusa_formas_invalidas(forma):
    with pytest.raises(ValidationError):
        criar(forma)


def test_imagem_mostra_peca_e_balanco():
    malha, _ = criar(
        {"tipo": "caixa", "tamanho": (10, 10, 30)},
        {"tipo": "caixa", "tamanho": (60, 60, 5), "posicao": (0, 0, 29)})
    imagem = Image.open(io.BytesIO(desenho.desenhar(malha, modelos.faces_em_balanco(malha))))
    cor = np.asarray(imagem).astype(int)
    laranja = cor[:, :, 0] - cor[:, :, 2] > 60
    lado = desenho.LADO
    assert laranja[lado : 2 * lado, lado:].sum() > 5000
    assert laranja[:lado].sum() == 0


def test_ferramentas_salvam_sem_mexer_no_original(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    original = tmp_path / "peça.stl"
    trimesh.creation.box((20, 30, 40)).export(original)
    antes = original.read_bytes()

    async def usar():
        saidas = {}
        for nome in ("reparar_modelo", "orientar_modelo", "renderizar_modelo"):
            saidas[nome] = await servidor.mcp.call_tool(nome, {"modelo": str(original)})
        saidas["criar_peca"] = await servidor.mcp.call_tool("criar_peca", {
            "nome": "../../fora", "formas": [{"tipo": "caixa", "tamanho": [20, 20, 20]}]})
        return saidas

    for saida in asyncio.run(usar()).values():
        dados = json.loads(saida[0].text)
        arquivo = dados.get("arquivo_stl") or dados["arquivo_png"]
        assert str(tmp_path / "Flashforge MCP") in arquivo and saida[1].type == "image"
    assert original.read_bytes() == antes
    assert len(list((tmp_path / "Flashforge MCP").iterdir())) == 4
