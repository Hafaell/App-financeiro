"""Como o dízimo do mês é calculado: automático ou manual.

A escolha fica na tabela `meta` (chave + número inteiro), que já existe no Supabase, então não precisa
de script novo. Os valores em dinheiro e o percentual são guardados em centavos / centésimos de
percentual para caber em número inteiro.

- automático: 10% de todas as receitas do mês;
- manual sobre a receita: um percentual escolhido (padrão 10%) sobre todas as receitas;
- manual com valor: um valor em reais escolhido para aquele mês.
"""
from controle_financeiro.nucleo.utilidades import dinheiro

MODOS = ("automatico", "manual")
BASES = ("receita", "valor")
PERCENTUAL_PADRAO = 10.0

_MODO = "dizimo_modo"            # 0 = automático, 1 = manual sobre a receita, 2 = manual com valor
_PERCENTUAL = "dizimo_percentual"  # centésimos de percentual (10% = 1000)
_VALOR = "dizimo_valor_"         # + mês (AAAA-MM); centavos


class Dizimo:
    def __init__(self, banco, meses):
        self.banco = banco
        self.meses = meses

    def _ler(self, chave):
        linhas = self.banco.consultar("SELECT valor FROM meta WHERE chave = ?", (chave,))
        return int(linhas[0]["valor"]) if linhas else None

    def _gravar(self, chave, valor):
        _, n = self.banco.gravar("UPDATE meta SET valor = ? WHERE chave = ?", (int(valor), chave))
        if n == 0:
            self.banco.gravar("INSERT INTO meta (chave, valor) VALUES (?, ?)", (chave, int(valor)))

    def obter(self, mes=None) -> dict:
        m = self.meses.interpretar(mes)
        codigo = self._ler(_MODO) or 0
        percentual = self._ler(_PERCENTUAL)
        valor = self._ler(_VALOR + m)
        return {
            "modo": "automatico" if codigo == 0 else "manual",
            "base": "valor" if codigo == 2 else "receita",
            "percentual": PERCENTUAL_PADRAO if percentual is None else percentual / 100,
            "valor": (valor or 0) / 100,
            "mes": m,
        }

    def definir(self, modo, base="receita", percentual=None, valor=None, mes=None) -> dict:
        if modo not in MODOS:
            raise ValueError("Escolha o modo automático ou manual.")
        if base not in BASES:
            raise ValueError("Escolha a base: receita ou valor.")
        m = self.meses.interpretar(mes)
        if modo == "automatico":
            self._gravar(_MODO, 0)
            return self.obter(m)
        if base == "receita":
            p = PERCENTUAL_PADRAO if percentual in (None, "") else dinheiro(percentual)
            if not 0 <= p <= 100:
                raise ValueError("O percentual precisa estar entre 0 e 100.")
            self._gravar(_PERCENTUAL, round(p * 100))
        else:
            v = dinheiro(valor if valor not in (None, "") else 0)
            if v < 0:
                raise ValueError("O valor não pode ser negativo.")
            self._gravar(_VALOR + m, round(v * 100))
        self._gravar(_MODO, 1 if base == "receita" else 2)
        return self.obter(m)
