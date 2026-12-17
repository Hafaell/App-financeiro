-- =====================================================================
-- Capital de giro: lançamentos à parte das receitas, que somam ao saldo do mês.
-- (O dízimo continua calculado só sobre as receitas.)
-- Rode no SQL Editor do Supabase, uma vez. Depois, feche e abra o app de novo.
-- Enquanto não rodar, o app funciona normalmente, só sem o container Capital de giro.
-- É seguro rodar de novo: não altera nada se a tabela já existir.
-- =====================================================================

CREATE TABLE IF NOT EXISTS public.capital_giro (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL DEFAULT auth.uid() REFERENCES auth.users(id) ON DELETE CASCADE,
    mes TEXT NOT NULL,
    descricao TEXT NOT NULL,
    valor DOUBLE PRECISION NOT NULL,
    data_lancamento TEXT
);
CREATE INDEX IF NOT EXISTS capital_giro_user_mes ON public.capital_giro (user_id, mes);

-- Cada alteração soma 1 na versão do usuário (o app atualiza a tela sozinho)
CREATE OR REPLACE TRIGGER somar_versao AFTER INSERT OR UPDATE OR DELETE ON public.capital_giro
    FOR EACH ROW EXECUTE FUNCTION public.somar_versao();

-- Cada usuário só enxerga e altera as próprias linhas
ALTER TABLE public.capital_giro ENABLE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public'
                   AND tablename = 'capital_giro' AND policyname = 'dono_das_linhas') THEN
        CREATE POLICY dono_das_linhas ON public.capital_giro FOR ALL TO authenticated
            USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());
    END IF;
END;
$$;
REVOKE ALL ON public.capital_giro FROM anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.capital_giro TO authenticated;
GRANT USAGE, SELECT ON SEQUENCE public.capital_giro_id_seq TO authenticated;
