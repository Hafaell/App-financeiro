"""Capital de giro: lançamentos à parte das receitas, só para isso.

Cada lançamento soma ao saldo do mês. Não é receita, então não entra no dízimo, e não é
copiado na virada. Tabela própria (`capital_giro`), script `12_capital_giro.sql`.
"""
from datetime import date

from controle_financeiro.nucleo.utilidades import dinheiro


class CapitalGiro:
    def __init__(self, banco, meses):
        self.banco = banco
        self.meses = meses

    def listar(self, mes=None):
        return self.banco.consultar("SELECT * FROM capital_giro WHERE mes = ? ORDER BY id",
                                    (self.meses.interpretar(mes),))

    def obter(self, id_):
        linhas = self.banco.consultar("SELECT * FROM capital_giro WHERE id = ?", (int(id_),))
        return linhas[0] if linhas else None

    def total(self, mes=None) -> float:
        m = self.meses.interpretar(mes)
        return round(self.banco.consultar(
            "SELECT COALESCE(SUM(valor), 0) AS total FROM capital_giro WHERE mes = ?", (m,))[0]["total"], 2)

    def adicionar(self, descricao, valor, mes=None) -> int:
        m = self.meses.interpretar(mes)
        self.meses.exigir(m)
        id_, _ = self.banco.gravar(
            "INSERT INTO capital_giro (mes, descricao, valor, data_lancamento) VALUES (?,?,?,?)",
            (m, self._descricao(descricao), self._valor(valor), date.today().isoformat()))
        return id_

    def editar(self, id_, **campos) -> dict:
        """Muda só os campos informados (descricao, valor). Mantém o id, o mês e a data de lançamento."""
        desconhecidos = set(campos) - {"descricao", "valor"}
        if desconhecidos:
            raise ValueError(f"Campo que não pode ser editado no capital de giro: {', '.join(sorted(desconhecidos))}.")
        atual = self.obter(id_)
        if not atual:
            raise ValueError("Lançamento não encontrado.")
        descricao = self._descricao(campos.get("descricao", atual["descricao"]))
        valor = self._valor(campos["valor"]) if "valor" in campos else atual["valor"]
        self.banco.gravar("UPDATE capital_giro SET descricao = ?, valor = ? WHERE id = ?",
                          (descricao, valor, int(id_)))
        return self.obter(id_)

    def apagar(self, id_) -> bool:
        _, n = self.banco.gravar("DELETE FROM capital_giro WHERE id = ?", (int(id_),))
        return n > 0

    def recolocar(self, linha: dict):
        """Desfazer: grava de novo uma linha apagada, com o mesmo id."""
        if linha.get("mes") not in self.meses.sessoes():
            raise ValueError("O mês desse lançamento não está mais aberto.")
        colunas = ["id", "mes", "descricao", "valor", "data_lancamento"]
        self.banco.gravar(f"INSERT INTO capital_giro ({', '.join(colunas)}) VALUES ({','.join('?' * len(colunas))})",
                          [linha.get(c) for c in colunas])

    @staticmethod
    def _valor(valor) -> float:
        v = dinheiro(valor)
        if v <= 0:
            raise ValueError("Informe um valor maior que zero.")
        return v

    @staticmethod
    def _descricao(descricao) -> str:
        desc = str(descricao or "").strip()
        if not desc:
            raise ValueError("Informe a descrição.")
        return desc
