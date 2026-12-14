"""Emissor de NFS-e do Sistema Nacional (padrão nacional, leiaute v1.02).

Monta a DPS, valida no XSD oficial, assina (XMLDSig) e conversa com as APIs da
Sefin Nacional e do ADN usando o certificado A1 da empresa.
"""

__version__ = "0.2.0"

from .assinatura import CertificadoA1, assinar, carregar_pfx, certificado_embutido, verificar_assinatura
from .cliente import ClienteNFSe, ResultadoConsulta, ResultadoConsultaEvento, ResultadoEmissao, ResultadoEvento
from .compactacao import compactar_b64, descompactar_b64
from .config import CamposAPI, Configuracao, Endpoints, carregar_configuracao
from .dps import gerar_id_dps, montar_dps
from .erros import (
    ErroAPI,
    ErroAssinatura,
    ErroCertificado,
    ErroDados,
    ErroNFSe,
    ErroValidacaoXSD,
    Mensagem,
)
from .eventos import gerar_id_evento, montar_pedido_cancelamento
from .modelos import (
    ISSQN,
    Ambiente,
    DadosNota,
    Endereco,
    MotivoCancelamento,
    MotivoSemNIF,
    Prestador,
    Regime,
    RegimeApuracaoSN,
    RegimeEspecial,
    RetencaoISSQN,
    RetencoesFederais,
    Servico,
    Tomador,
    TotalTributos,
    TributacaoISSQN,
    Valores,
)
from .xsd import erros_xsd, validar_xsd

__all__ = [
    "__version__",
    "Ambiente",
    "CamposAPI",
    "CertificadoA1",
    "ClienteNFSe",
    "Configuracao",
    "DadosNota",
    "Endereco",
    "Endpoints",
    "ErroAPI",
    "ErroAssinatura",
    "ErroCertificado",
    "ErroDados",
    "ErroNFSe",
    "ErroValidacaoXSD",
    "ISSQN",
    "Mensagem",
    "MotivoCancelamento",
    "MotivoSemNIF",
    "Prestador",
    "Regime",
    "RegimeApuracaoSN",
    "RegimeEspecial",
    "ResultadoConsulta",
    "ResultadoConsultaEvento",
    "ResultadoEmissao",
    "ResultadoEvento",
    "RetencaoISSQN",
    "RetencoesFederais",
    "Servico",
    "Tomador",
    "TotalTributos",
    "TributacaoISSQN",
    "Valores",
    "assinar",
    "carregar_configuracao",
    "carregar_pfx",
    "certificado_embutido",
    "compactar_b64",
    "descompactar_b64",
    "erros_xsd",
    "gerar_id_dps",
    "gerar_id_evento",
    "montar_dps",
    "montar_pedido_cancelamento",
    "validar_xsd",
    "verificar_assinatura",
]
