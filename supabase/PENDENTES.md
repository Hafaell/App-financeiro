# Scripts pendentes no Supabase

Scripts de `migracoes/` que ainda precisam ser rodados à mão no **SQL Editor** do Supabase
(quando o agente `banco-de-dados` não conseguiu aplicar pelo Google Chrome).
Rode na ordem da lista e, depois de rodar, mova a linha para "Aplicados".

## Pendentes

| Data | Script | O que faz | Como conferir |
|---|---|---|---|
| 2026-12-16 | `12_capital_giro.sql` | Cria a tabela `capital_giro` (aba Capital de giro) | A tabela `capital_giro` aparece no Table Editor; a aba salva sem erro |

## Aplicados

| Data | Script | Observação |
|---|---|---|
| 2026-12-16 | `11_pluggy_id.sql` | Rodado no SQL Editor (projeto Financeiro); a coluna `pluggy_id` aparece em compras, receitas e despesas |
| 2026-12-13 | `10_data_compra.sql` | Rodado no SQL Editor (projeto Financeiro); a coluna `data_compra` aparece em compras e despesas |
| 2026-12-03 | `09_pessoa_nas_caixinhas.sql` | Rodado no SQL Editor: "Success. No rows returned" |
