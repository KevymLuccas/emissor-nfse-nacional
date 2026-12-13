"""Validação contra o pacote XSD oficial v1.01 (esquemas-xsd-v1.01-20260209.zip).

Os arquivos em ``src/nfse_nacional/schemas/1.01`` são cópias byte a byte do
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
    "CNC_v1.00.xsd": "7032188bb6f137d52b16512583b739a361e6b1434c42cb539a29b8efa32f8321",
    "DPS_v1.01.xsd": "fe45e5250a48e519aba89fc6a472863b8e602ed957778fb64692804933a00d0c",
    "evento_v1.01.xsd": "986d0a1c4d27454f712169849aa7c2380aaa4560bd9c920e0ff03ba6599ae28b",
    "NFSe_v1.01.xsd": "af0bd2d8c50acba3d9c3f3f515426eca083b3f66e3211ce8dd48a7cf101818b8",
    "pedRegEvento_v1.01.xsd": "e90b6816d29cca0bd5ed8f86ad98d3b7b0d8bbfc11a7583e6ff8f98170fd4009",
    "tiposCnc_v1.00.xsd": "af606b7317824fa8fa7ad8e44bac2ad8530cd5d162ebcdec647205473c41d525",
    "tiposComplexos_v1.01.xsd": "e8e09d525574cc224ca6d1f8d8eb0366043ab2a3aa8d0d234058e6244d60e371",
    "tiposEventos_v1.01.xsd": "1b32bea21089dc232d78b62d805e9c07382f440d4e0ea2cb3fb6b82ebde68c11",
    "tiposSimples_v1.01.xsd": "830ea116c34d7310699e34b214b7214a65f7e5d3b1f09aeaa702f7e3f4283b17",
    "xmldsig-core-schema.xsd": "49848f732663aecb618d72ad6130c5c3240f0a10f3a1a8544b7d48a6c726046f",
}


def test_esquemas_distribuidos_sao_os_oficiais():
    pasta = resources.files("nfse_nacional").joinpath("schemas", "1.01")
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
    assert "<tpEmit>1</tpEmit><cLocEmi>3550308</cLocEmi>" in xml
    adulterado = xml.replace("<tpEmit>1</tpEmit><cLocEmi>3550308</cLocEmi>", "<cLocEmi>3550308</cLocEmi><tpEmit>1</tpEmit>")
    assert erros_xsd(adulterado)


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
