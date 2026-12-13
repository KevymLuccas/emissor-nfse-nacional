"""Fixtures compartilhadas.

O certificado usado nos testes é autoassinado e gerado em tempo de execução
(nunca é versionado). Ele imita um e-CNPJ: CN "NOME:CNPJ" e o OID ICP-Brasil
2.16.76.1.3.3 no SubjectAlternativeName.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from nfse_nacional import (
    ISSQN,
    DadosNota,
    Endereco,
    Prestador,
    Regime,
    Servico,
    Tomador,
    TotalTributos,
    Valores,
    carregar_pfx,
)

RAIZ = Path(__file__).resolve().parents[1]
EXEMPLOS = RAIZ / "exemplos"

CNPJ_PRESTADOR = "12345678000195"  # fictício, dígitos válidos
CNPJ_TOMADOR = "98765432000198"  # fictício, dígitos válidos
CPF_TOMADOR = "12345678909"  # fictício, dígitos válidos
SENHA_PFX = "senha-de-teste-123"
AGORA = dt.datetime(2026, 12, 10, 14, 30, 5, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
CHAVE = "3550308" + "2" + "12345678000195" + "0" * 27 + "1"  # 50 dígitos (formato apenas)


def _gerar_pfx(destino: Path, cnpj: str = CNPJ_PRESTADOR, senha: str = SENHA_PFX) -> Path:
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "ICP-Brasil"),
            x509.NameAttribute(NameOID.COMMON_NAME, f"EMPRESA EXEMPLO LTDA:{cnpj}"),
        ]
    )
    # Valor do otherName como PrintableString DER (tag 0x13).
    valor = bytes([0x13, len(cnpj)]) + cnpj.encode("ascii")
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(nome)
        .issuer_name(nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - dt.timedelta(days=1))
        .not_valid_after(agora + dt.timedelta(days=365))
        .add_extension(
            x509.SubjectAlternativeName([x509.OtherName(x509.ObjectIdentifier("2.16.76.1.3.3"), valor)]),
            critical=False,
        )
        .sign(chave, hashes.SHA256())
    )
    dados = pkcs12.serialize_key_and_certificates(
        b"teste", chave, cert, None, serialization.BestAvailableEncryption(senha.encode())
    )
    destino.write_bytes(dados)
    return destino


@pytest.fixture(scope="session")
def pfx_path(tmp_path_factory) -> Path:
    return _gerar_pfx(tmp_path_factory.mktemp("cert") / "teste.pfx")


@pytest.fixture(scope="session")
def outro_pfx_path(tmp_path_factory) -> Path:
    return _gerar_pfx(tmp_path_factory.mktemp("cert2") / "outro.pfx")


@pytest.fixture(scope="session")
def certificado(pfx_path):
    return carregar_pfx(pfx_path, SENHA_PFX)


@pytest.fixture
def prestador_sn() -> Prestador:
    return Prestador(
        cnpj=CNPJ_PRESTADOR,
        razao_social="Empresa Exemplo LTDA",
        inscricao_municipal="12345678",
        codigo_municipio="3550308",
        regime=Regime.SIMPLES_NACIONAL,
        email="contato@empresa-exemplo.com.br",
        telefone="11999990000",
    )


@pytest.fixture
def prestador_normal() -> Prestador:
    return Prestador(cnpj=CNPJ_PRESTADOR, codigo_municipio="3550308", regime=Regime.NORMAL)


@pytest.fixture
def prestador_mei() -> Prestador:
    return Prestador(cnpj=CNPJ_PRESTADOR, codigo_municipio="3550308", regime=Regime.MEI)


def endereco_sp() -> Endereco:
    return Endereco(
        logradouro="Avenida Exemplo",
        numero="1000",
        complemento="Sala 12",
        bairro="Centro",
        codigo_municipio="3550308",
        cep="01001-000",
    )


def tomador_pj() -> Tomador:
    return Tomador(cnpj=CNPJ_TOMADOR, nome="Cliente Exemplo S.A.", endereco=endereco_sp())


def tomador_pf() -> Tomador:
    return Tomador(cpf=CPF_TOMADOR, nome="Fulano de Tal Exemplo", email="fulano@exemplo.com")


def tomador_exterior() -> Tomador:
    return Tomador(
        nif="EX-99887766",
        nome="Example Corp Inc.",
        endereco=Endereco(
            logradouro="Example Street",
            numero="500",
            bairro="Downtown",
            codigo_pais="US",
            codigo_postal="10001",
            cidade="New York",
            estado_provincia="NY",
        ),
    )


def nota(
    *,
    tomador: Tomador | None = None,
    issqn: ISSQN | None = None,
    total: TotalTributos | None = None,
    numero: int = 1,
    **servico_kw,
) -> DadosNota:
    servico = {
        "codigo_tributacao_nacional": "010701",
        "descricao": "Suporte técnico em sistemas de informação",
        "municipio_prestacao": "3550308",
    }
    servico.update(servico_kw)
    return DadosNota(
        numero=numero,
        emissao=AGORA,
        tomador=tomador,
        servico=Servico(**servico),
        valores=Valores(
            valor_servico=Decimal("1500"),
            issqn=issqn or ISSQN(),
            total_tributos=total,
        ),
    )


TOTAL_SN = TotalTributos(percentual_simples=Decimal("6"))
TOTAL_VALORES = TotalTributos(federal=Decimal("100"), estadual=Decimal("0"), municipal=Decimal("75"), tipo="valores")
