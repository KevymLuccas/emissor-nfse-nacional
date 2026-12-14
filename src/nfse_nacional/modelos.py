"""Modelos tipados (Pydantic v2) dos dados de uma DPS.

Cobrem o caso comum de quem emite como **prestador** (``tpEmit = 1``):
prestador, tomador (nacional ou exterior), serviço, valores, ISSQN, retenções
federais simples e total aproximado de tributos. Grupos menos comuns do leiaute
(obra, evento, comércio exterior, intermediário, substituição, benefício
municipal, exigibilidade suspensa, PIS/COFINS, deduções por documento, IBS/CBS)
ficam de fora nesta versão. Veja "Limitações" no README.

Os nomes dos campos são em português; o comentário de cada um indica a tag do
leiaute (Anexo I do Sistema Nacional NFS-e).
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from enum import Enum, IntEnum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .erros import ErroDados

_SO_DIGITOS = re.compile(r"\D")


def somente_digitos(valor: str) -> str:
    """Remove pontuação: ``"12.345.678/0001-95"`` → ``"12345678000195"``."""
    return _SO_DIGITOS.sub("", str(valor))


def _dv_cnpj(base: str) -> str:
    def dv(numeros: str) -> str:
        pesos = list(range(len(numeros) - 7, 1, -1)) + list(range(9, 1, -1))
        soma = sum(int(n) * p for n, p in zip(numeros, pesos))
        resto = soma % 11
        return "0" if resto < 2 else str(11 - resto)

    d1 = dv(base)
    return d1 + dv(base + d1)


def cnpj_valido(cnpj: str) -> bool:
    """Confere os dígitos verificadores de um CNPJ numérico."""
    c = somente_digitos(cnpj)
    if len(c) != 14 or c == c[0] * 14:
        return False
    return _dv_cnpj(c[:12]) == c[12:]


def cpf_valido(cpf: str) -> bool:
    """Confere os dígitos verificadores de um CPF."""
    c = somente_digitos(cpf)
    if len(c) != 11 or c == c[0] * 11:
        return False
    for i in (9, 10):
        soma = sum(int(c[j]) * (i + 1 - j) for j in range(i))
        dv = (soma * 10) % 11 % 10
        if dv != int(c[i]):
            return False
    return True


class _Modelo(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid", populate_by_name=True)


# ---------------------------------------------------------------- enums


class Ambiente(str, Enum):
    """Ambiente de destino. ``tpAmb``: 1 = Produção, 2 = Homologação (produção restrita)."""

    PRODUCAO = "producao"
    PRODUCAO_RESTRITA = "producao_restrita"

    @property
    def tp_amb(self) -> str:
        return "1" if self is Ambiente.PRODUCAO else "2"


class Regime(str, Enum):
    """Situação perante o Simples Nacional (``opSimpNac``)."""

    NORMAL = "normal"  # 1 - Não optante
    MEI = "mei"  # 2 - Optante MEI
    SIMPLES_NACIONAL = "simples_nacional"  # 3 - Optante ME/EPP

    @property
    def op_simp_nac(self) -> str:
        return {"normal": "1", "mei": "2", "simples_nacional": "3"}[self.value]


class RegimeApuracaoSN(IntEnum):
    """``regApTribSN`` (só para ME/EPP)."""

    TRIBUTOS_FEDERAIS_E_MUNICIPAL_PELO_SN = 1
    FEDERAIS_PELO_SN_ISSQN_FORA = 2
    FEDERAIS_E_MUNICIPAL_FORA_DO_SN = 3


class RegimeEspecial(IntEnum):
    """``regEspTrib``."""

    NENHUM = 0
    ATO_COOPERADO = 1
    ESTIMATIVA = 2
    MICROEMPRESA_MUNICIPAL = 3
    NOTARIO_OU_REGISTRADOR = 4
    PROFISSIONAL_AUTONOMO = 5
    SOCIEDADE_DE_PROFISSIONAIS = 6
    OUTROS = 9


class TributacaoISSQN(IntEnum):
    """``tribISSQN``."""

    TRIBUTAVEL = 1
    IMUNIDADE = 2
    EXPORTACAO = 3
    NAO_INCIDENCIA = 4


class RetencaoISSQN(IntEnum):
    """``tpRetISSQN``."""

    NAO_RETIDO = 1
    RETIDO_PELO_TOMADOR = 2
    RETIDO_PELO_INTERMEDIARIO = 3


class MotivoSemNIF(IntEnum):
    """``cNaoNIF`` para tomador estrangeiro sem NIF."""

    NAO_INFORMADO_NA_ORIGEM = 0
    DISPENSADO = 1
    NAO_EXIGIDO = 2


class MotivoCancelamento(IntEnum):
    """``cMotivo`` do evento 101101 (Cancelamento de NFS-e)."""

    ERRO_NA_EMISSAO = 1
    SERVICO_NAO_PRESTADO = 2
    OUTROS = 9


# ---------------------------------------------------------------- pessoas


class Endereco(_Modelo):
    """Endereço nacional (``endNac``) **ou** no exterior (``endExt``)."""

    logradouro: str = Field(min_length=1, max_length=255)  # xLgr
    numero: str = Field(min_length=1, max_length=60)  # nro
    complemento: Optional[str] = Field(default=None, max_length=156)  # xCpl
    bairro: str = Field(min_length=1, max_length=60)  # xBairro
    # nacional
    codigo_municipio: Optional[str] = None  # endNac/cMun (IBGE, 7 dígitos)
    cep: Optional[str] = None  # endNac/CEP
    # exterior
    codigo_pais: Optional[str] = None  # endExt/cPais (ISO 3166 alfa-2)
    codigo_postal: Optional[str] = Field(default=None, max_length=11)  # endExt/cEndPost
    cidade: Optional[str] = Field(default=None, max_length=60)  # endExt/xCidade
    estado_provincia: Optional[str] = Field(default=None, max_length=60)  # endExt/xEstProvReg

    @field_validator("cep", "codigo_municipio")
    @classmethod
    def _digitos(cls, v: Optional[str]) -> Optional[str]:
        return somente_digitos(v) if v else v

    @field_validator("codigo_pais")
    @classmethod
    def _pais(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.upper()
        if not re.fullmatch(r"[A-Z]{2}", v):
            raise ValueError("codigo_pais deve ter 2 letras (ISO 3166-1 alfa-2), ex.: US")
        return v

    @model_validator(mode="after")
    def _nacional_ou_exterior(self) -> "Endereco":
        if self.complemento == "":
            self.complemento = None
        nacional = self.codigo_municipio or self.cep
        exterior = self.codigo_pais or self.codigo_postal or self.cidade or self.estado_provincia
        if nacional and exterior:
            raise ValueError("informe endereço nacional (codigo_municipio + cep) OU exterior, não ambos")
        if exterior:
            faltando = [n for n in ("codigo_pais", "codigo_postal", "cidade", "estado_provincia") if not getattr(self, n)]
            if faltando:
                raise ValueError(f"endereço no exterior exige: {', '.join(faltando)}")
            if self.codigo_pais == "BR":
                raise ValueError("endereço no exterior não pode ter codigo_pais BR")
        else:
            if not (self.codigo_municipio and len(self.codigo_municipio) == 7):
                raise ValueError("endereço nacional exige codigo_municipio IBGE com 7 dígitos")
            if not (self.cep and len(self.cep) == 8):
                raise ValueError("endereço nacional exige CEP com 8 dígitos")
        return self

    @property
    def exterior(self) -> bool:
        return self.codigo_pais is not None


class Prestador(_Modelo):
    """Prestador do serviço, que também é o emitente da DPS (``tpEmit = 1``).

    Pelas regras E0121 e E0128 do Anexo I, quando o próprio prestador emite, o
    nome e o endereço dele **não** vão na DPS (o sistema usa o cadastro).
    ``razao_social`` existe aqui só para uso local (mensagens, nomes de arquivo).
    """

    cnpj: Optional[str] = None
    cpf: Optional[str] = None
    inscricao_municipal: Optional[str] = Field(default=None, max_length=15)  # IM
    razao_social: Optional[str] = None
    codigo_municipio: str  # município do emitente: cLocEmi e parte do Id da DPS
    regime: Regime = Regime.SIMPLES_NACIONAL
    regime_apuracao_sn: Optional[RegimeApuracaoSN] = None
    regime_especial: RegimeEspecial = RegimeEspecial.NENHUM
    telefone: Optional[str] = None  # fone
    email: Optional[str] = Field(default=None, max_length=80)

    @field_validator("cnpj", "cpf", "codigo_municipio", "telefone")
    @classmethod
    def _digitos(cls, v: Optional[str]) -> Optional[str]:
        return somente_digitos(v) if v else v

    @field_validator("inscricao_municipal", "email")
    @classmethod
    def _vazio(cls, v: Optional[str]) -> Optional[str]:
        return v or None

    @model_validator(mode="after")
    def _regras(self) -> "Prestador":
        if bool(self.cnpj) == bool(self.cpf):
            raise ValueError("informe exatamente um entre cnpj e cpf do prestador")
        if self.cnpj and not cnpj_valido(self.cnpj):
            raise ValueError(f"CNPJ do prestador inválido: {self.cnpj}")
        if self.cpf and not cpf_valido(self.cpf):
            raise ValueError(f"CPF do prestador inválido: {self.cpf}")
        if not re.fullmatch(r"\d{7}", self.codigo_municipio):
            raise ValueError("codigo_municipio do prestador deve ser o código IBGE (7 dígitos)")
        if self.telefone and not re.fullmatch(r"\d{6,20}", self.telefone):
            raise ValueError("telefone deve ter de 6 a 20 dígitos (DDD + número)")
        # E0162 / E0166
        if self.regime is Regime.SIMPLES_NACIONAL and self.regime_apuracao_sn is None:
            self.regime_apuracao_sn = RegimeApuracaoSN.TRIBUTOS_FEDERAIS_E_MUNICIPAL_PELO_SN
        if self.regime is not Regime.SIMPLES_NACIONAL and self.regime_apuracao_sn is not None:
            raise ValueError("regime_apuracao_sn só se aplica a optante do Simples Nacional ME/EPP (E0162)")
        # E0174
        if self.regime is Regime.MEI and self.regime_especial is not RegimeEspecial.NENHUM:
            raise ValueError("MEI deve usar regime_especial 0 - Nenhum (E0174)")
        return self

    @property
    def documento(self) -> str:
        return self.cnpj or self.cpf or ""


class Tomador(_Modelo):
    """Tomador do serviço: CNPJ, CPF, NIF (exterior) ou motivo de não ter NIF."""

    cnpj: Optional[str] = None
    cpf: Optional[str] = None
    nif: Optional[str] = Field(default=None, max_length=40)
    motivo_sem_nif: Optional[MotivoSemNIF] = None  # cNaoNIF
    nome: str = Field(min_length=1, max_length=300)  # xNome
    inscricao_municipal: Optional[str] = Field(default=None, max_length=15)
    endereco: Optional[Endereco] = None
    telefone: Optional[str] = None
    email: Optional[str] = Field(default=None, max_length=80)

    @field_validator("cnpj", "cpf", "telefone")
    @classmethod
    def _digitos(cls, v: Optional[str]) -> Optional[str]:
        return somente_digitos(v) if v else v

    @field_validator("inscricao_municipal", "email", "nif")
    @classmethod
    def _vazio(cls, v: Optional[str]) -> Optional[str]:
        return v or None

    @model_validator(mode="after")
    def _regras(self) -> "Tomador":
        ids = [x for x in (self.cnpj, self.cpf, self.nif) if x] + (
            [self.motivo_sem_nif] if self.motivo_sem_nif is not None else []
        )
        if len(ids) != 1:
            raise ValueError("informe exatamente um entre cnpj, cpf, nif e motivo_sem_nif do tomador")
        if self.cnpj and not cnpj_valido(self.cnpj):
            raise ValueError(f"CNPJ do tomador inválido: {self.cnpj}")
        if self.cpf and not cpf_valido(self.cpf):
            raise ValueError(f"CPF do tomador inválido: {self.cpf}")
        estrangeiro = self.nif is not None or self.motivo_sem_nif is not None
        if estrangeiro and self.endereco is not None and not self.endereco.exterior:
            raise ValueError("tomador identificado por NIF deve ter endereço no exterior")
        if not estrangeiro and self.endereco is not None and self.endereco.exterior:
            raise ValueError("tomador com endereço no exterior deve ser identificado por nif ou motivo_sem_nif")
        if self.telefone and not re.fullmatch(r"\d{6,20}", self.telefone):
            raise ValueError("telefone deve ter de 6 a 20 dígitos")
        return self


# ---------------------------------------------------------------- serviço e valores


class Servico(_Modelo):
    """Serviço prestado (``serv``)."""

    codigo_tributacao_nacional: str  # cTribNac: item(2)+subitem(2)+desdobro(2) da LC 116
    codigo_tributacao_municipal: Optional[str] = None  # cTribMun (3 dígitos)
    descricao: str = Field(min_length=1, max_length=2000)  # xDescServ
    codigo_nbs: Optional[str] = None  # cNBS (9 dígitos)
    codigo_interno: Optional[str] = None  # cIntContrib
    municipio_prestacao: Optional[str] = None  # locPrest/cLocPrestacao (IBGE)
    pais_prestacao: Optional[str] = None  # locPrest/cPaisPrestacao (ISO alfa-2)
    informacoes_complementares: Optional[str] = Field(default=None, max_length=2000)  # infoCompl/xInfComp

    @field_validator("codigo_tributacao_nacional", "codigo_tributacao_municipal", "codigo_nbs", "municipio_prestacao")
    @classmethod
    def _digitos(cls, v: Optional[str]) -> Optional[str]:
        return somente_digitos(v) if v else None

    @model_validator(mode="after")
    def _regras(self) -> "Servico":
        if not re.fullmatch(r"\d{6}", self.codigo_tributacao_nacional):
            raise ValueError("codigo_tributacao_nacional (cTribNac) deve ter 6 dígitos, ex.: 010701")
        if self.codigo_tributacao_municipal and not re.fullmatch(r"\d{3}", self.codigo_tributacao_municipal):
            raise ValueError("codigo_tributacao_municipal (cTribMun) deve ter 3 dígitos")
        if self.codigo_nbs and not re.fullmatch(r"\d{9}", self.codigo_nbs):
            raise ValueError("codigo_nbs deve ter 9 dígitos")
        if self.codigo_interno and not re.fullmatch(r"[a-zA-Z0-9]{1,20}", self.codigo_interno):
            raise ValueError("codigo_interno: até 20 letras/dígitos")
        if self.pais_prestacao:
            self.pais_prestacao = self.pais_prestacao.upper()
            if not re.fullmatch(r"[A-Z]{2}", self.pais_prestacao):
                raise ValueError("pais_prestacao deve ter 2 letras (ISO alfa-2)")
        if bool(self.municipio_prestacao) == bool(self.pais_prestacao):
            raise ValueError("informe municipio_prestacao (IBGE) OU pais_prestacao")
        if self.municipio_prestacao and len(self.municipio_prestacao) != 7:
            raise ValueError("municipio_prestacao deve ter 7 dígitos (IBGE)")
        return self


class ISSQN(_Modelo):
    """Tributação municipal (``tribMun``)."""

    tributacao: TributacaoISSQN = TributacaoISSQN.TRIBUTAVEL
    retencao: RetencaoISSQN = RetencaoISSQN.NAO_RETIDO
    # Em %: "2.00" = 2 %. Município conveniado normalmente já tem a alíquota
    # parametrizada; veja as regras E0617/E0619/E0625 do Anexo I antes de informar.
    aliquota: Optional[Decimal] = Field(default=None, ge=0, le=5)
    pais_resultado: Optional[str] = None  # cPaisResult (exportação)
    tipo_imunidade: Optional[int] = Field(default=None, ge=0, le=9)  # tpImunidade (imunidade)

    @model_validator(mode="after")
    def _regras(self) -> "ISSQN":
        if (self.tipo_imunidade is not None) != (self.tributacao is TributacaoISSQN.IMUNIDADE):
            raise ValueError("tipo_imunidade é obrigatório com imunidade e proibido nos demais casos (E0592)")
        nao_tributavel = self.tributacao is not TributacaoISSQN.TRIBUTAVEL
        if nao_tributavel and self.retencao is not RetencaoISSQN.NAO_RETIDO:
            raise ValueError("não pode haver retenção com imunidade/exportação/não incidência (E0580)")
        if nao_tributavel and self.aliquota is not None:
            raise ValueError("não informe alíquota com imunidade/exportação/não incidência (E0602)")
        if self.pais_resultado:
            self.pais_resultado = self.pais_resultado.upper()
        if self.pais_resultado and self.tributacao is not TributacaoISSQN.EXPORTACAO:
            raise ValueError("pais_resultado só se aplica à exportação de serviço")
        return self


class RetencoesFederais(_Modelo):
    """Retenções federais simples (``tribFed``): CP, IRRF e CSLL em R$."""

    contribuicao_previdenciaria: Optional[Decimal] = Field(default=None, ge=0)  # vRetCP
    irrf: Optional[Decimal] = Field(default=None, ge=0)  # vRetIRRF
    csll: Optional[Decimal] = Field(default=None, ge=0)  # vRetCSLL

    @property
    def vazio(self) -> bool:
        return self.contribuicao_previdenciaria is None and self.irrf is None and self.csll is None


class TotalTributos(_Modelo):
    """Total aproximado de tributos (Lei 12.741/2012, grupo ``totTrib``).

    Use exatamente uma forma:

    * ``valores``: R$ federais, estaduais e municipais (``vTotTrib``);
    * ``percentuais``: % federais, estaduais e municipais (``pTotTrib``);
    * ``percentual_simples``: % aproximado do Simples Nacional (``pTotTribSN``);
    * ``nao_informar=True``: ``indTotTrib = 0`` (Decreto 8.264/2014).

    Regras do Anexo I: ME/EPP não pode usar ``indTotTrib`` (E0712); não optante
    não pode usar ``indTotTrib`` nem ``pTotTribSN`` (E0713); MEI não pode usar
    ``pTotTribSN`` (E0710).
    """

    federal: Optional[Decimal] = Field(default=None, ge=0)
    estadual: Optional[Decimal] = Field(default=None, ge=0)
    municipal: Optional[Decimal] = Field(default=None, ge=0)
    tipo: Optional[str] = None  # "valores" | "percentuais"
    percentual_simples: Optional[Decimal] = Field(default=None, ge=0, lt=100)
    nao_informar: bool = False

    @model_validator(mode="after")
    def _forma(self) -> "TotalTributos":
        trio = [self.federal, self.estadual, self.municipal]
        tem_trio = any(v is not None for v in trio)
        formas = int(tem_trio) + int(self.percentual_simples is not None) + int(self.nao_informar)
        if formas != 1:
            raise ValueError("total_tributos: use só uma forma (valores/percentuais, percentual_simples ou nao_informar)")
        if tem_trio:
            if any(v is None for v in trio):
                raise ValueError("total_tributos: informe federal, estadual e municipal")
            if self.tipo not in ("valores", "percentuais"):
                raise ValueError('total_tributos: tipo deve ser "valores" (R$) ou "percentuais" (%)')
            if self.tipo == "percentuais" and any(v > 100 for v in trio):  # type: ignore[operator]
                raise ValueError("total_tributos: percentual acima de 100")
        return self


class Valores(_Modelo):
    """Valores do serviço (``valores``)."""

    valor_servico: Decimal = Field(gt=0)  # vServPrest/vServ
    desconto_incondicionado: Optional[Decimal] = Field(default=None, ge=0)  # vDescIncond
    desconto_condicionado: Optional[Decimal] = Field(default=None, ge=0)  # vDescCond
    deducao_percentual: Optional[Decimal] = Field(default=None, ge=0, le=100)  # vAjusteBC/pAjusteBCISSQN (v1.01: vDedRed/pDR)
    deducao_valor: Optional[Decimal] = Field(default=None, ge=0)  # vAjusteBC/vAjusteBCISSQN (v1.01: vDedRed/vDR)
    issqn: ISSQN = Field(default_factory=ISSQN)
    retencoes_federais: Optional[RetencoesFederais] = None
    total_tributos: Optional[TotalTributos] = None

    @model_validator(mode="after")
    def _regras(self) -> "Valores":
        if self.deducao_percentual is not None and self.deducao_valor is not None:
            raise ValueError("informe deducao_percentual OU deducao_valor, não ambos")
        return self


class DadosNota(_Modelo):
    """Dados variáveis de uma nota (o que muda a cada emissão)."""

    numero: int = Field(ge=1, le=999_999_999_999_999)  # nDPS
    serie: Optional[str] = None  # se ausente, usa a série da configuração
    competencia: Optional[dt.date] = None  # dCompet (padrão: data da emissão)
    emissao: Optional[dt.datetime] = None  # dhEmi (padrão: agora)
    tomador: Optional[Tomador] = None
    servico: Servico
    valores: Valores


def validar_regras(prestador: Prestador, nota: DadosNota) -> None:
    """Regras de negócio do Anexo I que dá para checar localmente.

    É um subconjunto: a Sefin Nacional aplica centenas de regras que dependem do
    cadastro e da parametrização do município. Levanta :class:`ErroDados`.
    """
    iss = nota.valores.issqn
    reg = prestador.regime
    if reg is Regime.MEI and iss.retencao is not RetencaoISSQN.NAO_RETIDO:
        raise ErroDados("MEI não pode ter ISSQN retido (E0583)")
    if reg is Regime.MEI and iss.aliquota is not None:
        raise ErroDados("não informe alíquota para MEI (E0600)")
    if prestador.regime_especial is not RegimeEspecial.NENHUM:
        if iss.retencao is not RetencaoISSQN.NAO_RETIDO:
            raise ErroDados("prestador com regime especial não pode ter ISSQN retido (E0588)")
        if iss.aliquota is not None:
            raise ErroDados("não informe alíquota com regime especial de tributação (E0604)")
    tot = nota.valores.total_tributos
    if tot is None and reg is not Regime.MEI:
        raise ErroDados(
            "informe valores.total_tributos (Lei 12.741/2012): para ME/EPP use percentual_simples "
            "ou valores/percentuais; para não optante use valores/percentuais"
        )
    if tot is not None and tot.nao_informar and reg is not Regime.MEI:
        raise ErroDados("indTotTrib (nao_informar) não é aceito para ME/EPP nem não optante (E0712/E0713)")
    if tot is not None and tot.percentual_simples is not None and reg is not Regime.SIMPLES_NACIONAL:
        raise ErroDados("percentual_simples (pTotTribSN) só vale para optante ME/EPP (E0710/E0713)")
    toma = nota.tomador
    tomador_exterior = toma is not None and toma.endereco is not None and toma.endereco.exterior
    if (tomador_exterior or nota.servico.pais_prestacao) and not nota.servico.codigo_nbs:
        raise ErroDados("tomador no exterior ou prestação no exterior exige codigo_nbs no serviço (E0318)")
    if iss.tributacao is TributacaoISSQN.EXPORTACAO and not iss.pais_resultado:
        raise ErroDados("exportação de serviço exige issqn.pais_resultado (cPaisResult)")
