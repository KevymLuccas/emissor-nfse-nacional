# emissor-nfse-nacional

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/) ![Testes](https://img.shields.io/badge/testes-205%20passando-2ea44f) ![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green) ![Status](https://img.shields.io/badge/status-beta-orange)

Emite, consulta e cancela **NFS-e no padrão nacional** direto pela API do governo, com o certificado A1 da
empresa, sem portal e sem intermediário.

Biblioteca Python + linha de comando `nfse-nacional`. Ela monta a DPS (leiaute **v1.02**), valida no
**XSD oficial**, assina (XMLDSig), compacta (GZip + Base64) e envia à **Sefin Nacional**.

> **Status: beta.** Testado de ponta a ponta na **produção restrita** em 13/12/2026, com certificado A1 real:
> emissão, consulta (pela chave e pelo Id da DPS), cancelamento e consulta do evento, no leiaute v1.02.
> A **produção** (notas com validade jurídica) ainda não foi testada: comece pela produção restrita e
> confira as primeiras notas reais com o seu contador. O DANFSe não está disponível na API da produção
> restrita (veja [Limitações](#limitações)).

<p align="center"><img src="docs/terminal.png" alt="emissor-nfse-nacional rodando no terminal" width="90%"></p>

## O problema

O [Sistema Nacional NFS-e](https://www.gov.br/nfse/pt-br) unificou a nota fiscal de serviço: a empresa envia
uma **DPS** (Declaração de Prestação de Serviço) assinada para a **Sefin Nacional**, que devolve a **NFS-e**.
Na prática, integrar isso exige:

- montar o XML na ordem exata do XSD (um elemento fora do lugar e a DPS é rejeitada);
- respeitar regras que o XSD não mostra (por exemplo, com `tpEmit=1` o nome e o endereço do prestador **não**
  podem ir na DPS, ou a Sefin responde E0121);
- assinar com o e-CNPJ no formato que o leiaute pede, compactar e conversar com uma API que só responde com
  certificado cliente (mTLS).

O emissor público na web resolve isso nota a nota, com cliques. O `emissor-nfse-nacional` faz o mesmo por
script, para quem emite com recorrência ou quer integrar a emissão ao próprio sistema.

## Recursos

- **Modelos tipados** (pydantic) para prestador, tomador (PJ, PF ou do exterior), serviço e valores, com ISSQN,
  retenções federais e total de tributos. Regimes **Simples Nacional (ME/EPP)**, **MEI** e **normal**.
- **DPS v1.02** com Id de 45 caracteres (`DPS` + município + tipo + inscrição + série + número), série e número
  com o preenchimento correto e texto normalizado (`finNFSe`, `indDest` e a nova ordem de `cServ` incluídos).
- **Validação no XSD oficial** (os arquivos `.xsd` do gov.br vêm dentro do pacote, sem alteração).
- **Assinatura XMLDSig** envelopada (C14N, RSA-SHA1 como pede o leiaute; SHA-256 opcional) a partir do
  `.pfx`/`.p12`.
- **Cliente HTTP com certificado** (`httpx` + mTLS): emitir, consultar pela chave ou pelo Id da DPS, baixar o
  DANFSe, cancelar (evento 101101) e consultar o evento registrado.
- **CLI** com modo `validar` 100 % offline: monta, valida e assina sem enviar nada.
- **Produção restrita por padrão.** Produção exige `--producao` e confirmação.
- Erros da API (`E0014`, `E0312`...) listados com código e descrição, e **códigos de saída** para scripts.
- Senha do certificado **nunca** é registrada em log: vem de `NFSE_CERT_SENHA` ou de um prompt sem eco.

```mermaid
flowchart LR
    A[empresa.toml + nota.json] --> B[DPS XML v1.02]
    B --> C{XSD oficial}
    C --> D[Assinatura XMLDSig<br/>certificado A1]
    D --> E[GZip + Base64]
    E -->|POST /nfse, mTLS| F[API Sefin Nacional]
    F --> G[NFS-e XML<br/>chave de acesso]
    G -->|GET /danfse/chave, ADN| H[DANFSe PDF]
```

## Requisitos

- Python 3.10 ou superior.
- **Certificado digital A1 (e-CNPJ)** da empresa, em `.pfx`/`.p12`. Certificado A3 (token/cartão) não funciona.
- O **município do prestador precisa ser conveniado** ao Sistema Nacional NFS-e e aceitar emissão pela API.
  Confirme com a prefeitura ou no [portal da NFS-e](https://www.gov.br/nfse/pt-br).
- Para a produção restrita, a empresa usa o mesmo certificado; as notas lá não têm validade jurídica.

## Instalação

```bash
pip install git+https://github.com/KevymLuccas/emissor-nfse-nacional
```

Opcional, para conferir assinaturas também com o `xmlsec` (libxmlsec1):

```bash
pip install "emissor-nfse-nacional[xmlsec] @ git+https://github.com/KevymLuccas/emissor-nfse-nacional"
```

## Uso na linha de comando

1. Copie [`exemplos/empresa.toml`](exemplos/empresa.toml) e [`exemplos/nota.json`](exemplos/nota.json)
   (dados fictícios) e preencha com os dados reais.
2. Informe a senha do certificado pela variável de ambiente (ou deixe a CLI perguntar):

```powershell
# Windows (PowerShell)
$env:NFSE_CERT_SENHA = "..."
```

```bash
# Linux/macOS
export NFSE_CERT_SENHA='...'
```

3. Valide offline e, depois, emita na produção restrita:

```bash
nfse-nacional validar nota.json --config empresa.toml --saida saida
nfse-nacional emitir --config empresa.toml --dados nota.json
```

Saída do `validar`:

```text
DPS355030821234567800019500001000000000000001: XML válido no XSD v1.02
assinada com o certificado de EMPRESA EXEMPLO LTDA:12345678000195; assinatura conferida e XML assinado válido no XSD
gravado: saida/DPS355030821234567800019500001000000000000001-dps-assinada.xml
ok: nada foi enviado à Sefin
```

Os outros comandos:

```bash
nfse-nacional consultar 35503082123456780001950000000000000000000000000001
nfse-nacional consultar DPS355030821234567800019500001000000000000001   # pelo Id da DPS
nfse-nacional danfse 35503082123456780001950000000000000000000000000001 --destino notas/
nfse-nacional cancelar 35503082123456780001950000000000000000000000000001 --motivo "Erro na descrição do serviço" --codigo 1
nfse-nacional evento 35503082123456780001950000000000000000000000000001   # confere o cancelamento
```

A chave de acesso tem 50 posições e pode ter **letras** (o código aleatório e, com o CNPJ alfanumérico, o
documento); a CLI aceita maiúsculas ou minúsculas.

Para produção, acrescente `--producao`. A CLI pede confirmação (`s/N`); `--sim` dispensa a pergunta em
scripts.

### Comandos

| Comando | O que faz |
| --- | --- |
| `validar NOTA.json` | Monta a DPS, valida no XSD e assina com o certificado. **Não envia nada.** |
| `emitir --dados NOTA.json` | Monta, valida, assina e envia a DPS; grava a DPS assinada e a NFS-e devolvida |
| `consultar CHAVE` | Baixa o XML da NFS-e pela chave de acesso (50 posições) ou pelo Id da DPS (com ou sem o prefixo `DPS`) |
| `danfse CHAVE` | Baixa o PDF do DANFSe pelo ADN (veja [Limitações](#limitações)) |
| `cancelar CHAVE --motivo TEXTO` | Registra o evento de cancelamento (101101) |
| `evento CHAVE` | Baixa o XML de um evento registrado (padrão: cancelamento 101101, nº 1; `--tipo`, `--seq`) |

### Opções

| Opção | Comandos | Descrição |
| --- | --- | --- |
| `-c`, `--config` | todos | Arquivo TOML da empresa (padrão: `empresa.toml`) |
| `-d`, `--dados` | `emitir` | JSON com os dados da nota |
| `--pfx` | todos | Certificado A1; sobrepõe `[certificado].caminho` do TOML |
| `--producao` | todos | Usa o ambiente de **produção** (padrão: produção restrita). No `validar`, só grava `tpAmb=1` |
| `-y`, `--sim` | `emitir`, `cancelar` | Não pede confirmação para produção |
| `-o`, `--saida` | `validar`, `emitir`, `consultar`, `cancelar`, `evento` | Pasta onde gravar os XML (padrão: `notas`; no `validar`, só grava se informado) |
| `--sem-assinatura` | `validar` | Só monta e valida no XSD, sem certificado |
| `-o`, `--destino` | `danfse` | Arquivo `.pdf` ou pasta de destino |
| `-m`, `--motivo` | `cancelar` | Justificativa, de 15 a 255 caracteres |
| `--codigo` | `cancelar` | `1` erro na emissão (padrão), `2` serviço não prestado, `9` outros |
| `--tipo`, `--seq` | `evento` | Código do evento (padrão `101101`) e número sequencial (padrão `1`) |
| `--versao` | — | Mostra a versão |

### Códigos de saída

| Código | Significado |
| --- | --- |
| `0` | Sucesso |
| `1` | Dados, configuração ou XML inválidos (nada foi enviado) |
| `2` | Uso incorreto da linha de comando |
| `3` | Problema com o certificado (arquivo, senha) ou com a assinatura |
| `4` | A API rejeitou o pedido ou respondeu com erro HTTP |
| `5` | Falha de comunicação (rede, TLS, tempo esgotado) |
| `6` | Operação em produção não confirmada |

Rejeições aparecem com o código oficial:

```text
erro: a API respondeu HTTP 400:
  - E0014: Conjunto de Série, Número, Código do Município Emissor e CNPJ/CPF informado nesta DPS já existe em uma NFS-e gerada a partir de uma DPS enviada anteriormente.
```

### O `nota.json`

| Campo | Elemento na DPS | Observação |
| --- | --- | --- |
| `numero` | `nDPS` | Sequencial por série, a partir de 1 |
| `serie` | `serie` | Opcional; padrão: `[emissao].serie` do TOML (1 a 49999) |
| `competencia` | `dCompet` | `AAAA-MM-DD`; padrão: data da emissão |
| `tomador.cnpj` / `cpf` / `nif` | `toma` | PJ, PF ou exterior (com `nif` ou `motivo_sem_nif` e endereço com `codigo_pais`) |
| `servico.codigo_tributacao_nacional` | `cTribNac` | 6 dígitos da lista nacional (item, subitem e desdobro da LC 116) |
| `servico.descricao` | `xDescServ` | Até 2000 caracteres |
| `valores.valor_servico` | `vServ` | Use texto (`"1500.00"`) para não perder centavos |
| `valores.issqn.tributacao` | `tribISSQN` | 1 tributável, 2 imunidade, 3 exportação, 4 não incidência |
| `valores.issqn.retencao` | `tpRetISSQN` | 1 não retido, 2 retido pelo tomador, 3 retido pelo intermediário |
| `valores.deducao_percentual` / `deducao_valor` | `vAjusteBC` | Ajuste da base de cálculo do ISSQN (no v1.01 era `vDedRed`). Validado só no XSD, não na produção restrita |
| `valores.total_tributos` | `totTrib` | `percentual_simples` (Simples), valores ou percentuais (normal); MEI pode omitir |

## Uso como biblioteca

```python
from decimal import Decimal
from nfse_nacional import (
    ClienteNFSe, DadosNota, ErroAPI, ISSQN, Prestador, Servico, Tomador, TotalTributos, Valores,
    montar_dps, validar_xsd,
)

prestador = Prestador(cnpj="12345678000195", codigo_municipio="3550308", regime="simples_nacional",
                      regime_apuracao_sn=1)
nota = DadosNota(
    numero=1,
    tomador=Tomador(cnpj="98765432000198", nome="Cliente Exemplo S.A."),
    servico=Servico(codigo_tributacao_nacional="010701", descricao="Suporte técnico",
                    municipio_prestacao="3550308"),
    valores=Valores(valor_servico=Decimal("1500.00"), issqn=ISSQN(),
                    total_tributos=TotalTributos(percentual_simples=Decimal("6.00"))),
)

xml = montar_dps(prestador, nota, serie="1")   # produção restrita por padrão
validar_xsd(xml)                               # levanta ErroValidacaoXSD com a lista de erros

with ClienteNFSe("producao_restrita", pfx="certificado.pfx", senha=senha) as cliente:
    try:
        resultado = cliente.emitir(xml)        # assina, valida, compacta e envia
    except ErroAPI as erro:
        for msg in erro.mensagens:
            print(msg.codigo, msg.descricao)
        raise
    print(resultado.chave, resultado.id_dps)   # id_dps vem do XML enviado ("DPS..." com 45 posições)
    cliente.consultar(resultado.chave)
    cliente.consultar_dps(resultado.id_dps)    # devolve a chave; aceita com ou sem o prefixo "DPS"
    cliente.baixar_danfse(resultado.chave, "notas/")   # 404 na produção restrita (veja Limitações)
    cliente.cancelar(resultado.chave, "Erro na descrição do serviço", 1)
    cliente.consultar_evento(resultado.chave)  # XML do evento de cancelamento registrado
```

Também ficam expostos `assinar(xml, pfx_path, senha)`, `verificar_assinatura(xml)`, `carregar_pfx`,
`compactar_b64` / `descompactar_b64`, `montar_pedido_cancelamento`, `gerar_id_dps` e `carregar_configuracao`.
Todos os erros herdam de `ErroNFSe`.

## Ambientes

| Ambiente | `tpAmb` | Sefin Nacional | ADN (DANFSe) | Como usar |
| --- | --- | --- | --- | --- |
| Produção restrita | `2` | `https://sefin.producaorestrita.nfse.gov.br/SefinNacional` | `https://adn.producaorestrita.nfse.gov.br` | padrão |
| Produção | `1` | `https://sefin.nfse.gov.br/SefinNacional` | `https://adn.nfse.gov.br` | `--producao` + confirmação |

Fonte: [APIs - Produção Restrita e Produção](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/apis-prod-restrita-e-producao).
A biblioteca recusa enviar uma DPS montada para um ambiente a um cliente configurado para o outro.

### O que é configurável, e por quê

A documentação pública não fixa tudo. Onde ela é ambígua, o valor fica no `empresa.toml` em vez de ser
inventado:

| Item | Padrão | Por que é configurável |
| --- | --- | --- |
| URLs base (`[api] sefin_*`, `adn_*`) | tabela acima | A página de documentação da produção restrita aparece como `/API/SefinNacional/...` e a de produção como `/SefinNacional/...`; o padrão (sem `/API`) foi o que respondeu na produção restrita |
| Nomes dos campos JSON (`[api.campos]`) | `dpsXmlGZipB64`, `chaveAcesso`, `nfseXmlGZipB64`, `pedidoRegistroEventoXmlGZipB64`, `eventoXmlGZipB64`, `erros`/`erro`, `alertas` | Conferidos no Swagger oficial e nas respostas reais da produção restrita; continuam configuráveis caso a API mude. A leitura da resposta ignora maiúsculas/minúsculas e entende tanto a lista `erros` (emissão) quanto o objeto `erro` (consultas e eventos) |
| Caminho do DANFSe (`[api] caminho_danfse`) | `/danfse/{chave}` | API do DANFSe suspensa pela NT 008; pode voltar em outro caminho |
| Algoritmo da assinatura (`[emissao] algoritmo_assinatura`) | `sha1` | O leiaute pede RSA-SHA1 (aceito na produção restrita); `sha256` fica disponível caso a Sefin passe a exigir |
| `verAplic`, série e fuso (`[emissao]`) | `nfse-nacional/0.2.0`, `1`, `-03:00` | Dependem da empresa (`verAplic` tem no máximo 20 caracteres) |

Detalhes observados na produção restrita e já tratados: a consulta `GET /dps/{id}` recebe só as 42 posições do
Id (com o prefixo `DPS` a Sefin responde `E2400`), e o campo `idDps` da resposta da emissão traz, na prática, o
Id da NFS-e (`NFS` + chave). A biblioteca usa o Id lido da DPS enviada (`resultado.id_dps`) e guarda o valor da
API em `resultado.id_nfse`.

## Segurança do certificado

- A senha nunca vai para o TOML, para os logs ou para as mensagens de erro: vem de `NFSE_CERT_SENHA` ou de
  `getpass`.
- O `.pfx` é lido em memória. O `ssl` do Python só carrega a chave cliente a partir de arquivo; por isso a chave
  é gravada em um PEM temporário **cifrado com uma senha aleatória de uso único**, carregado e **apagado no
  `finally`**, mesmo em caso de erro.
- O `.gitignore` já ignora `*.pfx`, `*.p12`, `*.pem`, `*.key` e `.env`. Nunca versione o certificado.
- O log registra só método, URL e status HTTP.

## Limitações

- **Produção restrita testada; produção não.** Em 13/12/2026 o fluxo completo rodou na produção restrita com um
  certificado A1 real e a própria CLI: emissão (HTTP 201), consulta pela chave e pelo Id da DPS (HTTP 200),
  cancelamento (HTTP 201) e consulta do evento de cancelamento (HTTP 200). A produção (com validade jurídica)
  não foi exercitada; use-a com cuidado e confira as primeiras notas. O cenário testado foi Simples Nacional,
  sem tomador, ISSQN não retido; os demais cenários foram validados só contra o XSD oficial.
- **Leiaute v1.02 apenas.** A Sefin recusa DPS v1.01 (`E1235`). Os grupos opcionais da Reforma Tributária
  (IBS/CBS) existem no XSD v1.02, mas a biblioteca ainda não os preenche.
- **DANFSe:** a [NT 008](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/rtc/nt-008-se-cgnfse-danfse-v1-03.pdf)
  suspendeu a geração do DANFSe pela API do ADN, e na **produção restrita** `GET /danfse/{chave}` responde
  **404**. O comando tenta e, se não houver PDF, explica o motivo e mostra o link da Consulta Pública do mesmo
  ambiente ([produção](https://www.nfse.gov.br/ConsultaPublica/) ou
  [produção restrita](https://www.producaorestrita.nfse.gov.br/ConsultaPublica/)), onde o PDF pode ser gerado.
- Não implementa: substituição de NFS-e, outros eventos (manifestação, análise fiscal), intermediário, obra,
  evento, comércio exterior, benefício municipal, dedução por documentos, emissão por decisão judicial,
  emissão pelo tomador ou intermediário (`tpEmit` 2/3), nem consulta/distribuição pelo ADN (NSU).
- Certificado A3 não é suportado.
- A numeração (`nDPS`) é responsabilidade de quem chama: a biblioteca não guarda estado.

### Roteiro

- Grupos IBS e CBS do leiaute v1.02 (Reforma Tributária).
- Substituição de NFS-e e demais eventos.
- Distribuição por NSU no ADN.
- DANFSe local (gerar o PDF a partir do XML da NFS-e).

## Aviso

Este projeto **não substitui orientação contábil**. Códigos de tributação, alíquotas, retenções e regime são
responsabilidade do emissor; confirme-os com o seu contador e com a legislação do seu município. O uso é por sua
conta e risco (veja a [licença](LICENSE)).

## Documentação oficial usada

- [Documentação técnica atual](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual):
  [esquemas XSD v1.02](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/esquemas-xsd-v1.02-20261208.zip),
  [Anexo II (eventos)](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/anexo-ii-sefin-adn-pedregevt-evt-snnfse-v1.02-20261208.xlsx).
- [Manual do contribuinte: APIs do emissor público](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/manual-contribuintes-emissor-publico-api-snnfse-v1.0-20250317.pdf)
  e [APIs do ADN](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/manual-contribuintes-api-adn-snnfse-v1-1-20261103.pdf).
- [Manual Integrado do Sistema Nacional NFS-e](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/manualintegradosnnfse_v1-00-02-producao.pdf).
- [NT 008 (DANFSe)](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/rtc/nt-008-se-cgnfse-danfse-v1-03.pdf).

Os XSD incluídos no pacote são cópias sem alteração; veja
[`src/nfse_nacional/schemas/LEIA-ME.md`](src/nfse_nacional/schemas/LEIA-ME.md).

## Desenvolvimento

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux/macOS: source .venv/bin/activate
pip install -e . pytest
pytest
```

Para rodar a suíte completa (com `respx` para simular a API e o verificador `xmlsec`):

```bash
pip install -e ".[dev,xmlsec]"
pytest
```

Os testes não acessam a rede. Eles geram um certificado descartável na hora e cobrem:

- campos, Id e preenchimento da DPS;
- validação no XSD oficial (Simples Nacional, regime normal, MEI, ISS retido, tomador PF, PJ e do exterior,
  exportação, imunidade) e conferência do SHA-256 dos XSD incluídos;
- assinatura conferida por três verificadores independentes (`signxml`, `xmlsec` e um recálculo manual de
  digest e assinatura com `cryptography`), além da detecção de adulteração;
- a API simulada com os formatos vistos na produção restrita (emissão, rejeição com lista `erros` ou objeto
  `erro`, consulta pela chave alfanumérica e pelo Id da DPS, DANFSe 404, cancelamento, consulta de evento,
  falha de rede);
- GZip + Base64 e a CLI.

## Autor

**Kevym Luccas** — Fantom Tecnologias
<https://fantomstore.com.br/kevymluccas>

## Licença

[MIT](LICENSE)
