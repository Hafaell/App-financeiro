-- =====================================================================
-- Código da transação no Pluggy em cada compra, receita e despesa.
-- A checagem diária cruza as transações do Pluggy com o app por esse código e mostra só o que
-- ainda não foi lançado. Uma compra parcelada ou dividida entre pessoas repete o código em mais
-- de uma linha, por isso a coluna não é única.
-- Rode no SQL Editor do Supabase, uma vez, ANTES de usar a versão com "pluggy_id".
-- Enquanto não rodar, o app funciona normalmente; só não dá para gravar o código.
-- Itens antigos ficam sem código.
-- É seguro rodar de novo: não altera nada se a coluna já existir.
-- =====================================================================

ALTER TABLE public.compras  ADD COLUMN IF NOT EXISTS pluggy_id TEXT;
ALTER TABLE public.receitas ADD COLUMN IF NOT EXISTS pluggy_id TEXT;
ALTER TABLE public.despesas ADD COLUMN IF NOT EXISTS pluggy_id TEXT;
