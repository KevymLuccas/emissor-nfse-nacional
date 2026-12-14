"""CLI ``nfse-nacional`` com o CliRunner do Typer; HTTP simulado com respx."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import httpx
import pytest
import respx
from conftest import CHAVE, SENHA_PFX
from typer.testing import CliRunner

from nfse_nacional import Ambiente, __version__, compactar_b64, descompactar_b64, erros_xsd, verificar_assinatura
from nfse_nacional.cli import app
from nfse_nacional.config import carregar_configuracao, interpretar_fuso
from nfse_nacional.dps import extrair_id
from nfse_nacional.erros import ErroDados

EXEMPLOS = Path(__file__).resolve().parents[1] / "exemplos"
SEFIN = "https://sefin.producaorestrita.nfse.gov.br/SefinNacional"
SEFIN_PROD = "https://sefin.nfse.gov.br/SefinNacional"
ADN = "https://adn.producaorestrita.nfse.gov.br"
NFSE_XML = '<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.02"/>'
AMBIENTE = {"NFSE_CERT_SENHA": SENHA_PFX}


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def pasta(tmp_path, pfx_path) -> Path:
    """Cópia dos exemplos com o certificado de teste ao lado do empresa.toml."""
    shutil.copy(EXEMPLOS / "empresa.toml", tmp_path / "empresa.toml")
    shutil.copy(EXEMPLOS / "nota.json", tmp_path / "nota.json")
    shutil.copy(pfx_path, tmp_path / "certificado.pfx")
    return tmp_path


def _rodar(runner, args, pasta, **kw):
    args = [str(a) for a in args]
    if "--config" not in args and args and args[0] in {"validar", "emitir", "consultar", "danfse", "cancelar", "evento"}:
        args += ["--config", str(pasta / "empresa.toml")]
    kw.setdefault("env", AMBIENTE)
    return runner.invoke(app, args, **kw)


# ------------------------------------------------------------------ geral


def test_versao(runner):
    res = runner.invoke(app, ["--versao"])
    assert res.exit_code == 0 and f"nfse-nacional {__version__}" in res.output


def test_ajuda_lista_os_comandos(runner):
    res = runner.invoke(app, ["--help"])
    assert res.exit_code == 0
    for cmd in ("validar", "emitir", "consultar", "danfse", "cancelar", "evento"):
        assert cmd in res.output


def test_opcao_desconhecida_e_erro_de_uso(runner):
    assert runner.invoke(app, ["emitir", "--nao-existe"]).exit_code == 2


# ------------------------------------------------------------------ validar (offline)


@respx.mock(assert_all_mocked=True)
def test_validar_os_exemplos_monta_assina_e_nao_envia(runner, pasta):
    res = _rodar(runner, ["validar", pasta / "nota.json", "--saida", pasta / "saida"], pasta)
    assert res.exit_code == 0, res.output
    assert "XML válido no XSD v1.02" in res.output
    assert "assinatura conferida" in res.output
    assert "nada foi enviado" in res.output
    arquivos = list((pasta / "saida").glob("DPS*-dps-assinada.xml"))
    assert len(arquivos) == 1
    xml = arquivos[0].read_text(encoding="utf-8")
    assert erros_xsd(xml) == []
    verificar_assinatura(xml)
    assert "<tpAmb>2</tpAmb>" in xml
    assert not respx.calls  # nenhuma requisição


def test_validar_sem_assinatura_nao_pede_certificado(runner, pasta):
    (pasta / "certificado.pfx").unlink()
    res = _rodar(runner, ["validar", pasta / "nota.json", "--sem-assinatura", "-o", pasta], pasta, env={})
    assert res.exit_code == 0, res.output
    assert len(list(pasta.glob("DPS*-dps.xml"))) == 1


def test_validar_producao_marca_tpamb_1(runner, pasta):
    res = _rodar(runner, ["validar", pasta / "nota.json", "--producao", "--sem-assinatura", "-o", pasta], pasta)
    assert res.exit_code == 0, res.output
    assert "<tpAmb>1</tpAmb>" in next(pasta.glob("DPS*-dps.xml")).read_text(encoding="utf-8")


def test_validar_json_invalido(runner, pasta):
    (pasta / "nota.json").write_text("{ quebrado", encoding="utf-8")
    res = _rodar(runner, ["validar", pasta / "nota.json"], pasta)
    assert res.exit_code == 1 and "JSON inválido" in res.output


def test_validar_dados_invalidos_lista_os_campos(runner, pasta):
    dados = json.loads((pasta / "nota.json").read_text(encoding="utf-8"))
    del dados["servico"]
    (pasta / "nota.json").write_text(json.dumps(dados), encoding="utf-8")
    res = _rodar(runner, ["validar", pasta / "nota.json"], pasta)
    assert res.exit_code == 1 and "servico" in res.output


def test_validar_regra_de_negocio(runner, pasta):
    dados = json.loads((pasta / "nota.json").read_text(encoding="utf-8"))
    dados["valores"]["total_tributos"] = None
    (pasta / "nota.json").write_text(json.dumps(dados), encoding="utf-8")
    res = _rodar(runner, ["validar", pasta / "nota.json", "--sem-assinatura"], pasta)
    assert res.exit_code == 1 and "total_tributos" in res.output


def test_validar_config_inexistente(runner, pasta):
    res = runner.invoke(app, ["validar", str(pasta / "nota.json"), "--config", str(pasta / "nada.toml")])
    assert res.exit_code == 1 and "não encontrado" in res.output


def test_senha_errada_sai_com_3_e_nao_ecoa(runner, pasta):
    res = _rodar(runner, ["validar", pasta / "nota.json"], pasta, env={"NFSE_CERT_SENHA": "senha-errada-xyz"})
    assert res.exit_code == 3
    assert "senha-errada-xyz" not in res.output


def test_certificado_inexistente(runner, pasta):
    res = _rodar(runner, ["validar", pasta / "nota.json", "--pfx", pasta / "outro.pfx"], pasta)
    assert res.exit_code == 3 and "não encontrado" in res.output


def test_senha_pelo_prompt(runner, pasta, monkeypatch):
    pedidos = []

    def falso_getpass(prompt):
        pedidos.append(prompt)
        return SENHA_PFX

    monkeypatch.setattr("nfse_nacional.cli.getpass.getpass", falso_getpass)
    res = _rodar(runner, ["validar", pasta / "nota.json"], pasta, env={"NFSE_CERT_SENHA": ""})
    assert res.exit_code == 0, res.output
    assert pedidos == ["Senha do certificado: "]


# ------------------------------------------------------------------ emitir


@respx.mock
def test_emitir_em_producao_restrita(runner, pasta):
    rota = respx.post(f"{SEFIN}/nfse").mock(
        return_value=httpx.Response(
            201,
            json={
                "chaveAcesso": CHAVE,
                "nfseXmlGZipB64": compactar_b64(NFSE_XML),
                "alertas": [{"codigo": "A100", "descricao": "Alerta qualquer"}],
            },
        )
    )
    res = _rodar(runner, ["emitir", "--dados", pasta / "nota.json", "--saida", pasta / "notas"], pasta)
    assert res.exit_code == 0, res.output
    assert f"Chave de acesso: {CHAVE}" in res.output
    assert "produção restrita" in res.output
    assert "A100" in res.output
    assert (pasta / "notas" / f"{CHAVE}-nfse.xml").read_text(encoding="utf-8") == NFSE_XML
    enviado = descompactar_b64(json.loads(rota.calls.last.request.content)["dpsXmlGZipB64"])
    verificar_assinatura(enviado)
    assert len(list((pasta / "notas").glob("DPS*-dps-assinada.xml"))) == 1


@respx.mock
def test_emitir_grava_a_dps_com_o_id_da_dps_e_nao_com_o_idDps_da_resposta(runner, pasta):
    # a Sefin devolve em "idDps" o Id da NFS-e ("NFS" + chave)
    rota = respx.post(f"{SEFIN}/nfse").mock(
        return_value=httpx.Response(
            201, json={"idDps": "NFS" + CHAVE, "chaveAcesso": CHAVE, "nfseXmlGZipB64": compactar_b64(NFSE_XML)}
        )
    )
    res = _rodar(runner, ["emitir", "--dados", pasta / "nota.json", "--saida", pasta / "notas"], pasta)
    assert res.exit_code == 0, res.output
    enviado = descompactar_b64(json.loads(rota.calls.last.request.content)["dpsXmlGZipB64"])
    ident = extrair_id(enviado)
    assert (pasta / "notas" / f"{ident}-dps-assinada.xml").read_text(encoding="utf-8") == enviado
    assert not list((pasta / "notas").glob("NFS*-dps-assinada.xml"))
    assert f"Id da DPS: {ident}" in res.output


@respx.mock
def test_emitir_rejeitada_sai_com_4_e_lista_erros(runner, pasta):
    respx.post(f"{SEFIN}/nfse").mock(
        return_value=httpx.Response(400, json={"erros": [{"codigo": "E0008", "descricao": "Data inválida"}]})
    )
    res = _rodar(runner, ["emitir", "--dados", pasta / "nota.json", "-o", pasta / "notas"], pasta)
    assert res.exit_code == 4
    assert "E0008: Data inválida" in res.output


@respx.mock
def test_emitir_falha_de_rede_sai_com_5(runner, pasta):
    respx.post(f"{SEFIN}/nfse").mock(side_effect=httpx.ConnectTimeout("tempo esgotado"))
    res = _rodar(runner, ["emitir", "--dados", pasta / "nota.json", "-o", pasta / "notas"], pasta)
    assert res.exit_code == 5


@pytest.mark.parametrize("entrada", ["n\n", "\n", ""])
@respx.mock(assert_all_mocked=True)
def test_producao_sem_confirmacao_nao_envia(runner, pasta, entrada):
    res = _rodar(runner, ["emitir", "--dados", pasta / "nota.json", "--producao"], pasta, input=entrada)
    assert res.exit_code == 6
    assert "PRODUÇÃO" in res.output
    assert not respx.calls


@respx.mock
def test_producao_confirmada_no_prompt(runner, pasta):
    rota = respx.post(f"{SEFIN_PROD}/nfse").mock(return_value=httpx.Response(201, json={"chaveAcesso": CHAVE}))
    res = _rodar(runner, ["emitir", "--dados", pasta / "nota.json", "--producao", "-o", pasta / "n"], pasta, input="s\n")
    assert res.exit_code == 0, res.output
    assert "<tpAmb>1</tpAmb>" in descompactar_b64(json.loads(rota.calls.last.request.content)["dpsXmlGZipB64"])


@respx.mock
def test_producao_com_sim_dispensa_prompt(runner, pasta):
    rota = respx.post(f"{SEFIN_PROD}/nfse").mock(return_value=httpx.Response(201, json={"chaveAcesso": CHAVE}))
    res = _rodar(runner, ["emitir", "--dados", pasta / "nota.json", "--producao", "--sim", "-o", pasta / "n"], pasta)
    assert res.exit_code == 0, res.output
    assert rota.called and "Confirma" not in res.output


@respx.mock
def test_urls_e_campos_do_toml(runner, pasta):
    toml = (pasta / "empresa.toml").read_text(encoding="utf-8")
    toml = toml.replace(
        "[api]\ntimeout = 30",
        '[api]\ntimeout = 30\nsefin_producao_restrita = "https://homologa.exemplo.test/sefin"\n\n[api.campos]\nenvio_dps = "xml"',
    )
    (pasta / "empresa.toml").write_text(toml, encoding="utf-8")
    rota = respx.post("https://homologa.exemplo.test/sefin/nfse").mock(
        return_value=httpx.Response(201, json={"chaveAcesso": CHAVE})
    )
    res = _rodar(runner, ["emitir", "--dados", pasta / "nota.json", "-o", pasta / "n"], pasta)
    assert res.exit_code == 0, res.output
    assert "xml" in json.loads(rota.calls.last.request.content)


# ------------------------------------------------------------------ consultar / danfse / cancelar


@respx.mock
def test_consultar(runner, pasta):
    respx.get(f"{SEFIN}/nfse/{CHAVE}").mock(
        return_value=httpx.Response(200, json={"chaveAcesso": CHAVE, "nfseXmlGZipB64": compactar_b64(NFSE_XML)})
    )
    res = _rodar(runner, ["consultar", CHAVE, "-o", pasta / "notas"], pasta)
    assert res.exit_code == 0, res.output
    assert (pasta / "notas" / f"{CHAVE}-nfse.xml").exists()


def test_consultar_chave_invalida(runner, pasta):
    res = _rodar(runner, ["consultar", "123"], pasta)
    assert res.exit_code == 1 and "chave de acesso da NFS-e inválida" in res.output


IDENT_DPS = "DPS355030821234567800019500001000000000000001"


@respx.mock
@pytest.mark.parametrize("informado", [IDENT_DPS, IDENT_DPS[3:]])
def test_consultar_pelo_id_da_dps(runner, pasta, informado):
    rota_dps = respx.get(f"{SEFIN}/dps/{IDENT_DPS[3:]}").mock(return_value=httpx.Response(200, json={"chaveAcesso": CHAVE}))
    respx.get(f"{SEFIN}/nfse/{CHAVE}").mock(
        return_value=httpx.Response(200, json={"chaveAcesso": CHAVE, "nfseXmlGZipB64": compactar_b64(NFSE_XML)})
    )
    res = _rodar(runner, ["consultar", informado, "-o", pasta / "notas"], pasta)
    assert res.exit_code == 0, res.output
    assert rota_dps.call_count == 1
    assert f"chave de acesso {CHAVE}" in res.output
    assert (pasta / "notas" / f"{CHAVE}-nfse.xml").exists()


@respx.mock
def test_consultar_id_da_dps_inexistente_mostra_o_erro_da_api(runner, pasta):
    respx.get(f"{SEFIN}/dps/{IDENT_DPS[3:]}").mock(
        return_value=httpx.Response(404, json={"erro": {"codigo": "E2400", "descricao": "DPS não encontrada"}})
    )
    res = _rodar(runner, ["consultar", IDENT_DPS], pasta)
    assert res.exit_code == 4
    assert "E2400: DPS não encontrada" in res.output


@respx.mock(assert_all_mocked=True)
def test_consultar_id_da_dps_mal_formado_nao_chama_a_api(runner, pasta):
    res = _rodar(runner, ["consultar", "DPS123"], pasta)
    assert res.exit_code == 1 and "Id da DPS inválido" in res.output
    assert not respx.calls


@respx.mock
def test_evento_grava_o_xml_do_cancelamento(runner, pasta):
    respx.get(f"{SEFIN}/nfse/{CHAVE}/eventos/101101/1").mock(
        return_value=httpx.Response(
            200, json={"eventos": [{"chaveAcesso": CHAVE, "tipoEvento": 101101, "arquivoXml": compactar_b64("<evento/>")}]}
        )
    )
    res = _rodar(runner, ["evento", CHAVE, "-o", pasta / "n"], pasta)
    assert res.exit_code == 0, res.output
    assert (pasta / "n" / f"{CHAVE}-evento-101101-1.xml").read_text(encoding="utf-8") == "<evento/>"


@respx.mock
def test_evento_inexistente_sai_com_4(runner, pasta):
    respx.get(f"{SEFIN}/nfse/{CHAVE}/eventos/101101/1").mock(
        return_value=httpx.Response(404, json={"erro": {"codigo": "E2220", "descricao": "Evento não encontrado"}})
    )
    res = _rodar(runner, ["evento", CHAVE], pasta)
    assert res.exit_code == 4 and "E2220" in res.output


@respx.mock
def test_danfse_ok(runner, pasta):
    respx.get(f"{ADN}/danfse/{CHAVE}").mock(return_value=httpx.Response(200, content=b"%PDF-1.4 teste"))
    res = _rodar(runner, ["danfse", CHAVE, "--destino", pasta], pasta)
    assert res.exit_code == 0, res.output
    assert (pasta / f"{CHAVE}.pdf").read_bytes().startswith(b"%PDF")


@respx.mock
def test_danfse_indisponivel_sai_com_4(runner, pasta):
    respx.get(f"{ADN}/danfse/{CHAVE}").mock(return_value=httpx.Response(404))
    res = _rodar(runner, ["danfse", CHAVE, "--destino", pasta], pasta)
    assert res.exit_code == 4
    assert "DANFSe indisponível" in res.output and "NT 008" in res.output
    assert "https://www.producaorestrita.nfse.gov.br/ConsultaPublica/" in res.output


@respx.mock
def test_cancelar(runner, pasta):
    rota = respx.post(f"{SEFIN}/nfse/{CHAVE}/eventos").mock(
        return_value=httpx.Response(201, json={"eventoXmlGZipB64": compactar_b64("<evento/>")})
    )
    res = _rodar(runner, ["cancelar", CHAVE, "--motivo", "Serviço não foi prestado ao cliente", "--codigo", "2", "-o", pasta / "n"], pasta)
    assert res.exit_code == 0, res.output
    assert "cancelada" in res.output
    pedido = descompactar_b64(json.loads(rota.calls.last.request.content)["pedidoRegistroEventoXmlGZipB64"])
    assert "<cMotivo>2</cMotivo>" in pedido and "<CNPJAutor>12345678000195</CNPJAutor>" in pedido
    assert erros_xsd(pedido) == []
    assert (pasta / "n" / f"{CHAVE}-evento-cancelamento.xml").exists()


def test_cancelar_codigo_invalido(runner, pasta):
    res = _rodar(runner, ["cancelar", CHAVE, "--motivo", "Motivo suficientemente longo", "--codigo", "5"], pasta)
    assert res.exit_code == 1


@respx.mock(assert_all_mocked=True)
def test_cancelar_motivo_curto_nao_envia(runner, pasta):
    res = _rodar(runner, ["cancelar", CHAVE, "--motivo", "curto"], pasta)
    assert res.exit_code == 1 and "15" in res.output
    assert not respx.calls


# ------------------------------------------------------------------ configuração


def test_configuracao_de_exemplo():
    cfg = carregar_configuracao(EXEMPLOS / "empresa.toml")
    assert cfg.prestador.cnpj == "12345678000195"
    assert cfg.caminho_certificado() == (EXEMPLOS / "certificado.pfx").resolve()
    assert cfg.endpoints(Ambiente.PRODUCAO).sefin == SEFIN_PROD
    assert cfg.endpoints(Ambiente.PRODUCAO_RESTRITA).sefin == SEFIN
    assert cfg.campos_api().envio_dps == "dpsXmlGZipB64"


def test_campo_desconhecido_no_toml(tmp_path):
    texto = (EXEMPLOS / "empresa.toml").read_text(encoding="utf-8") + '\n[api.campos]\nnao_existe = "x"\n'
    (tmp_path / "e.toml").write_text(texto, encoding="utf-8")
    with pytest.raises(ErroDados, match="nao_existe"):
        carregar_configuracao(tmp_path / "e.toml").campos_api()


def test_toml_invalido(tmp_path):
    (tmp_path / "e.toml").write_text("[prestador\n", encoding="utf-8")
    with pytest.raises(ErroDados, match="TOML inválido"):
        carregar_configuracao(tmp_path / "e.toml")


def test_interpretar_fuso():
    import datetime as dt

    assert interpretar_fuso("-03:00").utcoffset(None) == dt.timedelta(hours=-3)
    assert interpretar_fuso("-05:00").utcoffset(None) == dt.timedelta(hours=-5)
    with pytest.raises(ErroDados):
        interpretar_fuso("UTC-3")
