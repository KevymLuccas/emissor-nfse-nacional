"""Exceções da biblioteca."""

from __future__ import annotations

from dataclasses import dataclass, field


class ErroNFSe(Exception):
    """Base de todas as exceções de ``nfse_nacional``."""


class ErroDados(ErroNFSe):
    """Dados de entrada inconsistentes (detectados antes de montar o XML)."""


class ErroValidacaoXSD(ErroNFSe):
    """O XML não passou na validação contra o esquema oficial."""

    def __init__(self, erros: list[str]):
        self.erros = list(erros)
        resumo = "; ".join(self.erros[:5])
        if len(self.erros) > 5:
            resumo += f" (+{len(self.erros) - 5} erro(s))"
        super().__init__(f"XML inválido no XSD: {resumo}")


class ErroCertificado(ErroNFSe):
    """Falha ao abrir o PFX/P12 (senha errada, arquivo corrompido etc.)."""


class ErroAssinatura(ErroNFSe):
    """Falha ao assinar ou verificar a assinatura XMLDSig."""


@dataclass
class Mensagem:
    """Mensagem de erro/alerta devolvida pela API (ex.: ``E0014``)."""

    codigo: str = ""
    descricao: str = ""
    complemento: str = ""

    def __str__(self) -> str:
        texto = f"{self.codigo}: {self.descricao}".strip(": ")
        if self.complemento:
            texto += f" ({self.complemento})"
        return texto


@dataclass(eq=False)
class ErroAPI(ErroNFSe):
    """Resposta de erro da API (rejeição, erro HTTP, recurso inexistente)."""

    status: int
    mensagens: list[Mensagem] = field(default_factory=list)
    corpo: str = ""
    detalhe: str = ""

    def __post_init__(self) -> None:
        super().__init__(str(self))

    def __str__(self) -> str:
        if self.mensagens:
            itens = "; ".join(str(m) for m in self.mensagens)
            return f"HTTP {self.status}: {itens}"
        if self.detalhe:
            return f"HTTP {self.status}: {self.detalhe}"
        trecho = self.corpo[:300].strip()
        return f"HTTP {self.status}" + (f": {trecho}" if trecho else "")
