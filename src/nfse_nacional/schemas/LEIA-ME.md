# Esquemas XSD oficiais

Os arquivos `.xsd` da pasta `1.01` são cópias **sem nenhuma alteração** do pacote
oficial publicado pelo Sistema Nacional NFS-e em
<https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual>:

- Pacote: [esquemas-xsd-v1.01-20260209.zip](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/esquemas-xsd-v1.01-20260209.zip)
- SHA-256 do .zip baixado: `e7935cbd9470527c6cc32984c1b2263e614183bf0139ce2733eaaed2de9a8072`
- Arquivos usados: `DPS_v1.01.xsd` e `pedRegEvento_v1.01.xsd` (e os que eles incluem).

Conteúdo do portal gov.br, publicado sob a licença
[Creative Commons Atribuição-SemDerivações 3.0](https://creativecommons.org/licenses/by-nd/3.0/deed.pt_BR).
Créditos: Receita Federal do Brasil / Comitê Gestor da NFS-e.
`xmldsig-core-schema.xsd` é o esquema do W3C (XML Signature) que acompanha o pacote oficial.

A versão 1.02 do leiaute (Reforma Tributária, grupos IBS/CBS, `finNFSe`, `indDest`)
ainda não é suportada por esta biblioteca; veja o README.

Para atualizar, baixe o novo pacote, crie uma pasta com o número da versão e copie os
arquivos sem editar. Qualquer ajuste de compatibilidade com o libxml2 é feito só em
memória, na hora de carregar o esquema (veja `nfse_nacional/xsd.py`).
