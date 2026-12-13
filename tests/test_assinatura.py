"""Assinatura XMLDSig: forma exigida pelo manual e verificação independente.

Três verificadores diferentes conferem a mesma assinatura:

1. ``signxml.XMLVerifier`` (o mesmo pacote que assina);
2. recomputação manual com ``lxml`` (C14N 1.0) + ``cryptography`` (SHA-1 e
   RSA PKCS#1 v1.5), sem passar por signxml;
3. ``xmlsec`` (binding da libxmlsec1), se estiver instalado.
"""

from __future__ import annotations

import base64
import hashlib
import xml.etree.ElementTree as ET

import pytest
from conftest import CHAVE, CNPJ_PRESTADOR, SENHA_PFX, TOTAL_SN, nota, tomador_pj
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from nfse_nacional import (
    ErroAssinatura,
    ErroCertificado,
    assinar,
    carregar_pfx,
    certificado_embutido,
    montar_dps,
    montar_pedido_cancelamento,
    verificar_assinatura,
)

DS = "http://www.w3.org/2000/09/xmldsig#"
NS = {"ds": DS}
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"


@pytest.fixture
def dps(prestador_sn) -> str:
    return montar_dps(prestador_sn, nota(tomador=tomador_pj(), total=TOTAL_SN), serie="1")


@pytest.fixture
def dps_assinada(dps, certificado) -> str:
    return assinar(dps, certificado=certificado)


# ------------------------------------------------------------------ verificador manual


def c14n_subarvore(elemento) -> bytes:
    """C14N 1.0 inclusivo de um elemento, como documento isolado.

    Serializar o elemento leva junto as declarações de namespace herdadas; depois
    canonicalizamos o documento inteiro. (Não usamos ``tostring(el, method="c14n")``
    direto no subelemento: com lxml 6.2 / libxml2 2.11 isso emite ``xmlns=""``
    espúrios nos netos e daria um digest errado.) O resultado é conferido com o
    ``canonicalize`` da biblioteca padrão, uma implementação totalmente separada
    (C14N 2.0, idêntico ao 1.0 para estes documentos).
    """
    isolado = etree.fromstring(etree.tostring(elemento))
    via_lxml = etree.tostring(isolado, method="c14n", exclusive=False, with_comments=False)
    via_stdlib = ET.canonicalize(etree.tostring(elemento).decode("utf-8")).encode("utf-8")
    assert via_lxml == via_stdlib, "as duas canonicalizações divergem"
    return via_lxml


def verificar_manual(xml: str) -> None:
    """Recalcula digest e assinatura só com lxml/stdlib + cryptography (independente de signxml)."""
    raiz = etree.fromstring(xml.encode("utf-8"))
    assinatura = raiz.find("ds:Signature", NS)
    signed_info = assinatura.find("ds:SignedInfo", NS)
    ref = signed_info.find("ds:Reference", NS)
    alvo_id = ref.get("URI")[1:]
    alvo = raiz.xpath("//*[@Id=$i]", i=alvo_id)[0]
    metodo_digest = ref.find("ds:DigestMethod", NS).get("Algorithm")
    metodo_assin = signed_info.find("ds:SignatureMethod", NS).get("Algorithm")
    h_digest = {"http://www.w3.org/2000/09/xmldsig#sha1": hashlib.sha1, "http://www.w3.org/2001/04/xmlenc#sha256": hashlib.sha256}[metodo_digest]
    h_assin = {
        "http://www.w3.org/2000/09/xmldsig#rsa-sha1": hashes.SHA1(),
        "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256": hashes.SHA256(),
    }[metodo_assin]

    # 1) digest do elemento referenciado: transformação enveloped (a Signature
    #    está fora de infDPS, então não remove nada) + C14N 1.0 inclusivo.
    canon = c14n_subarvore(alvo)
    digest = base64.b64encode(h_digest(canon).digest()).decode()
    assert digest == ref.findtext("ds:DigestValue", namespaces=NS).strip(), "DigestValue não confere"

    # 2) valor da assinatura sobre o SignedInfo canonicalizado.
    si_canon = c14n_subarvore(signed_info)
    valor = base64.b64decode("".join(assinatura.findtext("ds:SignatureValue", namespaces=NS).split()))
    der = base64.b64decode("".join(assinatura.findtext(".//ds:X509Certificate", namespaces=NS).split()))
    cert = x509.load_der_x509_certificate(der)
    cert.public_key().verify(valor, si_canon, padding.PKCS1v15(), h_assin)


# ------------------------------------------------------------------ forma


def test_forma_da_assinatura(dps_assinada):
    raiz = etree.fromstring(dps_assinada.encode("utf-8"))
    assert [etree.QName(e).localname for e in raiz] == ["infDPS", "Signature"]
    sig = raiz[1]
    assert sig.prefix is None and sig.nsmap[None] == DS
    assert "ds:" not in dps_assinada
    si = sig.find("ds:SignedInfo", NS)
    assert si.find("ds:CanonicalizationMethod", NS).get("Algorithm") == C14N
    assert si.find("ds:SignatureMethod", NS).get("Algorithm") == "http://www.w3.org/2000/09/xmldsig#rsa-sha1"
    ref = si.find("ds:Reference", NS)
    assert ref.get("URI") == "#" + raiz[0].get("Id")
    assert [t.get("Algorithm") for t in ref.find("ds:Transforms", NS)] == [ENVELOPED, C14N]
    assert ref.find("ds:DigestMethod", NS).get("Algorithm") == "http://www.w3.org/2000/09/xmldsig#sha1"
    key_info = sig.find("ds:KeyInfo", NS)
    assert [etree.QName(e).localname for e in key_info] == ["X509Data"]
    assert [etree.QName(e).localname for e in key_info[0]] == ["X509Certificate"]


def test_certificado_embutido_e_o_do_pfx(dps_assinada, certificado):
    assert certificado_embutido(dps_assinada) == certificado.certificado


def test_conteudo_assinado_nao_muda(dps, dps_assinada):
    raiz_a = etree.fromstring(dps.encode())
    raiz_b = etree.fromstring(dps_assinada.encode())
    assert c14n_subarvore(raiz_a[0]) == c14n_subarvore(raiz_b[0])


# ------------------------------------------------------------------ verificação


def test_signxml_verifica(dps_assinada, certificado):
    assert verificar_assinatura(dps_assinada) == certificado.certificado


def test_verificacao_manual_lxml_cryptography(dps_assinada):
    verificar_manual(dps_assinada)


def test_xmlsec_verifica(dps_assinada, certificado):
    xmlsec = pytest.importorskip("xmlsec")
    raiz = etree.fromstring(dps_assinada.encode("utf-8"))
    xmlsec.tree.add_ids(raiz, ["Id"])
    no = xmlsec.tree.find_node(raiz, xmlsec.constants.NodeSignature)
    ctx = xmlsec.SignatureContext()
    ctx.key = xmlsec.Key.from_memory(certificado.certificado_pem(), xmlsec.constants.KeyDataFormatCertPem)
    ctx.verify(no)  # levanta xmlsec.Error se falhar


def test_sha256_opcional(dps, certificado):
    assinado = assinar(dps, certificado=certificado, algoritmo="sha256")
    assert "rsa-sha256" in assinado and "xmlenc#sha256" in assinado
    verificar_assinatura(assinado)
    verificar_manual(assinado)


def test_assinar_pelo_caminho_do_pfx(dps, pfx_path):
    verificar_manual(assinar(dps, pfx_path, SENHA_PFX))


def test_pedido_de_evento_assinado(certificado):
    pedido = montar_pedido_cancelamento(CHAVE, 2, "Serviço não foi prestado ao cliente", cnpj_autor=CNPJ_PRESTADOR)
    assinado = assinar(pedido, certificado=certificado)
    raiz = etree.fromstring(assinado.encode())
    assert [etree.QName(e).localname for e in raiz] == ["infPedReg", "Signature"]
    verificar_assinatura(assinado)
    verificar_manual(assinado)


# ------------------------------------------------------------------ adulteração


def _adulterar_valor(xml: str) -> str:
    assert "<vServ>1500.00</vServ>" in xml
    return xml.replace("<vServ>1500.00</vServ>", "<vServ>15.00</vServ>")


def test_adulteracao_detectada_pelo_signxml(dps_assinada):
    with pytest.raises(ErroAssinatura):
        verificar_assinatura(_adulterar_valor(dps_assinada))


def test_adulteracao_detectada_pela_verificacao_manual(dps_assinada):
    with pytest.raises(AssertionError, match="DigestValue"):
        verificar_manual(_adulterar_valor(dps_assinada))


def test_adulteracao_detectada_pelo_xmlsec(dps_assinada, certificado):
    xmlsec = pytest.importorskip("xmlsec")
    raiz = etree.fromstring(_adulterar_valor(dps_assinada).encode("utf-8"))
    xmlsec.tree.add_ids(raiz, ["Id"])
    ctx = xmlsec.SignatureContext()
    ctx.key = xmlsec.Key.from_memory(certificado.certificado_pem(), xmlsec.constants.KeyDataFormatCertPem)
    with pytest.raises(xmlsec.Error):
        ctx.verify(xmlsec.tree.find_node(raiz, xmlsec.constants.NodeSignature))


def test_signature_value_adulterado(dps_assinada):
    raiz = etree.fromstring(dps_assinada.encode())
    no = raiz.find(".//ds:SignatureValue", NS)
    bruto = bytearray(base64.b64decode(no.text))
    bruto[10] ^= 0xFF
    no.text = base64.b64encode(bytes(bruto)).decode()
    xml = etree.tostring(raiz, encoding="unicode")
    with pytest.raises(ErroAssinatura):
        verificar_assinatura(xml)
    with pytest.raises(InvalidSignature):
        verificar_manual(xml)


def test_certificado_trocado_nao_verifica(dps_assinada, outro_pfx_path):
    outro = carregar_pfx(outro_pfx_path, SENHA_PFX)
    der = outro.certificado.public_bytes(serialization.Encoding.DER)
    raiz = etree.fromstring(dps_assinada.encode())
    raiz.find(".//ds:X509Certificate", NS).text = base64.b64encode(der).decode()
    xml = etree.tostring(raiz, encoding="unicode")
    with pytest.raises(ErroAssinatura):
        verificar_assinatura(xml)
    with pytest.raises(InvalidSignature):
        verificar_manual(xml)


# ------------------------------------------------------------------ certificado e erros


def test_senha_errada_nao_ecoa_a_senha(pfx_path):
    with pytest.raises(ErroCertificado) as info:
        carregar_pfx(pfx_path, "senha-errada-XYZ")
    assert "senha-errada-XYZ" not in str(info.value)


def test_arquivo_inexistente(tmp_path):
    with pytest.raises(ErroCertificado):
        carregar_pfx(tmp_path / "nao-existe.pfx", "x")


def test_repr_do_certificado_nao_expoe_chave(certificado):
    texto = repr(certificado)
    assert "EMPRESA EXEMPLO LTDA" in texto and "PRIVATE" not in texto and "chave" not in texto


def test_cnpj_lido_do_certificado(certificado):
    assert certificado.cnpj == CNPJ_PRESTADOR
    assert not certificado.expirado()


def test_nao_assina_duas_vezes(dps_assinada, certificado):
    with pytest.raises(ErroAssinatura, match="já está assinado"):
        assinar(dps_assinada, certificado=certificado)


def test_algoritmo_desconhecido(dps, certificado):
    with pytest.raises(ErroAssinatura):
        assinar(dps, certificado=certificado, algoritmo="md5")


def test_assinar_sem_certificado(dps):
    with pytest.raises(ErroCertificado):
        assinar(dps)
