"""Linha de comando ``nfse-nacional``.

Códigos de saída:

* 0 - sucesso;
* 1 - dados, configuração ou XML inválidos (nada foi enviado);
* 2 - uso incorreto da linha de comando;
* 3 - problema com o certificado ou com a assinatura;
* 4 - a API rejeitou o pedido ou respondeu com erro HTTP;
* 5 - falha de comunicação (rede, TLS, tempo esgotado);
* 6 - operação em produção não confirmada.
"""

from __future__ import annotations

import getpass
import json
import os
from pathlib import Path
from typing import Callable, NoReturn, Optional, TypeVar

import typer
from pydantic import ValidationError

from . import __version__
from .assinatura import CertificadoA1, assinar, carregar_pfx, verificar_assinatura
from .cliente import ClienteNFSe
from .config import ENV_SENHA, Configuracao, carregar_configuracao
from .dps import extrair_id, montar_dps, normalizar_id_dps
from .erros import ErroAPI, ErroAssinatura, ErroCertificado, ErroDados, ErroNFSe, ErroValidacaoXSD
from .eventos import CODIGO_CANCELAMENTO
from .modelos import Ambiente, DadosNota, MotivoCancelamento
from .xsd import VERSAO_LEIAUTE, validar_xsd

SAIDA_OK = 0
SAIDA_DADOS = 1
SAIDA_CERTIFICADO = 3
SAIDA_API = 4
SAIDA_REDE = 5
SAIDA_NAO_CONFIRMADO = 6

app = typer.Typer(
    name="nfse-nacional",
    help=f"Emite, consulta e cancela NFS-e no Sistema Nacional (padrão nacional, leiaute v{VERSAO_LEIAUTE}).",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)

T = TypeVar("T")

OPCAO_CONFIG = typer.Option(Path("empresa.toml"), "--config", "-c", help="Arquivo TOML da empresa.")
OPCAO_PRODUCAO = typer.Option(False, "--producao", help="Usa o ambiente de PRODUÇÃO (padrão: produção restrita).")
OPCAO_SIM = typer.Option(False, "--sim", "-y", help="Não pede confirmação para produção.")
OPCAO_PFX = typer.Option(None, "--pfx", help="Certificado A1 (.pfx/.p12); sobrepõe o do TOML.")


# ---------------------------------------------------------------- utilidades


def _erro(msg: str, codigo: int) -> NoReturn:
    typer.secho(f"erro: {msg}", fg=typer.colors.RED, err=True)
    raise typer.Exit(codigo)


def _executar(funcao: Callable[[], T]) -> T:
    """Traduz as exceções da biblioteca em mensagens e códigos de saída."""
    try:
        return funcao()
    except ErroValidacaoXSD as exc:
        typer.secho("erro: o XML não passou no XSD oficial:", fg=typer.colors.RED, err=True)
        for linha in exc.erros:
            typer.echo(f"  - {linha}", err=True)
        raise typer.Exit(SAIDA_DADOS)
    except ErroDados as exc:
        _erro(str(exc), SAIDA_DADOS)
    except (ErroCertificado, ErroAssinatura) as exc:
        _erro(str(exc), SAIDA_CERTIFICADO)
    except ErroAPI as exc:
        if exc.mensagens:
            typer.secho(f"erro: a API respondeu HTTP {exc.status}:", fg=typer.colors.RED, err=True)
            for m in exc.mensagens:
                typer.echo(f"  - {m}", err=True)
            raise typer.Exit(SAIDA_API)
        _erro(str(exc), SAIDA_API)
    except ErroNFSe as exc:
        _erro(str(exc), SAIDA_REDE)


def _config(caminho: Path) -> Configuracao:
    if not caminho.is_file():
        _erro(f"arquivo de configuração não encontrado: {caminho}", SAIDA_DADOS)
    return _executar(lambda: carregar_configuracao(caminho))


def _nota(caminho: Path) -> DadosNota:
    try:
        bruto = json.loads(caminho.read_text(encoding="utf-8"))
    except OSError as exc:
        _erro(f"não foi possível ler {caminho}: {exc.strerror}", SAIDA_DADOS)
    except json.JSONDecodeError as exc:
        _erro(f"{caminho}: JSON inválido: {exc}", SAIDA_DADOS)
    try:
        return DadosNota.model_validate(bruto)
    except ValidationError as exc:
        linhas = [f"{'.'.join(str(p) for p in e['loc']) or '(raiz)'}: {e['msg']}" for e in exc.errors()]
        _erro(f"{caminho}: dados inválidos:\n  - " + "\n  - ".join(linhas), SAIDA_DADOS)


def _senha() -> str:
    """Senha do PFX: variável ``NFSE_CERT_SENHA`` ou prompt sem eco."""
    senha = os.environ.get(ENV_SENHA)
    if senha:
        return senha
    try:
        return getpass.getpass("Senha do certificado: ")
    except (EOFError, KeyboardInterrupt):
        _erro(f"senha do certificado não informada (defina {ENV_SENHA} ou digite no prompt)", SAIDA_CERTIFICADO)


def _certificado(cfg: Optional[Configuracao], pfx: Optional[Path]) -> CertificadoA1:
    caminho = pfx or (cfg.caminho_certificado() if cfg else None)
    if caminho is None:
        _erro("informe o certificado com --pfx ou [certificado].caminho no TOML", SAIDA_CERTIFICADO)
    if not caminho.is_file():
        _erro(f"certificado não encontrado: {caminho}", SAIDA_CERTIFICADO)
    cert = _executar(lambda: carregar_pfx(caminho, _senha()))
    if cert.expirado():
        typer.secho(
            f"aviso: certificado fora da validade ({cert.validade_fim:%d/%m/%Y})", fg=typer.colors.YELLOW, err=True
        )
    return cert


def _ambiente(producao: bool, sim: bool, acao: str) -> Ambiente:
    if not producao:
        typer.secho("ambiente: produção restrita (testes, sem validade jurídica)", fg=typer.colors.CYAN, err=True)
        return Ambiente.PRODUCAO_RESTRITA
    typer.secho("ambiente: PRODUÇÃO", fg=typer.colors.YELLOW, bold=True, err=True)
    if not sim and not _confirmar(f"Confirma {acao} em PRODUÇÃO (com validade jurídica)?"):
        _erro("operação não confirmada", SAIDA_NAO_CONFIRMADO)
    return Ambiente.PRODUCAO


def _confirmar(pergunta: str) -> bool:
    """Pergunta s/N; aceita s, sim, y, yes. Qualquer outra resposta (ou EOF) é não."""
    try:
        resposta = typer.prompt(f"{pergunta} [s/N]", default="", show_default=False)
    except (typer.Abort, EOFError):
        return False
    return resposta.strip().lower() in {"s", "sim", "y", "yes"}


def _cliente(cfg: Configuracao, ambiente: Ambiente, cert: CertificadoA1) -> ClienteNFSe:
    return _executar(
        lambda: ClienteNFSe(
            ambiente,
            certificado=cert,
            endpoints=cfg.endpoints(ambiente),
            campos=cfg.campos_api(),
            timeout=cfg.api.timeout,
            algoritmo=cfg.emissao.algoritmo_assinatura,
            versao_aplicativo=cfg.emissao.versao_aplicativo,
            fuso=cfg.fuso(),
        )
    )


def _gravar(pasta: Path, nome: str, conteudo: str) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / nome
    caminho.write_text(conteudo, encoding="utf-8")
    return caminho


def _montar(cfg: Configuracao, nota: DadosNota, ambiente: Ambiente) -> str:
    return _executar(
        lambda: montar_dps(
            cfg.prestador,
            nota,
            ambiente=ambiente,
            serie=cfg.emissao.serie,
            versao_aplicativo=cfg.emissao.versao_aplicativo,
            fuso=cfg.fuso(),
        )
    )


def _versao(valor: bool) -> None:
    if valor:
        typer.echo(f"nfse-nacional {__version__}")
        raise typer.Exit()


@app.callback()
def _principal(
    versao: bool = typer.Option(False, "--versao", "--version", callback=_versao, is_eager=True, help="Mostra a versão."),
) -> None:
    """Emissor de NFS-e do Sistema Nacional."""


# ---------------------------------------------------------------- comandos


@app.command()
def validar(
    dados: Path = typer.Argument(..., help="JSON com os dados da nota."),
    config: Path = OPCAO_CONFIG,
    pfx: Optional[Path] = OPCAO_PFX,
    sem_assinatura: bool = typer.Option(False, "--sem-assinatura", help="Só monta e valida no XSD, sem assinar."),
    producao: bool = typer.Option(False, "--producao", help="Monta com tpAmb=1 (produção). Nada é enviado."),
    saida: Optional[Path] = typer.Option(None, "--saida", "-o", help="Pasta para gravar o XML gerado."),
) -> None:
    """Monta a DPS, valida no XSD oficial e assina, SEM enviar nada (offline)."""
    cfg = _config(config)
    nota = _nota(dados)
    ambiente = Ambiente.PRODUCAO if producao else Ambiente.PRODUCAO_RESTRITA
    xml = _montar(cfg, nota, ambiente)
    _executar(lambda: validar_xsd(xml))
    ident = extrair_id(xml)
    typer.echo(f"{ident}: XML válido no XSD v{VERSAO_LEIAUTE}")
    sufixo = "dps.xml"
    if not sem_assinatura:
        cert = _certificado(cfg, pfx)
        xml = _executar(lambda: assinar(xml, certificado=cert, algoritmo=cfg.emissao.algoritmo_assinatura))
        _executar(lambda: validar_xsd(xml))
        _executar(lambda: verificar_assinatura(xml))
        typer.echo(f"assinada com o certificado de {cert.titular}; assinatura conferida e XML assinado válido no XSD")
        sufixo = "dps-assinada.xml"
    if saida is not None:
        caminho = _gravar(saida, f"{ident}-{sufixo}", xml)
        typer.echo(f"gravado: {caminho}")
    typer.secho("ok: nada foi enviado à Sefin", fg=typer.colors.GREEN)


@app.command()
def emitir(
    config: Path = OPCAO_CONFIG,
    dados: Path = typer.Option(..., "--dados", "-d", help="JSON com os dados da nota."),
    producao: bool = OPCAO_PRODUCAO,
    sim: bool = OPCAO_SIM,
    pfx: Optional[Path] = OPCAO_PFX,
    saida: Path = typer.Option(Path("notas"), "--saida", "-o", help="Pasta onde gravar a DPS e a NFS-e."),
) -> None:
    """Monta, valida, assina e envia a DPS; grava a NFS-e devolvida."""
    cfg = _config(config)
    nota = _nota(dados)
    ambiente = _ambiente(producao, sim, "a EMISSÃO da nota")
    xml = _montar(cfg, nota, ambiente)
    _executar(lambda: validar_xsd(xml))
    cert = _certificado(cfg, pfx)
    with _cliente(cfg, ambiente, cert) as cliente:
        res = _executar(lambda: cliente.emitir(xml))
    ident = res.id_dps  # Id da DPS (lido do XML enviado), não o "idDps" da resposta
    _gravar(saida, f"{ident}-dps-assinada.xml", res.xml_dps)
    for alerta in res.alertas:
        typer.secho(f"alerta: {alerta}", fg=typer.colors.YELLOW, err=True)
    if res.xml_nfse:
        caminho = _gravar(saida, f"{res.chave or ident}-nfse.xml", res.xml_nfse)
        typer.echo(f"NFS-e gravada em {caminho}")
    typer.echo(f"Id da DPS: {ident}")
    typer.secho(f"NFS-e emitida. Chave de acesso: {res.chave}", fg=typer.colors.GREEN)


def _parece_id_dps(texto: str) -> bool:
    t = texto.strip().upper()
    return t.startswith("DPS") or len(t) == 42


@app.command()
def consultar(
    chave: str = typer.Argument(
        ..., help="Chave de acesso da NFS-e (50 posições) ou Id da DPS (DPS + 42 posições, com ou sem o prefixo)."
    ),
    config: Path = OPCAO_CONFIG,
    producao: bool = OPCAO_PRODUCAO,
    pfx: Optional[Path] = OPCAO_PFX,
    saida: Path = typer.Option(Path("notas"), "--saida", "-o", help="Pasta onde gravar o XML da NFS-e."),
) -> None:
    """Consulta a NFS-e pela chave de acesso (ou pelo Id da DPS) e grava o XML."""
    cfg = _config(config)
    ambiente = Ambiente.PRODUCAO if producao else Ambiente.PRODUCAO_RESTRITA
    id_dps = _executar(lambda: normalizar_id_dps(chave)) if _parece_id_dps(chave) else None
    cert = _certificado(cfg, pfx)
    with _cliente(cfg, ambiente, cert) as cliente:
        if id_dps is not None:
            encontrada = _executar(lambda: cliente.consultar_dps(id_dps))
            if not encontrada:
                _erro(f"a API não devolveu a chave de acesso para a DPS {id_dps}", SAIDA_API)
            typer.echo(f"DPS {id_dps} -> chave de acesso {encontrada}")
            chave = encontrada
        res = _executar(lambda: cliente.consultar(chave))
    if res.xml_nfse:
        caminho = _gravar(saida, f"{res.chave}-nfse.xml", res.xml_nfse)
        typer.echo(f"NFS-e {res.chave} gravada em {caminho}")
    else:
        typer.echo(json.dumps(res.resposta, ensure_ascii=False, indent=2))


@app.command()
def danfse(
    chave: str = typer.Argument(..., help="Chave de acesso da NFS-e (50 posições)."),
    config: Path = OPCAO_CONFIG,
    producao: bool = OPCAO_PRODUCAO,
    pfx: Optional[Path] = OPCAO_PFX,
    destino: Path = typer.Option(Path("."), "--destino", "-o", help="Arquivo .pdf ou pasta de destino."),
) -> None:
    """Baixa o PDF do DANFSe pelo ADN."""
    cfg = _config(config)
    ambiente = Ambiente.PRODUCAO if producao else Ambiente.PRODUCAO_RESTRITA
    cert = _certificado(cfg, pfx)
    with _cliente(cfg, ambiente, cert) as cliente:
        caminho = _executar(lambda: cliente.baixar_danfse(chave, destino))
    typer.echo(f"DANFSe gravado em {caminho}")


@app.command()
def cancelar(
    chave: str = typer.Argument(..., help="Chave de acesso da NFS-e (50 posições)."),
    motivo: str = typer.Option(..., "--motivo", "-m", help="Justificativa (15 a 255 caracteres)."),
    codigo: int = typer.Option(1, "--codigo", help="1 erro na emissão, 2 serviço não prestado, 9 outros."),
    config: Path = OPCAO_CONFIG,
    producao: bool = OPCAO_PRODUCAO,
    sim: bool = OPCAO_SIM,
    pfx: Optional[Path] = OPCAO_PFX,
    saida: Path = typer.Option(Path("notas"), "--saida", "-o", help="Pasta onde gravar o pedido e o evento."),
) -> None:
    """Cancela a NFS-e (evento 101101)."""
    if codigo not in {m.value for m in MotivoCancelamento}:
        _erro("--codigo deve ser 1, 2 ou 9", SAIDA_DADOS)
    cfg = _config(config)
    ambiente = _ambiente(producao, sim, f"o CANCELAMENTO da NFS-e {chave}")
    cert = _certificado(cfg, pfx)
    with _cliente(cfg, ambiente, cert) as cliente:
        res = _executar(
            lambda: cliente.cancelar(
                chave, motivo, codigo, cnpj_autor=cfg.prestador.cnpj, cpf_autor=cfg.prestador.cpf
            )
        )
    _gravar(saida, f"{res.chave}-pedido-cancelamento.xml", res.xml_pedido)
    if res.xml_evento:
        caminho = _gravar(saida, f"{res.chave}-evento-cancelamento.xml", res.xml_evento)
        typer.echo(f"evento gravado em {caminho}")
    typer.secho(f"NFS-e {res.chave} cancelada.", fg=typer.colors.GREEN)


@app.command()
def evento(
    chave: str = typer.Argument(..., help="Chave de acesso da NFS-e (50 posições)."),
    tipo: str = typer.Option(CODIGO_CANCELAMENTO, "--tipo", help="Código do evento (101101 = cancelamento)."),
    seq: int = typer.Option(1, "--seq", help="Número sequencial do evento."),
    config: Path = OPCAO_CONFIG,
    producao: bool = OPCAO_PRODUCAO,
    pfx: Optional[Path] = OPCAO_PFX,
    saida: Path = typer.Option(Path("notas"), "--saida", "-o", help="Pasta onde gravar o XML do evento."),
) -> None:
    """Consulta um evento registrado para a NFS-e (ex.: confirmar o cancelamento)."""
    cfg = _config(config)
    ambiente = Ambiente.PRODUCAO if producao else Ambiente.PRODUCAO_RESTRITA
    cert = _certificado(cfg, pfx)
    with _cliente(cfg, ambiente, cert) as cliente:
        res = _executar(lambda: cliente.consultar_evento(chave, tipo, seq))
    if res.xml_evento:
        caminho = _gravar(saida, f"{res.chave}-evento-{res.tipo}-{res.sequencial}.xml", res.xml_evento)
        typer.secho(f"evento {res.tipo} nº {res.sequencial} da NFS-e {res.chave} gravado em {caminho}", fg=typer.colors.GREEN)
    else:
        typer.echo(json.dumps(res.resposta, ensure_ascii=False, indent=2))


def main() -> None:
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
