-- =====================================================================
-- Data em que cada compra foi feita (compras de cartão e despesas de débito ou Pix).
-- É diferente de data_lancamento, que é o dia em que o item entrou no app.
-- Rode no SQL Editor do Supabase, uma vez, ANTES de usar a versão com "Data da compra".
-- Enquanto não rodar, o app funciona normalmente; só não dá para gravar a data da compra.
-- Itens antigos ficam sem data (o site mostra só o "Lançado em").
-- É seguro rodar de novo: não altera nada se a coluna já existir.
-- =====================================================================

ALTER TABLE public.compras  ADD COLUMN IF NOT EXISTS data_compra TEXT;
ALTER TABLE public.despesas ADD COLUMN IF NOT EXISTS data_compra TEXT;
