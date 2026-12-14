"""Montagem do XML da DPS (Declaração de Prestação de Serviço), leiaute v1.02.

Referências: Anexo I (leiaute e regras da DPS/NFS-e) e esquema ``DPS_v1.02.xsd``
publicados em https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica.

O XML sai compacto (sem espaços nem quebras entre as tags), em UTF-8, com o
namespace ``http://www.sped.fazenda.gov.br/nfse`` como namespace padrão e sem
prefixos (a Sefin rejeita prefixos com o erro E1228).

Diferenças da v1.02 em relação à v1.01 que afetam o que montamos:

* ``versao="1.02"`` na raiz (a Sefin recusa ``1.01`` com E1235);
* ``finNFSe`` (0 = NFS-e regular) logo depois de ``tpEmit``;
* ``indDest`` (0 = o destinatário é o próprio tomador) depois de ``toma``
  (ou de ``prest``, quando não há tomador);
* ``xDescServ`` passou para o fim de ``cServ`` (depois de ``cNBS``/``cIntContrib``);
* ``valores/vDedRed`` deixou de existir; a dedução/redução padrão (percentual ou
  valor) agora vai em ``valores/vAjusteBC`` (``pAjusteBCISSQN``/``vAjusteBCISSQN``).
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from lxml import etree

from . import __version__
from .erros import ErroDados
from .modelos import (
    Ambiente,
    DadosNota,
    Endereco,
    Prestador,
    Regime,
    Tomador,
    somente_digitos,
    validar_regras,
)
from .xsd import VERSAO_LEIAUTE

NS_NFSE = "http://www.sped.fazenda.gov.br/nfse"
# verAplic (TSVerAplic) aceita no máximo 20 caracteres: o padrão cabe inteiro
# (um teste garante isso; antes ele era cortado e saía "nfse-nacional-py/0.1").
VERSAO_APLICATIVO_PADRAO = f"nfse-nacional/{__version__}"

FINALIDADE_REGULAR = "0"  # finNFSe: 0 = NFS-e regular
DESTINATARIO_E_O_TOMADOR = "0"  # indDest: 0 = o destinatário é o próprio tomador
FUSO_BRASILIA = dt.timezone(dt.timedelta(hours=-3))

# Faixa de séries reservada a "emissão com aplicativo próprio" (Anexo I, campo serie).
SERIE_MIN, SERIE_MAX = 1, 49999


# ---------------------------------------------------------------- formatação


def gerar_id_dps(codigo_municipio: str, documento: str, serie: str | int, numero: int | str) -> str:
    """Monta o atributo ``Id`` de ``infDPS`` (45 caracteres).

    Regra do Anexo I (campo ``Id``):
    ``"DPS"`` + código IBGE do município do emitente (7) + tipo de inscrição
    federal (1 = CPF, 2 = CNPJ) + inscrição federal (14, CPF completado com
    zeros à esquerda) + série (5, zeros à esquerda) + número da DPS (15, zeros à
    esquerda).
    """
    mun = somente_digitos(codigo_municipio)
    if len(mun) != 7:
        raise ErroDados(f"código de município deve ter 7 dígitos: {codigo_municipio!r}")
    doc = somente_digitos(documento)
    if len(doc) == 14:
        tipo = "2"
    elif len(doc) == 11:
        tipo = "1"
    else:
        raise ErroDados(f"documento do emitente deve ser CNPJ (14) ou CPF (11): {documento!r}")
    ser = somente_digitos(str(serie))
    if not ser or len(ser) > 5:
        raise ErroDados(f"série inválida: {serie!r}")
    num = somente_digitos(str(numero))
    if not num or len(num) > 15 or int(num) < 1:
        raise ErroDados(f"número da DPS inválido: {numero!r}")
    return f"DPS{mun}{tipo}{doc.zfill(14)}{ser.zfill(5)}{num.zfill(15)}"


PADRAO_ID_DPS = r"[0-9]{7}(1[0-9]{14}|2[0-9A-Z]{14})[0-9]{20}"  # TSIdDPS v1.02, sem o "DPS"


def normalizar_id_dps(id_dps: str) -> str:
    """Id da DPS com ou sem o prefixo ``DPS`` → só as 42 posições (como pede ``GET /dps/{id}``)."""
    texto = (id_dps or "").strip().upper()
    if texto.startswith("DPS"):
        texto = texto[3:]
    if not re.fullmatch(PADRAO_ID_DPS, texto):
        raise ErroDados(
            "Id da DPS inválido: esperado DPS + 42 posições (município 7, tipo 1, inscrição 14, "
            "série 5, número 15), com ou sem o prefixo DPS"
        )
    return texto


def formatar_valor(valor: Decimal | int | float | str) -> str:
    """Formata valor monetário/percentual com 2 casas e ponto: ``1500`` → ``"1500.00"``."""
    d = Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if d < 0:
        raise ErroDados(f"valor negativo não é permitido: {valor}")
    return f"{d:.2f}"


def formatar_data_hora(momento: dt.datetime, fuso: dt.tzinfo = FUSO_BRASILIA) -> str:
    """``AAAA-MM-DDThh:mm:ss±hh:mm`` sem frações de segundo (tipo TSDateTimeUTC)."""
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=fuso)
    return momento.replace(microsecond=0).isoformat()


_TROCAS = str.maketrans(
    {
        "–": "-", "—": "-", "−": "-",
        "‘": "'", "’": "'", "“": '"', "”": '"',
        "…": "...", " ": " ", "•": "-",
    }
)


def normalizar_texto(texto: str, *, multilinha: bool = False) -> str:
    """Limpa texto para os tipos ``TSString`` do leiaute.

    ``TSString`` só aceita caracteres de U+0020 a U+00FF, sem espaço nas pontas.
    Trocamos travessões e aspas tipográficas pelos equivalentes simples e
    juntamos espaços repetidos. Com ``multilinha=True`` (``xDescServ``) as quebras
    de linha são mantidas.
    """
    t = unicodedata.normalize("NFC", texto).translate(_TROCAS)
    if multilinha:
        linhas = [re.sub(r"[ \t\f\v]+", " ", ln).strip() for ln in t.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
        t = "\n".join(linhas).strip()
    else:
        t = re.sub(r"\s+", " ", t).strip()
    return t


# ---------------------------------------------------------------- montagem


def _sub(pai: etree._Element, tag: str, texto: Optional[str] = None) -> etree._Element:
    el = etree.SubElement(pai, f"{{{NS_NFSE}}}{tag}")
    if texto is not None:
        el.text = texto
    return el


def _endereco(pai: etree._Element, end: Endereco) -> None:
    e = _sub(pai, "end")
    if end.exterior:
        ext = _sub(e, "endExt")
        _sub(ext, "cPais", end.codigo_pais)
        _sub(ext, "cEndPost", normalizar_texto(end.codigo_postal or ""))
        _sub(ext, "xCidade", normalizar_texto(end.cidade or ""))
        _sub(ext, "xEstProvReg", normalizar_texto(end.estado_provincia or ""))
    else:
        nac = _sub(e, "endNac")
        _sub(nac, "cMun", end.codigo_municipio)
        _sub(nac, "CEP", end.cep)
    _sub(e, "xLgr", normalizar_texto(end.logradouro))
    _sub(e, "nro", normalizar_texto(end.numero))
    if end.complemento:
        _sub(e, "xCpl", normalizar_texto(end.complemento))
    _sub(e, "xBairro", normalizar_texto(end.bairro))


def _prestador(pai: etree._Element, p: Prestador) -> None:
    el = _sub(pai, "prest")
    if p.cnpj:
        _sub(el, "CNPJ", p.cnpj)
    else:
        _sub(el, "CPF", p.cpf)
    if p.inscricao_municipal:
        _sub(el, "IM", normalizar_texto(p.inscricao_municipal))
    # xNome e end não são enviados quando o próprio prestador emite (E0121/E0128).
    if p.telefone:
        _sub(el, "fone", p.telefone)
    if p.email:
        _sub(el, "email", p.email)
    reg = _sub(el, "regTrib")
    _sub(reg, "opSimpNac", p.regime.op_simp_nac)
    if p.regime is Regime.SIMPLES_NACIONAL and p.regime_apuracao_sn is not None:
        _sub(reg, "regApTribSN", str(int(p.regime_apuracao_sn)))
    _sub(reg, "regEspTrib", str(int(p.regime_especial)))


def _tomador(pai: etree._Element, t: Tomador) -> None:
    el = _sub(pai, "toma")
    if t.cnpj:
        _sub(el, "CNPJ", t.cnpj)
    elif t.cpf:
        _sub(el, "CPF", t.cpf)
    elif t.nif:
        _sub(el, "NIF", normalizar_texto(t.nif))
    else:
        _sub(el, "cNaoNIF", str(int(t.motivo_sem_nif)))  # type: ignore[arg-type]
    if t.inscricao_municipal:
        _sub(el, "IM", normalizar_texto(t.inscricao_municipal))
    _sub(el, "xNome", normalizar_texto(t.nome))
    if t.endereco is not None:
        _endereco(el, t.endereco)
    if t.telefone:
        _sub(el, "fone", t.telefone)
    if t.email:
        _sub(el, "email", t.email)


def _servico(pai: etree._Element, nota: DadosNota) -> None:
    s = nota.servico
    serv = _sub(pai, "serv")
    loc = _sub(serv, "locPrest")
    if s.municipio_prestacao:
        _sub(loc, "cLocPrestacao", s.municipio_prestacao)
    else:
        _sub(loc, "cPaisPrestacao", s.pais_prestacao)
    c = _sub(serv, "cServ")
    _sub(c, "cTribNac", s.codigo_tributacao_nacional)
    if s.codigo_tributacao_municipal:
        _sub(c, "cTribMun", s.codigo_tributacao_municipal)
    if s.codigo_nbs:
        _sub(c, "cNBS", s.codigo_nbs)
    if s.codigo_interno:
        _sub(c, "cIntContrib", s.codigo_interno)
    _sub(c, "xDescServ", normalizar_texto(s.descricao, multilinha=True))  # v1.02: último de cServ
    if s.informacoes_complementares:
        info = _sub(serv, "infoCompl")
        _sub(info, "xInfComp", normalizar_texto(s.informacoes_complementares))


def _valores(pai: etree._Element, nota: DadosNota) -> None:
    v = nota.valores
    val = _sub(pai, "valores")
    vsp = _sub(val, "vServPrest")
    _sub(vsp, "vServ", formatar_valor(v.valor_servico))
    if v.desconto_incondicionado is not None or v.desconto_condicionado is not None:
        desc = _sub(val, "vDescCondIncond")
        if v.desconto_incondicionado is not None:
            _sub(desc, "vDescIncond", formatar_valor(v.desconto_incondicionado))
        if v.desconto_condicionado is not None:
            _sub(desc, "vDescCond", formatar_valor(v.desconto_condicionado))
    if v.deducao_percentual is not None or v.deducao_valor is not None:
        # v1.02: vDedRed (pDR/vDR) foi substituído por vAjusteBC, com a mesma escolha
        # entre percentual e valor para ajustar a base de cálculo do ISSQN.
        ajuste = _sub(val, "vAjusteBC")
        if v.deducao_percentual is not None:
            _sub(ajuste, "pAjusteBCISSQN", formatar_valor(v.deducao_percentual))
        else:
            _sub(ajuste, "vAjusteBCISSQN", formatar_valor(v.deducao_valor))  # type: ignore[arg-type]

    trib = _sub(val, "trib")
    iss = v.issqn
    mun = _sub(trib, "tribMun")
    _sub(mun, "tribISSQN", str(int(iss.tributacao)))
    if iss.pais_resultado:
        _sub(mun, "cPaisResult", iss.pais_resultado)
    if iss.tipo_imunidade is not None:
        _sub(mun, "tpImunidade", str(iss.tipo_imunidade))
    _sub(mun, "tpRetISSQN", str(int(iss.retencao)))
    if iss.aliquota is not None:
        _sub(mun, "pAliq", formatar_valor(iss.aliquota))

    rf = v.retencoes_federais
    if rf is not None and not rf.vazio:
        fed = _sub(trib, "tribFed")
        if rf.contribuicao_previdenciaria is not None:
            _sub(fed, "vRetCP", formatar_valor(rf.contribuicao_previdenciaria))
        if rf.irrf is not None:
            _sub(fed, "vRetIRRF", formatar_valor(rf.irrf))
        if rf.csll is not None:
            _sub(fed, "vRetCSLL", formatar_valor(rf.csll))

    tot = _sub(trib, "totTrib")
    tt = v.total_tributos
    if tt is None or tt.nao_informar:
        _sub(tot, "indTotTrib", "0")
    elif tt.percentual_simples is not None:
        _sub(tot, "pTotTribSN", formatar_valor(tt.percentual_simples))
    elif tt.tipo == "valores":
        g = _sub(tot, "vTotTrib")
        _sub(g, "vTotTribFed", formatar_valor(tt.federal))  # type: ignore[arg-type]
        _sub(g, "vTotTribEst", formatar_valor(tt.estadual))  # type: ignore[arg-type]
        _sub(g, "vTotTribMun", formatar_valor(tt.municipal))  # type: ignore[arg-type]
    else:
        g = _sub(tot, "pTotTrib")
        _sub(g, "pTotTribFed", formatar_valor(tt.federal))  # type: ignore[arg-type]
        _sub(g, "pTotTribEst", formatar_valor(tt.estadual))  # type: ignore[arg-type]
        _sub(g, "pTotTribMun", formatar_valor(tt.municipal))  # type: ignore[arg-type]


def montar_dps_elemento(
    prestador: Prestador,
    nota: DadosNota,
    *,
    ambiente: Ambiente | str = Ambiente.PRODUCAO_RESTRITA,
    serie: str | int | None = None,
    versao_aplicativo: str = VERSAO_APLICATIVO_PADRAO,
    agora: Optional[dt.datetime] = None,
    fuso: dt.tzinfo = FUSO_BRASILIA,
) -> etree._Element:
    """Como :func:`montar_dps`, mas devolve o elemento ``lxml`` da raiz."""
    ambiente = Ambiente(ambiente)
    validar_regras(prestador, nota)

    serie_txt = somente_digitos(str(nota.serie or serie or ""))
    if not serie_txt:
        raise ErroDados("informe a série da DPS (configuração [emissao].serie ou campo serie da nota)")
    if not SERIE_MIN <= int(serie_txt) <= SERIE_MAX:
        raise ErroDados(
            f"série {serie_txt} fora da faixa 1-49999 reservada a aplicativo próprio (Anexo I, campo serie)"
        )
    serie_txt = str(int(serie_txt))
    versao_aplicativo = (versao_aplicativo or VERSAO_APLICATIVO_PADRAO).strip()
    if not 1 <= len(versao_aplicativo) <= 20:
        raise ErroDados("versao_aplicativo deve ter de 1 a 20 caracteres")

    emissao = nota.emissao or agora or dt.datetime.now(fuso)
    if emissao.tzinfo is None:
        emissao = emissao.replace(tzinfo=fuso)
    competencia = nota.competencia or emissao.astimezone(fuso).date()

    id_dps = gerar_id_dps(prestador.codigo_municipio, prestador.documento, serie_txt, nota.numero)

    raiz = etree.Element(f"{{{NS_NFSE}}}DPS", nsmap={None: NS_NFSE})
    raiz.set("versao", VERSAO_LEIAUTE)
    inf = _sub(raiz, "infDPS")
    inf.set("Id", id_dps)
    _sub(inf, "tpAmb", ambiente.tp_amb)
    _sub(inf, "dhEmi", formatar_data_hora(emissao, fuso))
    _sub(inf, "verAplic", versao_aplicativo)
    _sub(inf, "serie", serie_txt)
    _sub(inf, "nDPS", str(nota.numero))
    _sub(inf, "dCompet", competencia.isoformat())
    _sub(inf, "tpEmit", "1")
    _sub(inf, "finNFSe", FINALIDADE_REGULAR)
    _sub(inf, "cLocEmi", prestador.codigo_municipio)
    _prestador(inf, prestador)
    if nota.tomador is not None:
        _tomador(inf, nota.tomador)
    _sub(inf, "indDest", DESTINATARIO_E_O_TOMADOR)
    _servico(inf, nota)
    _valores(inf, nota)
    return raiz


def serializar(elemento: etree._Element) -> str:
    """Serializa compacto, UTF-8, com declaração XML."""
    corpo = etree.tostring(elemento, encoding="UTF-8", xml_declaration=False).decode("utf-8")
    return '<?xml version="1.0" encoding="UTF-8"?>' + corpo


def montar_dps(
    prestador: Prestador,
    nota: DadosNota,
    *,
    ambiente: Ambiente | str = Ambiente.PRODUCAO_RESTRITA,
    serie: str | int | None = None,
    versao_aplicativo: str = VERSAO_APLICATIVO_PADRAO,
    agora: Optional[dt.datetime] = None,
    fuso: dt.tzinfo = FUSO_BRASILIA,
) -> str:
    """Monta o XML (``str``) da DPS, ainda sem assinatura.

    * ``ambiente``: define ``tpAmb`` (1 produção, 2 produção restrita/homologação).
    * ``serie``: série padrão quando a nota não traz a sua (1 a 49999).
    * ``agora``: data/hora de emissão quando a nota não traz ``emissao``.
    """
    return serializar(
        montar_dps_elemento(
            prestador, nota, ambiente=ambiente, serie=serie, versao_aplicativo=versao_aplicativo, agora=agora, fuso=fuso
        )
    )


def extrair_id(xml: str | bytes) -> str:
    """Lê o atributo ``Id`` do primeiro filho da raiz (``infDPS``/``infPedReg``)."""
    dados = xml.encode("utf-8") if isinstance(xml, str) else xml
    raiz = etree.fromstring(dados, etree.XMLParser(resolve_entities=False, no_network=True))
    filho = raiz[0]
    ident = filho.get("Id")
    if not ident:
        raise ErroDados("elemento sem atributo Id")
    return ident
