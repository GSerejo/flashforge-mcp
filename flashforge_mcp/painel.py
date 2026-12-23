"""Botão que acompanha o Flash Studio e a janela de pedidos ao Claude.

Roda em um processo separado, aberto quando o MCP conecta. O botão flutua sobre a janela do Flash
Studio: nenhum arquivo do programa é alterado.
"""

import asyncio
import atexit
import base64
import json
import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

from .perfis import ErroFatiamento, pasta_do_flash_studio

AZUL, AZUL_CLARO = "#0b8fe8", "#2ba6f7"
INSTALACAO = "https://code.claude.com/docs/en/setup"
MODELOS = {".stl", ".obj"}


def _pasta() -> Path:
    return Path.home() / "Flashforge MCP"


def _interna() -> Path:
    return _pasta() / ".painel"


def preferencias() -> dict[str, Any]:
    try:
        dados = json.loads((_interna() / "preferencias.json").read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar_preferencias(**novas: Any) -> None:
    _interna().mkdir(parents=True, exist_ok=True)
    (_interna() / "preferencias.json").write_text(
        json.dumps(preferencias() | novas), encoding="utf-8"
    )


# --- Lado do MCP ---------------------------------------------------------------------------------


def anunciar() -> None:
    """Chamado quando o MCP inicia: marca a conexão e abre o botão, se ele não estiver aberto."""
    if sys.platform != "win32" or os.environ.get("FLASHFORGE_PAINEL") == "0":
        return
    try:
        conexoes = _interna() / "conexoes"
        conexoes.mkdir(parents=True, exist_ok=True)
        marca = conexoes / str(os.getpid())
        marca.touch()
        atexit.register(marca.unlink, missing_ok=True)
        if preferencias().get("ativo", True):
            abrir_processo()
    except OSError:
        pass  # O painel é um extra. Ele nunca pode impedir o MCP de funcionar.


def abrir_processo() -> None:
    # A entrada e a saída do MCP são a conversa com o Claude, então o painel não pode herdá-las.
    subprocess.Popen(
        [str(Path(sys.executable).with_name("pythonw.exe")), "-m", "flashforge_mcp.painel"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True, cwd=Path.home(),
    )


def conexoes_vivas() -> int:
    from . import janela

    vivas = 0
    for marca in (_interna() / "conexoes").glob("*"):
        if marca.name.isdigit() and janela.processo_vivo(int(marca.name)):
            vivas += 1
        else:
            marca.unlink(missing_ok=True)
    return vivas


# --- Cartões de resultado ------------------------------------------------------------------------


def _resumo(d: dict[str, Any]) -> list[list[str]]:
    """Pares rótulo e valor dos dados que interessam em uma janela pequena."""
    linhas: list[list[str]] = []

    def por(rotulo: str, valor: Any, sufixo: str = "") -> None:
        if valor not in (None, "", []):
            linhas.append([rotulo, f"{valor}{sufixo}"])

    por("Estado", d.get("estado"))
    por("Tempo", d.get("tempo"))
    if d.get("filamento_g"):
        por("Filamento", f"{d['filamento_g']:.1f}".replace(".", ","), " g")
    por("Camadas", d.get("camadas"))
    medidas = d.get("medidas_mm") or d.get("medidas_modelo_mm") or (d.get("depois") or {}).get(
        "medidas_mm"
    )
    if medidas:
        por("Medidas", " × ".join(f"{m:g}" for m in medidas), " mm")
    por("Peso maciço em PLA", d.get("peso_macico_em_pla_g"), " g")
    if "malha_fechada" in d:
        por("Malha", "fechada" if d["malha_fechada"] else "com furos")
    por("Buracos tampados", d.get("buracos_tampados") or None)
    por("Escolha", d.get("escolha"))
    if "antes" in d and "balanco_cm2" in (d.get("depois") or {}):
        por("Balanço", f"{d['antes']['balanco_cm2']:g} → {d['depois']['balanco_cm2']:g}", " cm²")
    ajustes = d.get("configuracao") or {}
    por("Ajustes", " · ".join(str(ajustes[k]).split("@")[0].strip()
                              for k in ("qualidade", "filamento") if ajustes.get(k)))
    return linhas


def cartao(textos: list[str], imagens: list[tuple[str, str]]) -> dict[str, Any]:
    """Transforma a resposta de uma ferramenta em algo que a janela sabe desenhar."""
    pronto: dict[str, Any] = {"linhas": [], "avisos": [], "arquivos": [], "imagens": []}
    for texto in textos:
        try:
            dados = json.loads(texto)
        except ValueError:
            continue
        if not isinstance(dados, dict):
            continue
        pronto["linhas"] += _resumo(dados)
        pronto["avisos"] += [str(a) for a in dados.get("avisos") or []]
        for chave in ("arquivo_stl", "arquivo_gcode"):
            if dados.get(chave):
                caminho = Path(str(dados[chave]))
                pronto["arquivos"].append({"caminho": str(caminho), "nome": caminho.name})
    for tipo, dados in imagens:
        if tipo in ("image/png", "image/jpeg"):
            pronto["imagens"].append(f"data:{tipo};base64,{dados}")
    return pronto


def arquivo_permitido(caminho: str) -> Path:
    """Só deixa abrir o que este projeto criou."""
    arquivo = Path(caminho).resolve()
    if arquivo.parent != _pasta().resolve() or arquivo.suffix.lower() not in (".stl", ".gcode"):
        raise ErroFatiamento("Só dá para abrir arquivos da pasta Flashforge MCP.")
    if not arquivo.is_file():
        raise ErroFatiamento("O arquivo não está mais lá.")
    return arquivo


ATALHOS = {
    "foto": ("tirar_foto", False),
    "status": ("status", False),
    "analisar": ("analisar_modelo", True),
    "fatiar": ("fatiar", True),
    "orientar": ("orientar_modelo", True),
    "reparar": ("reparar_modelo", True),
}


# --- Janela --------------------------------------------------------------------------------------


class Api:
    """O que o JavaScript da janela pode chamar. Nomes com _ ficam escondidos dele."""

    def __init__(self) -> None:
        from .conversa import Conversa

        self._conversa = Conversa()
        self._ocupado = threading.Lock()
        self._janela: Any = None
        self._ao_mudar = lambda estado: None
        self._claude: list[str] | None = None
        self._projeto = ""

    def _avisar(self, aviso: dict[str, Any]) -> None:
        if aviso["tipo"] == "resultado":
            texto = " ".join(aviso["textos"])
            aviso = {
                "tipo": "resultado", "id": aviso["id"], "erro": texto if aviso["erro"] else None,
                "cartao": cartao(aviso["textos"], aviso["imagens"]),
            }
        if self._janela is not None:
            self._janela.evaluate_js(f"receber({json.dumps(json.dumps(aviso))})")

    def estado(self) -> dict[str, Any]:
        from . import conversa

        if self._claude is None:
            caminho = conversa.localizar()
            if caminho is None:
                return {"claude": "ausente", "projeto": self._projeto}
            if not conversa.conectado(caminho):
                return {"claude": "sem_login", "projeto": self._projeto}
            self._claude = [caminho]
        return {"claude": "pronto", "projeto": self._projeto}

    def _tarefa(self, fazer) -> bool:
        if not self._ocupado.acquire(blocking=False):
            return False

        def rodar() -> None:
            self._ao_mudar("pensando")
            try:
                fazer()
            except Exception as erro:  # A janela precisa sair do modo de espera em qualquer caso.
                mensagem = str(erro) or type(erro).__name__
                self._avisar({"tipo": "fim", "erro": mensagem})
            finally:
                self._ocupado.release()
                self._ao_mudar("pronto")

        threading.Thread(target=rodar, daemon=True).start()
        return True

    def enviar(self, texto: str, arquivos: list[str]) -> bool:
        texto = str(texto).strip()[:20_000]
        if not texto or self._claude is None:
            return False
        if arquivos:
            texto += "\n\nArquivos anexados: " + json.dumps(arquivos, ensure_ascii=False)
        return self._tarefa(lambda: self._conversa.pedir(self._claude, texto, self._avisar))

    def atalho(self, nome: str, arquivo: str | None) -> bool:
        """Usa uma ferramenta direto, sem gastar uso do Claude."""
        if nome not in ATALHOS:
            return False
        ferramenta, precisa = ATALHOS[nome]

        def fazer() -> None:
            from . import servidor

            argumentos = {"modelo": arquivo} if precisa else {}
            try:
                saida = asyncio.run(servidor.mcp.call_tool(ferramenta, argumentos))
            except Exception as erro:
                texto = str(erro).removeprefix(f"Error executing tool {ferramenta}: ")
                if "configurar.cmd" in texto:
                    texto = (
                        "Falta conectar a impressora. Feche esta janela, abra o configurar.cmd na "
                        "pasta do flashforge-mcp e digite o código que aparece na tela dela."
                    )
                self._avisar({"tipo": "fim", "erro": texto})
                return
            blocos = saida[0] if isinstance(saida, tuple) else saida
            self._avisar({
                "tipo": "resultado", "id": "atalho", "erro": False,
                "textos": [b.text for b in blocos if b.type == "text"],
                "imagens": [(b.mimeType, b.data) for b in blocos if b.type == "image"],
            })
            self._avisar({"tipo": "fim", "erro": None})

        return self._tarefa(fazer)

    def parar(self) -> None:
        self._conversa.parar()

    def nova_conversa(self) -> None:
        self._conversa.nova()

    def escolher_arquivo(self) -> list[str]:
        import webview

        escolhidos = self._janela.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True, file_types=("Modelos 3D (*.stl;*.obj)",)
        )
        return [c for c in escolhidos or [] if Path(c).suffix.lower() in MODELOS]

    def abrir(self, caminho: str, onde: str) -> str | None:
        """Devolve a mensagem de erro, se houver."""
        try:
            arquivo = arquivo_permitido(caminho)
            if onde == "fatiador":
                programa = pasta_do_flash_studio() / "flash studio.exe"
                subprocess.Popen([str(programa), str(arquivo)], cwd=arquivo.parent)
            else:
                subprocess.Popen(f'explorer /select,"{arquivo}"')
        except (ErroFatiamento, OSError) as erro:
            return str(erro)
        return None

    def entrar(self) -> None:
        from . import conversa

        if caminho := conversa.localizar():
            conversa.entrar(caminho)

    def instalar(self) -> None:
        webbrowser.open(INSTALACAO)


def _ligar_arrastar(janela: Any) -> None:
    from webview.dom import DOMEventHandler

    def soltou(evento: dict) -> None:
        arquivos = (evento.get("dataTransfer") or {}).get("files") or []
        caminhos = [a.get("pywebviewFullPath") for a in arquivos]
        bons = [c for c in caminhos if c and Path(c).suffix.lower() in MODELOS]
        janela.evaluate_js(f"anexar({json.dumps(bons)}, {len(caminhos)})")

    janela.dom.document.events.dragover += DOMEventHandler(lambda _: None, True, True, debounce=500)
    janela.dom.document.events.drop += DOMEventHandler(soltou, True, True)


# --- Botão ---------------------------------------------------------------------------------------


def desenhar_botao(escala: float, estado: str, aceso: bool, quadro: int = 0):
    """Imagem do botão. Desenhada quatro vezes maior e reduzida, para as bordas saírem lisas."""
    from PIL import Image, ImageDraw, ImageFont

    from .desenho import fonte_do_windows

    k = 4 * escala
    imagem = Image.new("RGB", (round(104 * k), round(30 * k)), AZUL_CLARO if aceso else AZUL)
    lapis = ImageDraw.Draw(imagem)
    cx, cy = 18 * k, 15 * k
    if estado == "pensando":
        for i in range(3):
            raio = (2.6 if i == quadro % 3 else 1.7) * k
            x = (11 + i * 7) * k
            lapis.ellipse((x - raio, cy - raio, x + raio, cy + raio), fill="white")
    else:
        # Uma faísca de quatro pontas e outra menor ao lado.
        for x, y, r in ((cx - 1 * k, cy + 1 * k, 7 * k), (cx + 6 * k, cy - 6 * k, 3 * k)):
            f = r * 0.28
            lapis.polygon(
                [(x, y - r), (x + f, y - f), (x + r, y), (x + f, y + f),
                 (x, y + r), (x - f, y + f), (x - r, y), (x - f, y - f)],
                fill="white",
            )
    fonte = fonte_do_windows()
    letra = (ImageFont.truetype(str(fonte), round(13 * k)) if fonte
             else ImageFont.load_default(round(13 * k)))
    lapis.text((34 * k, cy), "Claude", fill="white", font=letra, anchor="lm")
    if estado == "novidade":
        lapis.ellipse((90 * k, 4 * k, 98 * k, 12 * k), fill="#ffb020")
    return imagem.resize((round(104 * escala), round(30 * escala)), Image.LANCZOS)


def lugar_padrao(largura: int, escala: float) -> tuple[int, int]:
    """Distância até a direita e o topo da janela, em pixels sem escala.

    Fica na faixa das abas, à esquerda de "Slice plate". Em janelas estreitas, desce para não
    cobrir as abas.
    """
    return (345, 44) if largura / escala >= 960 else (20, 92)


class Botao:
    """Botão em tkinter, inteiro na sua própria thread."""

    def __init__(self, ao_clicar, ao_sair, api: Api) -> None:
        self._clicar, self._sair, self._api = ao_clicar, ao_sair, api
        self.fila: queue.Queue[str] = queue.Queue()
        self.estado, self._aceso, self._quadro = "pronto", False, 0
        self._alvo: int | None = None
        self._visivel = False
        self._desenhado: tuple | None = None
        self._procurar = self._sem_conexao = 0.0
        self.retangulo = (0, 0, 0, 0)
        self.aberta = lambda: False
        self.pedidos = 0  # Janela de pedidos, quando já existe.
        self._por_cima = True

    def rodar(self) -> None:
        import ctypes
        import tkinter as tk

        import win32con
        import win32gui

        from . import janela

        janela.usar_pixels_reais()
        self._raiz = raiz = tk.Tk()
        raiz.withdraw()
        raiz.overrideredirect(True)
        raiz.title("Claude no Flash Studio")
        self._rotulo = tk.Label(raiz, bd=0, cursor="hand2")
        self._rotulo.pack()
        raiz.update_idletasks()
        self.hwnd = win32gui.GetParent(raiz.winfo_id()) or raiz.winfo_id()
        estilo = win32gui.GetWindowLong(self.hwnd, win32con.GWL_EXSTYLE)
        # Não rouba o foco do fatiador nem aparece na barra de tarefas.
        win32gui.SetWindowLong(
            self.hwnd, win32con.GWL_EXSTYLE,
            estilo | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW,
        )
        redondo = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(self.hwnd), 33, ctypes.byref(redondo), 4
        )

        menu = tk.Menu(raiz, tearoff=False)
        menu.add_command(label="Voltar ao lugar original", command=self._voltar)
        menu.add_separator()
        menu.add_command(label="Fechar por agora", command=self._sair)
        menu.add_command(label="Não abrir mais sozinho", command=self._desligar)
        self._rotulo.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        self._rotulo.bind("<Enter>", lambda _: self._acender(True))
        self._rotulo.bind("<Leave>", lambda _: self._acender(False))
        self._rotulo.bind("<ButtonPress-1>", self._pegar)
        self._rotulo.bind("<B1-Motion>", self._arrastar)
        self._rotulo.bind("<ButtonRelease-1>", self._soltar)
        self._arraste: list | None = None
        self._passo()
        raiz.mainloop()

    def _acender(self, aceso: bool) -> None:
        self._aceso = aceso

    def _voltar(self) -> None:
        guardar_preferencias(lugar=None)

    def _desligar(self) -> None:
        guardar_preferencias(ativo=False)
        self._sair()

    def _pegar(self, e) -> None:
        self._arraste = [e.x_root, e.y_root, self.retangulo[0], self.retangulo[1], False]

    def _arrastar(self, e) -> None:
        if self._arraste is None:
            return
        x0, y0, bx, by, _ = self._arraste
        if self._arraste[4] or abs(e.x_root - x0) + abs(e.y_root - y0) > 6:
            self._arraste[4] = True
            self._mover(bx + e.x_root - x0, by + e.y_root - y0)

    def _soltar(self, _) -> None:
        import win32gui

        from . import janela

        arraste, self._arraste = self._arraste, None
        if arraste is None:
            return
        if not arraste[4]:
            self._clicar()
        elif self._alvo and win32gui.IsWindow(self._alvo):
            _, topo, direita, _ = win32gui.GetWindowRect(self._alvo)
            k = janela.escala(self._alvo)
            guardar_preferencias(
                lugar=[round((direita - self.retangulo[2]) / k), round((self.retangulo[1] - topo) / k)]
            )

    def _mover(self, x: int, y: int) -> None:
        import win32con
        import win32gui

        largura, altura = self._tamanho
        self.retangulo = (x, y, x + largura, y + altura)
        win32gui.SetWindowPos(
            self.hwnd, win32con.HWND_TOPMOST, x, y, largura, altura,
            win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW,
        )

    def _pintar(self, escala: float) -> None:
        from PIL import ImageTk

        quadro = int(time.monotonic() * 3) % 3 if self.estado == "pensando" else 0
        como = (escala, self.estado, self._aceso, quadro)
        if como != self._desenhado:
            self._desenhado = como
            imagem = desenhar_botao(*como)
            self._tamanho = imagem.size
            self._foto = ImageTk.PhotoImage(imagem, master=self._raiz)
            self._rotulo.configure(image=self._foto)

    def _passo(self) -> None:
        try:
            self._acompanhar()
        except Exception:
            # A janela do fatiador pode fechar no meio da conta. A próxima volta corrige.
            self._alvo = None
        self._raiz.after(120, self._passo)

    def _acompanhar(self) -> None:
        import win32con
        import win32gui
        import win32process

        from . import janela

        while not self.fila.empty():
            self.estado = self.fila.get()
        agora = time.monotonic()
        if agora >= self._procurar:
            self._procurar = agora + 1
            self._alvo = janela.achar()
            self._api._projeto = janela.projeto(self._alvo) if self._alvo else ""
            if conexoes_vivas() or self.aberta():
                self._sem_conexao = agora
            elif agora - self._sem_conexao > 15:
                self._sair()
                return

        frente = win32gui.GetForegroundWindow()
        dono = win32process.GetWindowThreadProcessId(frente)[1] if frente else 0
        alvo = self._alvo
        mostrar = bool(
            alvo and win32gui.IsWindow(alvo) and not win32gui.IsIconic(alvo)
            and dono in (os.getpid(), win32process.GetWindowThreadProcessId(alvo)[1])
        )
        if self.pedidos and self.aberta() and mostrar != self._por_cima:
            # Acompanha o fatiador, mas não cobre os outros programas.
            self._por_cima = mostrar
            ordem = win32con.HWND_TOPMOST if mostrar else win32con.HWND_NOTOPMOST
            win32gui.SetWindowPos(
                self.pedidos, ordem, 0, 0, 0, 0,
                win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE,
            )
        if not mostrar:
            if self._visivel:
                self._raiz.withdraw()
                win32gui.ShowWindow(self.hwnd, 0)
                self._visivel = False
            return
        k = janela.escala(alvo)
        self._pintar(k)
        if self._arraste is None:
            esquerda, topo, direita, base = win32gui.GetWindowRect(alvo)
            dx, dy = preferencias().get("lugar") or lugar_padrao(direita - esquerda, k)
            largura, altura = self._tamanho
            x = min(max(direita - round(dx * k) - largura, esquerda), direita - largura)
            y = min(max(topo + round(dy * k), topo), base - altura)
            if not self._visivel:
                self._raiz.deiconify()
            if not self._visivel or (x, y) != self.retangulo[:2]:
                self._mover(x, y)
        self._visivel = True


# --- Programa ------------------------------------------------------------------------------------


def main() -> None:
    import win32api
    import win32event
    import win32gui
    import winerror

    # Um painel por usuário, mesmo com vários MCPs abertos.
    trava = win32event.CreateMutex(None, False, "Local\\flashforge-mcp-painel")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        return

    import webview

    from . import janela

    janela.usar_pixels_reais()
    api = Api()
    html = Path(__file__).with_name("painel.html").read_text(encoding="utf-8")
    tela = webview.create_window(
        "Claude no Flash Studio", html=html, js_api=api, width=430, height=720,
        min_size=(360, 480), hidden=True, on_top=True, text_select=True, background_color="#f6f8fa",
    )
    api._janela = tela
    aberta = threading.Event()
    saindo = threading.Event()

    def alternar() -> None:
        def fazer() -> None:
            if aberta.is_set():
                aberta.clear()
                tela.hide()
                return
            aberta.set()
            tela.show()
            hwnd = win32gui.FindWindow(None, "Claude no Flash Studio · pedidos")
            botao.pedidos = hwnd
            _encostar(hwnd, botao.retangulo)
            botao.fila.put("pensando" if api._ocupado.locked() else "pronto")
            tela.evaluate_js("aoAbrir()")

        # O tkinter não pode esperar a outra janela responder.
        threading.Thread(target=fazer, daemon=True).start()

    def sair() -> None:
        saindo.set()
        threading.Thread(target=lambda: (api.parar(), tela.destroy()), daemon=True).start()

    def ao_fechar() -> bool:
        if saindo.is_set():
            return True
        aberta.clear()
        threading.Thread(target=tela.hide, daemon=True).start()
        return False

    botao = Botao(alternar, sair, api)
    botao.aberta = aberta.is_set

    def mudou(estado: str) -> None:
        novidade = estado == "pronto" and not aberta.is_set()
        botao.fila.put("novidade" if novidade else estado)

    api._ao_mudar = mudou
    tela.events.closing += ao_fechar
    tela.events.loaded += lambda: _ligar_arrastar(tela)

    def ao_iniciar() -> None:
        tela.set_title("Claude no Flash Studio · pedidos")
        botao.rodar()

    webview.start(ao_iniciar)
    del trava
    os._exit(0)  # A thread do tkinter não tem um encerramento limpo fora dela.


def _encostar(hwnd: int, botao: tuple[int, int, int, int]) -> None:
    """Põe a janela logo abaixo do botão, sem sair do monitor."""
    import win32api
    import win32con
    import win32gui

    from . import janela

    if not hwnd:
        return
    janela.usar_pixels_reais()
    esquerda, topo, direita, base = win32gui.GetWindowRect(hwnd)
    largura, altura = direita - esquerda, base - topo
    monitor = win32api.MonitorFromPoint((botao[0], botao[1]), win32con.MONITOR_DEFAULTTONEAREST)
    m_esq, m_topo, m_dir, m_base = win32api.GetMonitorInfo(monitor)["Work"]
    altura = min(altura, m_base - m_topo - 16)
    x = min(max(botao[0], m_esq + 8), m_dir - largura - 8)
    y = min(botao[3] + 8, m_base - altura - 8)
    win32gui.SetWindowPos(hwnd, 0, x, max(y, m_topo + 8), largura, altura, win32con.SWP_NOZORDER)


if __name__ == "__main__":
    main()
