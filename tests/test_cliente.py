"""Cliente HTTP com a API simulada (respx / httpx.MockTransport). Nenhum acesso à rede."""

from __future__ import annotations

import json
import os
import ssl

import httpx
import pytest
import respx
from conftest import CHAVE, CNPJ_PRESTADOR, SENHA_PFX, TOTAL_SN, nota, tomador_pj
from lxml import etree

from nfse_nacional import (
    Ambiente,
    CamposAPI,
    ClienteNFSe,
    ErroAPI,
    ErroCertificado,
    ErroDados,
    ErroNFSe,
    assinar,
    compactar_b64,
    descompactar_b64,
    erros_xsd,
    montar_dps,
    verificar_assinatura,
)
from nfse_nacional.cliente import criar_contexto_ssl
from nfse_nacional.dps import extrair_id
from nfse_nacional.config import ENDPOINTS_PADRAO

SEFIN = "https://sefin.producaorestrita.nfse.gov.br/SefinNacional"
ADN = "https://adn.producaorestrita.nfse.gov.br"
NFSE_XML = '<?xml version="1.0" encoding="UTF-8"?><NFSe xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.02"><infNFSe Id="NFS' + CHAVE + '"/></NFSe>'
EVENTO_XML = '<?xml version="1.0" encoding="UTF-8"?><evento xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.02"/>'
# A chave real tem letras nas posições do documento e do código aleatório (TSChaveNFSe).
CHAVE_ALFA = "4106902" + "2" + "2" + "12ABC34501DE35" + "0000000000001" + "2612" + "00001" + "XW0A" + "7"
assert len(CHAVE_ALFA) == 50


@pytest.fixture
def cliente(certificado):
    with ClienteNFSe("producao_restrita", certificado=certificado) as cli:
        yield cli


@pytest.fixture
def dps(prestador_sn) -> str:
    return montar_dps(prestador_sn, nota(tomador=tomador_pj(), total=TOTAL_SN), serie="1")


def _enviado(rota, campo: str) -> str:
    corpo = json.loads(rota.calls.last.request.content)
    return descompactar_b64(corpo[campo])


# ------------------------------------------------------------------ emissão


@respx.mock
def test_emissao_com_sucesso(cliente, dps):
    rota = respx.post(f"{SEFIN}/nfse").mock(
        return_value=httpx.Response(
            201,
            json={
                "tipoAmbiente": 2,
                # na prática a Sefin devolve aqui o Id da NFS-e ("NFS" + chave), não o da DPS
                "idDps": "NFS" + CHAVE,
                "chaveAcesso": CHAVE,
                "nfseXmlGZipB64": compactar_b64(NFSE_XML),
                "alertas": [{"Codigo": "A0001", "Descricao": "Alerta de teste", "Complemento": None}],
            },
        )
    )
    res = cliente.emitir(dps)
    assert res.chave == CHAVE
    assert res.xml_nfse == NFSE_XML
    assert res.id_dps == extrair_id(dps) and res.id_dps.startswith("DPS3550308")
    assert res.id_nfse == "NFS" + CHAVE
    assert [a.codigo for a in res.alertas] == ["A0001"]
    # o que foi enviado: DPS assinada, válida no XSD, compactada em GZip+Base64
    enviado = _enviado(rota, "dpsXmlGZipB64")
    assert enviado == res.xml_dps
    assert erros_xsd(enviado) == []
    verificar_assinatura(enviado)
    req = rota.calls.last.request
    assert req.headers["content-type"] == "application/json"


@respx.mock
def test_emissao_rejeitada_lista_os_erros(cliente, dps):
    respx.post(f"{SEFIN}/nfse").mock(
        return_value=httpx.Response(
            400,
            json={
                "erros": [
                    {"Codigo": "E0014", "Descricao": "DPS já utilizada para gerar NFS-e", "Complemento": None},
                    {"Codigo": "E0312", "Descricao": "Código de tributação nacional inexistente", "Complemento": "010701"},
                ]
            },
        )
    )
    with pytest.raises(ErroAPI) as info:
        cliente.emitir(dps)
    erro = info.value
    assert erro.status == 400
    assert [m.codigo for m in erro.mensagens] == ["E0014", "E0312"]
    assert "E0312: Código de tributação nacional inexistente (010701)" in str(erro)


@respx.mock
def test_erros_com_status_200_tambem_sao_rejeicao(cliente, dps):
    respx.post(f"{SEFIN}/nfse").mock(return_value=httpx.Response(200, json={"erros": {"codigo": "E1235", "descricao": "Falha no esquema"}}))
    with pytest.raises(ErroAPI, match="E1235"):
        cliente.emitir(dps)


@respx.mock
def test_erro_http_sem_json(cliente, dps):
    respx.post(f"{SEFIN}/nfse").mock(return_value=httpx.Response(403, text="<html>403 - Forbidden</html>"))
    with pytest.raises(ErroAPI) as info:
        cliente.emitir(dps)
    assert info.value.status == 403 and "Forbidden" in str(info.value)


@respx.mock
def test_problem_details(cliente, dps):
    respx.post(f"{SEFIN}/nfse").mock(
        return_value=httpx.Response(500, json={"title": "Erro interno", "detail": "Tente novamente", "status": 500})
    )
    with pytest.raises(ErroAPI, match="Tente novamente"):
        cliente.emitir(dps)


@respx.mock
def test_falha_de_rede(cliente, dps):
    respx.post(f"{SEFIN}/nfse").mock(side_effect=httpx.ConnectError("conexão recusada"))
    with pytest.raises(ErroNFSe, match="falha de comunicação"):
        cliente.emitir(dps)


def test_dps_de_outro_ambiente_e_barrada(cliente, prestador_sn):
    xml = montar_dps(prestador_sn, nota(total=TOTAL_SN), serie="1", ambiente=Ambiente.PRODUCAO)
    with pytest.raises(ErroDados, match="tpAmb"):
        cliente.emitir(xml)


@respx.mock
def test_dps_ja_assinada_nao_e_reassinada(cliente, dps, certificado):
    assinada = assinar(dps, certificado=certificado)
    rota = respx.post(f"{SEFIN}/nfse").mock(return_value=httpx.Response(201, json={"chaveAcesso": CHAVE}))
    res = cliente.emitir(assinada)
    assert _enviado(rota, "dpsXmlGZipB64") == assinada
    assert res.xml_nfse is None


@respx.mock
def test_nomes_de_campos_configuraveis_e_sem_diferenciar_maiusculas(certificado, dps):
    campos = CamposAPI(envio_dps="dps", chave="chave", nfse_xml="nfse")
    rota = respx.post(f"{SEFIN}/nfse").mock(
        return_value=httpx.Response(201, json={"CHAVE": CHAVE, "Nfse": compactar_b64(NFSE_XML)})
    )
    with ClienteNFSe(certificado=certificado, campos=campos) as cli:
        res = cli.emitir(dps)
    assert res.chave == CHAVE and res.xml_nfse == NFSE_XML
    assert "dps" in json.loads(rota.calls.last.request.content)


# ------------------------------------------------------------------ consultas


@respx.mock
def test_consulta_por_chave(cliente):
    respx.get(f"{SEFIN}/nfse/{CHAVE}").mock(
        return_value=httpx.Response(200, json={"chaveAcesso": CHAVE, "nfseXmlGZipB64": compactar_b64(NFSE_XML)})
    )
    res = cliente.consultar(CHAVE)
    assert res.chave == CHAVE and res.xml_nfse == NFSE_XML


@respx.mock
def test_consulta_inexistente(cliente):
    respx.get(f"{SEFIN}/nfse/{CHAVE}").mock(
        return_value=httpx.Response(404, json={"erros": [{"Codigo": "E2220", "Descricao": "NFS-e não encontrada"}]})
    )
    with pytest.raises(ErroAPI) as info:
        cliente.consultar(CHAVE)
    assert info.value.status == 404 and info.value.mensagens[0].codigo == "E2220"


def test_consulta_com_chave_invalida_nao_chama_a_api(cliente):
    with pytest.raises(ErroDados, match="chave de acesso da NFS-e inválida: são 50 posições"):
        cliente.consultar("123")


@respx.mock
def test_consulta_aceita_chave_alfanumerica_e_minuscula(cliente):
    # a validação antiga (50 dígitos) recusava chaves reais com letras
    rota = respx.get(f"{SEFIN}/nfse/{CHAVE_ALFA}").mock(
        return_value=httpx.Response(200, json={"chaveAcesso": CHAVE_ALFA, "nfseXmlGZipB64": compactar_b64(NFSE_XML)})
    )
    assert cliente.consultar(CHAVE_ALFA.lower()).chave == CHAVE_ALFA
    assert cliente.consultar("NFS" + CHAVE_ALFA).chave == CHAVE_ALFA
    assert rota.call_count == 2


@pytest.mark.parametrize("ruim", ["A" + CHAVE_ALFA[1:], CHAVE_ALFA[:-1] + "X", CHAVE_ALFA[:49], CHAVE_ALFA + "1"])
def test_chave_fora_do_padrao_tschavenfse(cliente, ruim):
    with pytest.raises(ErroDados, match="TSChaveNFSe"):
        cliente.consultar(ruim)


IDENT_DPS = "DPS355030821234567800019500001000000000000001"


@respx.mock
@pytest.mark.parametrize("informado", [IDENT_DPS, IDENT_DPS[3:], IDENT_DPS.lower()])
def test_consulta_por_id_da_dps_envia_so_as_42_posicoes(cliente, informado):
    # com o prefixo "DPS" na rota a Sefin responde E2400
    rota = respx.get(f"{SEFIN}/dps/{IDENT_DPS[3:]}").mock(return_value=httpx.Response(200, json={"chaveAcesso": CHAVE}))
    assert cliente.consultar_dps(informado) == CHAVE
    assert rota.call_count == 1


@pytest.mark.parametrize("ruim", ["DPS123", "DPS" + "9" * 41, "XYZ355030821234567800019500001000000000000001"])
def test_consulta_por_id_da_dps_invalido_nao_chama_a_api(cliente, ruim):
    with pytest.raises(ErroDados, match="Id da DPS"):
        cliente.consultar_dps(ruim)


@respx.mock
def test_erro_em_objeto_unico_e_lido(cliente):
    # consultas e eventos devolvem {"erro": {...}} (ResponseErro), não a lista "erros"
    respx.get(f"{SEFIN}/dps/{IDENT_DPS[3:]}").mock(
        return_value=httpx.Response(
            404,
            json={"erro": {"codigo": "E2400", "descricao": "Id da DPS informado inválido", "complemento": None}},
        )
    )
    with pytest.raises(ErroAPI) as info:
        cliente.consultar_dps(IDENT_DPS)
    assert info.value.status == 404
    assert [m.codigo for m in info.value.mensagens] == ["E2400"]
    assert "E2400: Id da DPS informado inválido" in str(info.value)


@respx.mock
def test_consulta_de_evento_de_cancelamento(cliente):
    # formato real: lista "eventos" com o XML em "arquivoXml" (GZip+Base64)
    respx.get(f"{SEFIN}/nfse/{CHAVE_ALFA}/eventos/101101/1").mock(
        return_value=httpx.Response(
            200,
            json={
                "eventos": [
                    {
                        "chaveAcesso": CHAVE_ALFA,
                        "tipoEvento": 101101,
                        "numeroPedidoRegistroEvento": 1,
                        "arquivoXml": compactar_b64(EVENTO_XML),
                    }
                ]
            },
        )
    )
    res = cliente.consultar_evento(CHAVE_ALFA)
    assert (res.chave, res.tipo, res.sequencial) == (CHAVE_ALFA, "101101", 1)
    assert res.xml_evento == EVENTO_XML


def test_consulta_de_evento_valida_tipo_e_sequencial(cliente):
    with pytest.raises(ErroDados, match="6 dígitos"):
        cliente.consultar_evento(CHAVE, "1011")
    with pytest.raises(ErroDados, match="começa em 1"):
        cliente.consultar_evento(CHAVE, "101101", 0)


# ------------------------------------------------------------------ DANFSe


@respx.mock
def test_danfse_grava_pdf(cliente, tmp_path):
    respx.get(f"{ADN}/danfse/{CHAVE}").mock(
        return_value=httpx.Response(200, content=b"%PDF-1.7\n%teste\n", headers={"content-type": "application/pdf"})
    )
    caminho = cliente.baixar_danfse(CHAVE, tmp_path)
    assert caminho == tmp_path / f"{CHAVE}.pdf"
    assert caminho.read_bytes().startswith(b"%PDF")


@respx.mock
def test_danfse_em_arquivo_especifico(cliente, tmp_path):
    respx.get(f"{ADN}/danfse/{CHAVE}").mock(return_value=httpx.Response(200, content=b"%PDF-1.7"))
    destino = tmp_path / "sub" / "nota.pdf"
    assert cliente.baixar_danfse(CHAVE, destino) == destino and destino.exists()


@respx.mock
def test_danfse_404_explica_suspensao_e_consulta_publica(cliente, tmp_path):
    respx.get(f"{ADN}/danfse/{CHAVE}").mock(return_value=httpx.Response(404))
    with pytest.raises(ErroAPI) as info:
        cliente.baixar_danfse(CHAVE, tmp_path)
    texto = str(info.value)
    assert info.value.status == 404
    assert "DANFSe indisponível" in texto and "produção restrita" in texto and "NT 008" in texto
    # o link aponta para a Consulta Pública do MESMO ambiente
    assert f"https://www.producaorestrita.nfse.gov.br/ConsultaPublica/?tpc=1&chave={CHAVE}" in texto
    assert list(tmp_path.iterdir()) == []


@respx.mock
def test_danfse_404_com_chave_alfanumerica_chega_a_chamar_o_adn(cliente, tmp_path):
    # antes, a chave real (com letras) era recusada localmente e o 404 nunca era explicado
    rota = respx.get(f"{ADN}/danfse/{CHAVE_ALFA}").mock(return_value=httpx.Response(404, text=""))
    with pytest.raises(ErroAPI, match="DANFSe indisponível"):
        cliente.baixar_danfse(CHAVE_ALFA, tmp_path)
    assert rota.call_count == 1


@respx.mock
def test_danfse_404_em_producao_aponta_consulta_publica_de_producao(certificado, tmp_path):
    respx.get(f"https://adn.nfse.gov.br/danfse/{CHAVE}").mock(return_value=httpx.Response(404))
    with ClienteNFSe(Ambiente.PRODUCAO, certificado=certificado) as cli:
        with pytest.raises(ErroAPI) as info:
            cli.baixar_danfse(CHAVE, tmp_path)
    texto = str(info.value)
    assert f"https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave={CHAVE}" in texto
    assert "producaorestrita" not in texto


@respx.mock
def test_danfse_resposta_que_nao_e_pdf(cliente, tmp_path):
    respx.get(f"{ADN}/danfse/{CHAVE}").mock(return_value=httpx.Response(200, text="<html>login</html>"))
    with pytest.raises(ErroAPI, match="não é um PDF"):
        cliente.baixar_danfse(CHAVE, tmp_path)


# ------------------------------------------------------------------ cancelamento


@respx.mock
def test_cancelamento(cliente):
    rota = respx.post(f"{SEFIN}/nfse/{CHAVE}/eventos").mock(
        return_value=httpx.Response(201, json={"eventoXmlGZipB64": compactar_b64(EVENTO_XML)})
    )
    res = cliente.cancelar(CHAVE, "Erro na descrição do serviço", 1)
    assert res.xml_evento == EVENTO_XML
    enviado = _enviado(rota, "pedidoRegistroEventoXmlGZipB64")
    assert enviado == res.xml_pedido
    assert erros_xsd(enviado) == []
    verificar_assinatura(enviado)
    raiz = etree.fromstring(enviado.encode())
    ns = {"n": "http://www.sped.fazenda.gov.br/nfse"}
    assert raiz.findtext("n:infPedReg/n:CNPJAutor", namespaces=ns) == CNPJ_PRESTADOR  # lido do e-CNPJ
    assert raiz.findtext("n:infPedReg/n:chNFSe", namespaces=ns) == CHAVE


@respx.mock
def test_cancelamento_com_chave_alfanumerica(cliente):
    rota = respx.post(f"{SEFIN}/nfse/{CHAVE_ALFA}/eventos").mock(
        return_value=httpx.Response(201, json={"eventoXmlGZipB64": compactar_b64(EVENTO_XML)})
    )
    res = cliente.cancelar(CHAVE_ALFA.lower(), "Erro na descrição do serviço", 1)
    enviado = _enviado(rota, "pedidoRegistroEventoXmlGZipB64")
    assert erros_xsd(enviado) == []
    raiz = etree.fromstring(enviado.encode())
    ns = {"n": "http://www.sped.fazenda.gov.br/nfse"}
    assert raiz.get("versao") == "1.02"
    assert raiz.findtext("n:infPedReg/n:chNFSe", namespaces=ns) == CHAVE_ALFA
    assert raiz.find("n:infPedReg", ns).get("Id") == "PRE" + CHAVE_ALFA + "101101"
    assert res.chave == CHAVE_ALFA


@respx.mock
def test_cancelamento_rejeitado(cliente):
    respx.post(f"{SEFIN}/nfse/{CHAVE}/eventos").mock(
        return_value=httpx.Response(400, json={"erros": [{"codigo": "E0840", "descricao": "Prazo de cancelamento expirado"}]})
    )
    with pytest.raises(ErroAPI, match="E0840"):
        cliente.cancelar(CHAVE, "Erro na descrição do serviço")


# ------------------------------------------------------------------ certificado / TLS


def test_cliente_exige_certificado():
    with pytest.raises(ErroCertificado):
        ClienteNFSe()


def test_cliente_abre_pfx_e_nao_expoe_senha(pfx_path):
    with ClienteNFSe(pfx=pfx_path, senha=SENHA_PFX, transport=httpx.MockTransport(lambda r: httpx.Response(200))) as cli:
        assert SENHA_PFX not in repr(cli)
    with pytest.raises(ErroCertificado) as info:
        ClienteNFSe(pfx=pfx_path, senha="errada-123")
    assert "errada-123" not in str(info.value)


def test_mock_transport(certificado, dps):
    def responder(req: httpx.Request) -> httpx.Response:
        assert req.url == httpx.URL(f"{SEFIN}/nfse")
        return httpx.Response(201, json={"chaveAcesso": CHAVE})

    with ClienteNFSe(certificado=certificado, transport=httpx.MockTransport(responder)) as cli:
        assert cli.emitir(dps).chave == CHAVE


def test_contexto_tls_usa_pem_cifrado_e_apaga_o_temporario(certificado, monkeypatch):
    vistos = []
    original = ssl.SSLContext.load_cert_chain

    def espiar(self, certfile, keyfile=None, password=None):
        with open(certfile, "rb") as arq:
            conteudo = arq.read()
        vistos.append((certfile, conteudo))
        return original(self, certfile, keyfile, password)

    monkeypatch.setattr(ssl.SSLContext, "load_cert_chain", espiar)
    ctx = criar_contexto_ssl(certificado)
    assert isinstance(ctx, ssl.SSLContext) and ctx.verify_mode == ssl.CERT_REQUIRED
    caminho, conteudo = vistos[0]
    assert b"BEGIN ENCRYPTED PRIVATE KEY" in conteudo
    assert b"BEGIN PRIVATE KEY" not in conteudo and b"BEGIN RSA PRIVATE KEY" not in conteudo
    assert not os.path.exists(caminho)


def test_temporario_e_apagado_mesmo_com_erro(certificado, monkeypatch):
    caminhos = []

    def falhar(self, certfile, keyfile=None, password=None):
        caminhos.append(certfile)
        raise ssl.SSLError("falha simulada")

    monkeypatch.setattr(ssl.SSLContext, "load_cert_chain", falhar)
    with pytest.raises(ErroCertificado):
        criar_contexto_ssl(certificado)
    assert caminhos and not os.path.exists(caminhos[0])


def test_endpoints_padrao():
    assert ENDPOINTS_PADRAO[Ambiente.PRODUCAO_RESTRITA].url_sefin("/nfse") == f"{SEFIN}/nfse"
    assert ENDPOINTS_PADRAO[Ambiente.PRODUCAO].url_sefin("/nfse/{chave}", chave=CHAVE) == (
        f"https://sefin.nfse.gov.br/SefinNacional/nfse/{CHAVE}"
    )
    assert ENDPOINTS_PADRAO[Ambiente.PRODUCAO].url_adn("/danfse/{chave}", chave="1") == "https://adn.nfse.gov.br/danfse/1"


@respx.mock
def test_cliente_de_producao_usa_hosts_de_producao(certificado, prestador_sn):
    rota = respx.post("https://sefin.nfse.gov.br/SefinNacional/nfse").mock(
        return_value=httpx.Response(201, json={"chaveAcesso": CHAVE})
    )
    xml = montar_dps(prestador_sn, nota(total=TOTAL_SN), serie="1", ambiente=Ambiente.PRODUCAO)
    with ClienteNFSe("producao", certificado=certificado) as cli:
        cli.emitir(xml)
    assert rota.called
