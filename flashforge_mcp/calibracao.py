"""Testes de calibração e os valores que o usuário escolheu a partir deles.

Cada teste é uma peça fatiada pelo Flash Studio em que um único valor muda por andar ou por placa.
A mudança é feita no G-code pronto e conferida em seguida.
"""

import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

import trimesh
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from . import criacao, fatiador, perfis
from .perfis import ErroFatiamento, primeiro

Tipo = Literal["temperatura", "vazao", "avanco_pressao", "fluxo", "retracao", "folga"]
Bico = Literal["0.25", "0.4", "0.6", "0.8"]
BASE = 1.0
AREA_FILAMENTO = math.pi * (1.75 / 2) ** 2
VELOCIDADE_MAXIMA = 500.0


@dataclass(frozen=True)
class Teste:
    campo: str
    unidade: str
    limites: tuple[float, float]
    casas: int
    observar: str


TESTES: dict[str, Teste] = {
    "temperatura": Teste(
        "temperatura_c", "°C", (150, 300), 0,
        "Compare os andares: ponte reta, rampa lisa, poucos fios e números nítidos. Tente quebrar "
        "a peça com a mão: entre os andares bonitos, prefira o mais resistente.",
    ),
    "vazao": Teste(
        "vazao_max_mm3_s", "mm³/s", (1, 45), 1,
        "Suba pela parede e ache onde ela fica fosca, falhada ou fina. Fique com cerca de 85% do "
        "último andar bom. Pare a impressão se o extrusor começar a estalar.",
    ),
    "avanco_pressao": Teste(
        "avanco_pressao", "", (0, 0.2), 3,
        "Olhe os quatro cantos. Canto inchado pede valor maior; canto falhado ou arredondado pede "
        "menor. Escolha o andar com cantos retos e parede uniforme.",
    ),
    "fluxo": Teste(
        "fluxo", "", (0.8, 1.2), 2,
        "Passe o dedo no topo de cada placa e olhe contra a luz. Sulcos entre as linhas são pouco "
        "material; rebarba e aspereza são excesso. Escolha a mais lisa.",
    ),
    "retracao": Teste(
        "retracao_mm", "mm", (0, 3), 2,
        "Procure fios entre as duas colunas. Escolha o menor valor sem fios. Se todos tiverem "
        "fios, o filamento pode estar úmido ou quente demais.",
    ),
    "folga": Teste(
        "folga_mm", "mm por lado", (0.05, 1), 2,
        "Gire cada pino com uma chave de fenda. O menor valor que gira serve para encaixe justo; "
        "o seguinte, para peças que se movem.",
    ),
}
# Cada teste depende dos anteriores.
ORDEM = list(TESTES)


class Valores(BaseModel):
    """Resultados escolhidos pelo usuário. Preencha só o que foi testado."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    temperatura_c: int | None = Field(None, ge=150, le=300)
    vazao_max_mm3_s: float | None = Field(None, ge=1, le=45)
    avanco_pressao: float | None = Field(None, ge=0, le=0.2)
    fluxo: float | None = Field(None, ge=0.8, le=1.2, description="1.0 = 100%")
    retracao_mm: float | None = Field(None, ge=0, le=3)
    folga_mm: float | None = Field(None, ge=0.05, le=1, description="Por lado")


Campo = Literal[
    "temperatura_c", "vazao_max_mm3_s", "avanco_pressao", "fluxo", "retracao_mm", "folga_mm"
]


# --- Valores guardados ---------------------------------------------------------------------------


def _arquivo() -> Path:
    return Path.home() / "Flashforge MCP" / "calibracoes.json"


def _ler() -> dict[str, dict[str, Any]]:
    try:
        dados = json.loads(_arquivo().read_text(encoding="utf-8"))
        if not isinstance(dados, dict) or not all(isinstance(v, dict) for v in dados.values()):
            raise ValueError
        return dados
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as erro:
        raise ErroFatiamento(f"Não consegui ler {_arquivo()}. Corrija ou renomeie o arquivo.") from erro


def _chave(filamento: str, bico: str) -> str:
    return f"{filamento} | bico {bico}"


def guardada(filamento: str, bico: str) -> dict[str, Any]:
    """Valores válidos para este filamento e bico. O arquivo pode ter sido editado à mão."""
    bruto = {k: v for k, v in _ler().get(_chave(filamento, bico), {}).items() if k != "data"}
    try:
        return Valores(**bruto).model_dump(exclude_none=True)
    except ValueError as erro:
        raise ErroFatiamento(
            f"A calibração de {filamento} em {_arquivo()} tem um valor inválido."
        ) from erro


def _perfil(filamento: str, bico: str) -> dict[str, Any]:
    return perfis.escolher("filament", bico, filamento, "Flashforge PLA Basic")


def guardar(filamento: str, bico: str, valores: Valores, remover: Iterable[str]) -> dict[str, Any]:
    perfil = _perfil(filamento, bico)
    novos = valores.model_dump(exclude_none=True)
    remover = set(remover)
    if not novos and not remover:
        raise ErroFatiamento("Informe ao menos um valor para guardar ou remover.")
    if repetidos := remover & set(novos):
        raise ErroFatiamento("Guardar e remover ao mesmo tempo: " + ", ".join(sorted(repetidos)))
    if (t := novos.get("temperatura_c")) is not None:
        fatiador.conferir_temperatura(perfil, t)
    todos = _ler()
    antes = guardada(perfil["name"], bico)
    depois = {k: v for k, v in (antes | novos).items() if k not in remover}
    chave = _chave(perfil["name"], bico)
    todos.pop(chave, None)
    if depois:
        todos[chave] = depois | {"data": date.today().isoformat()}
    destino = _arquivo()
    destino.parent.mkdir(exist_ok=True)
    provisorio = destino.with_suffix(".tmp")
    provisorio.write_text(json.dumps(todos, ensure_ascii=False, indent=2), encoding="utf-8")
    provisorio.replace(destino)
    return {"filamento": perfil["name"], "bico": bico, "antes": antes, "agora": depois}


def ver(filamento: str | None, bico: str) -> dict[str, Any]:
    """Tudo o que foi guardado e, para um filamento, o próximo teste."""
    dados: dict[str, Any] = {"guardadas": _ler(), "ordem_sugerida": ORDEM}
    if filamento:
        perfil = _perfil(filamento, bico)
        feito = guardada(perfil["name"], bico)
        dados |= {
            "filamento": perfil["name"],
            "bico": bico,
            "valores_do_perfil": {
                "temperatura_c": primeiro(perfil.get("nozzle_temperature")),
                "vazao_max_mm3_s": primeiro(perfil.get("filament_max_volumetric_speed")),
                "avanco_pressao": primeiro(perfil.get("pressure_advance")),
                "fluxo": primeiro(perfil.get("filament_flow_ratio")),
            },
            "calibrado": feito,
            "proximo_teste": next((t for t in ORDEM if TESTES[t].campo not in feito), None),
        }
    return dados


# --- Peças ---------------------------------------------------------------------------------------


_FORMAS = TypeAdapter(list[criacao.Forma])


def _montar(formas: list[dict]) -> trimesh.Trimesh:
    return criacao.criar(_FORMAS.validate_python(formas))[0]


def _rotulo(tipo: str, valor: float) -> str:
    if tipo == "fluxo":
        return f"{valor * 100:.0f}"
    casas = {"avanco_pressao": 3, "retracao": 2, "folga": 2, "vazao": 1}.get(tipo, 0)
    texto = f"{valor:.{casas}f}"
    return texto.rstrip("0").rstrip(".") if casas else texto


def _placa(texto: str, x: float, y: float, z: float, letra: float) -> dict:
    """Texto em relevo numa parede virada para a frente (-Y)."""
    return {
        "tipo": "texto", "texto": texto, "altura_letra": letra, "espessura": 0.9,
        "rotacao": (90, 0, 0), "posicao": (x, y + 0.3, z),
    }


def altura_do_andar(tipo: str, bico: str) -> float:
    return 10.0 if tipo == "temperatura" else max(5.0, round(float(bico) * 12, 1))


def pecas(tipo: str, valores: list[float], bico: str) -> list[trimesh.Trimesh]:
    andar = altura_do_andar(tipo, bico)
    n, letra = len(valores), andar * 0.62
    textos = [_rotulo(tipo, v) for v in valores]
    if tipo == "temperatura":
        formas = [{"tipo": "caixa", "tamanho": (80, 34, BASE), "raio_cantos": 4}]
        for i, texto in enumerate(textos):
            z = BASE + i * andar
            formas += [
                {"tipo": "caixa", "tamanho": (14, 10, andar + 0.01), "posicao": (-23, 0, z - 0.01)},
                {"tipo": "caixa", "tamanho": (10, 10, andar + 0.01), "posicao": (25, 0, z - 0.01)},
                {"tipo": "caixa", "tamanho": (60, 10, 2), "posicao": (0, 0, z + andar - 2)},
                {"tipo": "extrusao", "altura": 10, "rotacao": (90, 0, 0), "posicao": (29.9, 5, z),
                 "pontos": [(0, andar - 7), (7, andar), (0, andar)]},
                _placa(texto, -23, -5, z + andar / 2, 5),
            ]
        return [_montar(formas)]
    if tipo in ("vazao", "avanco_pressao"):
        lado = 80 if tipo == "vazao" else 60
        formas = [{"tipo": "caixa", "tamanho": (lado, lado, BASE + n * andar)}]
        formas += [
            _placa(t, 0, -lado / 2, BASE + (i + 0.5) * andar, letra) for i, t in enumerate(textos)
        ]
        return [_montar(formas)]
    if tipo == "retracao":
        formas = [
            {"tipo": "caixa", "tamanho": (80, 30, BASE), "raio_cantos": 4},
            {"tipo": "caixa", "tamanho": (16, 10, n * andar + 0.5), "posicao": (-26, 0, 0.5)},
            {"tipo": "cilindro", "diametro": 10, "altura": n * andar + 0.5, "posicao": (28, 0, 0.5)},
        ]
        formas += [
            _placa(t, -26, -5, BASE + (i + 0.5) * andar, letra) for i, t in enumerate(textos)
        ]
        return [_montar(formas)]
    if tipo == "fluxo":
        return [
            _montar([
                {"tipo": "caixa", "tamanho": (28, 28, 2)},
                {"tipo": "caixa", "tamanho": (28, 11, 1), "posicao": (0, -19.4, 0)},
                {"tipo": "texto", "texto": t, "altura_letra": 6.5, "espessura": 0.9,
                 "posicao": (0, -19.6, 0.8)},
            ])
            for t in textos
        ]
    # Folga: pinos impressos já dentro dos furos. Os chanfros evitam que a primeira camada cole.
    passo, alto = 20.0, 8.0
    formas = [{"tipo": "caixa", "tamanho": (n * passo, 32, alto), "raio_cantos": 3}]
    pinos = []
    for i, (valor, texto) in enumerate(zip(valores, textos, strict=True)):
        x = (i - (n - 1) / 2) * passo
        furo = 12 + 2 * valor
        formas += [
            {"tipo": "cilindro", "diametro": furo, "altura": alto + 2, "posicao": (x, 6, -1),
             "operacao": "subtrair"},
            {"tipo": "cilindro", "diametro": furo + 1.6, "diametro_topo": furo, "altura": 0.8,
             "posicao": (x, 6, 0), "operacao": "subtrair"},
            {"tipo": "texto", "texto": texto, "altura_letra": 5, "espessura": 0.9,
             "posicao": (x, -9, alto - 0.3)},
        ]
        pinos += [
            {"tipo": "cilindro", "diametro": 10.8, "diametro_topo": 12, "altura": 0.6,
             "posicao": (x, 6, 0)},
            {"tipo": "cilindro", "diametro": 12, "altura": alto - 0.6, "posicao": (x, 6, 0.6)},
        ]
    pinos += [
        {"tipo": "caixa", "tamanho": (9, 1.6, 4), "operacao": "subtrair",
         "posicao": ((i - (n - 1) / 2) * passo, 6, alto - 2.5)}
        for i in range(n)
    ]
    return [_montar(formas + pinos)]


# --- Mudanças no G-code --------------------------------------------------------------------------

_NUMERO = r"([-+]?\d*\.?\d+)"
_EIXO = {e: re.compile(rf"\b{e}{_NUMERO}") for e in "XYZEF"}
_SO_EXTRUSOR = re.compile(rf"^G1 E{_NUMERO}( F{_NUMERO})?\s*$")
_FIM = "; EXECUTABLE_BLOCK_END"


def _ler_eixo(linha: str, eixo: str) -> float | None:
    achado = _EIXO[eixo].search(linha)
    return float(achado[1]) if achado else None


def _num(valor: float, casas: int = 5) -> str:
    return f"{valor:.{casas}f}".rstrip("0").rstrip(".") or "0"


def _andar(z: float, z_anterior: float, andar: float) -> int:
    """Andar em que fica o meio da camada."""
    return max(int(((z + z_anterior) / 2 - BASE) // andar), 0)


def aplicar_por_andar(texto: str, tipo: str, valores: list[float], andar: float) -> str:
    """Troca temperatura, avanço, retração ou velocidade conforme a altura.

    A primeira camada fica como está, para não atrapalhar a aderência.
    """
    saida: list[str] = []
    camada, atual = 0, None
    x = y = 0.0
    z = recolhido = 0.0
    velocidade = None
    terminou = False
    for linha in texto.split("\n"):
        linha = linha.rstrip("\r")
        if linha.startswith(_FIM) or linha.startswith("; filament end gcode"):
            terminou = True
        if linha == ";LAYER_CHANGE":
            camada += 1
        if terminou or not camada:
            saida.append(linha)
            continue
        if linha.startswith(";Z:"):
            z, z_anterior = float(linha[3:]), z
            novo = valores[min(_andar(z, z_anterior, andar), len(valores) - 1)]
            saida.append(linha)
            if camada > 1 and novo != atual:
                atual = novo
                if tipo == "temperatura":
                    saida.append(f"M104 S{novo:.0f}")
                elif tipo == "avanco_pressao":
                    saida.append(f"SET_PRESSURE_ADVANCE ADVANCE={_num(novo, 4)}")
            continue
        if camada > 1 and tipo == "temperatura" and re.match(r"M10[49] S[1-9]", linha):
            continue
        if camada > 1 and tipo == "avanco_pressao" and linha.startswith("SET_PRESSURE_ADVANCE"):
            continue
        if tipo == "retracao" and (m := _SO_EXTRUSOR.match(linha)):
            e = float(m[1])
            if e < 0:
                recolhido += -e if atual is None else atual
                e = e if atual is None else -atual
            else:
                # Devolve exatamente o que foi recolhido, mesmo que o andar tenha mudado.
                e, recolhido = recolhido, 0.0
            linha = f"G1 E{_num(e)}{m[2] or ''}"
        elif linha.startswith("G1 "):
            nx, ny, e = _ler_eixo(linha, "X"), _ler_eixo(linha, "Y"), _ler_eixo(linha, "E")
            nx, ny = x if nx is None else nx, y if ny is None else ny
            f = _ler_eixo(linha, "F")
            if f is not None:
                velocidade = f
            distancia = math.hypot(nx - x, ny - y)
            if tipo == "vazao" and atual is not None and e and e > 0 and distancia > 0:
                alvo = min(atual * distancia / (e * AREA_FILAMENTO), VELOCIDADE_MAXIMA) * 60
                if velocidade is None or abs(alvo - velocidade) > 0.01 * alvo:
                    linha = re.sub(rf" F{_NUMERO}", "", linha) + f" F{alvo:.0f}"
                    velocidade = float(f"{alvo:.0f}")
            x, y = nx, ny
        saida.append(linha)
    return "\n".join(saida)


def aplicar_por_placa(texto: str, fatores: list[float]) -> str:
    """Multiplica o material de cada placa a partir da segunda camada."""
    saida, camada, fator = [], 0, 1.0
    for linha in texto.split("\n"):
        linha = linha.rstrip("\r")
        if linha == ";LAYER_CHANGE":
            camada += 1
        elif m := re.match(r"EXCLUDE_OBJECT_START NAME=\S*modelo_(\d+)", linha):
            fator = fatores[int(m[1])]
        elif linha.startswith("EXCLUDE_OBJECT_END"):
            fator = 1.0
        elif camada > 1 and fator != 1 and re.match(r"G[123] .*[XY]", linha):
            e = _ler_eixo(linha, "E")
            if e and e > 0:
                linha = _EIXO["E"].sub(f"E{_num(e * fator)}", linha, count=1)
        saida.append(linha)
    return "\n".join(saida)


def medir_por_andar(texto: str, tipo: str, andar: float) -> dict[int, set[float]]:
    """Lê o G-code final e devolve os valores encontrados em cada andar."""
    achados: dict[int, set[float]] = {}
    indice, camada, valor = 0, 0, None
    x = y = z = f = 0.0
    for linha in texto.split("\n"):
        if linha.startswith(_FIM) or linha.startswith("; filament end gcode"):
            break
        if linha == ";LAYER_CHANGE":
            camada += 1
        elif linha.startswith(";Z:"):
            z, z_anterior = float(linha[3:]), z
            indice = _andar(z, z_anterior, andar)
        elif tipo == "temperatura" and (m := re.match(r"M10[49] S(\d+)", linha)):
            valor = float(m[1])
        elif tipo == "avanco_pressao" and (
            m := re.match(rf"SET_PRESSURE_ADVANCE ADVANCE={_NUMERO}", linha)
        ):
            valor = float(m[1])
        elif tipo == "retracao" and (m := _SO_EXTRUSOR.match(linha)) and float(m[1]) < 0:
            valor = -float(m[1])
            if camada > 1:
                achados.setdefault(indice, set()).add(valor)
        if linha.startswith("G1 "):
            nx, ny, e = _ler_eixo(linha, "X"), _ler_eixo(linha, "Y"), _ler_eixo(linha, "E")
            f = _ler_eixo(linha, "F") or f
            nx, ny = x if nx is None else nx, y if ny is None else ny
            d = math.hypot(nx - x, ny - y)
            if camada > 1 and e and e > 0 and d > 0:
                if tipo == "vazao" and d > 5:
                    achados.setdefault(indice, set()).add(
                        round(f / 60 * e * AREA_FILAMENTO / d, 1)
                    )
                elif tipo in ("temperatura", "avanco_pressao"):
                    achados.setdefault(indice, set()).add(valor)
            x, y = nx, ny
    return achados


def material_por_placa(texto: str, quantidade: int) -> list[float]:
    """Milímetros de filamento por placa, da segunda camada em diante."""
    totais, camada, placa = [0.0] * quantidade, 0, None
    for linha in texto.split("\n"):
        if linha.startswith(";LAYER_CHANGE"):
            camada += 1
        elif m := re.match(r"EXCLUDE_OBJECT_START NAME=\S*modelo_(\d+)", linha):
            placa = int(m[1])
        elif linha.startswith("EXCLUDE_OBJECT_END"):
            placa = None
        elif placa is not None and camada > 1 and re.match(r"G[123] .*[XY]", linha):
            totais[placa] += max(_ler_eixo(linha, "E") or 0, 0)
    return totais


def _conferir(
    original: str, texto: str, tipo: str, valores: list[float], andar: float, base: float
) -> None:
    if tipo == "fluxo":
        antes = material_por_placa(original, len(valores))
        depois = material_por_placa(texto, len(valores))
        certo = all(
            a > 0 and abs(d / a - v / base) < 0.005
            for a, d, v in zip(antes, depois, valores, strict=True)
        )
    else:
        achados = medir_por_andar(texto, tipo, andar)
        folga = {"vazao": 0.03, "avanco_pressao": 1e-4}.get(tipo, 1e-3)
        certo = set(achados) == set(range(len(valores))) and all(
            abs(lido - valores[i]) <= (folga * valores[i] + 0.06 if tipo == "vazao" else folga)
            for i, lidos in achados.items()
            for lido in lidos
        )
    if not certo:
        raise ErroFatiamento("O G-code do teste não saiu como esperado, então não foi salvo.")


# --- Geração -------------------------------------------------------------------------------------


def faixa(
    tipo: str, filamento: dict, inicio: float | None, fim: float | None, passo: float | None
) -> list[float]:
    """Valores do teste. Sem pedido, parte do que o perfil do filamento usa hoje."""
    teste = TESTES[tipo]
    menor, maior = teste.limites
    if tipo == "temperatura":
        menor = float(primeiro(filamento["nozzle_temperature_range_low"]))
        maior = float(primeiro(filamento["nozzle_temperature_range_high"]))
        padrao = (maior, menor, 5.0 if maior - menor <= 40 else 10.0)
    elif tipo == "vazao":
        atual = float(primeiro(filamento["filament_max_volumetric_speed"]))
        p = max(0.5, round(atual * 0.15, 0 if atual > 7 else 1))
        a = max(menor, round(atual * 0.5, 0 if atual > 7 else 1))
        padrao = (a, min(a + 7 * p, maior), p)
    elif tipo == "fluxo":
        atual = float(primeiro(filamento["filament_flow_ratio"]))
        padrao = (max(menor, round(atual - 0.08, 2)), min(maior, round(atual + 0.08, 2)), 0.04)
    else:
        padrao = {
            "avanco_pressao": (0.0, 0.08, 0.01),
            "retracao": (0.2, 1.6, 0.2),
            "folga": (0.1, 0.5, 0.1),
        }[tipo]
    a = padrao[0] if inicio is None else inicio
    b = padrao[1] if fim is None else fim
    p = padrao[2] if passo is None else passo
    minimo = 10**-teste.casas
    if not all(map(math.isfinite, (a, b, p))) or p < minimo * 0.999:
        raise ErroFatiamento(f"O passo precisa ser de pelo menos {minimo:g} {teste.unidade}.")
    if not (menor <= a <= maior and menor <= b <= maior):
        raise ErroFatiamento(f"Use valores de {menor:g} a {maior:g} {teste.unidade}.")
    if tipo == "temperatura":
        a, b = max(a, b), min(a, b)  # Do mais quente para o mais frio.
    quantidade = int(abs(b - a) / p + 1e-6) + 1
    if not 2 <= quantidade <= 12:
        raise ErroFatiamento(f"Isso daria {quantidade} valores. Use de 2 a 12.")
    sinal = 1 if b >= a else -1
    valores = [round(a + sinal * i * p, teste.casas) for i in range(quantidade)]
    if len(set(valores)) != quantidade:
        raise ErroFatiamento("O passo é pequeno demais para este teste.")
    return valores


def _preparar(tipo: str, processo: dict, bico: str) -> dict[str, str]:
    """Ajustes de fatiamento próprios de cada teste."""
    mudar: dict[str, str] = {"enable_support": "0"}
    if tipo in ("vazao", "avanco_pressao"):
        # Só paredes, sem o freio de resfriamento, que esconderia o efeito da velocidade.
        mudar |= {
            "sparse_infill_density": "0%", "top_shell_layers": "0", "top_shell_thickness": "0",
            "wall_loops": "1" if tipo == "vazao" else "2",
        }
    if tipo == "vazao":
        mudar["outer_wall_line_width"] = _num(float(bico) * 1.5, 3)
    processo.update(mudar)
    return mudar


async def gerar(
    tipo: Tipo, bico: str, filamento: str | None,
    inicio: float | None, fim: float | None, passo: float | None,
) -> tuple[dict[str, Any], trimesh.Trimesh]:
    maquina, processo, perfil, conferir = fatiador.montar(
        fatiador.Ajustes(bico=bico, filamento=filamento)
    )
    valores = faixa(tipo, perfil, inicio, fim, passo)
    andar = altura_do_andar(tipo, bico)
    malhas = pecas(tipo, valores, bico)
    conferir |= _preparar(tipo, processo, bico)
    if tipo in ("vazao", "avanco_pressao"):
        perfil["slow_down_for_layer_cooling"] = ["0"]
    base = float(primeiro(perfil["filament_flow_ratio"]))

    original, dados = await fatiador.executar_malhas(
        malhas, (maquina, processo, perfil), conferir
    )
    texto = original
    if tipo == "fluxo":
        texto = aplicar_por_placa(original, [v / base for v in valores])
    elif tipo != "folga":
        texto = aplicar_por_andar(original, tipo, valores, andar)
    if tipo != "folga":
        _conferir(original, texto, tipo, valores, andar, base)

    destino = fatiador.destino(Path(f"calibracao_{tipo}"), dados)
    destino.write_text(texto, encoding="utf-8", newline="\n")
    teste = TESTES[tipo]
    por_andar = tipo not in ("fluxo", "folga")
    avisos = fatiador.aviso_de_bico(maquina, perfil)
    if tipo in ("avanco_pressao", "fluxo"):
        avisos.append(
            "Ao enviar, desligue a calibração de fluxo automática da impressora. Ela pode trocar "
            "os valores que este teste quer comparar."
        )
    if tipo == "vazao":
        avisos.append("O tempo informado é aproximado: as velocidades mudam depois do cálculo.")
    vista = malhas[0] if len(malhas) == 1 else _lado_a_lado(malhas)
    return {
        "arquivo_gcode": str(destino),
        "teste": tipo,
        "filamento": perfil["name"],
        "bico": bico,
        "tempo": dados.get("estimated printing time (normal mode)", ""),
        "filamento_g": float(dados.get("total filament used [g]") or 0),
        "unidade": teste.unidade,
        "valores": [
            {"valor": v, "escrito_na_peca": _rotulo(tipo, v)}
            | (
                {"altura_mm": [round(BASE + i * andar, 1), round(BASE + (i + 1) * andar, 1)]}
                if por_andar else {}
            )
            for i, v in enumerate(valores)
        ],
        "o_que_observar": teste.observar,
        "guardar_em": teste.campo,
        "calibracoes_ja_aplicadas": guardada(perfil["name"], bico),
        "avisos": avisos,
    }, vista


def _lado_a_lado(malhas: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    """Só para a imagem: na mesa, o Flash Studio escolhe as posições."""
    colunas = math.ceil(math.sqrt(len(malhas)))
    return trimesh.util.concatenate([
        m.copy().apply_translation(((i % colunas) * 34, -(i // colunas) * 46, 0))
        for i, m in enumerate(malhas)
    ])
