"""Configuração inicial: acha a impressora e guarda o código de acesso no Windows."""

import asyncio
from getpass import getpass

from flashforge import PrinterDiscovery

from . import credenciais, impressora


async def configurar() -> int:
    print("Procurando impressoras na rede...")
    achadas = [p for p in await PrinterDiscovery().discover() if p.serial_number]
    if not achadas:
        print("Nenhuma impressora encontrada. Veja se ela está ligada e na mesma rede.")
        return 1
    for i, p in enumerate(achadas, 1):
        print(f"  {i}. {p.name} ({p.ip_address})")
    escolha = "1" if len(achadas) == 1 else input("Número da impressora: ").strip()
    if not escolha.isdigit() or not 1 <= int(escolha) <= len(achadas):
        print("Opção inválida.")
        return 1
    alvo = achadas[int(escolha) - 1]
    print("O código aparece na tela da impressora: Configurações > Rede > Modo de rede.")
    codigo = getpass("Código de acesso (não aparece ao digitar): ").strip()
    acesso = credenciais.Acesso(alvo.ip_address, alvo.serial_number, codigo)
    try:
        await impressora.consultar(acesso, "/checkCode")
    except impressora.ErroImpressora as erro:
        print(f"Não funcionou: {erro}")
        return 1
    credenciais.salvar(acesso)
    print("Pronto. O acesso foi guardado no Gerenciador de Credenciais do Windows.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(configurar()))
