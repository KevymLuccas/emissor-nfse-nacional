"""Validação contra o pacote XSD oficial v1.02 (esquemas-xsd-v1.02-20261208.zip).

Os arquivos em ``src/nfse_nacional/schemas/1.02`` são cópias byte a byte do
pacote publicado em gov.br/nfse; o primeiro teste garante isso pelos SHA-256.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from importlib import resources

import pytest
from conftest import (
    CHAVE,
    CNPJ_PRESTADOR,
    TOTAL_SN,
    TOTAL_VALORES,
    nota,
    tomador_exterior,
    tomador_pf,
    tomador_pj,
)

from nfse_nacional import (
    ISSQN,
    ErroValidacaoXSD,
    Prestador,
    Regime,
    RetencaoISSQN,
    RetencoesFederais,
    TotalTributos,
    TributacaoISSQN,
    Valores,
    assinar,
    erros_xsd,
    montar_dps,
    montar_pedido_cancelamento,
    validar_xsd,
)
from nfse_nacional.xsd import carregar_esquema, corrigir_padroes_ancorados

SHA256_OFICIAIS = {
    "CNC_v1.00.xsd": "eec2bfbf7b00e1b098f72d097a2d7a1bb103340ccd760bdfea1d539a5f7b6826",
    "DPS_v1.02.xsd": "9a63a03fc220eb1859075354fd32e7acd96c0903ee905c5dd0ca928074c25a07",
    "evento_v1.02.xsd": "72152f2610bc515d3b7a7ea51def03b2786c09c3c8d57487e7c62493e5de9e38",
    "NFSe_v1.02.xsd": "c0ff9343af22ba9672882eddffa1f0c8a5718da6aa00e644dfbb436088898d90",
    "pedRegEvento_v1.02.xsd": "4577cd8b7ecfa97cf7feb48b34be9c03c67732895768528cc7d7833f37357a03",
    "tiposCnc_v1.02.xsd": "9c71b0764f40c4e0265ce4175e31b8f1654880fbd2f5739fc7c2b44981b709f8",
    "tiposComplexos_v1.02.xsd": "e54883863f2add2dd7e14586cfc56519e2a79422e0d8bca113e962b921effe77",
    "tiposEventos_v1.02.xsd": "4e9ddebf9b88fc1841bda6658d8fce74a86041609372eb73b2add73bfc20faf0",
    "tiposSimples_v1.02.xsd": "62b3de90b9678a587b00da737866399157c11368e3a673686d6ea65f275b9a6a",
    "xmldsig-core-schema.xsd": "8c9792a056aedcadfc95bf16f2d7448a35da40df71533e20aea37d0329980c48",
}


def test_esquemas_distribuidos_sao_os_oficiais():
    pasta = resources.files("nfse_nacional").joinpath("schemas", "1.02")
    encontrados = {i.name: hashlib.sha256(i.read_bytes()).hexdigest() for i in pasta.iterdir() if i.name.endswith(".xsd")}
    assert encontrados == SHA256_OFICIAIS


def test_esquemas_compilam():
    for nome in ("DPS", "pedRegEvento", "NFSe", "evento"):
        assert carregar_esquema(nome) is not None


def test_ajuste_de_padrao_ancorado():
    original = b'<xs:pattern value="^0{0,4}\\d{1,5}$"/>'
    assert corrigir_padroes_ancorados(original) == b'<xs:pattern value="0{0,4}\\d{1,5}"/>'
    sem_ancora = b'<xs:pattern value="[0-9]{7}"/>'
    assert corrigir_padroes_ancorados(sem_ancora) == sem_ancora


# ------------------------------------------------------------------ cenários exigidos


def _prest(regime, **kw):
    return Prestador(cnpj=CNPJ_PRESTADOR, codigo_municipio="3550308", regime=regime, **kw)


CENARIOS = {
    "simples_nacional_tomador_pj": lambda: (_prest(Regime.SIMPLES_NACIONAL), nota(tomador=tomador_pj(), total=TOTAL_SN)),
    "simples_nacional_tomador_pf": lambda: (_prest(Regime.SIMPLES_NACIONAL), nota(tomador=tomador_pf(), total=TOTAL_SN)),
    "simples_nacional_sem_tomador": lambda: (_prest(Regime.SIMPLES_NACIONAL), nota(total=TOTAL_SN)),
    "simples_nacional_apuracao_3": lambda: (
        _prest(Regime.SIMPLES_NACIONAL, regime_apuracao_sn=3),
        nota(tomador=tomador_pj(), total=TOTAL_SN),
    ),
    "regime_normal_valores": lambda: (_prest(Regime.NORMAL), nota(tomador=tomador_pj(), total=TOTAL_VALORES)),
    "regime_normal_percentuais": lambda: (
        _prest(Regime.NORMAL),
        nota(
            tomador=tomador_pf(),
            total=TotalTributos(federal=Decimal("13.45"), estadual=Decimal("0"), municipal=Decimal("5"), tipo="percentuais"),
        ),
    ),
    "mei": lambda: (_prest(Regime.MEI), nota(tomador=tomador_pf())),
    "iss_retido_pelo_tomador": lambda: (
        _prest(Regime.NORMAL),
        nota(
            tomador=tomador_pj(),
            issqn=ISSQN(retencao=RetencaoISSQN.RETIDO_PELO_TOMADOR, aliquota=Decimal("2")),
            total=TOTAL_VALORES,
        ),
    ),
    "iss_retido_simples": lambda: (
        _prest(Regime.SIMPLES_NACIONAL),
        nota(tomador=tomador_pj(), issqn=ISSQN(retencao=RetencaoISSQN.RETIDO_PELO_TOMADOR, aliquota=Decimal("3.5")), total=TOTAL_SN),
    ),
    "tomador_exterior_nif": lambda: (
        _prest(Regime.SIMPLES_NACIONAL),
        nota(tomador=tomador_exterior(), total=TOTAL_SN, codigo_nbs="115022000"),
    ),
    "exportacao": lambda: (
        _prest(Regime.NORMAL),
        nota(
            tomador=tomador_exterior(),
            issqn=ISSQN(tributacao=TributacaoISSQN.EXPORTACAO, pais_resultado="US"),
            total=TOTAL_VALORES,
            codigo_nbs="115022000",
        ),
    ),
    "imunidade": lambda: (
        _prest(Regime.NORMAL),
        nota(tomador=tomador_pj(), issqn=ISSQN(tributacao=TributacaoISSQN.IMUNIDADE, tipo_imunidade=1), total=TOTAL_VALORES),
    ),
}


@pytest.mark.parametrize("cenario", sorted(CENARIOS))
def test_dps_valida_no_xsd_oficial(cenario):
    prestador, dados = CENARIOS[cenario]()
    xml = montar_dps(prestador, dados, serie="1")
    assert erros_xsd(xml) == []


@pytest.mark.parametrize("cenario", ["simples_nacional_tomador_pj", "regime_normal_valores", "tomador_exterior_nif"])
def test_dps_assinada_valida_no_xsd_oficial(cenario, certificado):
    prestador, dados = CENARIOS[cenario]()
    assinado = assinar(montar_dps(prestador, dados, serie="1"), certificado=certificado)
    validar_xsd(assinado)


def test_dps_com_descontos_deducao_e_retencoes_federais(certificado):
    prestador = _prest(Regime.NORMAL)
    dados = nota(tomador=tomador_pj(), total=TOTAL_VALORES)
    dados = dados.model_copy(
        update={
            "valores": Valores(
                valor_servico=Decimal("1500"),
                desconto_incondicionado=Decimal("50"),
                desconto_condicionado=Decimal("10"),
                deducao_valor=Decimal("100"),
                issqn=ISSQN(aliquota=Decimal("5")),
                retencoes_federais=RetencoesFederais(irrf=Decimal("22.50"), csll=Decimal("15")),
                total_tributos=TOTAL_VALORES,
            )
        }
    )
    validar_xsd(assinar(montar_dps(prestador, dados, serie="1"), certificado=certificado))


def test_dps_com_serie_maxima_e_texto_longo():
    dados = nota(total=TOTAL_SN, descricao="Linha 1\nLinha 2 " + "x" * 1900, numero=999_999_999_999_999)
    validar_xsd(montar_dps(_prest(Regime.SIMPLES_NACIONAL), dados, serie=49999))


def test_pedido_de_cancelamento_valido_no_xsd(certificado):
    pedido = montar_pedido_cancelamento(CHAVE, 1, "Erro na descrição do serviço", cnpj_autor=CNPJ_PRESTADOR)
    assert erros_xsd(pedido) == []
    validar_xsd(assinar(pedido, certificado=certificado))


# ------------------------------------------------------------------ o XSD pega erros


def test_xsd_rejeita_tag_fora_de_ordem(prestador_sn):
    xml = montar_dps(prestador_sn, nota(total=TOTAL_SN), serie="1")
    trecho = "<tpEmit>1</tpEmit><finNFSe>0</finNFSe><cLocEmi>3550308</cLocEmi>"
    assert trecho in xml
    adulterado = xml.replace(trecho, "<finNFSe>0</finNFSe><tpEmit>1</tpEmit><cLocEmi>3550308</cLocEmi>")
    assert erros_xsd(adulterado)


# ------------------------------------------------------------------ leiaute v1.02 (E1235 com 1.01)


def test_xsd_rejeita_dps_na_versao_1_01(prestador_sn):
    # A Sefin recusa a versão 1.01 com E1235; o XSD 1.02 também.
    xml = montar_dps(prestador_sn, nota(total=TOTAL_SN), serie="1")
    assert 'versao="1.02"' in xml
    assert erros_xsd(xml.replace('versao="1.02"', 'versao="1.01"'))


def test_v102_finnfse_e_inddest_sao_obrigatorios(prestador_sn):
    xml = montar_dps(prestador_sn, nota(tomador=tomador_pj(), total=TOTAL_SN), serie="1")
    assert erros_xsd(xml.replace("<finNFSe>0</finNFSe>", ""))
    assert erros_xsd(xml.replace("<indDest>0</indDest>", ""))


def test_v102_inddest_vem_depois_do_tomador(prestador_sn):
    xml = montar_dps(prestador_sn, nota(tomador=tomador_pj(), total=TOTAL_SN), serie="1")
    assert "</toma><indDest>0</indDest><serv>" in xml


def test_v102_inddest_sem_tomador_vem_depois_do_prestador(prestador_sn):
    xml = montar_dps(prestador_sn, nota(total=TOTAL_SN), serie="1")
    assert "</prest><indDest>0</indDest><serv>" in xml
    assert erros_xsd(xml) == []


def test_v102_xdescserv_e_o_ultimo_filho_de_cserv(prestador_sn):
    xml = montar_dps(prestador_sn, nota(total=TOTAL_SN, codigo_nbs="115022000"), serie="1")
    assert erros_xsd(xml) == []
    inicio = xml.index("<cServ>")
    fim = xml.index("</cServ>")
    cserv = xml[inicio:fim]
    assert "<cNBS>" in cserv
    assert cserv.rindex("<xDescServ>") > cserv.rindex("</cNBS>")


def test_v102_deducao_vai_em_vajustebc():
    dados = nota(total=TOTAL_VALORES)
    dados = dados.model_copy(update={"valores": dados.valores.model_copy(update={"deducao_valor": Decimal("10")})})
    xml = montar_dps(_prest(Regime.NORMAL), dados, serie="1")
    assert "vDedRed" not in xml
    assert "<vAjusteBC><vAjusteBCISSQN>10.00</vAjusteBCISSQN></vAjusteBC>" in xml
    assert erros_xsd(xml) == []


def test_xsd_rejeita_serie_nao_numerica(prestador_sn):
    xml = montar_dps(prestador_sn, nota(total=TOTAL_SN), serie="1")
    assert erros_xsd(xml.replace("<serie>1</serie>", "<serie>A</serie>"))


def test_xsd_rejeita_cnpj_invalido_no_formato(prestador_sn):
    xml = montar_dps(prestador_sn, nota(total=TOTAL_SN), serie="1")
    with pytest.raises(ErroValidacaoXSD) as info:
        validar_xsd(xml.replace(f"<CNPJ>{CNPJ_PRESTADOR}</CNPJ>", "<CNPJ>123</CNPJ>"))
    assert any("CNPJ" in e for e in info.value.erros)


def test_xsd_rejeita_xml_mal_formado():
    assert erros_xsd("<DPS>")[0].startswith("XML mal formado")


def test_xsd_rejeita_caractere_fora_do_latin1_em_tsstring(prestador_sn):
    # xInfComp é TSString: só aceita U+0020..U+00FF (xNome, ao contrário, aceita qualquer caractere)
    dados = nota(tomador=tomador_pj(), total=TOTAL_SN, informacoes_complementares="Pedido 中文")
    erros = erros_xsd(montar_dps(prestador_sn, dados, serie="1"))
    assert any("xInfComp" in e for e in erros)
