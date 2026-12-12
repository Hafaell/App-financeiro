"""Ponto de entrada das regras: reúne todos os módulos de um usuário.

A interface e o servidor do Claude conversam só com esta classe.
"""
import logging
from datetime import date

from controle_financeiro.config import PASTA
from controle_financeiro.nucleo import pluggy
from controle_financeiro.dados.banco import criar_banco
from controle_financeiro.nucleo.caixinhas import Caixinhas
from controle_financeiro.nucleo.capital_giro import CapitalGiro
from controle_financeiro.nucleo.dizimo import Dizimo
from controle_financeiro.nucleo.copias import CopiasEmPasta, CopiasNoBanco
from controle_financeiro.nucleo.ferramentas import Ferramentas
from controle_financeiro.nucleo.importacao import ler_extrato, marcar_situacao
from controle_financeiro.nucleo.planejamento import Planejamento
from controle_financeiro.nucleo.categorias import Categorias, Rendas
from controle_financeiro.nucleo.cartoes import Cartoes
from controle_financeiro.nucleo.compras import Compras
from controle_financeiro.nucleo.emprestimos import Emprestimos
from controle_financeiro.nucleo.lancamentos import Lancamentos
from controle_financeiro.nucleo.meses import Meses
from controle_financeiro.nucleo.resumo import Resumo
from controle_financeiro.nucleo.utilidades import nome_mes, proximo_mes, slug
from controle_financeiro.nucleo.virada import Virada


class Financas:
    def __init__(self, banco, pasta_backups=None, copias_no_banco=False):
        self.banco = banco
        # Cópias automáticas antes da virada (uma pasta por usuário, fora do projeto)
        self.pasta_backups = pasta_backups or PASTA / "backups"
        self.meses = Meses(banco)
        self.cartoes = Cartoes(banco)
        self.compras = Compras(banco, self.meses, self.cartoes)
        self.lancamentos = Lancamentos(banco, self.meses)
        self.emprestimos = Emprestimos(banco, self.meses)
        self.caixinhas = Caixinhas(banco, self.meses)
        self.categorias = Categorias(banco, self.meses)
        self.rendas = Rendas(banco, self.meses)
        self.dizimo = Dizimo(banco, self.meses)
        self.capital_giro = CapitalGiro(banco, self.meses)
        self.planejamento = Planejamento(banco, self.meses, self.cartoes, self.dizimo)
        self.resumo = Resumo(banco, self.cartoes, self.meses, self.emprestimos, self.capital_giro)
        self.ferramentas = Ferramentas(banco, self.meses, self.resumo)
        self.virada = Virada(banco, self.meses, self.dizimo)
        # Desktop: arquivos na pasta; versão web: tabela backups no Supabase
        self.copias = (CopiasNoBanco(banco, self.ferramentas) if copias_no_banco
                       else CopiasEmPasta(self.ferramentas, self.pasta_backups))

    @classmethod
    def do_usuario(cls, usuario: str, cliente=None) -> "Financas":
        return cls(criar_banco(usuario, cliente), PASTA / "backups" / slug(usuario))

    # ----- Pluggy (somente leitura, não usa o banco do app) -----
    def pluggy_contas(self):
        return pluggy.contas()

    def pluggy_transacoes(self, de, ate, banco=""):
        return pluggy.transacoes(de, ate, banco)

    def pluggy_atualizar(self, banco=""):
        """Única chamada ao Pluggy que não é leitura: pede uma nova sincronização dos itens."""
        return pluggy.atualizar(banco)

    def versao(self) -> int:
        return self.banco.versao()

    # ----- cartões -----
    def listar_cartoes(self):
        return self.cartoes.listar()

    def adicionar_cartao(self, nome, cor):
        return self.cartoes.adicionar(nome, cor)

    # ----- meses -----
    def sessoes(self):
        return self.meses.sessoes()

    def mes_ativo(self):
        return self.meses.ativo()

    def _sinc_dizimo(self, *meses):
        """Mantém a despesa "Dízimo" em dia nos meses indicados (vazio = mês atual). Se falhar, o
        lançamento que estava sendo feito não pode ser perdido: o erro vai só para o registro."""
        for m in dict.fromkeys(meses or (None,)):
            try:
                self.dizimo.sincronizar(m)
            except Exception:
                logging.getLogger(__name__).warning("Não consegui atualizar a despesa Dízimo", exc_info=True)

    def virar_mes(self):
        """Salva uma cópia de todos os dados e só então vira o mês. Se a cópia falhar,
        o mês não é virado. O resultado traz o caminho da cópia em "backup"."""
        try:
            copia = self.copias.salvar("antes-da-virada", self.meses.ativo())
        except Exception as erro:
            raise ValueError("Não consegui salvar a cópia de segurança, então o mês não foi virado. "
                             f"Motivo: {erro}") from erro
        resultado = self.virada.executar()
        resultado["backup"] = str(copia)
        self._sinc_dizimo()  # o mês novo já nasce com o dízimo das receitas copiadas
        return resultado

    def previsao_proximo_mes(self, mes=None):
        """Como o mês seguinte começaria se a virada fosse feita agora (nada é gravado)."""
        return self.virada.prever(mes)

    def apagar_mes(self, mes):
        return self.meses.apagar(mes)

    nome_mes = staticmethod(nome_mes)
    proximo_mes = staticmethod(proximo_mes)

    # ----- transações (compras de cartão) -----
    def listar_compras(self, cartao=None, mes=None):
        return self.compras.listar(cartao, mes)

    def obter_compra(self, id_):
        return self.compras.obter(id_)

    def lancar_compra(self, *args, **kwargs):
        return self.compras.lancar(*args, **kwargs)

    def listar_backups(self):
        return self.copias.listar()

    def restaurar_backup(self, ref):
        """Volta todos os dados para os de uma cópia automática (ref: caminho no desktop, id na
        web). Antes, salva uma cópia do estado atual (para dar para voltar atrás). Devolve a
        referência dessa cópia nova."""
        try:
            dados = self.copias.ler(ref)
        except Exception as erro:
            raise ValueError(f"Não consegui abrir a cópia: {erro}") from erro
        estado = self.banco.estado()
        if estado["tipo"] != "local" and not estado["online"]:
            raise ValueError("Sem conexão com o Supabase. Conecte-se à internet para restaurar.")
        try:
            atual = self.copias.salvar("antes-de-restaurar")
        except Exception as erro:
            raise ValueError("Não consegui salvar a cópia de segurança dos dados atuais, então nada "
                             f"foi restaurado. Motivo: {erro}") from erro
        self.ferramentas.restaurar(dados)
        return str(atual)

    def recolocar(self, tabela, linha):
        """Desfaz a exclusão de uma compra, receita ou despesa (grava de novo, com o mesmo id)."""
        self.ferramentas.recolocar(tabela, linha)
        self._sinc_dizimo(linha.get("mes"))

    def editar_compra(self, id_, **campos):
        return self.compras.editar(id_, **campos)

    def apagar_compra(self, id_):
        return self.compras.apagar(id_)

    # ----- receitas e despesas -----
    def listar_lancamentos(self, tabela, mes=None):
        if tabela == "despesas":
            self._sinc_dizimo(mes)
        return self.lancamentos.listar(tabela, mes)

    def obter_lancamento(self, tabela, id_):
        return self.lancamentos.obter(tabela, id_)

    def adicionar_lancamento(self, tabela, descricao, valor, mes=None, recorrente=False,
                             categoria_id=None):
        novo = self.lancamentos.adicionar(tabela, descricao, valor, mes, recorrente, categoria_id)
        self._sinc_dizimo(mes)
        return novo

    def editar_lancamento(self, tabela, id_, **campos):
        resultado = self.lancamentos.editar(tabela, id_, **campos)
        self._sinc_dizimo(resultado.get("mes"))
        return resultado

    def apagar_lancamento(self, tabela, id_):
        antes = self.lancamentos.obter(tabela, id_)
        apagou = self.lancamentos.apagar(tabela, id_)
        self._sinc_dizimo(antes["mes"] if antes else None)
        return apagou

    def apagar_varios(self, tabela, ids):
        """Apaga várias compras, receitas ou despesas de uma vez (numa transação só).
        Devolve as linhas que existiam, as mesmas que `recolocar` aceita para desfazer."""
        if tabela not in ("compras", "receitas", "despesas"):
            raise ValueError("Tabela inválida.")
        ids = sorted({int(i) for i in ids})
        if not ids:
            return []
        marcas = ",".join("?" * len(ids))
        apagadas = self.banco.consultar(
            f"SELECT * FROM {tabela} WHERE id IN ({marcas}) ORDER BY id", ids)
        if apagadas:
            with self.banco.transacao() as con:
                con.execute(f"DELETE FROM {tabela} WHERE id IN ({marcas})", ids)
            self._sinc_dizimo(*{a.get("mes") for a in apagadas})
        return apagadas

    # ----- empréstimos -----
    def quanto_me_devem(self, mes=None):
        return self.emprestimos.por_pessoa(mes)

    def pessoas(self):
        return self.emprestimos.pessoas()

    def emprestimos_de(self, pessoa, mes=None):
        return self.emprestimos.detalhe(pessoa, mes)

    def registrar_pagamento(self, pessoa, valor, descricao="", mes=None):
        return self.emprestimos.pagar(pessoa, valor, descricao, mes)

    def pagamentos_de(self, pessoa, mes=None):
        return self.emprestimos.listar_pagamentos(pessoa, mes)

    def editar_pagamento(self, id_, **campos):
        return self.emprestimos.editar_pagamento(id_, **campos)

    def apagar_pagamento(self, id_):
        return self.emprestimos.apagar_pagamento(id_)

    # ----- caixinhas -----
    def listar_caixinhas(self):
        return self.caixinhas.listar()

    def apagar_caixinha(self, id_):
        return self.caixinhas.apagar(id_)

    def andamento_caixinhas(self):
        return self.caixinhas.andamento()

    def definir_meta_caixinha(self, id_, meta, data_alvo):
        return self.caixinhas.definir_meta(id_, meta, data_alvo)

    def definir_datas_cartao(self, id_, fechamento=None, vencimento=None):
        return self.cartoes.definir_datas(id_, fechamento, vencimento)

    def alertas_faturas(self, hoje=None, dias=5):
        return self.cartoes.alertas(hoje or date.today(), dias)

    def buscar(self, texto):
        return self.ferramentas.buscar(texto)

    def comparar_meses(self, quantos=6):
        return self.ferramentas.comparar_meses(quantos)

    def ler_extrato(self, nome_arquivo, conteudo, mes=None):
        """Lê o extrato e marca o que já está lançado no mês escolhido."""
        m = self.meses.interpretar(mes)
        itens = ler_extrato(nome_arquivo, conteudo)
        return marcar_situacao(itens, self.compras.listar(None, m),
                               self.lancamentos.listar("despesas", m), m)

    def importar_extrato(self, itens, destino, mes=None):
        """Grava os itens escolhidos. destino: nome de um cartão, ou 'despesas'.
        Cada item: {'data','descricao','valor','categoria_id'}."""
        m = self.meses.interpretar(mes)
        self.meses.exigir(m)
        feitos = 0
        for it in itens:
            if destino == "despesas":
                self.lancamentos.adicionar("despesas", it["descricao"], it["valor"], m,
                                           categoria_id=it.get("categoria_id"))
            else:
                self.compras.lancar(destino, it["descricao"][:80], it["valor"], it.get("parcelas") or "1/1",
                                    mes=m, pessoa=it.get("pessoa") or ".",
                                    categoria_id=it.get("categoria_id"))
            feitos += 1
        return feitos

    def exportar_backup(self, caminho, senha):
        return self.ferramentas.exportar_backup(caminho, senha)

    def gerar_backup(self, senha) -> bytes:
        """Conteúdo do arquivo .cfbak (protegido por senha), para o site oferecer como download."""
        return self.ferramentas.gerar_backup(senha)

    def assinaturas(self, mes=None):
        return self.planejamento.assinaturas(mes)

    def parcelas_futuras(self, mes=None, quantos=6):
        return self.planejamento.parcelas_futuras(mes, quantos)

    def obter_caixinha(self, id_):
        return self.caixinhas.obter(id_)

    def definir_caixinha(self, dono, nome, valor):
        return self.caixinhas.definir(dono, nome, valor)

    def guardar_na_caixinha(self, id_, valor, descricao="", pessoa=""):
        return self.caixinhas.movimentar(id_, valor, descricao, pessoa=pessoa)

    def retirar_da_caixinha(self, id_, valor, descricao="", pessoa=""):
        return self.caixinhas.movimentar(id_, valor, descricao, retirar=True, pessoa=pessoa)

    def totais_caixinha_por_pessoa(self, id_):
        c = self.caixinhas.obter(id_)
        return self.caixinhas.totais_por_pessoa(c) if c else []

    def historico_caixinha(self, id_):
        return self.caixinhas.historico(id_)

    def caixinhas_tem_historico(self):
        return self.caixinhas.tem_historico()

    def atualizar_caixinha(self, id_, dono, nome, valor, meta=None, data_alvo=None):
        return self.caixinhas.atualizar(id_, dono, nome, valor, meta, data_alvo)

    # ----- categorias, orçamento e renda -----
    def listar_categorias(self):
        return self.categorias.listar()

    def adicionar_categoria(self, nome, cor, orcamento=0):
        return self.categorias.adicionar(nome, cor, orcamento)

    def atualizar_categoria(self, id_, nome, cor, orcamento=0):
        return self.categorias.atualizar(id_, nome, cor, orcamento)

    def classificar(self, tabela, id_, categoria_id):
        return self.categorias.classificar(tabela, id_, categoria_id)

    def apagar_categoria(self, id_):
        return self.categorias.apagar(id_)

    def gasto_por_categoria(self, mes=None):
        return self.categorias.gasto_do_mes(mes)

    def obter_renda(self, mes=None):
        return self.rendas.obter(mes)

    def definir_renda(self, valor, mes=None):
        return self.rendas.definir(valor, mes)

    # ----- dízimo -----
    def obter_dizimo(self, mes=None):
        return self.dizimo.obter(mes)

    def definir_dizimo(self, modo, base="receita", percentual=None, valor=None, mes=None):
        self.dizimo.definir(modo, base, percentual, valor, mes)
        self._sinc_dizimo(mes)
        return self.dizimo.obter(mes)

    # ----- capital de giro -----
    def obter_capital_giro(self, mes=None):
        m = self.meses.interpretar(mes)
        saldo, meta = self.capital_giro.saldo(), self.capital_giro.meta()
        return {"saldo": saldo, "meta": meta, "falta": round(max(meta - saldo, 0), 2),
                "a_repor": self.capital_giro.a_repor(), "movimentos": self.capital_giro.movimentos(),
                "efeito_no_mes": self.capital_giro.efeito_no_mes(m), "mes": m}

    def definir_meta_capital_giro(self, valor, mes=None):
        self.capital_giro.definir_meta(valor)
        return self.obter_capital_giro(mes)

    def excluir_retirada_capital_giro(self, id_, mes=None):
        """Apaga de vez uma retirada: o valor não volta para a reserva."""
        self.capital_giro.excluir(id_)
        return self.obter_capital_giro(mes)

    def pagar_capital_giro(self, id_, mes=None):
        """Repõe uma retirada: sai do histórico, volta à reserva e desconta do saldo do mês."""
        self.capital_giro.pagar(id_, mes)
        return self.obter_capital_giro(mes)

    def guardar_capital_giro(self, valor, mes=None):
        """Tira da conta e põe na reserva (o saldo do mês desce). Não vira receita nem despesa."""
        self.capital_giro.guardar(valor, mes)
        return self.obter_capital_giro(mes)

    def retirar_capital_giro(self, valor, mes=None):
        """Tira da reserva e põe na conta (o saldo do mês sobe). Não vira receita nem despesa."""
        self.capital_giro.retirar(valor, mes)
        return self.obter_capital_giro(mes)

    # ----- resumo -----
    def resumo_mes(self, mes=None):
        self._sinc_dizimo(mes)
        return self.resumo.do_mes(mes)
