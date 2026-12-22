"""Perfis da AD5X que vêm com o Flash Studio, com a herança já resolvida.

A linha de comando do Flash Studio não resolve o campo `inherits`: um perfil passado como está
perde quase todas as configurações.
"""

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

PASTA_PADRAO = r"C:\Program Files\Flashforge\Flash Studio Desktop"
BICOS = ("0.25", "0.4", "0.6", "0.8")
MARCAS = ("Flashforge", "OrcaFilamentLibrary")
TIPOS = ("machine", "process", "filament")


class ErroFatiamento(Exception):
    """Falha com uma mensagem que pode ser mostrada ao usuário."""


def pasta_do_flash_studio() -> Path:
    pasta = Path(os.environ.get("FLASH_STUDIO_DIR", PASTA_PADRAO))
    if not (pasta / "flash studio.exe").is_file():
        raise ErroFatiamento(
            f"Não achei o Flash Studio em {pasta}. Instale o programa ou defina a variável "
            "FLASH_STUDIO_DIR com a pasta dele."
        )
    return pasta


@lru_cache(maxsize=2)
def _ler(raiz: Path) -> dict[tuple[str, str, str], dict[str, Any]]:
    indice = {}
    for marca in MARCAS:
        for tipo in TIPOS:
            for arquivo in (raiz / marca / tipo).rglob("*.json"):
                try:
                    dados = json.loads(arquivo.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    continue
                if isinstance(dados, dict) and dados.get("name"):
                    indice[marca, tipo, dados["name"]] = dados
    return indice


def _resolver(indice: dict, tipo: str, nome: str, vistos: tuple[str, ...] = ()) -> dict[str, Any]:
    if nome in vistos:
        raise KeyError(nome)
    dados = next((indice[m, tipo, nome] for m in MARCAS if (m, tipo, nome) in indice), None)
    if dados is None:
        raise KeyError(nome)
    pai = dados.get("inherits")
    base = _resolver(indice, tipo, pai, (*vistos, nome)) if pai else {}
    return {**base, **dados}


def _indice() -> dict:
    return _ler(pasta_do_flash_studio() / "resources" / "profiles")


def maquina(bico: str) -> dict[str, Any]:
    if bico not in BICOS:
        raise ErroFatiamento(f"Bico inválido: {bico}. Use {', '.join(BICOS)}.")
    try:
        return _resolver(_indice(), "machine", f"Flashforge AD5X {bico} nozzle")
    except KeyError as erro:
        raise ErroFatiamento("Esta versão do Flash Studio não tem o perfil da AD5X.") from erro


@lru_cache(maxsize=16)
def compativeis(tipo: str, bico: str) -> dict[str, dict[str, Any]]:
    """Perfis de processo ou filamento feitos para a AD5X com este bico."""
    alvo, indice = maquina(bico)["name"], _indice()
    achados = {}
    for _, t, nome in indice:
        if t != tipo or nome in achados:
            continue
        try:
            perfil = _resolver(indice, tipo, nome)
        except KeyError:
            continue
        if perfil.get("instantiation") == "true" and alvo in (
            perfil.get("compatible_printers") or []
        ):
            achados[nome] = perfil
    return dict(sorted(achados.items()))


def primeiro(valor: Any) -> Any:
    return valor[0] if isinstance(valor, list) and valor else valor


def escolher(tipo: str, bico: str, pedido: str | None, padrao: str) -> dict[str, Any]:
    """Acha um perfil pelo nome completo ou pela parte antes do '@'."""
    opcoes = compativeis(tipo, bico)
    if not opcoes:
        raise ErroFatiamento(f"Não há perfis de {tipo} para o bico {bico}.")
    texto = (pedido or padrao).strip().casefold()
    exatos = [n for n in opcoes if texto in (n.casefold(), n.split("@")[0].strip().casefold())]
    parciais = exatos or [n for n in opcoes if texto in n.split("@")[0].casefold()]
    if len(parciais) == 1:
        return opcoes[parciais[0]]
    if not pedido and not parciais:
        return next(iter(opcoes.values()))
    motivo = "serve para mais de um perfil" if parciais else "não existe para este bico"
    nomes = ", ".join(n.split("@")[0].strip() for n in parciais or opcoes)
    raise ErroFatiamento(f'"{pedido or padrao}" {motivo}. Opções: {nomes}.')


def listar(bico: str) -> dict[str, Any]:
    return {
        "bico": bico,
        "qualidades": [
            {"nome": n.split("@")[0].strip(), "altura_camada_mm": p.get("layer_height")}
            for n, p in compativeis("process", bico).items()
        ],
        "filamentos": [
            {
                "nome": n.split("@")[0].strip(),
                "tipo": primeiro(p.get("filament_type")),
                "bico_c": primeiro(p.get("nozzle_temperature")),
                "faixa_bico_c": [
                    primeiro(p.get("nozzle_temperature_range_low")),
                    primeiro(p.get("nozzle_temperature_range_high")),
                ],
                "mesa_c": primeiro(p.get("textured_plate_temp")),
            }
            for n, p in compativeis("filament", bico).items()
        ],
    }
