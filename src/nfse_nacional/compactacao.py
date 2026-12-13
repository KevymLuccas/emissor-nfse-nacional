"""GZip + Base64, formato exigido pela API para trafegar documentos XML.

Manual Integrado do Sistema Nacional NFS-e, item "Documentos da NFS-e": os XML
"trafegados nas mensagens de requisição e resposta deverão ser compactados no
padrão GZip com representação base64binary".
"""

from __future__ import annotations

import base64
import binascii
import gzip

from .erros import ErroNFSe


def compactar_b64(xml: str | bytes) -> str:
    """Compacta ``xml`` (UTF-8) com GZip e devolve o texto Base64."""
    dados = xml.encode("utf-8") if isinstance(xml, str) else xml
    # mtime=0 deixa a saída determinística (útil em testes e logs).
    return base64.b64encode(gzip.compress(dados, mtime=0)).decode("ascii")


def descompactar_b64(texto: str | bytes) -> str:
    """Desfaz :func:`compactar_b64` e devolve o XML como ``str``.

    Aceita também Base64 sem GZip (algumas respostas do ADN trazem o XML só em
    Base64) e Base64 aninhado (Base64 de um Base64 compactado).
    """
    try:
        bruto = base64.b64decode(texto, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ErroNFSe(f"conteúdo não é Base64 válido: {exc}") from exc
    for _ in range(2):
        if bruto[:2] == b"\x1f\x8b":
            bruto = gzip.decompress(bruto)
            break
        if bruto.lstrip()[:1] == b"<":
            break
        # pode ser Base64 dentro de Base64
        try:
            bruto = base64.b64decode(bruto, validate=True)
        except (binascii.Error, ValueError):
            break
    try:
        return bruto.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ErroNFSe("conteúdo descompactado não é texto UTF-8") from exc
