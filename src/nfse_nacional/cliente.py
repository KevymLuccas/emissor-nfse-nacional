"""Cliente HTTP das APIs da Sefin Nacional e do ADN (mTLS com certificado A1).

Métodos (Manual de Contribuintes - Emissor Público API e Manual Integrado):

* ``POST /nfse``: recebe a DPS e devolve a NFS-e (síncrono);
* ``GET /nfse/{chaveAcesso}``: consulta a NFS-e;
* ``GET /dps/{id}``: descobre a chave de acesso a partir do Id da DPS (o ``id``
  vai sem o prefixo ``DPS``: só as 42 posições; com o prefixo a Sefin responde E2400);
* ``POST /nfse/{chaveAcesso}/eventos``: registra eventos (aqui, cancelamento);
* ``GET /nfse/{chaveAcesso}/eventos/{tipo}/{seq}``: consulta um evento registrado;
* ``GET /danfse/{chaveAcesso}`` (ADN): PDF do DANFSe. A NT 008 (DANFSe v1.03)
  suspendeu essa API (na produção restrita ela responde 404); a biblioteca
  explica isso e indica a Consulta Pública do mesmo ambiente.

Erros: a emissão devolve uma lista ``erros``; consultas e eventos devolvem um
objeto único ``erro`` (``ResponseErro`` do Swagger). As duas formas são lidas.

Sobre o certificado do cliente: o módulo ``ssl`` do Python só carrega chave e
certificado a partir de arquivo. Por isso a chave é gravada **cifrada** com uma
senha aleatória de uso único em um arquivo temporário, carregada no
``SSLContext`` e o arquivo é apagado no ``finally`` em seguida. A senha do PFX
nunca vai para log, mensagem de erro ou disco.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import re
import secrets
import ssl
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union

import certifi
import httpx
from cryptography.hazmat.primitives import serialization
from lxml import etree

from .assinatura import ALGORITMO_PADRAO, NS_DS, CertificadoA1, Senha, assinar, carregar_pfx
from .compactacao import compactar_b64, descompactar_b64
from .config import ENDPOINTS_PADRAO, CamposAPI, Endpoints
from .dps import FUSO_BRASILIA, NS_NFSE, VERSAO_APLICATIVO_PADRAO, extrair_id, normalizar_id_dps
from .erros import ErroAPI, ErroCertificado, ErroDados, ErroNFSe, Mensagem
from .eventos import CODIGO_CANCELAMENTO, montar_pedido_cancelamento, validar_chave
from .modelos import Ambiente, MotivoCancelamento
from .xsd import validar_xsd

log = logging.getLogger("nfse_nacional")


# ---------------------------------------------------------------- resultados


@dataclass
class ResultadoEmissao:
    """NFS-e gerada a partir da DPS.

    ``id_dps`` é o ``Id`` de ``infDPS`` (``DPS`` + 42 posições), lido do XML enviado.
    ``id_nfse`` é o identificador devolvido pela API no campo ``idDps``, que na
    prática é o Id da NFS-e (``NFS`` + chave de acesso).
    """

    chave: Optional[str]
    id_dps: str
    xml_nfse: Optional[str]
    xml_dps: str  # DPS assinada que foi enviada
    alertas: list[Mensagem] = field(default_factory=list)
    resposta: dict[str, Any] = field(default_factory=dict)
    id_nfse: Optional[str] = None


@dataclass
class ResultadoConsulta:
    chave: str
    xml_nfse: Optional[str]
    resposta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ResultadoEvento:
    chave: str
    xml_pedido: str  # pedido de registro assinado que foi enviado
    xml_evento: Optional[str]
    alertas: list[Mensagem] = field(default_factory=list)
    resposta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ResultadoConsultaEvento:
    """Evento registrado para a NFS-e, lido por ``GET /nfse/{chave}/eventos/{tipo}/{seq}``."""

    chave: str
    tipo: str
    sequencial: int
    xml_evento: Optional[str]
    resposta: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------- TLS


def criar_contexto_ssl(certificado: CertificadoA1, *, cafile: Optional[str] = None) -> ssl.SSLContext:
    """``SSLContext`` com o certificado A1 como certificado de cliente (mTLS).

    O PEM temporário tem a chave cifrada (senha aleatória que só existe em
    memória) e é removido no ``finally``, com ou sem erro.
    """
    ctx = ssl.create_default_context(cafile=cafile or certifi.where())
    senha_tmp = secrets.token_urlsafe(32).encode("ascii")
    pem = certificado.chave.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(senha_tmp),
    )
    pem += certificado.certificado_pem()
    for intermediario in certificado.cadeia:
        pem += intermediario.public_bytes(serialization.Encoding.PEM)
    fd, caminho = tempfile.mkstemp(prefix="nfse-", suffix=".pem")
    try:
        with os.fdopen(fd, "wb") as arq:
            arq.write(pem)
        ctx.load_cert_chain(caminho, password=senha_tmp)
    except ssl.SSLError:
        raise ErroCertificado("não foi possível usar o certificado como certificado de cliente TLS") from None
    finally:
        try:
            os.remove(caminho)
        except OSError:  # pragma: no cover - já removido
            pass
    return ctx


# ---------------------------------------------------------------- utilidades


def _pegar(dados: Any, nome: str) -> Any:
    """Lê ``dados[nome]`` ignorando maiúsculas/minúsculas."""
    if not isinstance(dados, dict):
        return None
    if nome in dados:
        return dados[nome]
    alvo = nome.lower()
    for k, v in dados.items():
        if isinstance(k, str) and k.lower() == alvo:
            return v
    return None


def _mensagens(valor: Any, campos: CamposAPI) -> list[Mensagem]:
    if not valor:
        return []
    if isinstance(valor, (str, int)):
        return [Mensagem(descricao=str(valor))]
    if isinstance(valor, dict):
        valor = [valor]
    saida = []
    for item in valor:
        if isinstance(item, dict):
            saida.append(
                Mensagem(
                    codigo=str(_pegar(item, campos.codigo) or ""),
                    descricao=str(_pegar(item, campos.descricao) or ""),
                    complemento=str(_pegar(item, campos.complemento) or ""),
                )
            )
        else:
            saida.append(Mensagem(descricao=str(item)))
    return saida


def _tem_assinatura(xml: str) -> bool:
    raiz = etree.fromstring(xml.encode("utf-8"), etree.XMLParser(resolve_entities=False, no_network=True))
    return raiz.find(f"{{{NS_DS}}}Signature") is not None


def _tp_amb(xml: str) -> Optional[str]:
    raiz = etree.fromstring(xml.encode("utf-8"), etree.XMLParser(resolve_entities=False, no_network=True))
    no = raiz.find(f"{{{NS_NFSE}}}*/{{{NS_NFSE}}}tpAmb")
    return no.text if no is not None else None


# ---------------------------------------------------------------- cliente


class ClienteNFSe:
    """Emite, consulta e cancela NFS-e no Sistema Nacional.

    >>> with ClienteNFSe("producao_restrita", pfx="certificado.pfx", senha=senha) as cli:  # doctest: +SKIP
    ...     resultado = cli.emitir(xml_dps)

    ``endpoints``/``campos`` permitem ajustar URLs e nomes de campos JSON sem
    mudar o código. ``transport`` existe para testes (``httpx.MockTransport``);
    com ele o certificado não é usado na conexão, só para assinar.
    """

    def __init__(
        self,
        ambiente: Union[Ambiente, str] = Ambiente.PRODUCAO_RESTRITA,
        pfx: Union[str, Path, bytes, None] = None,
        senha: Senha = None,
        *,
        certificado: Optional[CertificadoA1] = None,
        endpoints: Optional[Endpoints] = None,
        campos: Optional[CamposAPI] = None,
        timeout: float = 30.0,
        transport: Optional[httpx.BaseTransport] = None,
        algoritmo: str = ALGORITMO_PADRAO,
        versao_aplicativo: str = VERSAO_APLICATIVO_PADRAO,
        fuso: dt.tzinfo = FUSO_BRASILIA,
    ) -> None:
        self.ambiente = Ambiente(ambiente)
        if certificado is None:
            if pfx is None:
                raise ErroCertificado("informe o certificado A1 (pfx + senha ou certificado=)")
            certificado = carregar_pfx(pfx, senha)
        self.certificado = certificado
        self.endpoints = endpoints or ENDPOINTS_PADRAO[self.ambiente]
        self.campos = campos or CamposAPI()
        self.algoritmo = algoritmo
        self.versao_aplicativo = versao_aplicativo
        self.fuso = fuso
        cabecalhos = {"Accept": "application/json", "User-Agent": f"{VERSAO_APLICATIVO_PADRAO} (python-httpx)"}
        if transport is not None:
            self._http = httpx.Client(transport=transport, timeout=timeout, headers=cabecalhos)
        else:
            self._http = httpx.Client(verify=criar_contexto_ssl(certificado), timeout=timeout, headers=cabecalhos)

    # -- ciclo de vida

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "ClienteNFSe":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"ClienteNFSe(ambiente={self.ambiente.value!r}, certificado={self.certificado!r})"

    # -- HTTP

    def _requisitar(self, metodo: str, url: str, **kw: Any) -> httpx.Response:
        log.info("%s %s", metodo, url)
        try:
            resp = self._http.request(metodo, url, **kw)
        except httpx.HTTPError as exc:
            raise ErroNFSe(f"falha de comunicação com {httpx.URL(url).host}: {exc.__class__.__name__}: {exc}") from exc
        log.info("HTTP %s em %s %s", resp.status_code, metodo, url)
        return resp

    def _json(self, resp: httpx.Response) -> dict[str, Any]:
        try:
            dados = resp.json()
        except ValueError:
            dados = None
        if not isinstance(dados, dict):
            if resp.is_success:
                raise ErroAPI(resp.status_code, corpo=resp.text, detalhe="resposta não é um objeto JSON")
            raise ErroAPI(resp.status_code, corpo=resp.text)
        # "erros" (lista, emissão) e "erro" (objeto único, consultas/eventos)
        erros = _mensagens(_pegar(dados, self.campos.erros), self.campos)
        erros += _mensagens(_pegar(dados, self.campos.erro), self.campos)
        if erros or not resp.is_success:
            detalhe = ""
            if not erros:  # ProblemDetails (RFC 7807) ou mensagem simples
                detalhe = str(_pegar(dados, "detail") or _pegar(dados, "title") or _pegar(dados, "mensagem") or "")
            raise ErroAPI(resp.status_code, mensagens=erros, corpo=resp.text, detalhe=detalhe)
        return dados

    def _xml_da_resposta(self, dados: dict[str, Any], campo: str) -> Optional[str]:
        valor = _pegar(dados, campo)
        return descompactar_b64(valor) if valor else None

    # -- operações

    def emitir(self, dps: str) -> ResultadoEmissao:
        """Assina (se ainda não estiver assinada), valida no XSD e envia a DPS.

        Levanta :class:`ErroAPI` com a lista de mensagens se a DPS for rejeitada.
        """
        tp = _tp_amb(dps)
        if tp is not None and tp != self.ambiente.tp_amb:
            raise ErroDados(
                f"a DPS tem tpAmb={tp}, mas o cliente está em {self.ambiente.value} (tpAmb={self.ambiente.tp_amb})"
            )
        xml = dps if _tem_assinatura(dps) else assinar(dps, certificado=self.certificado, algoritmo=self.algoritmo)
        validar_xsd(xml)
        corpo = {self.campos.envio_dps: compactar_b64(xml)}
        resp = self._requisitar("POST", self.endpoints.url_sefin(self.endpoints.emitir), json=corpo)
        dados = self._json(resp)
        chave = _pegar(dados, self.campos.chave)
        return ResultadoEmissao(
            chave=chave.strip().upper() if isinstance(chave, str) else chave,
            id_dps=extrair_id(xml),
            id_nfse=_pegar(dados, self.campos.id_dps),
            xml_nfse=self._xml_da_resposta(dados, self.campos.nfse_xml),
            xml_dps=xml,
            alertas=_mensagens(_pegar(dados, self.campos.alertas), self.campos),
            resposta=dados,
        )

    def consultar(self, chave: str) -> ResultadoConsulta:
        """Consulta a NFS-e pela chave de acesso (50 posições, padrão ``TSChaveNFSe``)."""
        chave = validar_chave(chave)
        resp = self._requisitar("GET", self.endpoints.url_sefin(self.endpoints.consultar, chave=chave))
        dados = self._json(resp)
        return ResultadoConsulta(
            chave=_pegar(dados, self.campos.chave) or chave,
            xml_nfse=self._xml_da_resposta(dados, self.campos.nfse_xml),
            resposta=dados,
        )

    def consultar_dps(self, id_dps: str) -> Optional[str]:
        """Devolve a chave de acesso da NFS-e gerada a partir do Id da DPS.

        Aceita o Id com ou sem o prefixo ``DPS``; a API recebe só as 42 posições.
        """
        ident = normalizar_id_dps(id_dps)
        resp = self._requisitar("GET", self.endpoints.url_sefin(self.endpoints.consultar_dps, id=ident))
        return _pegar(self._json(resp), self.campos.chave)

    def consultar_evento(
        self, chave: str, tipo: Union[str, int] = CODIGO_CANCELAMENTO, sequencial: int = 1
    ) -> ResultadoConsultaEvento:
        """Consulta um evento registrado para a NFS-e (padrão: cancelamento 101101, nº 1)."""
        chave = validar_chave(chave)
        tipo = str(tipo)
        if not re.fullmatch(r"\d{6}", tipo):
            raise ErroDados("tipo de evento deve ter 6 dígitos (ex.: 101101)")
        if int(sequencial) < 1:
            raise ErroDados("o número sequencial do evento começa em 1")
        url = self.endpoints.url_sefin(self.endpoints.eventos_consulta, chave=chave, tipo=tipo, seq=str(int(sequencial)))
        dados = self._json(self._requisitar("GET", url))
        xml = self._xml_da_resposta(dados, self.campos.evento_xml)
        lista = _pegar(dados, self.campos.eventos)
        if xml is None and isinstance(lista, list) and lista:
            xml = self._xml_da_resposta(lista[0], self.campos.evento_arquivo)
        return ResultadoConsultaEvento(chave=chave, tipo=tipo, sequencial=int(sequencial), xml_evento=xml, resposta=dados)

    def cancelar(
        self,
        chave: str,
        motivo: str,
        codigo: Union[MotivoCancelamento, int] = MotivoCancelamento.ERRO_NA_EMISSAO,
        *,
        cnpj_autor: Optional[str] = None,
        cpf_autor: Optional[str] = None,
    ) -> ResultadoEvento:
        """Registra o evento 101101 (cancelamento) para a NFS-e ``chave``.

        O autor padrão é o CNPJ do certificado (e-CNPJ). Informe ``cnpj_autor``
        ou ``cpf_autor`` se o certificado não trouxer o CNPJ.
        """
        chave = validar_chave(chave)
        if not cnpj_autor and not cpf_autor:
            cnpj_autor = self.certificado.cnpj
            if not cnpj_autor:
                raise ErroDados("não foi possível ler o CNPJ do certificado; informe cnpj_autor ou cpf_autor")
        pedido = montar_pedido_cancelamento(
            chave,
            codigo,
            motivo,
            cnpj_autor=cnpj_autor,
            cpf_autor=cpf_autor,
            ambiente=self.ambiente,
            versao_aplicativo=self.versao_aplicativo,
            fuso=self.fuso,
        )
        xml = assinar(pedido, certificado=self.certificado, algoritmo=self.algoritmo)
        validar_xsd(xml)
        corpo = {self.campos.envio_evento: compactar_b64(xml)}
        resp = self._requisitar("POST", self.endpoints.url_sefin(self.endpoints.eventos, chave=chave), json=corpo)
        dados = self._json(resp)
        return ResultadoEvento(
            chave=chave,
            xml_pedido=xml,
            xml_evento=self._xml_da_resposta(dados, self.campos.evento_xml),
            alertas=_mensagens(_pegar(dados, self.campos.alertas), self.campos),
            resposta=dados,
        )

    def baixar_danfse(self, chave: str, destino: Union[str, Path]) -> Path:
        """Baixa o PDF do DANFSe pelo ADN e grava em ``destino`` (arquivo ou pasta)."""
        chave = validar_chave(chave)
        url = self.endpoints.url_adn(self.endpoints.danfse, chave=chave)
        resp = self._requisitar("GET", url, headers={"Accept": "application/pdf"})
        consulta = self.endpoints.url_consulta_publica(chave)
        if resp.status_code == 404:
            onde = (
                "Na produção restrita esse serviço não está disponível"
                if self.ambiente is Ambiente.PRODUCAO_RESTRITA
                else "O ADN não devolveu o PDF"
            )
            raise ErroAPI(
                404,
                corpo=resp.text[:300],
                detalhe=(
                    f"DANFSe indisponível pela API (HTTP 404). {onde}: a API de DANFSe do ADN foi "
                    "suspensa pela NT 008 (DANFSe v1.03). A NFS-e continua válida; gere o PDF pela "
                    f"Consulta Pública: {consulta}"
                ),
            )
        if not resp.is_success:
            raise ErroAPI(resp.status_code, corpo=resp.text)
        conteudo = resp.content
        if not conteudo.startswith(b"%PDF"):
            raise ErroAPI(
                resp.status_code,
                corpo=resp.text[:300],
                detalhe=f"a resposta não é um PDF; tente a Consulta Pública: {consulta}",
            )
        caminho = Path(destino)
        if caminho.is_dir():
            caminho = caminho / f"{chave}.pdf"
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_bytes(conteudo)
        return caminho
