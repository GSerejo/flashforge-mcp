"""Leitura da impressora pela rede local. Este módulo só chama rotas de consulta."""

from typing import Any

import httpx

from .credenciais import Acesso

PORTA_API = 8898
ROTAS_DE_LEITURA = frozenset({"/checkCode", "/detail", "/gcodeList"})

ERROS = {
    -2: "A impressora recusou o acesso local. Ative o modo somente LAN nas configurações de rede.",
    1: "Número de série ou código de acesso incorreto. Rode a configuração de novo.",
    2: "A impressora está ocupada. Tente de novo em instantes.",
}


class ErroImpressora(Exception):
    """Falha com uma mensagem que pode ser mostrada ao usuário."""


async def consultar(
    acesso: Acesso, rota: str, transporte: httpx.AsyncBaseTransport | None = None
) -> dict[str, Any]:
    if rota not in ROTAS_DE_LEITURA:
        raise ValueError(f"Rota não permitida: {rota}")
    corpo = {"serialNumber": acesso.serial, "checkCode": acesso.codigo}
    try:
        async with httpx.AsyncClient(timeout=8, trust_env=False, transport=transporte) as cliente:
            resposta = await cliente.post(f"http://{acesso.ip}:{PORTA_API}{rota}", json=corpo)
            resposta.raise_for_status()
            dados = resposta.json()
    except httpx.TransportError as erro:
        raise ErroImpressora(
            "Não consegui falar com a impressora. Veja se ela está ligada e na mesma rede. "
            "Se o endereço dela mudou, rode a configuração de novo."
        ) from erro
    except (httpx.HTTPStatusError, ValueError) as erro:
        raise ErroImpressora("A impressora deu uma resposta que não entendi.") from erro
    if not isinstance(dados, dict):
        raise ErroImpressora("A impressora deu uma resposta que não entendi.")
    codigo = dados.get("code")
    if codigo != 0:
        raise ErroImpressora(ERROS.get(codigo, f"A impressora devolveu o erro {codigo}."))
    return dados


def resumir(detalhe: dict[str, Any]) -> dict[str, Any]:
    """Escolhe os campos úteis. Série, IP, MAC e códigos de registro ficam de fora."""
    d = detalhe.get
    progresso = d("printProgress")
    estacao = d("matlStationInfo") or {}
    return {
        "estado": d("status"),
        "erro": d("errorCode") or None,
        "arquivo": d("printFileName") or None,
        "progresso_pct": round(progresso * 100, 1) if progresso is not None else None,
        "camada": d("printLayer"),
        "camadas_total": d("targetPrintLayer"),
        "decorrido_s": d("printDuration"),
        "restante_s": d("estimatedTime"),
        # Na AD5X, que tem um bico só, o firmware usa os campos "right".
        "bico_c": {"atual": d("rightTemp"), "alvo": d("rightTargetTemp")},
        "mesa_c": {"atual": d("platTemp"), "alvo": d("platTargetTemp")},
        "camara_c": {"atual": d("chamberTemp"), "alvo": d("chamberTargetTemp")},
        "velocidade_pct": d("printSpeedAdjust"),
        "porta": d("doorStatus"),
        "luz": d("lightStatus"),
        "bico_modelo": d("nozzleModel"),
        "firmware": d("firmwareVersion"),
        "disco_livre_gb": d("remainingDiskSpace"),
        "slot_atual": estacao.get("currentSlot"),
        "filamentos": [
            {
                "slot": s.get("slotId"),
                "carregado": s.get("hasFilament"),
                "material": s.get("materialName"),
                "cor": s.get("materialColor"),
            }
            for s in estacao.get("slotInfos") or []
        ],
    }
