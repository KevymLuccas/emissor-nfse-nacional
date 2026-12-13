"""Assinatura XMLDSig da DPS e do pedido de registro de evento.

Padrão exigido pelo Manual Integrado do Sistema Nacional NFS-e (seção "Padrão de
assinatura digital"):

* assinatura *enveloped*, elemento ``Signature`` **sem prefixo** (namespace
  padrão ``http://www.w3.org/2000/09/xmldsig#``), logo após ``infDPS``/``infPedReg``;
* ``Reference URI="#<Id>"`` apontando para o elemento assinado;
* transformações ``enveloped-signature`` e C14N 1.0
  (``http://www.w3.org/TR/2001/REC-xml-c14n-20010315``), também usado em
  ``CanonicalizationMethod``;
* ``KeyInfo`` apenas com ``X509Data/X509Certificate`` do certificado do titular;
* algoritmos RSA-SHA1 / SHA-1 (``rsa-sha1`` e ``sha1``).

SHA-1 é o que o manual oficial especifica, por isso é o padrão aqui. Como SHA-1
é considerado fraco, a biblioteca aceita ``algoritmo="sha256"`` (RSA-SHA256 /
SHA-256) para quando a Sefin passar a aceitar ou exigir; confirme na produção
restrita antes de mudar.

Segurança: a senha nunca é registrada em log nem aparece em mensagens de erro,
e a chave privada fica só em memória.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Union

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree
from signxml import DigestAlgorithm, SignatureMethod, XMLSigner, XMLVerifier
from signxml.algorithms import CanonicalizationMethod, SignatureConstructionMethod
from signxml.verifier import SignatureConfiguration

from .erros import ErroAssinatura, ErroCertificado

NS_DS = "http://www.w3.org/2000/09/xmldsig#"
C14N_10 = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
OID_CNPJ_ICP_BRASIL = "2.16.76.1.3.3"  # CNPJ da pessoa jurídica titular (ICP-Brasil)

ALGORITMOS: dict[str, tuple[SignatureMethod, DigestAlgorithm]] = {
    "sha1": (SignatureMethod.RSA_SHA1, DigestAlgorithm.SHA1),
    "sha256": (SignatureMethod.RSA_SHA256, DigestAlgorithm.SHA256),
}
ALGORITMO_PADRAO = "sha1"

Senha = Union[str, bytes, None]


@dataclass(repr=False)
class CertificadoA1:
    """Chave privada + certificado carregados de um arquivo PFX/P12 (em memória)."""

    chave: rsa.RSAPrivateKey
    certificado: x509.Certificate
    cadeia: list[x509.Certificate] = field(default_factory=list)

    def __repr__(self) -> str:  # nunca mostra material da chave
        return f"CertificadoA1(titular={self.titular!r}, validade_fim={self.validade_fim:%Y-%m-%d})"

    @property
    def titular(self) -> str:
        nomes = self.certificado.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
        return str(nomes[0].value) if nomes else self.certificado.subject.rfc4514_string()

    @property
    def validade_inicio(self) -> datetime:
        return self.certificado.not_valid_before_utc

    @property
    def validade_fim(self) -> datetime:
        return self.certificado.not_valid_after_utc

    def expirado(self, agora: Optional[datetime] = None) -> bool:
        agora = agora or datetime.now(timezone.utc)
        return not (self.validade_inicio <= agora <= self.validade_fim)

    @property
    def cnpj(self) -> Optional[str]:
        """CNPJ do titular: OID 2.16.76.1.3.3 do SAN (e-CNPJ) ou sufixo ``:CNPJ`` do CN."""
        try:
            san = self.certificado.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            for outro in san.get_values_for_type(x509.OtherName):
                if outro.type_id.dotted_string == OID_CNPJ_ICP_BRASIL:
                    digitos = re.sub(r"\D", "", outro.value.decode("latin-1", "ignore"))
                    if len(digitos) >= 14:
                        return digitos[-14:]
        except x509.ExtensionNotFound:
            pass
        m = re.search(r":(\d{14})$", self.titular)
        return m.group(1) if m else None

    def certificado_pem(self) -> bytes:
        return self.certificado.public_bytes(serialization.Encoding.PEM)


def carregar_pfx(origem: Union[str, Path, bytes], senha: Senha) -> CertificadoA1:
    """Abre um certificado A1 (``.pfx``/``.p12``) a partir do caminho ou dos bytes."""
    try:
        dados = origem if isinstance(origem, bytes) else Path(origem).read_bytes()
    except OSError as exc:
        raise ErroCertificado(f"não foi possível ler o arquivo do certificado: {exc.strerror}") from None
    senha_b = senha.encode("utf-8") if isinstance(senha, str) else senha
    try:
        chave, cert, extras = pkcs12.load_key_and_certificates(dados, senha_b or None)
    except (ValueError, TypeError):
        # Mensagem genérica de propósito: não ecoa a senha nem detalhes do arquivo.
        raise ErroCertificado("não foi possível abrir o certificado: senha incorreta ou arquivo PFX inválido") from None
    if chave is None or cert is None:
        raise ErroCertificado("o PFX não contém chave privada e certificado")
    if not isinstance(chave, rsa.RSAPrivateKey):
        raise ErroCertificado("a chave do certificado não é RSA (o padrão ICP-Brasil A1 usa RSA)")
    return CertificadoA1(chave=chave, certificado=cert, cadeia=list(extras or []))


class _AssinadorNFSe(XMLSigner):
    """``XMLSigner`` que aceita SHA-1, exigido pelo leiaute oficial."""

    def check_deprecated_methods(self) -> None:  # pragma: no cover - trivial
        return None


def _parse(xml: Union[str, bytes]) -> etree._Element:
    dados = xml.encode("utf-8") if isinstance(xml, str) else xml
    parser = etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False)
    return etree.fromstring(dados, parser)


def _resolver_certificado(pfx_path, senha, certificado) -> CertificadoA1:
    if certificado is not None:
        return certificado
    if pfx_path is None:
        raise ErroCertificado("informe pfx_path e senha, ou um CertificadoA1 já carregado")
    return carregar_pfx(pfx_path, senha)


def assinar(
    xml: Union[str, bytes],
    pfx_path: Union[str, Path, bytes, None] = None,
    senha: Senha = None,
    *,
    certificado: Optional[CertificadoA1] = None,
    algoritmo: str = ALGORITMO_PADRAO,
) -> str:
    """Assina a DPS ou o pedido de evento e devolve o XML assinado (``str``).

    O elemento assinado é o primeiro filho da raiz (``infDPS``/``infPedReg``),
    identificado pelo atributo ``Id``. Passe ``certificado`` para reaproveitar um
    PFX já aberto com :func:`carregar_pfx`.
    """
    if algoritmo not in ALGORITMOS:
        raise ErroAssinatura(f"algoritmo desconhecido: {algoritmo!r} (use 'sha1' ou 'sha256')")
    cert = _resolver_certificado(pfx_path, senha, certificado)
    raiz = _parse(xml)
    if raiz.find(f"{{{NS_DS}}}Signature") is not None:
        raise ErroAssinatura("o XML já está assinado")
    if len(raiz) == 0 or not raiz[0].get("Id"):
        raise ErroAssinatura("o primeiro filho da raiz precisa ter o atributo Id")
    ident = raiz[0].get("Id")

    metodo, digest = ALGORITMOS[algoritmo]
    assinador = _AssinadorNFSe(
        method=SignatureConstructionMethod.enveloped,
        signature_algorithm=metodo,
        digest_algorithm=digest,
        c14n_algorithm=CanonicalizationMethod.CANONICAL_XML_1_0,
    )
    assinador.namespaces = {None: NS_DS}  # type: ignore[dict-item]  # sem prefixo "ds:" (E1228)
    try:
        assinado = assinador.sign(
            raiz,
            key=cert.chave,
            cert=[cert.certificado],  # só o certificado do titular (sem cadeia)
            reference_uri=ident,
            id_attribute="Id",
        )
    except Exception as exc:  # signxml levanta tipos variados
        raise ErroAssinatura(f"falha ao assinar: {exc}") from exc
    corpo = etree.tostring(assinado, encoding="UTF-8", xml_declaration=False).decode("utf-8")
    texto = '<?xml version="1.0" encoding="UTF-8"?>' + corpo
    _conferir_forma(texto)
    return texto


def _conferir_forma(xml: str) -> None:
    """Garante a forma exigida: Signature sem prefixo, logo após o elemento assinado."""
    raiz = _parse(xml)
    assinaturas = raiz.findall(f"{{{NS_DS}}}Signature")
    if len(assinaturas) != 1 or raiz.index(assinaturas[0]) != 1:
        raise ErroAssinatura("Signature deve ser o segundo filho da raiz")
    if assinaturas[0].prefix is not None:
        raise ErroAssinatura("Signature não pode ter prefixo de namespace (E1228)")


def certificado_embutido(xml: Union[str, bytes]) -> x509.Certificate:
    """Lê o certificado de ``Signature/KeyInfo/X509Data/X509Certificate``."""
    raiz = _parse(xml)
    no = raiz.find(f".//{{{NS_DS}}}X509Certificate")
    if no is None or not (no.text or "").strip():
        raise ErroAssinatura("X509Certificate não encontrado na assinatura")
    der = base64.b64decode("".join(no.text.split()))
    return x509.load_der_x509_certificate(der)


def verificar_assinatura(xml: Union[str, bytes], certificado: Optional[x509.Certificate] = None) -> x509.Certificate:
    """Confere digest e valor da assinatura (integridade). Devolve o certificado usado.

    Usa o certificado embutido no ``KeyInfo`` (ou ``certificado``, se informado).
    **Não** valida a cadeia ICP-Brasil nem revogação: isso é feito pela Sefin.
    """
    cert = certificado or certificado_embutido(xml)
    config = SignatureConfiguration(
        require_x509=True,
        expect_references=1,
        signature_methods=frozenset({SignatureMethod.RSA_SHA1, SignatureMethod.RSA_SHA256}),
        digest_algorithms=frozenset({DigestAlgorithm.SHA1, DigestAlgorithm.SHA256}),
    )
    try:
        XMLVerifier().verify(
            _parse(xml),
            x509_cert=cert,
            id_attribute="Id",
            expect_config=config,
        )
    except Exception as exc:
        raise ErroAssinatura(f"assinatura inválida: {exc}") from exc
    return cert
