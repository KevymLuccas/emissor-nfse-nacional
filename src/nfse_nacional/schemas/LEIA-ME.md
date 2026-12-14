# Esquemas XSD oficiais

Os arquivos `.xsd` da pasta `1.02` são cópias **sem nenhuma alteração** do pacote
oficial publicado pelo Sistema Nacional NFS-e em
<https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual>:

- Pacote: [esquemas-xsd-v1.02-20261208.zip](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/esquemas-xsd-v1.02-20261208.zip)
- SHA-256 do .zip baixado: `1674752917cda3f7d7ba318c4550e2dd9a1c5af93009680f24f42616db4529e3`
- Arquivos usados: `DPS_v1.02.xsd` e `pedRegEvento_v1.02.xsd` (e os que eles incluem).
- Os SHA-256 de cada `.xsd` estão em `tests/test_xsd.py` (o teste falha se um byte mudar).

Conteúdo do portal gov.br, publicado sob a licença
[Creative Commons Atribuição-SemDerivações 3.0](https://creativecommons.org/licenses/by-nd/3.0/deed.pt_BR).
Créditos: Receita Federal do Brasil / Comitê Gestor da NFS-e.
`xmldsig-core-schema.xsd` é o esquema do W3C (XML Signature) que acompanha o pacote oficial.

A Sefin Nacional recusa DPS no leiaute 1.01 (`E1235`), por isso só a 1.02 é distribuída.
Os grupos opcionais da Reforma Tributária (IBS/CBS) existem no XSD, mas a biblioteca
ainda não os preenche; veja o README.

Para atualizar, baixe o novo pacote, crie uma pasta com o número da versão e copie os
arquivos sem editar. Qualquer ajuste de compatibilidade com o libxml2 é feito só em
memória, na hora de carregar o esquema (veja `nfse_nacional/xsd.py`).
