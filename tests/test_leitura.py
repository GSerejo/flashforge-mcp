import asyncio
import io
import json

import httpx
import pytest
from PIL import Image

from flashforge_mcp import camera, impressora, servidor
from flashforge_mcp.credenciais import Acesso

ACESSO = Acesso("192.0.2.1", "SERIE-SECRETA", "CODIGO-SECRETO")


def rodar(resposta, rota="/detail"):
    t = httpx.MockTransport(resposta)
    return asyncio.run(impressora.consultar(ACESSO, rota, t))


def jpeg():
    saida = io.BytesIO()
    Image.effect_noise((160, 120), 80).save(saida, "JPEG")
    return saida.getvalue()


def test_envia_credenciais_para_a_rota():
    def resposta(req):
        assert str(req.url) == "http://192.0.2.1:8898/detail"
        assert json.loads(req.content) == {
            "serialNumber": "SERIE-SECRETA", "checkCode": "CODIGO-SECRETO"}
        return httpx.Response(200, json={"code": 0, "detail": {}})
    assert rodar(resposta)["code"] == 0


@pytest.mark.parametrize("rota", ["/control", "/printGcode", "/uploadGcode"])
def test_bloqueia_rotas_de_acao(rota):
    with pytest.raises(ValueError):
        rodar(lambda r: httpx.Response(200, json={"code": 0}), rota)


@pytest.mark.parametrize("codigo,trecho", [(-2, "LAN"), (1, "incorreto"), (99, "99")])
def test_erros_do_firmware(codigo, trecho):
    with pytest.raises(impressora.ErroImpressora, match=trecho):
        rodar(lambda r: httpx.Response(200, json={"code": codigo}))


@pytest.mark.parametrize("corpo", [b"nao e json", b"[]"])
def test_resposta_estranha(corpo):
    with pytest.raises(impressora.ErroImpressora):
        rodar(lambda r: httpx.Response(200, content=corpo))


def test_impressora_desligada():
    def cai(req):
        raise httpx.ConnectError("x")
    with pytest.raises(impressora.ErroImpressora, match="ligada"):
        rodar(cai)


def test_resumo_nao_vaza_dados_sensiveis():
    r = impressora.resumir({
        "status": "printing", "printProgress": 0.425, "ipAddr": "IP-X", "macAddr": "MAC-X",
        "flashRegisterCode": "REG-X", "polarRegisterCode": "POL-X", "rightTemp": 210,
        "matlStationInfo": {"slotInfos": [{"slotId": 1, "hasFilament": True,
                                           "materialName": "PLA", "materialColor": "#FFF"}]}})
    assert r["progresso_pct"] == 42.5 and r["filamentos"][0]["material"] == "PLA"
    assert "-X" not in json.dumps(r)
    assert "SECRET" not in repr(ACESSO)


def test_resumo_aceita_campos_ausentes():
    assert impressora.resumir({})["filamentos"] == []


def test_captura_quadro_do_video():
    foto = jpeg()
    corpo = b"--b\r\nContent-Type: image/jpeg\r\n\r\n" + foto + b"\r\n--b\r\n"
    t = httpx.MockTransport(lambda r: httpx.Response(200, content=corpo))
    assert asyncio.run(camera.capturar("192.0.2.1", t)) == foto


def test_quadro_incompleto():
    assert camera.extrair_jpeg(jpeg()[:-2]) is None
    t = httpx.MockTransport(lambda r: httpx.Response(200, content=b"nada"))
    with pytest.raises(impressora.ErroImpressora):
        asyncio.run(camera.capturar("192.0.2.1", t))


def test_nenhuma_ferramenta_age_na_impressora():
    ferramentas = {f.name: f for f in asyncio.run(servidor.mcp.list_tools())}
    assert set(ferramentas) == {
        "status", "listar_arquivos", "tirar_foto", "sequencia_de_fotos",
        "listar_perfis", "fatiar", "comparar_configuracoes",
        "analisar_modelo", "renderizar_modelo", "reparar_modelo", "orientar_modelo", "criar_peca",
        "gerar_calibracao", "ver_calibracoes", "salvar_calibracao",
        "ver_fatiador"}
    assert {n for n, f in ferramentas.items() if not f.annotations.readOnlyHint} == {
        "fatiar", "renderizar_modelo", "reparar_modelo", "orientar_modelo", "criar_peca",
        "gerar_calibracao", "salvar_calibracao"}
