# Scripts pendentes no Supabase

Scripts de `migracoes/` que ainda precisam ser rodados à mão no **SQL Editor** do Supabase
(quando o agente `banco-de-dados` não conseguiu aplicar pelo Google Chrome).
Rode na ordem da lista e, depois de rodar, mova a linha para "Aplicados".

## Pendentes

| Data | Script | O que faz | Como conferir |
|---|---|---|---|
| 2026-12-13 | `10_data_compra.sql` | Coluna `data_compra` em compras e despesas | `select data_compra from compras limit 1;` roda sem erro |

## Aplicados

| Data | Script | Observação |
|---|---|---|
| 2026-12-03 | `09_pessoa_nas_caixinhas.sql` | Rodado no SQL Editor: "Success. No rows returned" |
