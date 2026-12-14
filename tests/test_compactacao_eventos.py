"""GZip+Base64 e pedido de cancelamento."""

from __future__ import annotations

import base64
import datetime as dt
import gzip

import pytest
from conftest import CHAVE, CNPJ_PRESTADOR, CPF_TOMADOR
from lxml import etree

from nfse_nacional import (
    ErroDados,
    ErroNFSe,
    compactar_b64,
    descompactar_b64,
    erros_xsd,
    gerar_id_evento,
    montar_pedido_cancelamento,
)
from nfse_nacional.eventos import validar_chave

NS = {"n": "http://www.sped.fazenda.gov.br/nfse"}
XML = '<?xml version="1.0" encoding="UTF-8"?><DPS xmlns="http://www.sped.fazenda.gov.br/nfse"><x>Serviço ção</x></DPS>'


# ------------------------------------------------------------------ gzip + base64


def test_ida_e_volta():
    assert descompactar_b64(compactar_b64(XML)) == XML


def test_saida_e_gzip_de_verdade_e_deterministica():
    b64 = compactar_b64(XML)
    bruto = base64.b64decode(b64)
    assert bruto[:2] == b"\x1f\x8b"
    assert gzip.decompress(bruto).decode("utf-8") == XML
    assert compactar_b64(XML) == b64


def test_aceita_bytes():
    assert descompactar_b64(compactar_b64(XML.encode("utf-8"))) == XML


def test_base64_sem_gzip():
    assert descompactar_b64(base64.b64encode(XML.encode("utf-8"))) == XML


def test_base64_aninhado():
    duplo = base64.b64encode(compactar_b64(XML).encode("ascii"))
    assert descompactar_b64(duplo) == XML


def test_conteudo_invalido():
    with pytest.raises(ErroNFSe):
        descompactar_b64(base64.b64encode(b"\xff\xfe\x00binario"))


# ------------------------------------------------------------------ evento de cancelamento


def test_id_do_evento():
    ident = gerar_id_evento(CHAVE)
    assert ident == "PRE" + CHAVE + "101101"
    assert len(ident) == 59


def test_pedido_de_cancelamento_campos():
    momento = dt.datetime(2026, 12, 11, 9, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
    xml = montar_pedido_cancelamento(
        CHAVE, 9, "  Cancelamento — nota emitida em duplicidade ", cnpj_autor=CNPJ_PRESTADOR, dh_evento=momento
    )
    raiz = etree.fromstring(xml.encode())
    assert etree.QName(raiz).localname == "pedRegEvento" and raiz.get("versao") == "1.02"
    inf = raiz.find("n:infPedReg", NS)
    assert inf.get("Id") == "PRE" + CHAVE + "101101"
    assert [etree.QName(e).localname for e in inf] == ["tpAmb", "verAplic", "dhEvento", "CNPJAutor", "chNFSe", "e101101"]
    assert inf.findtext("n:tpAmb", namespaces=NS) == "2"
    assert inf.findtext("n:dhEvento", namespaces=NS) == "2026-12-11T09:00:00-03:00"
    assert inf.findtext("n:e101101/n:xDesc", namespaces=NS) == "Cancelamento de NFS-e"
    assert inf.findtext("n:e101101/n:cMotivo", namespaces=NS) == "9"
    assert inf.findtext("n:e101101/n:xMotivo", namespaces=NS) == "Cancelamento - nota emitida em duplicidade"


CHAVE_ALFA = "4106902" + "2" + "2" + "12ABC34501DE35" + "0000000000001" + "2612" + "00001" + "XW0A" + "7"


def test_validar_chave_segue_tschavenfse():
    # chave real tem letras (documento alfanumérico e código aleatório); antes só 50 dígitos passavam
    assert validar_chave(CHAVE_ALFA) == CHAVE_ALFA
    assert validar_chave(f"  {CHAVE_ALFA.lower()} ") == CHAVE_ALFA
    assert validar_chave("NFS" + CHAVE_ALFA) == CHAVE_ALFA
    assert validar_chave(CHAVE) == CHAVE


@pytest.mark.parametrize(
    "ruim",
    [
        "123",
        CHAVE_ALFA[:-1] + "A",  # dígito verificador tem de ser número
        "A" + CHAVE_ALFA[1:],  # município é numérico
        CHAVE_ALFA[:23] + "X" + CHAVE_ALFA[24:],  # bloco de 22 dígitos
        CHAVE_ALFA[:30] + "-" + CHAVE_ALFA[31:],
    ],
)
def test_validar_chave_recusa_fora_do_padrao(ruim):
    with pytest.raises(ErroDados, match="TSChaveNFSe"):
        validar_chave(ruim)


def test_pedido_de_cancelamento_com_chave_alfanumerica_valida_no_xsd():
    xml = montar_pedido_cancelamento(CHAVE_ALFA.lower(), 1, "Erro na descrição do serviço", cnpj_autor=CNPJ_PRESTADOR)
    assert f"<chNFSe>{CHAVE_ALFA}</chNFSe>" in xml
    assert f'Id="PRE{CHAVE_ALFA}101101"' in xml
    assert erros_xsd(xml) == []


def test_pedido_com_cpf_do_autor():
    xml = montar_pedido_cancelamento(CHAVE, 1, "Erro no valor do serviço", cpf_autor=CPF_TOMADOR)
    assert "<CPFAutor>12345678909</CPFAutor>" in xml


@pytest.mark.parametrize(
    "kw",
    [
        {"chave": "123", "codigo_motivo": 1, "motivo": "Motivo suficientemente longo"},
        {"chave": CHAVE, "codigo_motivo": 3, "motivo": "Motivo suficientemente longo"},
        {"chave": CHAVE, "codigo_motivo": 1, "motivo": "curto"},
        {"chave": CHAVE, "codigo_motivo": 1, "motivo": "x" * 256},
        {"chave": CHAVE, "codigo_motivo": 1, "motivo": "Motivo com 中文 caracteres"},
    ],
)
def test_pedido_invalido(kw):
    with pytest.raises(ErroDados):
        montar_pedido_cancelamento(**kw, cnpj_autor=CNPJ_PRESTADOR)


def test_pedido_exige_um_autor():
    with pytest.raises(ErroDados, match="autor"):
        montar_pedido_cancelamento(CHAVE, 1, "Motivo suficientemente longo")
    with pytest.raises(ErroDados, match="autor"):
        montar_pedido_cancelamento(CHAVE, 1, "Motivo suficientemente longo", cnpj_autor=CNPJ_PRESTADOR, cpf_autor=CPF_TOMADOR)
