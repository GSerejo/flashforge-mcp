"""Botão e janela do Flash Studio, sem abrir janela nenhuma."""

import io
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from flashforge_mcp import conversa, painel, servidor
from flashforge_mcp.perfis import ErroFatiamento

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Só no Windows")
FALSO = [sys.executable, str(Path(__file__).with_name("claude_falso.py"))]


@pytest.fixture(autouse=True)
def casa(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    return tmp_path


def pedir(texto, c=None):
    avisos = []
    (c or conversa.Conversa()).pedir(FALSO, texto, avisos.append)
    return avisos


def test_conversa_completa_e_retomada():
    c = conversa.Conversa()
    avisos = pedir('Olá "aspas" & ção', c)
    falado = "".join(a["texto"] for a in avisos if a["tipo"] == "texto")
    assert 'Olá "aspas" & ção' in falado and "retomada: `None`" in falado
    assert [a["nome"] for a in avisos if a["tipo"] == "ferramenta"] == ["fatiar"]
    assert avisos[-1] == {"tipo": "fim", "sessao": "s1", "erro": None}
    assert "retomada: `s1`" in "".join(a.get("texto", "") for a in pedir("de novo", c))
    c.nova()
    assert c.sessao is None


def test_erros_da_conversa_sempre_terminam():
    assert "Not logged in" in pedir("sem login")[-1]["erro"]
    assert "faltou alguma coisa" in pedir("quebra")[-1]["erro"]
    avisos = []
    conversa.Conversa().pedir([r"C:\nao\existe.exe"], "oi", avisos.append)
    assert len(avisos) == 1 and avisos[0]["erro"]


def test_parar_interrompe():
    c, avisos = conversa.Conversa(), []
    t = threading.Thread(target=c.pedir, args=(FALSO, "demora", avisos.append))
    t.start()
    time.sleep(1)
    c.parar()
    t.join(10)
    assert not t.is_alive() and avisos[-1]["erro"] == "Interrompido."


def test_claude_so_recebe_as_ferramentas_do_projeto():
    a = conversa.argumentos(None)
    assert a[a.index("--tools") + 1] == "" and "--strict-mcp-config" in a
    assert a[a.index("--permission-mode") + 1] == "dontAsk"
    permitidas = a[a.index("--allowedTools") + 1].split(",")
    assert all(f.startswith("mcp__flashforge__") for f in permitidas)
    import asyncio
    existentes = {f.name for f in asyncio.run(servidor.mcp.list_tools())}
    assert set(conversa.FERRAMENTAS) == existentes


def test_ambiente_nao_leva_segredos(monkeypatch):
    for nome in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR"):
        monkeypatch.setenv(nome, "x")
    limpo = conversa.ambiente()
    assert "ANTHROPIC_API_KEY" not in limpo and "CLAUDE_CODE_OAUTH_TOKEN" not in limpo
    assert limpo["CLAUDE_CONFIG_DIR"] == "x" and "PATH" in {k.upper() for k in limpo}


def test_cartao():
    c = painel.cartao(
        [json.dumps({"tempo": "9m", "filamento_g": 4.17, "avisos": ["a"], "arquivo_stl": r"C:\x\y.stl"}),
         "texto solto"],
        [("image/png", "AAAA"), ("text/html", "BBBB")])
    assert ["Filamento", "4,2 g"] in c["linhas"] and c["avisos"] == ["a"]
    assert c["arquivos"][0]["nome"] == "y.stl" and c["imagens"] == ["data:image/png;base64,AAAA"]


def test_so_abre_arquivos_do_projeto(casa):
    pasta = casa / "Flashforge MCP"
    pasta.mkdir()
    for nome in ("a.stl", "a.exe"):
        (pasta / nome).touch()
    (casa / "fora.stl").touch()
    assert painel.arquivo_permitido(str(pasta / "a.stl")).name == "a.stl"
    for ruim in (pasta / "a.exe", casa / "fora.stl", pasta / ".." / "fora.stl", pasta / "sumiu.stl"):
        with pytest.raises(ErroFatiamento):
            painel.arquivo_permitido(str(ruim))


def test_conexoes_mortas_somem(casa):
    pasta = casa / "Flashforge MCP" / ".painel" / "conexoes"
    pasta.mkdir(parents=True)
    (pasta / str(os.getpid())).touch()
    (pasta / "999999999").touch()
    assert painel.conexoes_vivas() == 1 and len(list(pasta.iterdir())) == 1


@pytest.mark.parametrize("prefs,variavel,abre", [({}, None, 1), ({"ativo": False}, None, 0), ({}, "0", 0)])
def test_anuncio_respeita_a_escolha(monkeypatch, prefs, variavel, abre):
    abertos = []
    monkeypatch.setattr(painel, "abrir_processo", lambda: abertos.append(1))
    monkeypatch.setattr(painel.atexit, "register", lambda *a, **k: None)
    monkeypatch.delenv("FLASHFORGE_PAINEL", raising=False)
    if variavel:
        monkeypatch.setenv("FLASHFORGE_PAINEL", variavel)
    if prefs:
        painel.guardar_preferencias(**prefs)
    painel.anunciar()
    assert len(abertos) == abre


def test_falha_do_painel_nao_derruba_o_mcp(monkeypatch):
    def falhar():
        raise OSError
    monkeypatch.setattr(painel, "abrir_processo", falhar)
    monkeypatch.setattr(painel.atexit, "register", lambda *a, **k: None)
    monkeypatch.delenv("FLASHFORGE_PAINEL", raising=False)
    painel.anunciar()


@pytest.mark.parametrize("escala", [1, 1.5, 2])
def test_botao(escala):
    for estado in ("pronto", "pensando", "novidade"):
        assert painel.desenhar_botao(escala, estado, False).size == (104 * escala, 30 * escala)


def test_ver_fatiador_sem_janela(monkeypatch):
    from flashforge_mcp import janela
    monkeypatch.setattr(janela, "achar", lambda: None)
    with pytest.raises(ErroFatiamento, match="não está aberto"):
        janela.fotografar()


def test_ver_fatiador_real():
    from flashforge_mcp import janela
    alvo = janela.achar()
    if not alvo or janela.win32gui.IsIconic(alvo):
        pytest.skip("Flash Studio fechado")
    assert min(Image.open(io.BytesIO(janela.fotografar())).size) > 200
