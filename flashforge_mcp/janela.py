"""Acha e fotografa a janela do Flash Studio. Nada aqui clica, digita ou altera o programa."""

import ctypes
import io
from ctypes import wintypes
from pathlib import Path

import win32gui
import win32process
import win32ui
from PIL import Image

from .perfis import ErroFatiamento

PROGRAMA = "flash studio.exe"
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
_user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
_user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
_user32.GetDpiForWindow.argtypes = [wintypes.HWND]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]


def usar_pixels_reais() -> None:
    """Faz esta thread trabalhar com pixels de verdade, sem a escala do Windows."""
    _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))


def programa_do_processo(pid: int) -> str:
    processo = _kernel32.OpenProcess(0x1000, False, pid)
    if not processo:
        return ""
    try:
        tamanho = wintypes.DWORD(1024)
        nome = ctypes.create_unicode_buffer(tamanho.value)
        if not _kernel32.QueryFullProcessImageNameW(processo, 0, nome, ctypes.byref(tamanho)):
            return ""
        return Path(nome.value).name.casefold()
    finally:
        _kernel32.CloseHandle(processo)


def processo_vivo(pid: int) -> bool:
    processo = _kernel32.OpenProcess(0x100000, False, pid)
    if not processo:
        return False
    try:
        return _kernel32.WaitForSingleObject(processo, 0) == 0x102
    finally:
        _kernel32.CloseHandle(processo)


def achar() -> int | None:
    """Janela principal do Flash Studio, ou None. Com várias abertas, a que está mais à frente."""
    achadas: list[int] = []

    def olhar(janela: int, _) -> bool:
        if (
            win32gui.IsWindowVisible(janela)
            and not win32gui.GetWindow(janela, 4)
            and win32gui.GetWindowText(janela).endswith("Flash Studio")
            and programa_do_processo(win32process.GetWindowThreadProcessId(janela)[1]) == PROGRAMA
        ):
            achadas.append(janela)
        return True

    win32gui.EnumWindows(olhar, None)
    return achadas[0] if achadas else None


def projeto(janela: int) -> str:
    """Nome do projeto aberto, tirado do título."""
    titulo = win32gui.GetWindowText(janela).removesuffix("Flash Studio").rstrip(" -")
    return titulo.removeprefix("*")[:80]


def escala(janela: int) -> float:
    return (_user32.GetDpiForWindow(janela) or 96) / 96


def fotografar() -> bytes:
    """PNG só da janela do Flash Studio, mesmo com outra na frente."""
    usar_pixels_reais()
    janela = achar()
    if janela is None:
        raise ErroFatiamento("O Flash Studio não está aberto.")
    if win32gui.IsIconic(janela):
        raise ErroFatiamento("O Flash Studio está minimizado. Abra a janela dele e tente de novo.")
    esquerda, topo, direita, base = win32gui.GetWindowRect(janela)
    largura, altura = direita - esquerda, base - topo
    origem = win32gui.GetWindowDC(janela)
    tela = win32ui.CreateDCFromHandle(origem)
    memoria = tela.CreateCompatibleDC()
    mapa = win32ui.CreateBitmap()
    try:
        mapa.CreateCompatibleBitmap(tela, largura, altura)
        memoria.SelectObject(mapa)
        if not _user32.PrintWindow(janela, memoria.GetSafeHdc(), 2):
            raise ErroFatiamento("O Windows não deixou ver a janela do Flash Studio.")
        imagem = Image.frombuffer(
            "RGB", (largura, altura), mapa.GetBitmapBits(True), "raw", "BGRX", 0, 1
        )
    finally:
        win32gui.DeleteObject(mapa.GetHandle())
        memoria.DeleteDC()
        tela.DeleteDC()
        win32gui.ReleaseDC(janela, origem)
    imagem.thumbnail((1920, 1920))
    saida = io.BytesIO()
    imagem.save(saida, "PNG", optimize=True)
    return saida.getvalue()
