# Atualizações de esquema

Os scripts desta pasta são alterações pontuais para bancos já existentes. Execute
cada script uma única vez no Db2, com o schema `ORCAMENTO` selecionado ou usando o
nome qualificado da tabela. Para um banco novo, a coluna deve estar presente no
DDL correspondente em `sql/create`.

`01_empenhos_numero_empenho_sie.sql` adiciona o número do empenho no SIE. A coluna
é opcional e não altera os valores já armazenados em `NUMERO_EMPENHO` (número do
empenho no SIAFI) ou `NUMERO_PEN`.
