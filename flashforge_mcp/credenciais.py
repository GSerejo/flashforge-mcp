"""Dados de acesso, guardados no Gerenciador de Credenciais do Windows."""

import json
from dataclasses import asdict, dataclass

import keyring

SERVICO = "flashforge-mcp"
CONTA = "impressora"


@dataclass(frozen=True, repr=False)
class Acesso:
    ip: str
    serial: str
    codigo: str


def carregar() -> Acesso | None:
    bruto = keyring.get_password(SERVICO, CONTA)
    return Acesso(**json.loads(bruto)) if bruto else None


def salvar(acesso: Acesso) -> None:
    keyring.set_password(SERVICO, CONTA, json.dumps(asdict(acesso)))
