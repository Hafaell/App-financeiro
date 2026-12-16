"""Receitas e despesas lançadas por mês. Só despesas podem ser recorrentes."""
from datetime import date

from controle_financeiro.config import TABELAS_LANCAMENTO
from controle_financeiro.nucleo.utilidades import data_compra as ler_data, dinheiro, pluggy_id as ler_pluggy

_MANTER = object()  # em atualizar: data da compra ou código do Pluggy não informado, fica como está


class Lancamentos:
    def __init__(self, banco, meses):
        self.banco = banco
        self.meses = meses

    @staticmethod
    def _tabela(tabela) -> str:
        if tabela not in TABELAS_LANCAMENTO:
            raise ValueError("Use 'receitas' ou 'despesas'.")
        return tabela

    def listar(self, tabela, mes=None):
        return self.banco.consultar(
            f"SELECT * FROM {self._tabela(tabela)} WHERE mes = ? ORDER BY id",
            (self.meses.interpretar(mes),))

    def obter(self, tabela, id_):
        linhas = self.banco.consultar(
            f"SELECT * FROM {self._tabela(tabela)} WHERE id = ?", (int(id_),))
        return linhas[0] if linhas else None

    def adicionar(self, tabela, descricao, valor, mes=None, recorrente=False, categoria_id=None,
                  data_compra=None, pluggy_id=None) -> int:
        """data_compra (só despesas): dia em que o débito ou Pix foi feito. Vazio = sem data.
        pluggy_id (receitas e despesas): código da transação no Pluggy. Vazio = sem código."""
        t = self._tabela(tabela)
        m = self.meses.interpretar(mes)
        self.meses.exigir(m)
        desc = self._descricao(descricao)
        hoje = date.today().isoformat()  # dia em que foi lançado
        codigo = ler_pluggy(pluggy_id)
        if t == "despesas":
            colunas = ["mes", "descricao", "valor", "recorrente", "categoria_id", "data_lancamento"]
            valores = [m, desc, dinheiro(valor), int(bool(recorrente)), self._cat(categoria_id), hoje]
            data = ler_data(data_compra)
            if data:  # só cita a coluna quando precisa: sem o script 10 o resto continua funcionando
                colunas.append("data_compra")
                valores.append(data)
        else:
            if str(data_compra or "").strip():
                raise ValueError("Receitas não têm data da compra.")
            colunas = ["mes", "descricao", "valor", "data_lancamento"]
            valores = [m, desc, dinheiro(valor), hoje]
        if codigo:  # só cita a coluna quando precisa: sem o script 11 o resto continua funcionando
            colunas.append("pluggy_id")
            valores.append(codigo)
        id_, _ = self.banco.gravar(
            f"INSERT INTO {t} ({', '.join(colunas)}) VALUES ({','.join('?' * len(colunas))})",
            tuple(valores))
        return id_

    def atualizar(self, tabela, id_, descricao, valor, recorrente=False, categoria_id=None,
                  data_compra=_MANTER, pluggy_id=_MANTER) -> bool:
        """data_compra (só despesas) e pluggy_id: omitidos = não mudam; vazios = tiram o valor."""
        t = self._tabela(tabela)
        desc = self._descricao(descricao)
        extra_p, valor_p = "", ()
        if pluggy_id is not _MANTER:
            extra_p, valor_p = ", pluggy_id = ?", (ler_pluggy(pluggy_id),)
        if t == "despesas":
            extra, valor_extra = "", ()
            if data_compra is not _MANTER:
                extra, valor_extra = ", data_compra = ?", (ler_data(data_compra),)
            extra, valor_extra = extra + extra_p, valor_extra + valor_p
            _, n = self.banco.gravar(
                f"UPDATE despesas SET descricao = ?, valor = ?, recorrente = ?, categoria_id = ?{extra} WHERE id = ?",
                (desc, dinheiro(valor), int(bool(recorrente)), self._cat(categoria_id)) + valor_extra
                + (int(id_),))
        else:
            _, n = self.banco.gravar(f"UPDATE {t} SET descricao = ?, valor = ?{extra_p} WHERE id = ?",
                                     (desc, dinheiro(valor)) + valor_p + (int(id_),))
        if n == 0:
            raise ValueError("Lançamento não encontrado.")
        return True

    def editar(self, tabela, id_, **campos) -> dict:
        """Muda só os campos informados de uma receita ou despesa (os outros ficam como estão).
        Mantém o id, o mês e a data de lançamento. Receitas não têm recorrente, categoria nem
        data da compra.
        Devolve o lançamento como ficou."""
        t = self._tabela(tabela)
        permitidos = ("descricao", "valor", "pluggy_id") + (("recorrente", "categoria_id", "data_compra")
                                                            if t == "despesas" else ())
        desconhecidos = set(campos) - set(permitidos)
        if desconhecidos:
            raise ValueError(f"Campo que não pode ser editado em {t}: {', '.join(sorted(desconhecidos))}.")
        atual = self.obter(t, id_)
        if not atual:
            raise ValueError("Lançamento não encontrado.")
        novos = {k: atual.get(k) for k in ("descricao", "valor", "recorrente", "categoria_id")}
        novos.update(campos)
        extra = {k: campos[k] for k in ("data_compra", "pluggy_id") if k in campos}
        self.atualizar(t, id_, novos["descricao"], novos["valor"], recorrente=novos["recorrente"],
                       categoria_id=novos["categoria_id"], **extra)
        return self.obter(t, id_)

    def apagar(self, tabela, id_) -> bool:
        _, n = self.banco.gravar(f"DELETE FROM {self._tabela(tabela)} WHERE id = ?", (int(id_),))
        return n > 0

    @staticmethod
    def _cat(categoria_id):
        return int(categoria_id) if categoria_id not in (None, "") else None

    @staticmethod
    def _descricao(descricao) -> str:
        desc = str(descricao or "").strip()
        if not desc:
            raise ValueError("Informe a descrição.")
        return desc
