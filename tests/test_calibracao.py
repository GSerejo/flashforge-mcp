"""Calibração: faixas, mudanças no G-code, valores guardados e testes reais no Flash Studio."""

import asyncio
import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from test_fatiamento import caixa, real

from flashforge_mcp import calibracao as cal
from flashforge_mcp import fatiador, servidor
from flashforge_mcp.perfis import ErroFatiamento

PLA = "Flashforge PLA Basic"
PERFIL = {
    "nozzle_temperature_range_low": ["190"], "nozzle_temperature_range_high": ["230"],
    "filament_max_volumetric_speed": ["21"], "filament_flow_ratio": ["0.98"],
}


@pytest.fixture(autouse=True)
def casa(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    return tmp_path


def test_faixa_de_temperatura_comeca_quente():
    assert cal.faixa("temperatura", PERFIL, None, None, None) == list(range(230, 185, -5))
    assert cal.faixa("temperatura", PERFIL, 200, 210, 5) == [210, 205, 200]


@pytest.mark.parametrize("tipo,a,b,p", [
    ("temperatura", 190, 260, 10), ("temperatura", 190, 230, 0), ("temperatura", 190, 230, 1),
    ("fluxo", 0.5, 1, 0.1), ("retracao", 0, 5, 1), ("folga", 0.2, 0.2, 0.1),
    ("avanco_pressao", 0, float("nan"), 0.01), ("fluxo", 0.9, 1, 0.001)])
def test_recusa_faixas(tipo, a, b, p):
    with pytest.raises(ErroFatiamento):
        cal.faixa(tipo, PERFIL, a, b, p)


def gcode(meio, camadas=11, altura=1.0):
    linhas = ["M109 S215", "SET_PRESSURE_ADVANCE ADVANCE=0.03; perfil"]
    for i in range(1, camadas + 1):
        linhas += [";LAYER_CHANGE", f";Z:{i * altura}", *meio(i)]
    return "\n".join([*linhas, "; filament end gcode", "G1 E-3 F3600", "M104 S0"])


def test_temperatura_muda_no_andar_certo_e_desliga_no_fim():
    texto = gcode(lambda i: ["M104 S210"] if i == 2 else [])
    novo = cal.aplicar_por_andar(texto, "temperatura", [230, 220], 5).split("\n")
    assert [x for x in novo if x.startswith("M1")] == ["M109 S215", "M104 S230", "M104 S220", "M104 S0"]
    assert novo[novo.index("M104 S220") - 1] == ";Z:7.0"


def test_retracao_devolve_o_que_recolheu():
    # O filamento é recolhido no fim de uma camada e só volta na seguinte.
    texto = gcode(lambda i: ["G1 E.8 F1800", "G1 X1 Y1 E.1", "G1 E-.8 F1800"])
    novo = cal.aplicar_por_andar(texto, "retracao", [0.4, 1.2], 5)
    movimentos = [float(x.split()[1][1:]) for x in novo.split("\n") if x.startswith("G1 E")]
    assert movimentos[-1] == -3  # O final da máquina fica intacto.
    assert {-0.4, -1.2} <= set(movimentos)
    for antes, depois in zip(movimentos[1:-2:2], movimentos[2:-1:2], strict=True):
        assert antes == -depois


def test_vazao_respeita_o_limite_de_velocidade():
    texto = gcode(lambda i: ["G1 X0 Y0 F30000", "G1 F3000", "G1 X50 Y0 E1", "G1 X0 Y0 E.001"])
    novo = cal.aplicar_por_andar(texto, "vazao", [10, 20], 5)
    velocidades = {float(x.split("F")[1]) for x in novo.split("\n") if " E" in x and "F" in x}
    assert max(velocidades - {3600}) == cal.VELOCIDADE_MAXIMA * 60


def test_fluxo_muda_so_a_placa_certa():
    def meio(_):
        return [x for n in (0, 1) for x in (
            f"EXCLUDE_OBJECT_START NAME=modelo_{n}.stl_id_{n}_copy_0", "G1 X1 Y1 E1", "G1 E-.8",
            f"EXCLUDE_OBJECT_END NAME=modelo_{n}.stl_id_{n}_copy_0")]
    novo = cal.aplicar_por_placa(gcode(meio, 3), [0.9, 1.0])
    assert cal.material_por_placa(novo, 2) == pytest.approx([1.8, 2.0])
    assert novo.count("G1 E-.8") == 6 and novo.count("G1 X1 Y1 E1\n") == 4


def test_valores_invalidos():
    for ruim in ({"fluxo": 2}, {"temperatura_c": 400}, {"retracao_mm": -1}, {"gcode": "M104"}):
        with pytest.raises(ValidationError):
            cal.Valores(**ruim)


@real
def test_guarda_usa_e_remove(casa):
    modelo = caixa(casa, 15, 15, 5)
    valores = dict(temperatura_c=205, vazao_max_mm3_s=12, avanco_pressao=0.045, fluxo=0.95,
                   retracao_mm=0.6, folga_mm=0.2)
    assert cal.guardar(PLA, "0.4", cal.Valores(**valores), [])["antes"] == {}
    ver = cal.ver(PLA, "0.4")
    assert ver["calibrado"] == valores and ver["proximo_teste"] is None

    def fatiar(**k):
        return asyncio.run(fatiador.fatiar(modelo, fatiador.Ajustes(**k)))

    com = fatiar()
    texto = Path(com["arquivo_gcode"]).read_text(encoding="utf-8")
    assert com["configuracao"]["calibracao_usada"] == {
        k: v for k, v in valores.items() if k != "folga_mm"}
    assert "M109 S205" in texto and "ADVANCE=0.045" in texto and "G1 E-.6 " in texto
    sem = fatiar(usar_calibracao=False)
    assert sem["configuracao"]["calibracao_usada"] == {} and sem["filamento_g"] > com["filamento_g"]
    manual = fatiar(temperatura_bico_c=200)["configuracao"]
    assert manual["bico_c"] == "200" and "temperatura_c" not in manual["calibracao_usada"]
    assert fatiar(filamento="Flashforge PLA Silk")["configuracao"]["calibracao_usada"] == {}
    cal.guardar(PLA, "0.4", cal.Valores(), ["fluxo"])
    assert "fluxo" not in cal.guardada(cal.ver(PLA, "0.4")["filamento"], "0.4")


@real
def test_guardar_recusa_temperatura_fora_do_filamento_e_arquivo_estragado(casa):
    with pytest.raises(ErroFatiamento, match="fora da faixa"):
        cal.guardar(PLA, "0.4", cal.Valores(temperatura_c=280), [])
    with pytest.raises(ErroFatiamento, match="ao menos um"):
        cal.guardar(PLA, "0.4", cal.Valores(), [])
    arquivo = casa / "Flashforge MCP" / "calibracoes.json"
    arquivo.parent.mkdir(exist_ok=True)
    arquivo.write_text("{estragado", encoding="utf-8")
    with pytest.raises(ErroFatiamento, match="Não consegui ler"):
        cal.guardar(PLA, "0.4", cal.Valores(fluxo=1), [])
    assert arquivo.read_text(encoding="utf-8") == "{estragado"


@real
@pytest.mark.parametrize("tipo", cal.ORDEM)
def test_gera_pelo_servidor(tipo):
    saida = asyncio.run(servidor.mcp.call_tool("gerar_calibracao", {"teste": tipo}))
    dados = json.loads(saida[0].text)
    assert Path(dados["arquivo_gcode"]).is_file() and len(dados["valores"]) >= 5
    assert dados["o_que_observar"] and saida[1].type == "image"


@real
def test_nao_salva_quando_a_conferencia_falha(casa, monkeypatch):
    monkeypatch.setattr(cal, "aplicar_por_andar", lambda texto, *_: texto)
    with pytest.raises(ErroFatiamento, match="não foi salvo"):
        asyncio.run(cal.gerar("retracao", "0.4", None, None, None, None))
    assert not list(casa.rglob("*.gcode"))
