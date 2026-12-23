"""Fatiamento pela linha de comando do Flash Studio, sem abrir a interface."""

import asyncio
import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
import trimesh
from pydantic import BaseModel, ConfigDict, Field

from . import perfis
from .perfis import ErroFatiamento, primeiro

# STEP fica de fora porque a linha de comando do Flash Studio não lê esse formato. 3MF, porque
# esses projetos trazem configurações próprias, que podem até incluir scripts.
FORMATOS = {".stl", ".obj"}
ABRASIVOS = re.compile(r"-CF|-GF|Luminous|Sparkle", re.IGNORECASE)
LIMITE_ARQUIVO = 300 * 1024 * 1024
TEMPO_MAXIMO_S = 300
MESA = "Textured PEI Plate"
_vaga = asyncio.Semaphore(2)


class Ajustes(BaseModel):
    """Escolhas do fatiamento. O que ficar de fora segue o perfil da Flashforge."""

    model_config = ConfigDict(extra="forbid")

    bico: Literal["0.25", "0.4", "0.6", "0.8"] = "0.4"
    qualidade: str | None = Field(None, description="Nome vindo de listar_perfis")
    filamento: str | None = Field(None, description="Nome vindo de listar_perfis")
    suportes: bool | None = None
    aba: bool | None = Field(None, description="Aba de 5 mm em volta da base, para aderência")
    preenchimento_pct: int | None = Field(None, ge=0, le=100)
    paredes: int | None = Field(None, ge=1, le=20)
    temperatura_bico_c: int | None = Field(None, description="Dentro da faixa do filamento")
    orientar: bool = Field(False, description="Deixa o Flash Studio escolher a orientação")
    usar_calibracao: bool = Field(
        True, description="Usa os valores guardados por salvar_calibracao para este filamento"
    )


def validar_modelo(caminho: str) -> Path:
    if caminho.startswith(("\\\\", "//")):
        raise ErroFatiamento("Use um arquivo deste computador, não um caminho de rede.")
    modelo = Path(caminho)
    if not modelo.is_absolute():
        raise ErroFatiamento("Informe o caminho completo do modelo.")
    if modelo.suffix.lower() not in FORMATOS:
        raise ErroFatiamento("Formato não aceito. Use STL ou OBJ. Um STEP ou 3MF pode ser exportado como STL no "
            "Flash Studio.")
    if not modelo.is_file():
        raise ErroFatiamento(f"Arquivo não encontrado: {modelo}")
    if modelo.stat().st_size > LIMITE_ARQUIVO:
        raise ErroFatiamento("O modelo passa de 300 MB.")
    return modelo


def conferir_temperatura(filamento: dict, temperatura: float) -> None:
    minimo = int(primeiro(filamento["nozzle_temperature_range_low"]))
    maximo = int(primeiro(filamento["nozzle_temperature_range_high"]))
    if not minimo <= temperatura <= maximo:
        raise ErroFatiamento(
            f"{temperatura} °C está fora da faixa deste filamento: {minimo} a {maximo} °C."
        )


def aplicar_calibracao(filamento: dict, valores: dict[str, Any]) -> dict[str, str]:
    """Troca os valores do perfil pelos calibrados e devolve o que o G-code precisa confirmar."""
    novos: dict[str, str] = {}
    if (t := valores.get("temperatura_c")) is not None:
        conferir_temperatura(filamento, t)
        novos["nozzle_temperature"] = novos["nozzle_temperature_initial_layer"] = str(t)
    if (v := valores.get("vazao_max_mm3_s")) is not None:
        novos["filament_max_volumetric_speed"] = str(v)
    if (v := valores.get("avanco_pressao")) is not None:
        novos["enable_pressure_advance"] = "1"
        novos["pressure_advance"] = str(v)
    if (v := valores.get("fluxo")) is not None:
        novos["filament_flow_ratio"] = str(v)
    if (v := valores.get("retracao_mm")) is not None:
        novos["filament_retraction_length"] = str(v)
    filamento.update({k: [v] for k, v in novos.items()})
    return novos


def montar(ajustes: Ajustes) -> tuple[dict, dict, dict, dict[str, str]]:
    """Devolve máquina, processo e filamento, mais os valores que o G-code precisa confirmar."""
    maquina = dict(perfis.maquina(ajustes.bico))
    altura = {"0.25": "0.12", "0.4": "0.20", "0.6": "0.30", "0.8": "0.40"}[ajustes.bico]
    processo = dict(
        perfis.escolher("process", ajustes.bico, ajustes.qualidade, f"{altura}mm Standard")
    )
    filamento = dict(
        perfis.escolher("filament", ajustes.bico, ajustes.filamento, "Flashforge PLA Basic")
    )

    if ajustes.suportes is not None:
        processo["enable_support"] = str(int(ajustes.suportes))
    if ajustes.aba is not None:
        processo["brim_type"] = "outer_only" if ajustes.aba else "no_brim"
        processo["brim_width"] = "5" if ajustes.aba else "0"
    if ajustes.preenchimento_pct is not None:
        processo["sparse_infill_density"] = f"{ajustes.preenchimento_pct}%"
    if ajustes.paredes is not None:
        processo["wall_loops"] = str(ajustes.paredes)
    calibrados = {}
    if ajustes.usar_calibracao:
        # Importado aqui porque calibracao também usa este módulo.
        from .calibracao import guardada

        calibrados = aplicar_calibracao(filamento, guardada(filamento["name"], ajustes.bico))
    if (temperatura := ajustes.temperatura_bico_c) is not None:
        conferir_temperatura(filamento, temperatura)
        filamento["nozzle_temperature"] = [str(temperatura)]
        filamento["nozzle_temperature_initial_layer"] = [str(temperatura)]

    processo["curr_bed_type"] = MESA
    processo["post_process"] = []
    for perfil, tipo in ((maquina, "machine"), (processo, "process"), (filamento, "filament")):
        perfil.pop("inherits", None)
        perfil.update(type=tipo, **{"from": "system", "instantiation": "true"})

    conferir = calibrados | {
        k: str(primeiro(processo[k]))
        for k in (
            "layer_height", "outer_wall_speed", "enable_support", "brim_type",
            "sparse_infill_density", "wall_loops",
        )
        if k in processo
    }
    for k in ("nozzle_temperature", "nozzle_temperature_initial_layer", "textured_plate_temp"):
        if k in filamento:
            conferir[k] = str(primeiro(filamento[k]))
    return maquina, processo, filamento, conferir


def ler_gcode(texto: str) -> dict[str, str]:
    """Pares 'chave = valor' e 'chave: valor' dos comentários do G-code."""
    return {
        m[1].strip(): m[2].strip()
        for m in re.finditer(r"^; ([^=:\n]+?)\s*[=:] ?(.*)$", texto, re.MULTILINE)
    }


def segundos(tempo: str) -> int:
    pesos = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    return sum(int(n) * pesos[u] for n, u in re.findall(r"(\d+)([dhms])", tempo))


def _igual(a: str, b: str) -> bool:
    try:
        return float(a.rstrip("%")) == float(b.rstrip("%"))
    except ValueError:
        return a == b


def arestas_abertas(faces: np.ndarray) -> np.ndarray:
    """Arestas sem par no sentido contrário. Uma malha fechada não tem nenhuma.

    Peças que se encostam podem dividir a mesma aresta entre quatro faces, e isso é válido.
    """
    a, b = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2).astype(np.int64).T
    a, b = a[a != b], b[a != b]
    if not len(a):
        return np.empty((0, 2), np.int64)
    total = int(max(a.max(), b.max())) + 1
    chaves, inverso = np.unique(
        np.minimum(a, b) * total + np.maximum(a, b), return_inverse=True
    )
    saldo = np.bincount(inverso, np.where(a < b, 1, -1)).astype(int)
    pares = np.stack([chaves // total, chaves % total], axis=1)
    pares[saldo < 0] = pares[saldo < 0][:, ::-1]
    return np.repeat(pares, np.abs(saldo), axis=0)


def analisar_malha(modelo: Path, orientar: bool, suportes: bool) -> tuple[list[float], list[str]]:
    """Medidas do modelo e avisos sobre a malha."""
    try:
        malha = trimesh.load(modelo, force="mesh")
        if not len(malha.faces):
            raise ValueError
    except Exception as erro:
        raise ErroFatiamento("Não consegui ler o modelo. O arquivo pode estar corrompido.") from erro
    medidas = [round(float(x), 2) for x in malha.extents]
    avisos = []
    if len(arestas_abertas(malha.faces)):
        avisos.append("A malha tem furos ou erros. Confira as camadas antes de imprimir.")
    if max(medidas) < 2:
        avisos.append("O modelo tem menos de 2 mm. Ele pode estar em outra unidade.")
    if not orientar and not suportes:
        base = malha.bounds[0][2]
        altura = malha.triangles[:, :, 2].min(axis=1) - base
        balanco = (malha.face_normals[:, 2] < -np.cos(np.radians(40))) & (altura > 0.5)
        area = float(malha.area_faces[balanco].sum())
        if area > 50:
            avisos.append(
                f"Há cerca de {area / 100:.1f} cm² virados para baixo e os suportes estão "
                "desligados. Pontes curtas podem sair bem; balanços longos, não."
            )
    return medidas, avisos


def aviso_de_bico(maquina: dict, filamento: dict) -> list[str]:
    # Os perfis não informam a dureza exigida, então o nome do filamento decide.
    if primeiro(maquina.get("nozzle_type")) == "stainless_steel" and ABRASIVOS.search(
        filamento["name"]
    ):
        return ["Este filamento é abrasivo e pode gastar o bico de aço inox. Prefira o endurecido."]
    return []


def _explicar(log: str) -> str:
    if "no object is fully inside the print volume" in log or "can not be arranged" in log:
        return "O modelo não cabe na área da AD5X (220 × 220 × 220 mm)."
    if "stl_open" in log or "empty file" in log:
        return "O Flash Studio não conseguiu ler o modelo."
    erros = re.findall(r"\[error\]\s*(.+)", log)
    return "O Flash Studio não conseguiu fatiar. " + (erros[-1][:200] if erros else "")


async def _executar(entradas: list[Path], partes: tuple[dict, dict, dict], orientar: bool, pasta: Path):
    # Nomes simples evitam problemas do programa com acentos e espaços.
    copias = []
    for i, modelo in enumerate(entradas):
        numero = f"_{i}" if len(entradas) > 1 else ""
        copias.append(pasta / f"modelo{numero}{modelo.suffix.lower()}")
        await asyncio.to_thread(shutil.copyfile, modelo, copias[-1])
    caminhos = []
    for nome, perfil in zip(("maquina", "processo", "filamento"), partes, strict=True):
        caminhos.append(pasta / f"{nome}.json")
        caminhos[-1].write_text(json.dumps(perfil), encoding="utf-8")
    saida = pasta / "saida"
    saida.mkdir()
    # Não usar --export-3mf: o Flash Studio 2.4.2 fecha com erro ao gerar a miniatura.
    comando = [
        str(perfis.pasta_do_flash_studio() / "flash studio.exe"),
        "--datadir", str(pasta / "dados"),
        "--load-settings", f"{caminhos[0]};{caminhos[1]}",
        "--load-filaments", str(caminhos[2]),
        "--arrange", "1",
        "--orient", str(int(orientar)),
        "--slice", "0",
        "--debug", "2",
        "--outputdir", str(saida),
        *map(str, copias),
    ]
    registro = pasta / "log.txt"
    with registro.open("wb") as log:
        processo = await asyncio.create_subprocess_exec(
            *comando, stdin=asyncio.subprocess.DEVNULL, stdout=log, stderr=log, cwd=pasta
        )
        try:
            await asyncio.wait_for(processo.wait(), TEMPO_MAXIMO_S)
        except TimeoutError as erro:
            raise ErroFatiamento("O fatiamento passou de 5 minutos e foi interrompido.") from erro
        finally:
            if processo.returncode is None:
                processo.kill()
                await processo.wait()
    gcode = saida / "plate_1.gcode"
    if processo.returncode != 0 or not gcode.is_file():
        raise ErroFatiamento(_explicar(registro.read_text(encoding="utf-8", errors="replace")))
    return gcode


def destino(modelo: Path, dados: dict[str, str]) -> Path:
    pasta = Path.home() / "Flashforge MCP"
    pasta.mkdir(exist_ok=True)
    nome = re.sub(r"[^A-Za-z0-9_-]+", "_", modelo.stem).strip("_")[:40] or "modelo"
    momento = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    return pasta / f"{nome}_{dados.get('layer_height', '')}mm_{momento}.gcode"


async def _fatiar_e_conferir(
    entradas: list[Path], partes: tuple[dict, dict, dict], orientar: bool, conferir: dict[str, str]
) -> tuple[str, dict[str, str]]:
    """Devolve o G-code e seus dados, depois de confirmar que os ajustes foram aplicados."""
    async with _vaga:
        with tempfile.TemporaryDirectory(
            prefix="flashforge-mcp-", ignore_cleanup_errors=True
        ) as pasta:
            gcode = await _executar(entradas, partes, orientar, Path(pasta))
            texto = await asyncio.to_thread(gcode.read_text, "utf-8", "replace")
    dados = ler_gcode(texto)
    diferentes = [
        k for k, v in conferir.items() if not _igual(dados.get(k, "").split(",")[0], v)
    ]
    if diferentes:
        raise ErroFatiamento(
            "O Flash Studio não aplicou estas configurações: " + ", ".join(diferentes)
        )
    return texto, dados


async def executar_malhas(
    malhas: list[trimesh.Trimesh], partes: tuple[dict, dict, dict], conferir: dict[str, str]
) -> tuple[str, dict[str, str]]:
    """Fatia peças que só existem na memória, todas na mesma mesa."""
    with tempfile.TemporaryDirectory(prefix="flashforge-mcp-", ignore_cleanup_errors=True) as pasta:
        entradas = []
        for i, malha in enumerate(malhas):
            entradas.append(Path(pasta) / f"{i}.stl")
            malha.export(entradas[-1])
        return await _fatiar_e_conferir(entradas, partes, False, conferir)


async def fatiar(caminho: str, ajustes: Ajustes, salvar: bool = True) -> dict[str, Any]:
    modelo = validar_modelo(caminho)
    maquina, processo, filamento, conferir = await asyncio.to_thread(montar, ajustes)
    calibrados = {}
    if ajustes.usar_calibracao:
        from .calibracao import guardada

        calibrados = guardada(filamento["name"], ajustes.bico)
        calibrados.pop("folga_mm", None)
        if ajustes.temperatura_bico_c is not None:
            calibrados.pop("temperatura_c", None)
    suportes = conferir.get("enable_support") == "1"
    medidas, avisos = await asyncio.to_thread(analisar_malha, modelo, ajustes.orientar, suportes)
    avisos += aviso_de_bico(maquina, filamento)

    texto, dados = await _fatiar_e_conferir(
        [modelo], (maquina, processo, filamento), ajustes.orientar, conferir
    )
    arquivo = None
    if salvar:
        arquivo = destino(modelo, dados)
        await asyncio.to_thread(arquivo.write_text, texto, "utf-8", newline="\n")

    tempo = dados.get("estimated printing time (normal mode)", "")
    return {
        "arquivo_gcode": str(arquivo) if arquivo else None,
        "tempo": tempo,
        "tempo_s": segundos(tempo),
        "filamento_g": float(dados.get("total filament used [g]") or 0),
        "filamento_m": round(float(dados.get("filament used [mm]") or 0) / 1000, 2),
        "camadas": int(dados.get("total layers count") or 0),
        "medidas_modelo_mm": medidas,
        "configuracao": {
            "bico": ajustes.bico,
            "qualidade": processo["name"],
            "filamento": filamento["name"],
            "altura_camada_mm": dados.get("layer_height"),
            "bico_c": dados.get("nozzle_temperature"),
            "mesa_c": dados.get("textured_plate_temp"),
            "suportes": dados.get("enable_support") == "1",
            "aba": dados.get("brim_type"),
            "preenchimento": dados.get("sparse_infill_density"),
            "paredes": dados.get("wall_loops"),
            "calibracao_usada": calibrados,
        },
        "avisos": avisos,
    }
