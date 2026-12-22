<p align="center">
  <img src="assets/banner.svg" alt="flashforge-mcp: converse com a sua impressora 3D" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img alt="Licença MIT" src="https://img.shields.io/badge/licen%C3%A7a-MIT-0f766e"></a>
  <img alt="Python 3.11 ou mais novo" src="https://img.shields.io/badge/python-3.11%2B-3776ab">
  <img alt="Windows" src="https://img.shields.io/badge/sistema-Windows-475569">
  <img alt="Impressora Flashforge AD5X" src="https://img.shields.io/badge/impressora-AD5X-f59e0b">
</p>

<p align="center">
  <a href="#-comece-em-3-passos">Começar</a> ·
  <a href="#-o-que-dá-para-pedir">O que pedir</a> ·
  <a href="#-ferramentas">Ferramentas</a> ·
  <a href="#-segurança">Segurança</a> ·
  <a href="#-deu-problema">Ajuda</a>
</p>

Este projeto liga o **Claude** à sua **Flashforge AD5X**. Você conversa normalmente, e ele olha a
impressora pela câmera, lê as temperaturas e fatia seus modelos com o Flash Studio. Tudo pela rede
da sua casa, sem passar pela nuvem da Flashforge.

> 🇬🇧 *A local MCP server for the Flashforge AD5X: printer status, camera snapshots and slicing
> through the Flash Studio command line. Docs are in Portuguese.*

## 💬 Como é usar

> **Você:** Fatia o `C:\Modelos\cubo.stl`. Qual qualidade vale mais a pena?
>
> **Claude:** Comparei as três, com PLA Basic e bico 0.4:
>
> | Qualidade | Tempo | Filamento |
> |---|---|---|
> | 0.16 mm | 19m 32s | 3,68 g |
> | **0.20 mm** | **15m 55s** | **3,65 g** |
> | 0.24 mm | 13m 30s | 3,68 g |
>
> Eu iria de 0.20 mm. Posso gerar o G-code?

<sub>Conversa ilustrativa. Os números são reais, de um cubo de 20 mm fatiado por este projeto.</sub>

## 🚀 Comece em 3 passos

**Você vai precisar de:** Windows, [Python 3.11+](https://www.python.org/downloads/),
[Git](https://git-scm.com/) e o
[Flash Studio](https://www.flashforge.com/pages/flash-studio-desktop), que faz o fatiamento.

### 1. Instale

Com a impressora ligada e na mesma rede do PC:

```powershell
git clone https://github.com/GSerejo/flashforge-mcp.git
cd flashforge-mcp
.\instalar.cmd
```

### 2. Digite o código da impressora

O instalador acha a impressora sozinho e pede o **código de acesso**. Ele aparece na tela dela:

**Configurações ⚙️ → Rede 📶 → Modo de rede**

O código não aparece enquanto você digita. É assim mesmo.

### 3. Conecte ao Claude

<details open>
<summary><b>Claude Code</b></summary>

Troque `C:\caminho` pela pasta onde você clonou:

```powershell
claude mcp add --scope user flashforge -- "C:\caminho\flashforge-mcp\.venv\Scripts\python.exe" -m flashforge_mcp.servidor
```

</details>

<details>
<summary><b>Claude Desktop</b></summary>

Coloque isto no `claude_desktop_config.json`, com as barras duplicadas, e reinicie o aplicativo:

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

</details>

Pronto! Abra uma conversa nova e pergunte: **"tira uma foto da minha impressora?"** 📸

## ✨ O que dá para pedir

| Você quer... | Experimente dizer |
|---|---|
| 👀 Espiar a impressão | *"Tira uma foto e me diz se está tudo bem"* |
| ⏱️ Saber quanto falta | *"Quanto tempo falta para terminar?"* |
| 🎨 Ver os filamentos | *"Que cores estão carregadas?"* |
| 🔪 Fatiar um modelo | *"Fatia o `C:\Modelos\suporte.stl` em PETG, com suportes"* |
| ⚖️ Escolher a qualidade | *"Compara 15% e 40% de preenchimento nesse modelo"* |

## 🧰 Ferramentas

| Ferramenta | O que faz | Testada em |
|---|---|---|
| `tirar_foto` | Uma foto da câmera | AD5X real |
| `sequencia_de_fotos` | De 2 a 5 fotos seguidas | A captura, em AD5X real |
| `status` | Progresso, temperaturas, erros e filamentos | Respostas simuladas |
| `listar_arquivos` | Arquivos guardados na impressora | Respostas simuladas |
| `listar_perfis` | Qualidades e filamentos para o seu bico | Flash Studio 2.4.2 |
| `fatiar` | STL ou OBJ vira G-code, com tempo, peso e avisos | Flash Studio 2.4.2 |
| `comparar_configuracoes` | Compara de 2 a 4 jeitos de fatiar | Flash Studio 2.4.2 |

O G-code vai para a pasta `Flashforge MCP`, dentro da sua pasta de usuário. Por enquanto, **você**
envia o arquivo para a impressora.

<details>
<summary><b>Ajustes aceitos ao fatiar</b></summary>

Bico (0.25, 0.4, 0.6 ou 0.8), qualidade, filamento, suportes, aba, preenchimento, paredes,
temperatura do bico (só dentro da faixa do filamento) e orientação automática. O resto segue o
perfil oficial da Flashforge.

Depois de fatiar, o servidor confere no G-code se os ajustes foram mesmo aplicados. Ele também
avisa sobre malha furada, partes em balanço sem suporte e filamento abrasivo em bico de aço inox.

</details>

## 🗺️ Como funciona

```mermaid
flowchart LR
    V([Você]) <--> C[Claude]
    C <--> M[flashforge-mcp<br/>no seu PC]
    M -->|status e fotos| I[AD5X]
    M -->|fatiamento| F[Flash Studio]
    F --> G[(G-code)]
```

## 🔒 Segurança

- **Não mexe na impressora.** O projeto não imprime, não aquece e não move nada.
- **Seu código fica com você.** Ele é guardado no Gerenciador de Credenciais do Windows. Nunca o
  mande no chat.
- **O que o Claude recebe:** as respostas das ferramentas, incluindo as fotos. Veja o que aparece
  ao fundo da câmera. Número de série, IP e MAC ficam de fora.
- **Só na rede de casa.** A impressora usa HTTP sem criptografia, e a câmera não pede senha. Não
  abra as portas 8898 e 8080 para a internet.

## 🆘 Deu problema?

<details>
<summary><b>"Nenhuma impressora encontrada"</b></summary>

Veja se a impressora está ligada e na mesma rede do PC. Redes de convidados costumam isolar os
aparelhos, e o firewall do Windows pode bloquear a busca.
</details>

<details>
<summary><b>"A impressora recusou o acesso local"</b></summary>

Em firmware antigo, é preciso ativar o modo somente LAN nas configurações de rede da impressora.
Isso pode desligar o acesso pela nuvem.
</details>

<details>
<summary><b>"Não consegui falar com a impressora"</b></summary>

O endereço dela pode ter mudado. Rode `configurar.cmd` de novo.
</details>

<details>
<summary><b>"Não achei o Flash Studio"</b></summary>

Se você instalou em outra pasta, crie a variável de ambiente `FLASH_STUDIO_DIR` com o caminho dela.
</details>

<details>
<summary><b>Meu modelo é 3MF ou STEP</b></summary>

Abra no Flash Studio e exporte como STL. O 3MF ainda não é aceito, e a linha de comando do Flash
Studio não lê STEP.
</details>

<details>
<summary><b>Funciona com outra impressora?</b></summary>

Só a AD5X foi testada, e o fatiamento usa apenas os perfis dela.
</details>

## 🛣️ Próximos passos

- [x] Status e câmera
- [x] Fatiamento
- [ ] Enviar e imprimir, sempre com a sua confirmação
- [ ] Criar e reparar modelos 3D
- [ ] Vigia que avisa quando algo dá errado

## 🤝 Participe

Testou na sua AD5X? Conte como foi em uma
[issue](https://github.com/GSerejo/flashforge-mcp/issues), com a versão do firmware. Não inclua o
código de acesso nem o número de série.

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

## 💚 Créditos

- [flashforge-python-api](https://pypi.org/project/flashforge-python-api/), que encontra a
  impressora na rede
- [flashforge-api-docs](https://github.com/Parallel-7/flashforge-api-docs), a documentação da
  comunidade
- [trimesh](https://trimesh.org), que analisa os modelos

Projeto independente, sem vínculo com a Flashforge ou a Anthropic. Licença [MIT](LICENSE).
