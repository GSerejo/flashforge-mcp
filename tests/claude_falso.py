"""Imita o Claude Code: lê o pedido da entrada padrão e responde em stream-json."""

import json
import sys
import time


def diga(**evento):
    print(json.dumps(evento), flush=True)


def parte(**evento):
    diga(type="stream_event", event=evento, parent_tool_use_id=None)


def texto(t):
    parte(type="content_block_start", content_block={"type": "text"})
    for i in range(0, len(t), 9):
        parte(type="content_block_delta", delta={"type": "text_delta", "text": t[i : i + 9]})


pedido = sys.stdin.buffer.read().decode("utf-8")
retomada = sys.argv[sys.argv.index("--resume") + 1] if "--resume" in sys.argv else None
diga(type="system", subtype="init", session_id="s1")
if "demora" in pedido:
    time.sleep(60)
if "sem login" in pedido:
    diga(type="result", is_error=True, result="Not logged in · Please run /login", session_id="x")
    sys.exit(1)
if "quebra" in pedido:
    sys.exit("faltou alguma coisa")
texto(f"Você pediu: **{pedido.splitlines()[0]}**\n\n- retomada: `{retomada}`\n- <img src=x onerror=alert(1)>")
parte(type="content_block_start",
      content_block={"type": "tool_use", "id": "t1", "name": "mcp__flashforge__fatiar"})
dados = {"tempo": "9m 25s", "filamento_g": 4.17, "camadas": 21, "medidas_modelo_mm": [70, 22, 4.3],
         "avisos": ["Aviso de teste."], "arquivo_gcode": r"C:\fora\x.gcode"}
diga(type="user", parent_tool_use_id=None, message={"content": [{
    "type": "tool_result", "tool_use_id": "t1", "content": [
        {"type": "text", "text": json.dumps(dados)},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KGgo="}},
    ]}]})
texto("Pronto. | não é tabela\n\n| Ajuste | Valor |\n|---|---|\n| Paredes | 3 |")
diga(type="result", is_error=False, result="ok", session_id="s1")
