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
  <a href="#-o-botão-no-flash-studio">Botão no fatiador</a> ·
  <a href="#-ferramentas">Ferramentas</a> ·
  <a href="#-segurança">Segurança</a> ·
  <a href="#-deu-problema">Ajuda</a>
</p>

Este projeto liga o **Claude** à sua **Flashforge AD5X**. Você conversa normalmente, e ele olha a
impressora pela câmera, lê as temperaturas, cria e conserta modelos 3D, fatia tudo com o Flash
Studio e ajuda a calibrar cada filamento. Tem até um botão dentro da janela do fatiador. A conversa com a impressora é pela rede da sua casa, sem passar pela nuvem da Flashforge.

> 🇬🇧 *A local MCP server for the Flashforge AD5X: printer status, camera snapshots, 3D model
> creation and repair, calibration tests, and slicing through the Flash Studio command line. Docs are in Portuguese.*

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
| 🧱 Criar uma peça | *"Faz um chaveiro de 70 × 22 mm escrito LUCAS"* |
| 🩹 Consertar um modelo | *"Esse STL está com furos na malha, arruma?"* |
| 🔄 Achar a melhor posição | *"Como eu deito essa peça para usar menos suporte?"* |
| 🎯 Calibrar um filamento | *"Me ajuda a calibrar meu PLA novo?"* |

## 🪄 O botão no Flash Studio

Quando o MCP conecta e o Flash Studio está aberto, aparece um botão **Claude** ao lado de "Slice
plate". Ele abre uma janelinha de pedidos sem você sair do fatiador.

<p align="center">
  <img src="assets/painel.png" alt="Janela de pedidos ao lado do fatiador, com sugestões e um resultado de fatiamento" width="760">
</p>

- **"Olha a minha tela":** o Claude vê a janela do fatiador e comenta os ajustes e a peça. Ele não
  clica nem muda nada: diz onde você deve mexer.
- **Anexe um STL ou OBJ** pelo botão **＋**, ou arraste o arquivo para a janela.
- **Atalhos rápidos:** analisar, fatiar, orientar, consertar e foto rodam direto no PC, sem gastar
  uso do Claude.
- **Resultado com botões:** abra o arquivo no Flash Studio ou na pasta.
- **Mova se atrapalhar:** arraste o botão para onde quiser. O clique direito traz as opções,
  inclusive a de não abrir mais sozinho.

Para conversar pela janela, instale o [Claude Code](https://code.claude.com/docs/en/setup) e entre
na sua conta. Os pedidos contam no uso dela. Sem ele, os atalhos rápidos continuam funcionando.

> [!NOTE]
> A janela é nova. A conversa foi testada só com um Claude simulado, e o login e o arrastar de
> arquivos ainda não foram testados. Se algo falhar, abra uma issue.

<details>
<summary><b>Como isso funciona por baixo</b></summary>

O Flash Studio não aceita extensões, então o botão é uma janelinha separada que acompanha a dele.
Nenhum arquivo do programa é alterado. O botão some quando você troca de programa e fecha quando o
MCP desconecta.

O Claude aberto por essa janela só recebe as ferramentas deste projeto: sem terminal, sem leitura
de outros arquivos e sem as suas outras conexões. A senha da sua conta nunca passa por aqui; o login
é o do próprio Claude Code.

Para desligar de vez, use o clique direito no botão ou crie a variável de ambiente
`FLASHFORGE_PAINEL` com o valor `0`. Para religar depois do clique direito, apague a pasta `.painel`,
dentro de `Flashforge MCP`.

</details>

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
| `analisar_modelo` | Medidas, furos na malha, balanços e paredes finas | Peças de teste e modelos reais |
| `renderizar_modelo` | Imagem do modelo em quatro vistas | Peças de teste |
| `reparar_modelo` | Fecha buracos e corrige faces do avesso | Peças de teste e modelos reais |
| `orientar_modelo` | Gira, redimensiona e procura a posição com menos balanço | Peças de teste e modelos reais |
| `criar_peca` | Monta uma peça com formas simples e texto | Peças fatiadas no Flash Studio 2.4.2 |
| `ver_fatiador` | Mostra ao Claude a janela do Flash Studio | Flash Studio 2.4.2 |
| `gerar_calibracao` | Prepara o G-code de um teste de calibração | Flash Studio 2.4.2, ainda sem impressão |
| `ver_calibracoes` | Mostra o que já foi calibrado e o próximo teste | Flash Studio 2.4.2 |
| `salvar_calibracao` | Guarda o valor que você escolheu | Flash Studio 2.4.2 |

Os arquivos vão para a pasta `Flashforge MCP`, dentro da sua pasta de usuário. Por enquanto, **você**
envia o arquivo para a impressora.

<details>
<summary><b>O que dá para criar e consertar</b></summary>

**Criar:** caixas com cantos arredondados, cilindros, cones, prismas, esferas, contornos
extrudados, perfis girados e texto. As formas podem ser somadas, subtraídas e repetidas em linha ou
em círculo. Serve para suportes, caixas, espaçadores e plaquinhas, não para esculturas. Passe
medidas reais quando a peça tiver que encaixar em outra.

**Consertar:** os buracos recebem tampas retas. Se faltar um pedaço grande e curvo, ele não volta à
forma original. O seu arquivo nunca é alterado: o resultado é sempre um STL novo.

**Orientar:** a escolha olha balanço, apoio e altura. Ela não sabe em que sentido a peça vai
receber força, então conte isso ao Claude.

</details>

<details>
<summary><b>Ajustes aceitos ao fatiar</b></summary>

Bico (0.25, 0.4, 0.6 ou 0.8), qualidade, filamento, suportes, aba, preenchimento, paredes,
temperatura do bico (só dentro da faixa do filamento) e orientação automática. O resto segue o
perfil oficial da Flashforge.

Depois de fatiar, o servidor confere no G-code se os ajustes foram mesmo aplicados. Ele também
avisa sobre malha furada, partes em balanço sem suporte e filamento abrasivo em bico de aço inox.

</details>

## 🎯 Calibrando um filamento

Um teste por vez, nesta ordem, porque cada um depende do anterior:

| | Teste | O que você olha na peça |
|---|---|---|
| 1 | `temperatura` | Ponte, rampa, fios e resistência de cada andar |
| 2 | `vazao` | Até que altura a parede sai perfeita |
| 3 | `avanco_pressao` | Em que andar os cantos ficam retos |
| 4 | `fluxo` | Qual placa tem o topo mais liso |
| 5 | `retracao` | A partir de que andar somem os fios |
| 6 | `folga` | Qual é o pino mais justo que ainda gira |

O valor testado vem **escrito na própria peça**. Você imprime, conta o que viu ou manda uma foto de
perto tirada com o celular, e o Claude ajuda a escolher. O valor confirmado fica guardado para
aquele filamento e bico, e o fatiamento passa a usá-lo. Para comparar com o perfil original, peça
para fatiar sem a calibração.

> [!NOTE]
> Os testes foram conferidos no G-code, mas ainda não impressos. Acompanhe o primeiro de perto,
> principalmente o de vazão, que acelera de propósito até falhar.

## 🗺️ Como funciona

```mermaid
flowchart LR
    V([Você]) <--> C[Claude]
    C <--> M[flashforge-mcp<br/>no seu PC]
    M -->|status e fotos| I[AD5X]
    M -->|fatiamento| F[Flash Studio]
    M -->|cria e conserta| S[(STL)]
    S --> F
    F --> G[(G-code)]
```

## 🔒 Segurança

- **Não mexe na impressora.** O projeto não imprime, não aquece e não move nada.
- **Seu código fica com você.** Ele é guardado no Gerenciador de Credenciais do Windows. Nunca o
  mande no chat.
- **O que o Claude recebe:** as respostas das ferramentas, incluindo as fotos. Veja o que aparece
  ao fundo da câmera. Número de série, IP e MAC ficam de fora.
- **A tela do fatiador** só é vista quando a ferramenta `ver_fatiador` é usada, e só aquela janela.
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

| Fase | O que traz | Situação |
|---|---|---|
| 1 | Status e câmera | ✅ Pronta |
| 2 | Fatiamento | ✅ Pronta |
| 3 | Enviar e imprimir, sempre com a sua confirmação | 🔜 Planejada |
| 4 | Criar, consertar e orientar modelos 3D | ✅ Pronta |
| 5 | Vigia: olha a câmera de tempos em tempos | 🔜 Planejada |
| 6 | Ajuda nas calibrações | ✅ Pronta |
| 7 | Botão e janela de pedidos no Flash Studio | ✅ Pronta |

<details>
<summary><b>Fase 5: a vigia da câmera</b></summary>

- Você escolhe o intervalo, por exemplo uma foto a cada 5 minutos.
- Um programa separado tira as fotos e lê o status só enquanto há impressão. Ele continua rodando
  com o Claude fechado.
- Erro da impressora, temperatura estranha, impressão parada e câmera fora do ar geram aviso no
  Windows, sem precisar do Claude.
- Para achar "espaguete" ou peça solta, o Claude olha as fotos. Isso gasta uso da sua conta, então
  terá intervalo próprio e limite por impressão.
- Pausar sozinha virá desligado. Só funciona se você ligar, e depende da fase 3.

</details>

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
- [Manifold](https://github.com/elalish/manifold), que soma e subtrai as formas

Projeto independente, sem vínculo com a Flashforge ou a Anthropic. Licença [MIT](LICENSE).
