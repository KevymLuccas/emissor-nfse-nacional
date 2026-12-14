"""Validação contra os esquemas XSD oficiais (pacote v1.02, incluso no pacote Python).

A Sefin Nacional recusa DPS no leiaute v1.01 (``E1235``: "The value '1.01' is
invalid according to its datatype TVerNFSe"), por isso só a v1.02 é suportada.

Ajuste de compatibilidade
-------------------------
O pacote v1.01 trazia padrões como ``^0{0,4}\\d{1,5}$``. Na sintaxe de
expressões regulares do XML Schema, ``^`` e ``$`` **não** são âncoras e sim
caracteres literais, então um validador que segue a especificação (como o
libxml2, usado pelo lxml) rejeitaria qualquer valor real. O validador da Sefin
(.NET) trata ``^``/``$`` como âncoras. Para reproduzir esse comportamento, ao
carregar o esquema removemos ``^`` do início e ``$`` do fim de qualquer
``xs:pattern``. O pacote v1.02 não tem mais esses padrões, mas o ajuste fica
para pacotes futuros. É feito só em memória: os arquivos ``.xsd`` distribuídos
continuam idênticos aos oficiais.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from importlib import resources

from lxml import etree

from .erros import ErroValidacaoXSD

VERSAO_LEIAUTE = "1.02"

ESQUEMAS = {
    "DPS": "DPS_v{v}.xsd",
    "pedRegEvento": "pedRegEvento_v{v}.xsd",
    "NFSe": "NFSe_v{v}.xsd",
    "evento": "evento_v{v}.xsd",
}

_PADRAO_ANCORADO = re.compile(rb'(<xs:pattern\s+value=")\^([^"]*)\$(")')


def _ler_pasta(versao: str) -> dict[str, bytes]:
    pasta = resources.files("nfse_nacional").joinpath("schemas", versao)
    arquivos: dict[str, bytes] = {}
    for item in pasta.iterdir():
        if item.name.endswith(".xsd"):
            arquivos[item.name] = item.read_bytes()
    if not arquivos:
        raise FileNotFoundError(f"esquemas da versão {versao} não encontrados")
    return arquivos


def corrigir_padroes_ancorados(conteudo: bytes) -> bytes:
    """Remove ``^``/``$`` das extremidades dos ``xs:pattern`` (veja o docstring do módulo)."""
    return _PADRAO_ANCORADO.sub(rb"\1\2\3", conteudo)


class _Resolvedor(etree.Resolver):
    def __init__(self, arquivos: dict[str, bytes]):
        super().__init__()
        self._arquivos = arquivos

    def resolve(self, system_url, public_id, context):  # noqa: D401 - API do lxml
        nome = os.path.basename(str(system_url).replace("\\", "/"))
        if nome in self._arquivos:
            return self.resolve_string(self._arquivos[nome], context, base_url=nome)
        return None


@lru_cache(maxsize=None)
def carregar_esquema(nome: str = "DPS", versao: str = VERSAO_LEIAUTE) -> etree.XMLSchema:
    """Compila (e guarda em cache) o esquema ``nome`` da ``versao`` indicada."""
    if nome not in ESQUEMAS:
        raise ValueError(f"esquema desconhecido: {nome!r} (opções: {', '.join(ESQUEMAS)})")
    arquivos = {k: corrigir_padroes_ancorados(v) for k, v in _ler_pasta(versao).items()}
    principal = ESQUEMAS[nome].format(v=versao)
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    parser.resolvers.add(_Resolvedor(arquivos))
    doc = etree.fromstring(arquivos[principal], parser, base_url=principal)
    return etree.XMLSchema(etree.ElementTree(doc))


def _como_bytes(xml: str | bytes) -> bytes:
    return xml.encode("utf-8") if isinstance(xml, str) else xml


def erros_xsd(xml: str | bytes, esquema: str | None = None, versao: str = VERSAO_LEIAUTE) -> list[str]:
    """Devolve a lista de erros de validação (vazia se o XML for válido).

    ``esquema`` é deduzido da raiz (``DPS`` ou ``pedRegEvento``) quando omitido.
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    try:
        raiz = etree.fromstring(_como_bytes(xml), parser)
    except etree.XMLSyntaxError as exc:
        return [f"XML mal formado: {exc}"]
    if esquema is None:
        esquema = etree.QName(raiz).localname
    schema = carregar_esquema(esquema, versao)
    if schema.validate(raiz):
        return []
    return [f"linha {e.line}: {e.message}" for e in schema.error_log]


def validar_xsd(xml: str | bytes, esquema: str | None = None, versao: str = VERSAO_LEIAUTE) -> None:
    """Valida ``xml`` contra o XSD oficial. Levanta :class:`ErroValidacaoXSD` se houver erro."""
    erros = erros_xsd(xml, esquema, versao)
    if erros:
        raise ErroValidacaoXSD(erros)
