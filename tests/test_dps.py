"""Montagem da DPS: campos, Id, formatação e regras locais."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from conftest import AGORA, CNPJ_PRESTADOR, TOTAL_SN, TOTAL_VALORES, nota, tomador_exterior, tomador_pf, tomador_pj
from lxml import etree

from nfse_nacional import (
    ISSQN,
    Ambiente,
    ErroDados,
    Prestador,
    Regime,
    RetencaoISSQN,
    TotalTributos,
    TributacaoISSQN,
    gerar_id_dps,
    montar_dps,
)
from nfse_nacional.dps import extrair_id, formatar_data_hora, formatar_valor, normalizar_texto

NS = {"n": "http://www.sped.fazenda.gov.br/nfse"}


def _xml(prestador, dados, **kw):
    return montar_dps(prestador, dados, serie="1", **kw)


def _raiz(xml: str):
    return etree.fromstring(xml.encode("utf-8"))


def _txt(raiz, caminho):
    return raiz.findtext(caminho, namespaces=NS)


# ------------------------------------------------------------------ Id


def test_id_cnpj_tem_45_caracteres_e_zeros_a_esquerda():
    ident = gerar_id_dps("3550308", CNPJ_PRESTADOR, 1, 42)
    assert ident == "DPS" + "3550308" + "2" + CNPJ_PRESTADOR + "00001" + "000000000000042"
    assert len(ident) == 45


def test_id_cpf_completa_14_digitos_e_tipo_1():
    ident = gerar_id_dps("3550308", "123.456.789-09", "7", 3)
    assert ident[10] == "1"
    assert ident[11:25] == "00012345678909"
    assert ident[25:30] == "00007"


def test_id_numero_maximo_de_15_digitos():
    ident = gerar_id_dps("3550308", CNPJ_PRESTADOR, 49999, 999_999_999_999_999)
    assert ident.endswith("49999999999999999999")


@pytest.mark.parametrize(
    "mun,doc,serie,num",
    [
        ("355030", CNPJ_PRESTADOR, 1, 1),  # município com 6 dígitos
        ("3550308", "123", 1, 1),  # documento inválido
        ("3550308", CNPJ_PRESTADOR, 123456, 1),  # série com 6 dígitos
        ("3550308", CNPJ_PRESTADOR, 1, 0),  # número zero
        ("3550308", CNPJ_PRESTADOR, 1, 10**15),  # número com 16 dígitos
    ],
)
def test_id_rejeita_entradas_invalidas(mun, doc, serie, num):
    with pytest.raises(ErroDados):
        gerar_id_dps(mun, doc, serie, num)


def test_id_no_xml_bate_com_serie_e_numero(prestador_sn):
    xml = _xml(prestador_sn, nota(tomador=tomador_pj(), total=TOTAL_SN, numero=123))
    raiz = _raiz(xml)
    ident = extrair_id(xml)
    assert ident == gerar_id_dps("3550308", CNPJ_PRESTADOR, 1, 123)
    # no corpo, série e número vão sem zeros não significativos
    assert _txt(raiz, "n:infDPS/n:serie") == "1"
    assert _txt(raiz, "n:infDPS/n:nDPS") == "123"


def test_serie_da_nota_tem_prioridade_e_perde_zeros(prestador_sn):
    dados = nota(total=TOTAL_SN).model_copy(update={"serie": "00010"})
    raiz = _raiz(_xml(prestador_sn, dados))
    assert _txt(raiz, "n:infDPS/n:serie") == "10"
    assert raiz[0].get("Id")[25:30] == "00010"


@pytest.mark.parametrize("serie", ["0", "50000", "99999"])
def test_serie_fora_da_faixa_de_aplicativo_proprio(prestador_sn, serie):
    with pytest.raises(ErroDados, match="49999"):
        montar_dps(prestador_sn, nota(total=TOTAL_SN), serie=serie)


# ------------------------------------------------------------------ campos


def test_cabecalho_da_dps(prestador_sn):
    xml = _xml(prestador_sn, nota(total=TOTAL_SN))
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?><DPS xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.02">')
    raiz = _raiz(xml)
    assert _txt(raiz, "n:infDPS/n:tpAmb") == "2"
    assert _txt(raiz, "n:infDPS/n:dhEmi") == "2026-12-10T14:30:05-03:00"
    assert _txt(raiz, "n:infDPS/n:dCompet") == "2026-12-10"
    assert _txt(raiz, "n:infDPS/n:tpEmit") == "1"
    assert _txt(raiz, "n:infDPS/n:finNFSe") == "0"
    assert _txt(raiz, "n:infDPS/n:indDest") == "0"
    assert _txt(raiz, "n:infDPS/n:cLocEmi") == "3550308"


def test_veraplic_padrao_traz_a_versao_inteira(prestador_sn):
    # Antes era "nfse-nacional-py/0.1.0" cortado em 20 caracteres ("nfse-nacional-py/0.1").
    from nfse_nacional import __version__

    ver = _txt(_raiz(_xml(prestador_sn, nota(total=TOTAL_SN))), "n:infDPS/n:verAplic")
    assert ver == f"nfse-nacional/{__version__}"
    assert len(ver) <= 20  # TSVerAplic


def test_xml_compacto_sem_prefixos(prestador_sn):
    xml = _xml(prestador_sn, nota(tomador=tomador_pj(), total=TOTAL_SN))
    assert ">\n" not in xml and "> <" not in xml
    assert "ns0:" not in xml and "xmlns:" not in xml


def test_producao_usa_tpamb_1(prestador_sn):
    raiz = _raiz(_xml(prestador_sn, nota(total=TOTAL_SN), ambiente=Ambiente.PRODUCAO))
    assert _txt(raiz, "n:infDPS/n:tpAmb") == "1"


def test_prestador_nao_envia_nome_nem_endereco(prestador_sn):
    raiz = _raiz(_xml(prestador_sn, nota(total=TOTAL_SN)))
    prest = raiz.find("n:infDPS/n:prest", NS)
    tags = [etree.QName(e).localname for e in prest]
    assert tags == ["CNPJ", "IM", "fone", "email", "regTrib"]
    assert _txt(prest, "n:regTrib/n:opSimpNac") == "3"
    assert _txt(prest, "n:regTrib/n:regApTribSN") == "1"
    assert _txt(prest, "n:regTrib/n:regEspTrib") == "0"


@pytest.mark.parametrize("regime,op", [(Regime.NORMAL, "1"), (Regime.MEI, "2"), (Regime.SIMPLES_NACIONAL, "3")])
def test_opsimpnac_por_regime(regime, op):
    p = Prestador(cnpj=CNPJ_PRESTADOR, codigo_municipio="3550308", regime=regime)
    total = TOTAL_SN if regime is Regime.SIMPLES_NACIONAL else (None if regime is Regime.MEI else TOTAL_VALORES)
    raiz = _raiz(_xml(p, nota(total=total)))
    assert _txt(raiz, "n:infDPS/n:prest/n:regTrib/n:opSimpNac") == op
    tem_ap = raiz.find("n:infDPS/n:prest/n:regTrib/n:regApTribSN", NS) is not None
    assert tem_ap is (regime is Regime.SIMPLES_NACIONAL)


def test_tomador_pj_com_endereco(prestador_sn):
    raiz = _raiz(_xml(prestador_sn, nota(tomador=tomador_pj(), total=TOTAL_SN)))
    toma = raiz.find("n:infDPS/n:toma", NS)
    assert _txt(toma, "n:CNPJ") == "98765432000198"
    assert _txt(toma, "n:xNome") == "Cliente Exemplo S.A."
    assert _txt(toma, "n:end/n:endNac/n:cMun") == "3550308"
    assert _txt(toma, "n:end/n:endNac/n:CEP") == "01001000"


def test_tomador_pf(prestador_sn):
    raiz = _raiz(_xml(prestador_sn, nota(tomador=tomador_pf(), total=TOTAL_SN)))
    assert _txt(raiz, "n:infDPS/n:toma/n:CPF") == "12345678909"
    assert raiz.find("n:infDPS/n:toma/n:end", NS) is None


def test_tomador_exterior(prestador_sn):
    dados = nota(tomador=tomador_exterior(), total=TOTAL_SN, codigo_nbs="115022000")
    raiz = _raiz(_xml(prestador_sn, dados))
    toma = raiz.find("n:infDPS/n:toma", NS)
    assert _txt(toma, "n:NIF") == "EX-99887766"
    assert _txt(toma, "n:end/n:endExt/n:cPais") == "US"
    assert _txt(raiz, "n:infDPS/n:serv/n:cServ/n:cNBS") == "115022000"


def test_sem_tomador_omite_grupo(prestador_sn):
    raiz = _raiz(_xml(prestador_sn, nota(total=TOTAL_SN)))
    assert raiz.find("n:infDPS/n:toma", NS) is None


def test_servico_e_valores(prestador_sn):
    dados = nota(total=TOTAL_SN, codigo_tributacao_municipal="001", informacoes_complementares="Pedido 123")
    raiz = _raiz(_xml(prestador_sn, dados))
    assert _txt(raiz, "n:infDPS/n:serv/n:locPrest/n:cLocPrestacao") == "3550308"
    assert _txt(raiz, "n:infDPS/n:serv/n:cServ/n:cTribNac") == "010701"
    assert _txt(raiz, "n:infDPS/n:serv/n:cServ/n:cTribMun") == "001"
    assert _txt(raiz, "n:infDPS/n:serv/n:infoCompl/n:xInfComp") == "Pedido 123"
    assert _txt(raiz, "n:infDPS/n:valores/n:vServPrest/n:vServ") == "1500.00"
    assert _txt(raiz, "n:infDPS/n:valores/n:trib/n:tribMun/n:tribISSQN") == "1"
    assert _txt(raiz, "n:infDPS/n:valores/n:trib/n:tribMun/n:tpRetISSQN") == "1"
    assert _txt(raiz, "n:infDPS/n:valores/n:trib/n:totTrib/n:pTotTribSN") == "6.00"


def test_iss_retido_com_aliquota(prestador_normal):
    iss = ISSQN(retencao=RetencaoISSQN.RETIDO_PELO_TOMADOR, aliquota=Decimal("2"))
    raiz = _raiz(_xml(prestador_normal, nota(tomador=tomador_pj(), issqn=iss, total=TOTAL_VALORES)))
    mun = raiz.find("n:infDPS/n:valores/n:trib/n:tribMun", NS)
    assert [etree.QName(e).localname for e in mun] == ["tribISSQN", "tpRetISSQN", "pAliq"]
    assert _txt(mun, "n:tpRetISSQN") == "2"
    assert _txt(mun, "n:pAliq") == "2.00"
    assert _txt(raiz, "n:infDPS/n:valores/n:trib/n:totTrib/n:vTotTrib/n:vTotTribMun") == "75.00"


def test_mei_sem_total_usa_indtottrib_zero(prestador_mei):
    raiz = _raiz(_xml(prestador_mei, nota()))
    assert _txt(raiz, "n:infDPS/n:valores/n:trib/n:totTrib/n:indTotTrib") == "0"


def test_competencia_explicita(prestador_sn):
    dados = nota(total=TOTAL_SN).model_copy(update={"competencia": dt.date(2026, 11, 30)})
    assert _txt(_raiz(_xml(prestador_sn, dados)), "n:infDPS/n:dCompet") == "2026-11-30"


# ------------------------------------------------------------------ formatação


@pytest.mark.parametrize(
    "entrada,saida", [(1500, "1500.00"), ("10.005", "10.01"), (Decimal("0.004"), "0.00"), (2.5, "2.50")]
)
def test_formatar_valor(entrada, saida):
    assert formatar_valor(entrada) == saida


def test_formatar_valor_negativo():
    with pytest.raises(ErroDados):
        formatar_valor(-1)


def test_formatar_data_hora_sem_fuso_e_sem_microssegundos():
    assert formatar_data_hora(dt.datetime(2026, 1, 2, 3, 4, 5, 999)) == "2026-01-02T03:04:05-03:00"
    assert formatar_data_hora(AGORA) == "2026-12-10T14:30:05-03:00"


def test_normalizar_texto():
    assert normalizar_texto("  Serviço — “consultoria”   mensal ") == 'Serviço - "consultoria" mensal'
    assert normalizar_texto("linha 1  \r\n  linha 2", multilinha=True) == "linha 1\nlinha 2"


# ------------------------------------------------------------------ regras do Anexo I


def test_mei_nao_pode_ter_retencao(prestador_mei):
    with pytest.raises(ErroDados, match="E0583"):
        montar_dps(prestador_mei, nota(issqn=ISSQN(retencao=RetencaoISSQN.RETIDO_PELO_TOMADOR)), serie=1)


def test_sem_total_tributos_para_simples(prestador_sn):
    with pytest.raises(ErroDados, match="total_tributos"):
        montar_dps(prestador_sn, nota(), serie=1)


def test_nao_optante_nao_usa_percentual_simples(prestador_normal):
    with pytest.raises(ErroDados, match="E0710"):
        montar_dps(prestador_normal, nota(total=TOTAL_SN), serie=1)


def test_simples_nao_usa_indtottrib(prestador_sn):
    with pytest.raises(ErroDados, match="E0712"):
        montar_dps(prestador_sn, nota(total=TotalTributos(nao_informar=True)), serie=1)


def test_exterior_exige_nbs(prestador_sn):
    with pytest.raises(ErroDados, match="E0318"):
        montar_dps(prestador_sn, nota(tomador=tomador_exterior(), total=TOTAL_SN), serie=1)


def test_exportacao_exige_pais_resultado(prestador_sn):
    iss = ISSQN(tributacao=TributacaoISSQN.EXPORTACAO)
    with pytest.raises(ErroDados, match="cPaisResult"):
        montar_dps(prestador_sn, nota(tomador=tomador_exterior(), issqn=iss, total=TOTAL_SN, codigo_nbs="115022000"), serie=1)


def test_mei_com_regime_especial_e_rejeitado():
    with pytest.raises(ValueError, match="E0174"):
        Prestador(cnpj=CNPJ_PRESTADOR, codigo_municipio="3550308", regime=Regime.MEI, regime_especial=6)


@pytest.mark.parametrize(
    "kw",
    [
        {"tributacao": TributacaoISSQN.IMUNIDADE},  # falta tipo_imunidade (E0592)
        {"tributacao": TributacaoISSQN.NAO_INCIDENCIA, "retencao": RetencaoISSQN.RETIDO_PELO_TOMADOR},  # E0580
        {"tributacao": TributacaoISSQN.NAO_INCIDENCIA, "aliquota": Decimal("2")},  # E0602
        {"aliquota": Decimal("5.01")},  # alíquota acima de 5 %
    ],
)
def test_issqn_inconsistente(kw):
    with pytest.raises(ValueError):
        ISSQN(**kw)


def test_cnpj_com_digito_errado_e_rejeitado():
    with pytest.raises(ValueError, match="CNPJ"):
        Prestador(cnpj="12345678000100", codigo_municipio="3550308")
