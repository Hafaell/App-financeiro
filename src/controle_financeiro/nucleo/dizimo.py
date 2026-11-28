"""Como o dízimo do mês é calculado (automático ou manual) e a despesa "Dízimo" que ele gera.

A escolha fica na tabela `meta` (chave + número inteiro), que já existe no Supabase, então não precisa
de script novo. Os valores em dinheiro e o percentual são guardados em centavos / centésimos de
percentual para caber em número inteiro.

- automático: 10% de todas as receitas do mês;
- manual sobre a receita: um percentual escolhido (padrão 10%) sobre todas as receitas;
- manual com valor: um valor em reais escolhido para aquele mês.

Em qualquer modo o dízimo vira uma despesa de verdade chamada "Dízimo" (para entrar nos totais), que
`sincronizar` cria e mantém sozinha. Ela não é recorrente: a virada de mês não a copia, quem cria a
do mês novo é a própria sincronização. Uma despesa lançada à mão como "DIZ." ou "Dízimo" no mês é
aproveitada (renomeada e com o valor ajustado) em vez de contar o dízimo duas vezes.
"""
import re
from datetime import date

from controle_financeiro.nucleo.utilidades import dinheiro

MODOS = ("automatico", "manual")
BASES = ("receita", "valor")
PERCENTUAL_PADRAO = 10.0
NOME_DESPESA = "Dízimo"
# "DIZ", "DIZ.", "Diz" ou "Dízimo" no começo da descrição (mas não "Dizer", "Dizeres" etc.)
_PARECE_DIZIMO = re.compile(r"^\s*d[ií]z(imo)?\b", re.IGNORECASE)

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
        config = {
            "modo": "automatico" if codigo == 0 else "manual",
            "base": "valor" if codigo == 2 else "receita",
            "percentual": PERCENTUAL_PADRAO if percentual is None else percentual / 100,
            "valor": (valor or 0) / 100,
            "mes": m,
        }
        config["receitas"] = self._receitas(m)
        config["devido"] = self._devido(config)
        return config

    def _receitas(self, mes) -> float:
        linhas = self.banco.consultar("SELECT valor FROM receitas WHERE mes = ?", (mes,))
        return round(sum(r["valor"] for r in linhas), 2)

    @staticmethod
    def _devido(config) -> float:
        if config["modo"] == "manual" and config["base"] == "valor":
            return round(config["valor"], 2)
        percentual = PERCENTUAL_PADRAO if config["modo"] == "automatico" else config["percentual"]
        return round(config["receitas"] * percentual / 100, 2)

    def prever(self, mes, receitas) -> float:
        """Dízimo que o `mes` teria com `receitas` (usado na previsão da virada: nada é gravado)."""
        config = self.obter(mes)
        config["receitas"] = receitas
        return self._devido(config)

    def sincronizar(self, mes=None):
        """Deixa em Despesas uma linha "Dízimo" com o valor certo do mês (cria, ajusta ou tira).
        Só mexe em meses abertos. Só grava quando algo mudou."""
        m = self.meses.interpretar(mes)
        if m not in self.meses.sessoes():
            return None
        devido = self.obter(m)["devido"]
        linhas = [d for d in self.banco.consultar("SELECT * FROM despesas WHERE mes = ? ORDER BY id", (m,))
                  if _PARECE_DIZIMO.match(d["descricao"] or "")]
        geradas = [d for d in linhas if (d["descricao"] or "").strip() == NOME_DESPESA]
        if devido <= 0:
            for d in geradas:  # sem valor, a despesa gerada sai (as lançadas à mão ficam)
                self.banco.gravar("DELETE FROM despesas WHERE id = ?", (d["id"],))
            return None
        if not linhas:
            self.banco.gravar(
                "INSERT INTO despesas (mes, descricao, valor, recorrente, categoria_id, data_lancamento) "
                "VALUES (?,?,?,?,?,?)", (m, NOME_DESPESA, devido, 0, None, date.today().isoformat()))
            return devido
        principal = linhas[0]
        if ((principal["descricao"] or "").strip() != NOME_DESPESA or principal["valor"] != devido
                or principal.get("recorrente")):
            self.banco.gravar("UPDATE despesas SET descricao = ?, valor = ?, recorrente = 0 WHERE id = ?",
                              (NOME_DESPESA, devido, principal["id"]))
        for d in geradas:  # cópias geradas por duas telas abrindo ao mesmo tempo
            if d["id"] != principal["id"]:
                self.banco.gravar("DELETE FROM despesas WHERE id = ?", (d["id"],))
        return devido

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
