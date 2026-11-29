"""Capital de giro: reserva separada da conta bancária, para cobrir as contas num mês em que se recebe menos.

O saldo fica na tabela `meta` (chave `capital_giro`, em centavos), então não precisa de script novo no
Supabase. Guardar ou tirar dinheiro do saldo NÃO mexe em receitas nem em despesas. Só a retirada gera
uma receita (chamada "Capital de giro") no mês pedido, porque aí o dinheiro volta para a conta.
"""
from controle_financeiro.nucleo.utilidades import dinheiro

NOME_RECEITA = "Capital de giro"
_CHAVE = "capital_giro"


class CapitalGiro:
    def __init__(self, banco):
        self.banco = banco

    def saldo(self) -> float:
        linhas = self.banco.consultar("SELECT valor FROM meta WHERE chave = ?", (_CHAVE,))
        return round(int(linhas[0]["valor"]) / 100, 2) if linhas else 0.0

    def _gravar(self, valor):
        centavos = round(valor * 100)
        _, n = self.banco.gravar("UPDATE meta SET valor = ? WHERE chave = ?", (centavos, _CHAVE))
        if n == 0:
            self.banco.gravar("INSERT INTO meta (chave, valor) VALUES (?, ?)", (_CHAVE, centavos))

    @staticmethod
    def _quanto(valor) -> float:
        quanto = dinheiro(valor)
        if quanto <= 0:
            raise ValueError("Informe um valor maior que zero.")
        return quanto

    def guardar(self, valor) -> float:
        """Soma `valor` ao capital de giro (não vira receita nem despesa)."""
        novo = round(self.saldo() + self._quanto(valor), 2)
        self._gravar(novo)
        return novo

    def conferir_retirada(self, valor) -> float:
        """Valida a retirada antes de qualquer lançamento e devolve o valor."""
        quanto = self._quanto(valor)
        saldo = self.saldo()
        if quanto > saldo + 0.001:
            raise ValueError(f"O capital de giro só tem {saldo:.2f}".replace(".", ",")
                             + ": não dá para retirar mais que isso.")
        return quanto

    def baixar(self, valor) -> float:
        """Tira `valor` do saldo (a receita correspondente é lançada pela fachada)."""
        novo = round(self.saldo() - self.conferir_retirada(valor), 2)
        self._gravar(max(novo, 0.0))
        return max(novo, 0.0)
