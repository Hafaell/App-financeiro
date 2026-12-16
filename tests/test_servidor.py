"""Ferramentas do servidor MCP (as que a Ayla usa), com o banco SQLite dos testes."""
import pytest

from controle_financeiro.dados.banco import criar_banco
from controle_financeiro.nucleo.servico import Financas

servidor = pytest.importorskip("controle_financeiro.servidor_claude.servidor")


@pytest.fixture
def app(monkeypatch, tmp_path):
    a = Financas(criar_banco("teste"), pasta_backups=tmp_path)
    monkeypatch.setattr(servidor, "fin", lambda: a)
    return a


def test_editar_compra_pela_ayla_muda_so_os_campos_informados(app):
    cartao = app.listar_cartoes()[0]["nome"]
    id_ = app.lancar_compra(cartao, "Mercado", "R$ 100,00", parcelas="", pessoa=".")
    r = servidor.editar_compra(id_, valor_parcela="R$ 95,40", categoria="Lazer")
    assert r["ok"] and r["compra"]["id"] == id_
    assert r["compra"]["valor_parcela"] == 95.4 and r["compra"]["item"] == "Mercado"
    lazer = next(c["id"] for c in app.listar_categorias() if c["nome"] == "Lazer")
    assert app.obter_compra(id_)["categoria_id"] == lazer


def test_editar_compra_pela_ayla_avisa_categoria_errada_e_nada_para_mudar(app):
    cartao = app.listar_cartoes()[0]["nome"]
    id_ = app.lancar_compra(cartao, "Uber", "R$ 20,00", parcelas="", pessoa=".")
    assert servidor.editar_compra(id_, categoria="Não existe")["ok"] is False
    assert servidor.editar_compra(id_)["ok"] is False
    assert app.obter_compra(id_)["valor_parcela"] == 20.0


def test_editar_pagamento_pela_ayla(app):
    id_ = app.registrar_pagamento("Pai", "R$ 500,00", "pix")
    assert [p["id"] for p in servidor.listar_pagamentos("Pai")] == [id_]
    r = servidor.editar_pagamento(id_, valor="R$ 50,00")
    assert r["ok"] and r["pagamento"]["valor"] == 50 and r["pagamento"]["descricao"] == "pix"
    assert servidor.editar_pagamento(id_)["ok"] is False


def test_apagar_pagamento_pela_ayla(app):
    id_ = app.registrar_pagamento("Tio Apaga", "R$ 50,00")
    assert servidor.apagar_pagamento(id_) == {"ok": True}
    assert servidor.listar_pagamentos("Tio Apaga") == []


def test_virar_mes_pela_ayla_devolve_a_copia(app, tmp_path):
    r = servidor.virar_mes()
    assert r["backup"].startswith(str(tmp_path))


def test_editar_lancamento_pela_ayla(app):
    id_ = app.adicionar_lancamento("despesas", "Luz", "R$ 120,00", recorrente=True)
    antes = app.obter_lancamento("despesas", id_)
    r = servidor.editar_lancamento("despesas", id_, valor="R$ 135,10", categoria="Outros")
    assert r["ok"] and r["lancamento"]["valor"] == 135.1
    depois = app.obter_lancamento("despesas", id_)
    assert depois["descricao"] == "Luz" and depois["recorrente"] == 1
    assert depois["data_lancamento"] == antes["data_lancamento"] and depois["mes"] == antes["mes"]


def test_editar_receita_pela_ayla_nao_aceita_categoria(app):
    id_ = app.adicionar_lancamento("receitas", "Freela", "R$ 300,00")
    assert servidor.editar_lancamento("receitas", id_, descricao="Freela site")["ok"]
    assert app.obter_lancamento("receitas", id_)["descricao"] == "Freela site"
    with pytest.raises(ValueError):
        servidor.editar_lancamento("receitas", id_, categoria="Lazer")


def test_buscar_pela_ayla_soma_os_resultados(app):
    cartao = app.listar_cartoes()[0]["nome"]
    app.lancar_compra(cartao, "Uber busca-ayla", "R$ 20,00", parcelas="", pessoa=".")
    app.adicionar_lancamento("despesas", "uber busca-ayla trabalho", "R$ 15,50")
    r = servidor.buscar("BUSCA-AYLA")
    assert r["quantidade"] == 2 and r["total"] == 35.5


def test_caixinhas_pela_ayla(app):
    import uuid
    nome = f"Carro {uuid.uuid4().hex[:6]}"
    app.definir_caixinha("Rafael", nome, "R$ 500,00")
    assert servidor.guardar_na_caixinha("rafael", nome.lower(), "R$ 100,00")["caixinha"]["valor"] == 600.0
    assert servidor.retirar_da_caixinha("Rafael", nome, "R$ 40,00", "IPVA")["caixinha"]["valor"] == 560.0
    movimentos = servidor.historico_caixinha("Rafael", nome)["movimentos"]
    assert [m["descricao"] for m in movimentos] == ["IPVA", "Guardado", "Valor inicial"]
    assert servidor.guardar_na_caixinha("Rafael", "Não existe", "R$ 1,00")["ok"] is False


def test_previsao_pela_ayla(app):
    r = servidor.previsao_proximo_mes()
    assert set(r) >= {"mes", "receitas", "despesas", "meu_cartao", "emprestimos", "saldo"}


def test_ayla_lanca_edita_e_lista_a_data_da_compra(app):
    cartao = app.listar_cartoes()[0]["nome"]
    r = servidor.lancar_compra(cartao, "Tf Alimentos teste", "R$ 25,00", categoria="Alimentação",
                               data_compra="11/12/2026")
    assert r["ok"]
    compra = next(c for c in servidor.listar_compras() if c["id"] == r["id"])
    assert compra["data_compra"] == "2026-12-11"
    assert servidor.editar_compra(r["id"], data_compra="2026-12-10")["compra"]["data_compra"] == "2026-12-10"
    assert servidor.editar_compra(r["id"], data_compra="-")["compra"]["data_compra"] is None
    sem = servidor.lancar_compra(cartao, "Sem data teste", "R$ 5,00")
    assert app.obter_compra(sem["id"])["data_compra"] is None


def test_ayla_lanca_edita_e_lista_o_pluggy_id(app):
    cartao = app.listar_cartoes()[0]["nome"]
    r = servidor.lancar_compra(cartao, "Lindt teste", "R$ 62,99", data_compra="12/12/2026",
                               pluggy_id="tx-lindt")
    assert r["ok"]
    compra = next(c for c in servidor.listar_compras() if c["id"] == r["id"])
    assert compra["pluggy_id"] == "tx-lindt"
    e = servidor.editar_compra(r["id"], pluggy_id="tx-lindt-2")["compra"]
    assert e["pluggy_id"] == "tx-lindt-2" and e["data_compra"] == "2026-12-12"
    assert servidor.editar_compra(r["id"], pluggy_id="-")["compra"]["pluggy_id"] is None
    sem = servidor.lancar_compra(cartao, "Sem código teste", "R$ 5,00")
    assert app.obter_compra(sem["id"])["pluggy_id"] is None
    rec = servidor.adicionar_lancamento("receitas", "Pix recebido teste", "R$ 75,00", pluggy_id="tx-pix")
    assert any(x["id"] == rec["id"] and x["pluggy_id"] == "tx-pix"
               for x in servidor.listar_lancamentos("receitas"))
    d = servidor.adicionar_lancamento("despesas", "Pix enviado teste", "R$ 10,00", pluggy_id="tx-d")
    assert servidor.editar_lancamento("despesas", d["id"], pluggy_id="-")["lancamento"]["pluggy_id"] is None


def test_ayla_data_da_compra_nas_despesas(app):
    r = servidor.adicionar_lancamento("despesas", "Pix padaria teste", "R$ 15,00", data_compra="09/12/2026")
    assert app.obter_lancamento("despesas", r["id"])["data_compra"] == "2026-12-09"
    e = servidor.editar_lancamento("despesas", r["id"], data_compra="08/12/2026")
    assert e["lancamento"]["data_compra"] == "2026-12-08"
