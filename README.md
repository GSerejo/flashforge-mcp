# flashforge-mcp

Servidor [MCP](https://modelcontextprotocol.io) que deixa o Claude (ou outro cliente MCP) ver o que
a sua impressora 3D **Flashforge AD5X** está fazendo, pela rede local, sem passar pela nuvem.

**Fase 1: somente leitura.** Ele não imprime, não aquece e não move nada.

> Projeto da comunidade, sem vínculo com a Flashforge. *English: local, read-only MCP server for the
> Flashforge AD5X (status, files, camera snapshots).*

## Ferramentas

| Ferramenta | O que faz |
|---|---|
| `status` | Progresso, temperaturas, erros e filamento em cada slot |
| `listar_arquivos` | Arquivos guardados na impressora |
| `tirar_foto` | Uma foto da câmera |
| `sequencia_de_fotos` | De 2 a 5 fotos em sequência |

## Situação dos testes

- A captura da câmera foi testada em uma AD5X real.
- `status` e `listar_arquivos` foram testados só com respostas simuladas, feitas a partir da
  [documentação da comunidade](https://github.com/Parallel-7/flashforge-api-docs).
- Outros modelos Flashforge não foram testados.

## Instalar (Windows)

Precisa de [Python 3.11 ou mais novo](https://www.python.org/downloads/) e
[Git](https://git-scm.com/).

```powershell
git clone https://github.com/GSerejo/flashforge-mcp.git
cd flashforge-mcp
.\instalar.cmd
```

O instalador cria um ambiente Python na própria pasta e abre a configuração. Nela, você digita o
código de acesso mostrado na tela da impressora (Configurações > Rede > Modo de rede).

Em firmware antigo, talvez seja preciso ativar o modo somente LAN na impressora, o que pode
desligar o acesso pela nuvem.

## Conectar ao Claude

**Claude Code**, trocando `C:\caminho` pela pasta onde você clonou:

```powershell
claude mcp add --scope user flashforge -- "C:\caminho\flashforge-mcp\.venv\Scripts\python.exe" -m flashforge_mcp.servidor
```

**Claude Desktop**, em `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "flashforge": {
      "command": "C:\\caminho\\flashforge-mcp\\.venv\\Scripts\\python.exe",
      "args": ["-m", "flashforge_mcp.servidor"]
    }
  }
}
```

Abra uma sessão nova e pergunte: *"como está a minha impressão?"*

## Segurança

- O código de acesso fica no Gerenciador de Credenciais do Windows. Nunca o mande no chat.
- Número de série, IP, MAC e códigos de registro são retirados do `status`.
- As fotos vão para o cliente MCP que você usa. Lembre do que aparece ao fundo da câmera.
- A impressora usa HTTP sem criptografia, e a câmera não pede senha. Use só na rede local e não
  abra as portas 8898 e 8080 para a internet.

Se o endereço da impressora mudar, rode `configurar.cmd` de novo.

## Desenvolvimento

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

A busca da impressora na rede usa a
[flashforge-python-api](https://pypi.org/project/flashforge-python-api/) (MIT).

## Licença

[MIT](LICENSE)
