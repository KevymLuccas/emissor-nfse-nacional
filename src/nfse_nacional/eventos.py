"""Pedido de registro de evento: cancelamento de NFS-e (evento 101101).

Leiaute ``pedRegEvento`` v1.01 (``pedRegEvento_v1.01.xsd`` / ``tiposEventos_v1.01.xsd``)
e Anexo II (leiaute e regras dos eventos).

O ``Id`` de ``infPedReg`` é ``"PRE"`` + chave de acesso (50) + código do evento (6),
o que fecha os 59 caracteres do padrão ``PRE[0-9]{56}`` do XSD. A anotação do XSD
ainda cita um "número do pedido" no fim do Id, mas o padrão do próprio tipo e o
Anexo II não deixam espaço para ele; seguimos o padrão.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Optional, Union

from lxml import etree

from .dps import FUSO_BRASILIA, NS_NFSE, VERSAO_APLICATIVO_PADRAO, formatar_data_hora, normalizar_texto, serializar
from .erros import ErroDados
from .modelos import Ambiente, MotivoCancelamento, cnpj_valido, cpf_valido, somente_digitos
from .xsd import VERSAO_LEIAUTE

CODIGO_CANCELAMENTO = "101101"
DESCRICAO_CANCELAMENTO = "Cancelamento de NFS-e"


def validar_chave(chave: str) -> str:
    """Confere a chave de acesso da NFS-e (50 dígitos) e devolve só os dígitos."""
    texto = (chave or "").strip()
    if not re.fullmatch(r"\d{50}", texto):
        raise ErroDados("a chave de acesso da NFS-e deve ter exatamente 50 dígitos")
    return texto


def gerar_id_evento(chave: str, codigo_evento: str = CODIGO_CANCELAMENTO) -> str:
    """``"PRE"`` + chave (50) + código do evento (6)."""
    if not re.fullmatch(r"\d{6}", codigo_evento):
        raise ErroDados("código do evento deve ter 6 dígitos")
    return f"PRE{validar_chave(chave)}{codigo_evento}"


def montar_pedido_cancelamento(
    chave: str,
    codigo_motivo: Union[MotivoCancelamento, int],
    motivo: str,
    *,
    cnpj_autor: Optional[str] = None,
    cpf_autor: Optional[str] = None,
    ambiente: Union[Ambiente, str] = Ambiente.PRODUCAO_RESTRITA,
    versao_aplicativo: str = VERSAO_APLICATIVO_PADRAO,
    dh_evento: Optional[dt.datetime] = None,
    fuso: dt.tzinfo = FUSO_BRASILIA,
) -> str:
    """Monta o XML (sem assinatura) do pedido de cancelamento.

    * ``codigo_motivo``: 1 erro na emissão, 2 serviço não prestado, 9 outros.
    * ``motivo``: texto livre de 15 a 255 caracteres (``xMotivo``).
    * ``cnpj_autor``/``cpf_autor``: quem pede o cancelamento (normalmente o prestador).
    """
    ambiente = Ambiente(ambiente)
    try:
        cod = MotivoCancelamento(int(codigo_motivo))
    except ValueError:
        raise ErroDados("código do motivo de cancelamento deve ser 1, 2 ou 9") from None
    texto = normalizar_texto(motivo or "")
    if not 15 <= len(texto) <= 255:
        raise ErroDados("o motivo do cancelamento deve ter de 15 a 255 caracteres")
    if any(ord(c) > 0xFF for c in texto):
        raise ErroDados("o motivo do cancelamento só aceita caracteres latinos (ISO-8859-1)")

    cnpj = somente_digitos(cnpj_autor) if cnpj_autor else None
    cpf = somente_digitos(cpf_autor) if cpf_autor else None
    if bool(cnpj) == bool(cpf):
        raise ErroDados("informe exatamente um entre cnpj_autor e cpf_autor")
    if cnpj and not cnpj_valido(cnpj):
        raise ErroDados("CNPJ do autor inválido")
    if cpf and not cpf_valido(cpf):
        raise ErroDados("CPF do autor inválido")

    ident = gerar_id_evento(chave)
    momento = dh_evento or dt.datetime.now(fuso)

    def sub(pai: etree._Element, tag: str, valor: Optional[str] = None) -> etree._Element:
        el = etree.SubElement(pai, f"{{{NS_NFSE}}}{tag}")
        if valor is not None:
            el.text = valor
        return el

    raiz = etree.Element(f"{{{NS_NFSE}}}pedRegEvento", nsmap={None: NS_NFSE})
    raiz.set("versao", VERSAO_LEIAUTE)
    inf = sub(raiz, "infPedReg")
    inf.set("Id", ident)
    sub(inf, "tpAmb", ambiente.tp_amb)
    sub(inf, "verAplic", (versao_aplicativo or VERSAO_APLICATIVO_PADRAO).strip()[:20])
    sub(inf, "dhEvento", formatar_data_hora(momento, fuso))
    if cnpj:
        sub(inf, "CNPJAutor", cnpj)
    else:
        sub(inf, "CPFAutor", cpf)
    sub(inf, "chNFSe", chave.strip())
    ev = sub(inf, "e" + CODIGO_CANCELAMENTO)
    sub(ev, "xDesc", DESCRICAO_CANCELAMENTO)
    sub(ev, "cMotivo", str(int(cod)))
    sub(ev, "xMotivo", texto)
    return serializar(raiz)
