"""Compras nos cartões. Pessoa preenchida = empréstimo daquela pessoa."""
import re
from datetime import date

from controle_financeiro.nucleo.utilidades import data_compra as ler_data, dinheiro, pluggy_id as ler_pluggy

_MANTER = object()  # em atualizar: data da compra ou código do Pluggy não informado, fica como está


class Compras:
    def __init__(self, banco, meses, cartoes):
        self.banco = banco
        self.meses = meses
        self.cartoes = cartoes

    def listar(self, cartao=None, mes=None):
        sql = "SELECT * FROM compras WHERE mes = ?"
        args = [self.meses.interpretar(mes)]
        if cartao:
            sql += " AND cartao = ?"
            args.append(self.cartoes.canonico(cartao))
        return self.banco.consultar(sql + " ORDER BY cartao, id", args)

    def obter(self, id_):
        linhas = self.banco.consultar("SELECT * FROM compras WHERE id = ?", (int(id_),))
        return linhas[0] if linhas else None

    def lancar(self, cartao, item, valor_parcela, parcelas="1/1", mes=None,
               pessoa=".", recorrente=False, categoria_id=None, data_compra=None,
               pluggy_id=None) -> int:
        """data_compra: dia em que a compra foi feita (vazio = sem data). data_lancamento é
        sempre o dia de hoje, em que a compra entrou no app. pluggy_id: código da transação no
        Pluggy (vazio = sem código); pode repetir em mais de uma compra (parcelada ou dividida)."""
        m = self.meses.interpretar(mes)
        self.meses.exigir(m)
        dados = self._validar(cartao, item, parcelas, valor_parcela, pessoa,
                              recorrente, categoria_id)
        colunas = ["mes", "cartao", "item", "parcelas", "valor_parcela", "emprestimo", "pessoa",
                   "valor_real", "recorrente", "categoria_id", "data_lancamento"]
        valores = [m, *dados, date.today().isoformat()]
        data = ler_data(data_compra)
        if data:  # só cita a coluna quando precisa: sem o script 10 o resto continua funcionando
            colunas.append("data_compra")
            valores.append(data)
        codigo = ler_pluggy(pluggy_id)
        if codigo:  # idem, sem o script 11
            colunas.append("pluggy_id")
            valores.append(codigo)
        id_, _ = self.banco.gravar(
            f"INSERT INTO compras ({', '.join(colunas)}) VALUES ({','.join('?' * len(colunas))})",
            tuple(valores))
        return id_

    def atualizar(self, id_, cartao, item, parcelas, valor_parcela, pessoa=".",
                  recorrente=False, categoria_id=None, data_compra=_MANTER,
                  pluggy_id=_MANTER) -> bool:
        """data_compra e pluggy_id omitidos = não mudam; vazios = tiram o valor."""
        dados = self._validar(cartao, item, parcelas, valor_parcela, pessoa,
                              recorrente, categoria_id)
        extra, valor_extra = "", ()
        if data_compra is not _MANTER:
            extra, valor_extra = ", data_compra = ?", (ler_data(data_compra),)
        if pluggy_id is not _MANTER:
            extra, valor_extra = extra + ", pluggy_id = ?", valor_extra + (ler_pluggy(pluggy_id),)
        _, n = self.banco.gravar(
            "UPDATE compras SET cartao = ?, item = ?, parcelas = ?, valor_parcela = ?, "
            "emprestimo = ?, pessoa = ?, valor_real = ?, recorrente = ?, categoria_id = ?"
            f"{extra} WHERE id = ?",
            dados + valor_extra + (int(id_),))
        if n == 0:
            raise ValueError("Compra não encontrada.")
        return True

    CAMPOS_EDITAVEIS = ("cartao", "item", "parcelas", "valor_parcela", "pessoa", "recorrente",
                        "categoria_id", "data_compra", "pluggy_id")

    def editar(self, id_, **campos) -> dict:
        """Muda só os campos informados de uma compra que já existe (os outros ficam como estão).
        Mantém o id, o mês e a data de lançamento (data_compra e pluggy_id podem mudar). Devolve a
        compra como ficou."""
        desconhecidos = set(campos) - set(self.CAMPOS_EDITAVEIS)
        if desconhecidos:
            raise ValueError(f"Campo que não pode ser editado: {', '.join(sorted(desconhecidos))}.")
        atual = self.obter(id_)
        if not atual:
            raise ValueError("Compra não encontrada.")
        novos = {k: atual.get(k) for k in self.CAMPOS_EDITAVEIS}
        novos.update(campos)
        extra = {k: campos[k] for k in ("data_compra", "pluggy_id") if k in campos}
        self.atualizar(id_, novos["cartao"], novos["item"], novos["parcelas"], novos["valor_parcela"],
                       pessoa=novos["pessoa"], recorrente=novos["recorrente"],
                       categoria_id=novos["categoria_id"], **extra)
        return self.obter(id_)

    def apagar(self, id_) -> bool:
        _, n = self.banco.gravar("DELETE FROM compras WHERE id = ?", (int(id_),))
        return n > 0

    def _validar(self, cartao, item, parcelas, valor_parcela, pessoa, recorrente,
                 categoria_id=None):
        """Confere os campos e devolve a tupla na ordem das colunas (sem mês e id)."""
        cartao = self.cartoes.canonico(cartao)
        item = str(item or "").strip()
        if not item:
            raise ValueError("Informe a descrição da compra.")
        parcelas = str(parcelas or "").strip() or "1/1"
        if not re.fullmatch(r"\d+/\d+", parcelas):
            raise ValueError("Parcelas deve ser no formato 3/12.")
        valor = dinheiro(valor_parcela)
        if valor <= 0:
            raise ValueError("O valor da parcela precisa ser maior que zero.")
        pessoa = str(pessoa or "").strip() or "."
        if isinstance(recorrente, str):
            recorrente = recorrente.strip().lower() in ("1", "sim", "s", "true", "yes")
        emprestimo = 1 if pessoa != "." else 0
        # Regra interna (não aparece na tela): o valor real é o que você paga.
        # Empréstimo (outra pessoa paga) fica 0.
        real = 0.0 if emprestimo else valor
        cat = int(categoria_id) if categoria_id not in (None, "") else None
        return cartao, item, parcelas, valor, emprestimo, pessoa, real, int(bool(recorrente)), cat
