"""Endereços da API, nomes de campos do JSON e leitura do ``empresa.toml``.

Tudo o que a documentação pública não deixa 100 % claro fica configurável:

* **URLs base.** Padrões tirados da página oficial "APIs - Produção Restrita e
  Produção" (https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/apis-prod-restrita-e-producao).
  A página de documentação da produção restrita aparece como
  ``/API/SefinNacional/docs/index``, enquanto a de produção é
  ``/SefinNacional/docs/index``; usamos ``/SefinNacional`` nas duas e você pode
  trocar pelo ``[api]`` do ``empresa.toml``.
* **Nomes dos campos JSON.** O Manual Integrado diz apenas que os documentos
  trafegam "compactados no padrão GZip com representação base64binary" e que as
  mensagens usam JSON. Os nomes exatos (``dpsXmlGZipB64``, ``chaveAcesso``,
  ``nfseXmlGZipB64``, ``erros``/``erro``...) estão no Swagger da Sefin, que só
  abre com certificado; os padrões abaixo foram conferidos nele e nas respostas
  reais da produção restrita. Ficam em :class:`CamposAPI` (``[api.campos]`` no
  toml) e a leitura da resposta ignora maiúsculas/minúsculas.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .dps import FUSO_BRASILIA, VERSAO_APLICATIVO_PADRAO
from .erros import ErroDados
from .modelos import Ambiente, Prestador

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

ENV_SENHA = "NFSE_CERT_SENHA"


@dataclass(frozen=True)
class Endpoints:
    """URLs base e caminhos relativos de cada operação."""

    sefin: str
    adn: str
    emitir: str = "/nfse"  # POST
    consultar: str = "/nfse/{chave}"  # GET
    consultar_dps: str = "/dps/{id}"  # GET (chave a partir do Id da DPS)
    eventos: str = "/nfse/{chave}/eventos"  # POST
    danfse: str = "/danfse/{chave}"  # GET no ADN (API suspensa pela NT 008)
    eventos_consulta: str = "/nfse/{chave}/eventos/{tipo}/{seq}"  # GET
    # Página de Consulta Pública do mesmo ambiente (usada nas mensagens do DANFSe).
    consulta_publica: str = "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave={chave}"

    def url_sefin(self, caminho: str, **kw: str) -> str:
        return self.sefin.rstrip("/") + caminho.format(**kw)

    def url_adn(self, caminho: str, **kw: str) -> str:
        return self.adn.rstrip("/") + caminho.format(**kw)

    def url_consulta_publica(self, chave: str) -> str:
        return self.consulta_publica.format(chave=chave)


URL_CONSULTA_PUBLICA = {
    Ambiente.PRODUCAO_RESTRITA: "https://www.producaorestrita.nfse.gov.br/ConsultaPublica/?tpc=1&chave={chave}",
    Ambiente.PRODUCAO: "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave={chave}",
}

ENDPOINTS_PADRAO: dict[Ambiente, Endpoints] = {
    Ambiente.PRODUCAO_RESTRITA: Endpoints(
        sefin="https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
        adn="https://adn.producaorestrita.nfse.gov.br",
        consulta_publica=URL_CONSULTA_PUBLICA[Ambiente.PRODUCAO_RESTRITA],
    ),
    Ambiente.PRODUCAO: Endpoints(
        sefin="https://sefin.nfse.gov.br/SefinNacional",
        adn="https://adn.nfse.gov.br",
        consulta_publica=URL_CONSULTA_PUBLICA[Ambiente.PRODUCAO],
    ),
}


@dataclass(frozen=True)
class CamposAPI:
    """Nomes dos campos JSON de envio e de retorno."""

    envio_dps: str = "dpsXmlGZipB64"
    envio_evento: str = "pedidoRegistroEventoXmlGZipB64"
    chave: str = "chaveAcesso"
    # Na resposta do POST /nfse o campo "idDps" traz, na prática, o Id da NFS-e
    # ("NFS" + chave); o Id da DPS é lido do próprio XML enviado.
    id_dps: str = "idDps"
    nfse_xml: str = "nfseXmlGZipB64"
    evento_xml: str = "eventoXmlGZipB64"
    erros: str = "erros"  # lista (NFSePostResponseErro)
    erro: str = "erro"  # objeto único (ResponseErro: consultas e eventos)
    alertas: str = "alertas"
    eventos: str = "eventos"  # lista devolvida por GET /nfse/{chave}/eventos/...
    evento_arquivo: str = "arquivoXml"
    codigo: str = "codigo"
    descricao: str = "descricao"
    complemento: str = "complemento"


# ---------------------------------------------------------------- empresa.toml


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ConfigEmissao(_Base):
    serie: str = "1"
    versao_aplicativo: str = Field(default=VERSAO_APLICATIVO_PADRAO, min_length=1, max_length=20)
    algoritmo_assinatura: Literal["sha1", "sha256"] = "sha1"
    fuso_horario: str = "-03:00"


class ConfigCertificado(_Base):
    caminho: Optional[str] = None  # .pfx/.p12; a senha vem de NFSE_CERT_SENHA ou do prompt


class ConfigAPI(_Base):
    sefin_producao_restrita: Optional[str] = None
    sefin_producao: Optional[str] = None
    adn_producao_restrita: Optional[str] = None
    adn_producao: Optional[str] = None
    caminho_danfse: Optional[str] = None
    timeout: float = 30.0
    campos: dict[str, str] = Field(default_factory=dict)


class Configuracao(_Base):
    prestador: Prestador
    emissao: ConfigEmissao = Field(default_factory=ConfigEmissao)
    certificado: ConfigCertificado = Field(default_factory=ConfigCertificado)
    api: ConfigAPI = Field(default_factory=ConfigAPI)
    pasta_base: Optional[str] = None  # preenchido ao ler o arquivo

    def caminho_certificado(self) -> Optional[Path]:
        if not self.certificado.caminho:
            return None
        p = Path(self.certificado.caminho).expanduser()
        if not p.is_absolute() and self.pasta_base:
            p = Path(self.pasta_base) / p
        return p

    def endpoints(self, ambiente: Ambiente) -> Endpoints:
        base = ENDPOINTS_PADRAO[ambiente]
        restrita = ambiente is Ambiente.PRODUCAO_RESTRITA
        sefin = self.api.sefin_producao_restrita if restrita else self.api.sefin_producao
        adn = self.api.adn_producao_restrita if restrita else self.api.adn_producao
        mud: dict[str, Any] = {}
        if sefin:
            mud["sefin"] = sefin
        if adn:
            mud["adn"] = adn
        if self.api.caminho_danfse:
            mud["danfse"] = self.api.caminho_danfse
        return replace(base, **mud) if mud else base

    def campos_api(self) -> CamposAPI:
        validos = {f.name for f in fields(CamposAPI)}
        desconhecidos = set(self.api.campos) - validos
        if desconhecidos:
            raise ErroDados(f"[api.campos] desconhecido(s): {', '.join(sorted(desconhecidos))}")
        return CamposAPI(**self.api.campos)

    def fuso(self):
        return interpretar_fuso(self.emissao.fuso_horario)


def interpretar_fuso(texto: str):
    """``"-03:00"`` → ``timezone(-3h)``."""
    import datetime as dt
    import re

    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", texto.strip())
    if not m:
        raise ErroDados(f"fuso_horario inválido: {texto!r} (use, por exemplo, -03:00)")
    sinal = -1 if m.group(1) == "-" else 1
    delta = dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3))) * sinal
    return dt.timezone(delta) if delta != FUSO_BRASILIA.utcoffset(None) else FUSO_BRASILIA


def carregar_configuracao(caminho: str | Path) -> Configuracao:
    """Lê o ``empresa.toml``."""
    p = Path(caminho)
    try:
        dados = tomllib.loads(p.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ErroDados(f"não foi possível ler {p}: {exc.strerror}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ErroDados(f"{p}: TOML inválido: {exc}") from None
    dados["pasta_base"] = str(p.resolve().parent)
    try:
        return Configuracao.model_validate(dados)
    except ValueError as exc:
        raise ErroDados(f"{p}: {exc}") from None
