"""Capital de giro: reserva separada da conta bancária, para cobrir as contas num mês em que se recebe menos.

Nada daqui vira linha em Receitas ou Despesas. O saldo da reserva e cada movimento ficam na tabela
`meta` (chave + número inteiro), então não precisa de script novo no Supabase:
- `capital_giro`: saldo da reserva, em centavos;
- `capital_giro_meta`: o capital de giro fixo que se quer ter guardado, em centavos;
- `cgmov:AAAA-MM:AAAAMMDDHHMMSSffffff`: um movimento, em centavos, do ponto de vista da CONTA.
  Positivo = retirou da reserva (o dinheiro entrou na conta, e ainda precisa ser reposto).
  Negativo = guardou na reserva (saiu da conta);
- `cgpago:AAAA-MM:AAAAMMDDHHMMSSffffff`: uma retirada que já foi reposta. Continua valendo no saldo do
  mês em que foi feita, mas some da lista (a reposição entra como um guardado normal no mês de hoje).

O saldo do mês (Resumo) soma os movimentos do mês: retirar aumenta, guardar de volta diminui.
"""
from datetime import datetime

from controle_financeiro.nucleo.utilidades import dinheiro

_CHAVE = "capital_giro"
_PREFIXO = "cgmov:"
_PAGO = "cgpago:"
_META = "capital_giro_meta"


class CapitalGiro:
    def __init__(self, banco, meses):
        self.banco = banco
        self.meses = meses

    def saldo(self) -> float:
        linhas = self.banco.consultar("SELECT valor FROM meta WHERE chave = ?", (_CHAVE,))
        return round(int(linhas[0]["valor"]) / 100, 2) if linhas else 0.0

    def _gravar_saldo(self, valor):
        self._gravar(_CHAVE, valor)

    def _gravar(self, chave, valor):
        centavos = round(valor * 100)
        _, n = self.banco.gravar("UPDATE meta SET valor = ? WHERE chave = ?", (centavos, chave))
        if n == 0:
            self.banco.gravar("INSERT INTO meta (chave, valor) VALUES (?, ?)", (chave, centavos))

    def meta(self) -> float:
        linhas = self.banco.consultar("SELECT valor FROM meta WHERE chave = ?", (_META,))
        return round(int(linhas[0]["valor"]) / 100, 2) if linhas else 0.0

    def definir_meta(self, valor) -> float:
        """Capital de giro fixo que se quer ter guardado (0 = sem meta)."""
        v = dinheiro(valor if valor not in (None, "") else 0)
        if v < 0:
            raise ValueError("A meta não pode ser negativa.")
        self._gravar(_META, v)
        return v

    def a_repor(self) -> float:
        """Soma das retiradas que ainda não foram repostas."""
        return round(sum(m["valor"] for m in self.movimentos() if m["tipo"] == "retirada"), 2)

    def _anotar(self, mes, efeito_na_conta):
        chave = f"{_PREFIXO}{mes}:{datetime.now():%Y%m%d%H%M%S%f}"
        self.banco.gravar("INSERT INTO meta (chave, valor) VALUES (?, ?)", (chave, round(efeito_na_conta * 100)))

    @staticmethod
    def _quanto(valor) -> float:
        quanto = dinheiro(valor)
        if quanto <= 0:
            raise ValueError("Informe um valor maior que zero.")
        return quanto

    def movimentos(self) -> list:
        """Do mais novo para o mais antigo. `valor` é sempre positivo; `tipo` diz o que foi."""
        saida = []
        for r in self.banco.consultar("SELECT chave, valor FROM meta WHERE chave LIKE ?", (_PREFIXO + "%",)):
            _, mes, carimbo = r["chave"].split(":", 2)
            efeito = int(r["valor"]) / 100
            saida.append({"id": f"{mes}:{carimbo}", "mes": mes, "data": f"{carimbo[:4]}-{carimbo[4:6]}-{carimbo[6:8]}", "carimbo": carimbo,
                          "tipo": "retirada" if efeito > 0 else "guardado", "valor": round(abs(efeito), 2)})
        saida.sort(key=lambda x: x["carimbo"], reverse=True)
        for x in saida:
            del x["carimbo"]
        return saida

    def efeito_no_mes(self, mes) -> float:
        """Quanto o capital de giro mexeu na conta no mês (retiradas menos o que foi guardado)."""
        linhas = self.banco.consultar("SELECT valor FROM meta WHERE chave LIKE ? OR chave LIKE ?",
                                      (f"{_PREFIXO}{mes}:%", f"{_PAGO}{mes}:%"))
        return round(sum(int(r["valor"]) for r in linhas) / 100, 2)

    def guardar(self, valor, mes=None) -> float:
        """Põe dinheiro da conta na reserva: o saldo da reserva sobe e o da conta desce."""
        quanto = self._quanto(valor)
        m = self.meses.interpretar(mes)
        self.meses.exigir(m)
        novo = round(self.saldo() + quanto, 2)
        self._gravar_saldo(novo)
        self._anotar(m, -quanto)
        return novo

    def retirar(self, valor, mes=None) -> float:
        """Tira da reserva para a conta: o saldo da reserva desce e o da conta sobe."""
        quanto = self._quanto(valor)
        m = self.meses.interpretar(mes)
        self.meses.exigir(m)
        saldo = self.saldo()
        if quanto > saldo + 0.001:
            raise ValueError(f"O capital de giro só tem {saldo:.2f}".replace(".", ",")
                             + ": não dá para retirar mais que isso.")
        novo = max(round(saldo - quanto, 2), 0.0)
        self._gravar_saldo(novo)
        self._anotar(m, quanto)
        return novo

    def pagar(self, id_, mes=None) -> float:
        """Repõe uma retirada: ela some da lista, o valor volta para a reserva e sai da conta (neste mês)."""
        m = self.meses.interpretar(mes)
        self.meses.exigir(m)
        origem = f"{_PREFIXO}{id_}"
        linhas = self.banco.consultar("SELECT valor FROM meta WHERE chave = ?", (origem,))
        if not linhas or int(linhas[0]["valor"]) <= 0:
            raise ValueError("Retirada não encontrada (talvez já tenha sido reposta).")
        quanto = int(linhas[0]["valor"]) / 100
        self.banco.gravar("UPDATE meta SET chave = ? WHERE chave = ?", (f"{_PAGO}{id_}", origem))
        novo = round(self.saldo() + quanto, 2)
        self._gravar_saldo(novo)
        self._anotar(m, -quanto)
        return novo

    def excluir(self, id_) -> float:
        """Apaga uma retirada lançada por engano: some da lista, o valor volta à reserva e o saldo da conta
        do mês em que ela foi feita deixa de contá-la, como se nunca tivesse existido."""
        mes = str(id_).split(":", 1)[0]
        self.meses.exigir(mes)
        origem = f"{_PREFIXO}{id_}"
        linhas = self.banco.consultar("SELECT valor FROM meta WHERE chave = ?", (origem,))
        if not linhas or int(linhas[0]["valor"]) <= 0:
            raise ValueError("Retirada não encontrada (talvez já tenha sido reposta ou excluída).")
        quanto = int(linhas[0]["valor"]) / 100
        self.banco.gravar("DELETE FROM meta WHERE chave = ?", (origem,))
        novo = round(self.saldo() + quanto, 2)
        self._gravar_saldo(novo)
        return novo
