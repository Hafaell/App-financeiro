-- =====================================================================
-- Quem guardou (ou de quem é a retirada) em cada movimento das caixinhas.
-- Rode no SQL Editor do Supabase, uma vez, depois do script 07.
-- Enquanto não rodar, o app funciona normalmente, só não grava o nome da pessoa.
-- É seguro rodar de novo: não altera nada se a coluna já existir.
-- =====================================================================

ALTER TABLE public.movimentos_caixinha ADD COLUMN IF NOT EXISTS pessoa TEXT;
