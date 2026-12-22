"""Os testes marcados com `real` usam o Flash Studio instalado; sem ele, são pulados."""

import asyncio
from pathlib import Path

import pytest
import trimesh
from pydantic import ValidationError

from flashforge_mcp import fatiador, perfis
from flashforge_mcp.fatiador import Ajustes
from flashforge_mcp.perfis import ErroFatiamento

try:
    perfis.pasta_do_flash_studio()
    TEM = True
except ErroFatiamento:
    TEM = False
real = pytest.mark.skipif(not TEM, reason="Flash Studio não instalado")


def caixa(pasta, *medidas, nome="peça de teste.stl"):
    destino = pasta / nome
    trimesh.creation.box(medidas).export(destino)
    return str(destino)


def rodar(modelo, salvar=False, **ajustes):
    return asyncio.run(fatiador.fatiar(modelo, Ajustes(**ajustes), salvar))


@pytest.mark.parametrize("texto,total", [("15m 55s", 955), ("1d 2h 3m 4s", 93784), ("", 0)])
def test_segundos(texto, total):
    assert fatiador.segundos(texto) == total


@pytest.mark.parametrize("ruim", [
    "relativo.stl", r"\\servidor\pasta\a.stl", "//servidor/a.stl",
    r"C:\nao-existe.stl", r"C:\Windows\win.ini", r"C:\a.3mf", r"C:\a.step"])
def test_recusa_caminhos(ruim):
    with pytest.raises(ErroFatiamento):
        fatiador.validar_modelo(ruim)


@pytest.mark.parametrize("ruim", [
    {"paredes": 0}, {"preenchimento_pct": 101}, {"bico": "1.0"}, {"gcode": "M104 S400"}])
def test_recusa_ajustes(ruim):
    with pytest.raises(ValidationError):
        Ajustes(**ruim)


def test_avisa_malha_furada(tmp_path):
    malha = trimesh.creation.box((20, 20, 20))
    malha.update_faces(list(range(2, 12)))
    malha.export(tmp_path / "f.stl")
    assert "furos" in fatiador.analisar_malha(tmp_path / "f.stl", False, False)[1][0]


def test_avisa_balanco(tmp_path):
    topo = trimesh.creation.box((60, 60, 5))
    topo.apply_translation((0, 0, 30))
    trimesh.util.concatenate([trimesh.creation.box((10, 10, 55)), topo]).export(tmp_path / "t.stl")
    def avisos(suportes):
        return " ".join(fatiador.analisar_malha(tmp_path / "t.stl", False, suportes)[1])
    assert "virados para baixo" in avisos(False)
    assert "virados para baixo" not in avisos(True)


@real
@pytest.mark.parametrize("bico", perfis.BICOS)
def test_perfis_padrao_existem(bico):
    _, processo, filamento, _ = fatiador.montar(Ajustes(bico=bico))
    assert "AD5X" in processo["name"] and "PLA Basic" in filamento["name"]
    assert "inherits" not in processo


@real
@pytest.mark.parametrize("temperatura", [100, 400])
def test_temperatura_fora_da_faixa(temperatura):
    with pytest.raises(ErroFatiamento, match="faixa"):
        fatiador.montar(Ajustes(temperatura_bico_c=temperatura))


@real
@pytest.mark.parametrize("bico,filamento,avisa", [
    ("0.4", "Flashforge PLA-CF", True), ("0.6", "Flashforge PLA-CF", False),
    ("0.4", "Flashforge PLA Basic", False)])
def test_aviso_de_abrasivo(bico, filamento, avisa):
    maquina, _, material, _ = fatiador.montar(Ajustes(bico=bico, filamento=filamento))
    assert bool(fatiador.aviso_de_bico(maquina, material)) is avisa


@real
def test_filamento_desconhecido():
    with pytest.raises(ErroFatiamento, match="Opções"):
        fatiador.montar(Ajustes(filamento="Queijo"))


@real
def test_fatia_e_aplica_ajustes(tmp_path):
    r = rodar(caixa(tmp_path, 20, 20, 20), suportes=True, aba=True, preenchimento_pct=40,
              paredes=4, temperatura_bico_c=220, filamento="Flashforge PLA Basic")
    c = r["configuracao"]
    assert r["camadas"] == 100 and r["tempo_s"] > 60 and r["filamento_g"] > 1
    assert (c["suportes"], c["aba"], c["preenchimento"], c["paredes"], c["bico_c"]) == (
        True, "outer_only", "40%", "4", "220")
    assert r["avisos"] == [] and r["arquivo_gcode"] is None


@real
def test_fatia_obj(tmp_path):
    r = rodar(caixa(tmp_path, 20, 20, 20, nome="c.obj"))
    assert r["camadas"] == 100 and r["medidas_modelo_mm"] == [20, 20, 20]


@real
def test_modelo_grande_demais(tmp_path):
    with pytest.raises(ErroFatiamento, match="não cabe"):
        rodar(caixa(tmp_path, 300, 50, 20))


@real
def test_salva_sem_sobrescrever(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    modelo = caixa(tmp_path, 10, 10, 5)
    a, b = (Path(rodar(modelo, salvar=True)["arquivo_gcode"]) for _ in range(2))
    assert a != b and a.parent == tmp_path / "Flashforge MCP" and a.stat().st_size > 1000
