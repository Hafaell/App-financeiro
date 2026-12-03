"""Planejamento: assinaturas (itens recorrentes) e parcelas que ainda vão cair nos próximos meses."""
from controle_financeiro.nucleo.utilidades import nome_mes, proximo_mes
from controle_financeiro.nucleo.virada import descricao_seguinte


class Planejamento:
    def __init__(self, banco, meses, cartoes, dizimo=None):
        self.banco = banco
        self.meses = meses
        self.cartoes = cartoes
        self.dizimo = dizimo

    def assinaturas(self, mes=None) -> dict:
        """Itens recorrentes do mês (compras suas e despesas), com o total mensal e anual."""
        m = self.meses.interpretar(mes)
        itens = []
        for c in self.banco.consultar(
                "SELECT item, cartao, valor_parcela FROM compras "
                "WHERE mes = ? AND recorrente = 1 AND emprestimo = 0 ORDER BY item", (m,)):
            itens.append({"item": c["item"], "origem": f"Cartão {c['cartao']}",
                          "valor_mes": round(c["valor_parcela"], 2)})
        for d in self.banco.consultar(
                "SELECT descricao, valor FROM despesas WHERE mes = ? AND recorrente = 1 "
                "ORDER BY descricao", (m,)):
            itens.append({"item": d["descricao"], "origem": "Despesa",
                          "valor_mes": round(d["valor"], 2)})
        total = round(sum(i["valor_mes"] for i in itens), 2)
        return {"itens": itens, "total_mes": total, "total_ano": round(total * 12, 2)}

    def parcelas_futuras(self, mes=None, quantos=6) -> list:
        """Tudo o que vai cair em cada um dos próximos meses, sem empréstimos.
        - por cartão: parcelas que ainda faltam (x/y) e compras suas recorrentes (assinaturas no cartão);
        - despesas: despesas recorrentes e parceladas no nome, como "Celular (6/12)", até a última parcela;
        - dizimo: o dízimo previsto sobre as receitas que a virada copia.
        Parte do mês escolhido: cada mês seguinte soma uma parcela."""
        m = self.meses.interpretar(mes)
        nomes_cartoes = [c["nome"] for c in self.cartoes.listar()]
        compras = self.banco.consultar(
            "SELECT cartao, parcelas, valor_parcela, recorrente FROM compras "
            "WHERE mes = ? AND emprestimo = 0", (m,))
        # as que continuam no mês seguinte; a cada volta do laço passam pela regra da virada
        despesas_vivas = [dict(d) for d in self.banco.consultar(
            "SELECT descricao, valor, recorrente FROM despesas WHERE mes = ?", (m,))]
        receitas = self.banco.consultar(
            "SELECT COALESCE(SUM(valor), 0) AS total FROM receitas WHERE mes = ?", (m,))[0]["total"]
        saida = []
        atual = m
        for k in range(1, quantos + 1):
            atual = proximo_mes(atual)
            seguintes = ((d, descricao_seguinte(d)) for d in despesas_vivas)
            despesas_vivas = [{**d, "descricao": nova} for d, nova in seguintes if nova is not None]
            despesas = round(sum(d["valor"] for d in despesas_vivas), 2)
            por_cartao = {n: 0.0 for n in nomes_cartoes}
            for c in compras:
                if c["recorrente"]:
                    por_cartao[c["cartao"]] = por_cartao.get(c["cartao"], 0) + c["valor_parcela"]
                    continue
                x, y = (int(p) for p in c["parcelas"].split("/"))
                if x + k <= y:
                    por_cartao[c["cartao"]] = por_cartao.get(c["cartao"], 0) + c["valor_parcela"]
            por_cartao = {n: round(v, 2) for n, v in por_cartao.items()}
            dizimo = round(self.dizimo.prever(atual, receitas), 2) if self.dizimo else 0.0
            saida.append({"mes": atual, "nome": nome_mes(atual), "por_cartao": por_cartao,
                          "despesas": despesas, "dizimo": dizimo,
                          "total": round(sum(por_cartao.values()) + despesas + dizimo, 2)})
        return saida
