"""Captura de quadros do vídeo MJPEG da impressora."""

import asyncio
import io

import httpx
from PIL import Image

from .impressora import ErroImpressora

PORTA_CAMERA = 8080
LIMITE_BYTES = 8_000_000
TEMPO_MAXIMO_S = 12


def extrair_jpeg(dados: bytes) -> bytes | None:
    """Devolve o primeiro JPEG completo e válido, ou None se ainda faltam bytes."""
    inicio = dados.find(b"\xff\xd8\xff")
    fim = dados.find(b"\xff\xd9", inicio) if inicio >= 0 else -1
    while fim >= 0:
        candidato = dados[inicio : fim + 2]
        try:
            with Image.open(io.BytesIO(candidato)) as imagem:
                imagem.load()
            return candidato
        except OSError:
            fim = dados.find(b"\xff\xd9", fim + 2)
    return None


async def _ler_quadro(ip: str, transporte: httpx.AsyncBaseTransport | None) -> bytes:
    url = f"http://{ip}:{PORTA_CAMERA}/?action=stream"
    dados = b""
    async with httpx.AsyncClient(timeout=6, trust_env=False, transport=transporte) as cliente:
        async with cliente.stream("GET", url) as resposta:
            resposta.raise_for_status()
            async for parte in resposta.aiter_bytes():
                dados += parte
                if b"\xff\xd9" in dados[-len(parte) - 1 :]:
                    if quadro := extrair_jpeg(dados):
                        return quadro
                if len(dados) > LIMITE_BYTES:
                    break
    raise ErroImpressora("A câmera respondeu, mas não enviou uma imagem válida.")


async def capturar(ip: str, transporte: httpx.AsyncBaseTransport | None = None) -> bytes:
    try:
        async with asyncio.timeout(TEMPO_MAXIMO_S):
            return await _ler_quadro(ip, transporte)
    except (httpx.HTTPError, TimeoutError) as erro:
        raise ErroImpressora(
            "A câmera não respondeu. Veja se ela está ativada na tela da impressora."
        ) from erro
