"""API da versão web (FastAPI), com SQLite temporário no lugar do Supabase."""
import base64

import pytest
from fastapi.testclient import TestClient

from controle_financeiro.dados.banco import BancoSqlite
from controle_financeiro.nucleo.servico import Financas
from controle_financeiro.web import api


@pytest.fixture
def cliente(tmp_path):
    banco = BancoSqlite(tmp_path / "api.db")
    api.app.dependency_overrides[api.financas] = lambda: Financas(banco, copias_no_banco=True)
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


def test_saude_nao_precisa_de_login():
    assert TestClient(api.app).get("/api/saude").json()["ok"] is True


def test_sem_token_responde_401():
    resp = TestClient(api.app).get("/api/inicio")
    assert resp.status_code == 401
    assert "erro" in resp.json()


def test_inicio_e_painel(cliente):
    inicio = cliente.get("/api/inicio").json()
    assert inicio["mes_ativo"] in inicio["meses"]
    assert [c["nome"] for c in inicio["cartoes"]] == ["Inter", "Nubank"]
    painel = cliente.get("/api/painel").json()
    assert painel["mes"] == inicio["mes_ativo"]
    assert painel["resumo"]["saldo"] == 0


def test_lancar_editar_apagar_e_desfazer_compra(cliente):
    id_ = cliente.post("/api/compras", json={"cartao": "inter", "item": "Mouse",
                                             "valor_parcela": "50,00", "parcelas": "1/3"}).json()["id"]
    editada = cliente.patch(f"/api/compras/{id_}", json={"valor_parcela": 60}).json()
    assert editada["valor_parcela"] == 60 and editada["parcelas"] == "1/3"
    apagada = cliente.delete(f"/api/compras/{id_}").json()["apagada"]
    assert cliente.get("/api/compras").json() == []
    assert cliente.post("/api/recolocar", json={"tabela": "compras", "linha": apagada}).json()["ok"]
    assert [c["id"] for c in cliente.get("/api/compras").json()] == [id_]


def test_data_da_compra_pelo_site(cliente):
    id_ = cliente.post("/api/compras", json={"cartao": "inter", "item": "Pão", "valor_parcela": 8,
                                             "data_compra": "2026-12-11"}).json()["id"]
    assert cliente.get("/api/compras").json()[0]["data_compra"] == "2026-12-11"
    assert cliente.patch(f"/api/compras/{id_}", json={"data_compra": "2026-12-10"}).json()["data_compra"] == "2026-12-10"
    assert cliente.patch(f"/api/compras/{id_}", json={"data_compra": None}).json()["data_compra"] is None
    assert cliente.post("/api/compras", json={"cartao": "inter", "item": "X", "valor_parcela": 1,
                                              "data_compra": "31/02/2026"}).status_code == 400
    did = cliente.post("/api/lancamentos/despesas", json={"descricao": "Pix", "valor": 10,
                                                          "data_compra": "2026-12-09"}).json()["id"]
    assert cliente.patch(f"/api/lancamentos/despesas/{did}",
                         json={"data_compra": "2026-12-08"}).json()["data_compra"] == "2026-12-08"


def test_erro_de_regra_vira_400_em_portugues(cliente):
    resp = cliente.post("/api/compras", json={"cartao": "Inter", "item": "", "valor_parcela": 10})
    assert resp.status_code == 400
    assert resp.json()["erro"] == "Informe a descrição da compra."


def test_item_inexistente_vira_404(cliente):
    assert cliente.delete("/api/compras/999").status_code == 404


def test_receitas_e_despesas(cliente):
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": "3.000,00"})
    did = cliente.post("/api/lancamentos/despesas",
                       json={"descricao": "Luz", "valor": 100, "recorrente": True}).json()["id"]
    cliente.patch(f"/api/lancamentos/despesas/{did}", json={"valor": 120})
    resumo = cliente.get("/api/painel").json()["resumo"]
    # as despesas incluem o Dízimo automático (10% de 3.000 = 300)
    assert resumo["receitas"] == 3000 and resumo["despesas_manuais"] == 120 + 300
    assert cliente.get("/api/lancamentos/outra").status_code == 400


def test_categoria_e_gasto_no_painel(cliente):
    cat = cliente.get("/api/inicio").json()["categorias"][0]["id"]
    cliente.post("/api/lancamentos/despesas", json={"descricao": "Pão", "valor": 10, "categoria_id": cat})
    assert {"categoria_id": cat, "valor": 10} in cliente.get("/api/painel").json()["gasto"]


def test_emprestimos_e_pagamento(cliente):
    cliente.post("/api/compras", json={"cartao": "Nubank", "item": "Tênis", "valor_parcela": 200,
                                       "pessoa": "Pai"})
    cliente.post("/api/pagamentos", json={"pessoa": "Pai", "valor": 50})
    assert cliente.get("/api/emprestimos").json() == [
        {"pessoa": "Pai", "emprestado": 200, "ja_pago": 50, "em_aberto": 150}]
    assert cliente.get("/api/inicio").json()["pessoas"] == ["Pai"]


def test_editar_pagamento(cliente):
    cliente.post("/api/compras", json={"cartao": "Nubank", "item": "Tênis", "valor_parcela": 200,
                                       "pessoa": "Pai"})
    pid = cliente.post("/api/pagamentos", json={"pessoa": "Pai", "valor": 500}).json()["id"]
    antes = cliente.get("/api/pagamentos/Pai").json()
    assert [(p["id"], p["valor"]) for p in antes] == [(pid, 500)]
    resp = cliente.put(f"/api/pagamentos/{pid}", json={"pessoa": "Pai", "valor": "50,00", "descricao": "pix"})
    assert resp.status_code == 200 and resp.json()["valor"] == 50
    depois = cliente.get("/api/pagamentos/Pai").json()
    assert [(p["id"], p["valor"], p["descricao"], p["data"], p["mes"]) for p in depois] == [
        (pid, 50, "pix", antes[0]["data"], antes[0]["mes"])]
    assert cliente.get("/api/emprestimos").json()[0]["em_aberto"] == 150
    assert cliente.put(f"/api/pagamentos/{pid}", json={"pessoa": " ", "valor": 1}).status_code == 400
    assert cliente.put("/api/pagamentos/99999", json={"pessoa": "Pai", "valor": 1}).status_code == 400


def test_apagar_pagamento(cliente):
    cliente.post("/api/compras", json={"cartao": "Nubank", "item": "Tênis", "valor_parcela": 200,
                                       "pessoa": "Pai"})
    pid = cliente.post("/api/pagamentos", json={"pessoa": "Pai", "valor": 50}).json()["id"]
    assert cliente.delete(f"/api/pagamentos/{pid}").json() == {"ok": True}
    assert cliente.get("/api/pagamentos/Pai").json() == []
    assert cliente.get("/api/emprestimos").json()[0]["em_aberto"] == 200
    assert cliente.delete(f"/api/pagamentos/{pid}").status_code == 400


def test_caixinhas(cliente):
    cliente.post("/api/caixinhas", json={"dono": "Eu", "nome": "Viagem", "valor": 100})
    cid = cliente.get("/api/caixinhas").json()["caixinhas"][0]["id"]
    assert cliente.post(f"/api/caixinhas/{cid}/guardar", json={"valor": "50"}).json()["valor"] == 150
    resp = cliente.post(f"/api/caixinhas/{cid}/retirar", json={"valor": 500})
    assert resp.status_code == 400
    assert len(cliente.get(f"/api/caixinhas/{cid}/historico").json()) == 2


def test_virar_salva_copia_no_banco_e_restaura(cliente):
    cliente.post("/api/compras", json={"cartao": "Inter", "item": "Antes", "valor_parcela": 10})
    mes = cliente.get("/api/inicio").json()["mes_ativo"]
    virada = cliente.post("/api/meses/virar").json()
    assert virada["origem"] == mes
    copias = cliente.get("/api/backups").json()
    assert copias[0]["motivo"].startswith("Antes da virada de")
    restaurado = cliente.post("/api/backups/restaurar", json={"id": copias[0]["id"]}).json()
    assert restaurado["copia_antes"]
    assert cliente.get("/api/inicio").json()["mes_ativo"] == mes  # voltou para antes da virada
    assert len(cliente.get("/api/backups").json()) == 2


def test_copias_no_banco_guardam_so_as_6_mais_novas(tmp_path):
    app = Financas(BancoSqlite(tmp_path / "c.db"), copias_no_banco=True)
    for i in range(8):
        app.copias.salvar("antes-da-virada", f"2026-0{i + 1}")
    assert len(app.listar_backups()) == 6


def test_planejamento_comparativo_e_busca(cliente):
    cliente.post("/api/compras", json={"cartao": "Inter", "item": "Curso", "valor_parcela": 100,
                                       "parcelas": "1/3"})
    plano = cliente.get("/api/planejamento").json()
    assert plano["previsao"]["meu_cartao"] == 100
    assert plano["parcelas_futuras"][0]["total"] == 100
    assert len(cliente.get("/api/comparativo").json()) == 1
    assert cliente.get("/api/buscar", params={"texto": "curso"}).json()["total"] == 100


def test_extrato_ler_e_importar(cliente):
    csv = "data,descricao,valor\n05/11/2026,Padaria,12.50\n06/11/2026,Pagamento recebido,-100\n"
    lido = cliente.post("/api/extrato/ler", json={
        "nome": "Nubank_2026-11.csv", "conteudo_base64": base64.b64encode(csv.encode()).decode()}).json()
    assert lido["cartao_sugerido"] == "Nubank"
    novos = [i for i in lido["itens"] if i["situacao"] == "Novo"]
    assert [i["descricao"] for i in novos] == ["Padaria"]
    feito = cliente.post("/api/extrato/importar", json={"itens": novos, "destino": "Nubank"}).json()
    assert feito["importados"] == 1


def test_exportar_backup_com_senha(cliente):
    assert cliente.post("/api/backups/exportar", json={"senha": "123"}).status_code == 400
    resp = cliente.post("/api/backups/exportar", json={"senha": "segredo1"})
    assert resp.content.startswith(b"CFBK1")
    assert "attachment" in resp.headers["content-disposition"]


def test_renda_e_cartao(cliente):
    cliente.put("/api/renda", json={"valor": "5000"})
    assert cliente.get("/api/renda").json()["valor"] == 5000
    assert cliente.post("/api/cartoes", json={"nome": "C6", "cor": "#222222"}).json()["ok"]
    cid = cliente.get("/api/inicio").json()["cartoes"][-1]["id"]
    assert cliente.patch(f"/api/cartoes/{cid}/datas", json={"dia_fechamento": 3}).json()["ok"]


def _compra(cliente, item):
    return cliente.post("/api/compras", json={"cartao": "inter", "item": item,
                                              "valor_parcela": 10}).json()["id"]


def test_apagar_varios_compras_e_desfazer(cliente):
    a, b, c = (_compra(cliente, i) for i in ("A", "B", "C"))
    resp = cliente.post("/api/apagar-varios", json={"tabela": "compras", "ids": [a, b]}).json()
    assert resp["ok"] and sorted(l["id"] for l in resp["apagadas"]) == sorted([a, b])
    assert [x["id"] for x in cliente.get("/api/compras").json()] == [c]
    for linha in resp["apagadas"]:
        cliente.post("/api/recolocar", json={"tabela": "compras", "linha": linha})
    assert sorted(x["id"] for x in cliente.get("/api/compras").json()) == sorted([a, b, c])


def test_apagar_varios_despesas_nao_mexe_em_receitas(cliente):
    d1 = cliente.post("/api/lancamentos/despesas", json={"descricao": "Luz", "valor": 10}).json()["id"]
    d2 = cliente.post("/api/lancamentos/despesas", json={"descricao": "Água", "valor": 20}).json()["id"]
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": 100})
    cliente.post("/api/apagar-varios", json={"tabela": "despesas", "ids": [d1, d2]})
    # sobra só o Dízimo automático (10% de 100), que volta sozinho quando as receitas existem
    assert [(d["descricao"], d["valor"]) for d in cliente.get("/api/lancamentos/despesas").json()] == [("Dízimo", 10)]
    assert len(cliente.get("/api/lancamentos/receitas").json()) == 1


def test_apagar_varios_ids_vazios_ou_inexistentes(cliente):
    for ids in ([], [9999]):
        resp = cliente.post("/api/apagar-varios", json={"tabela": "compras", "ids": ids})
        assert resp.status_code == 200 and resp.json()["apagadas"] == []


def test_apagar_varios_tabela_invalida(cliente):
    resp = cliente.post("/api/apagar-varios", json={"tabela": "outra", "ids": [1]})
    assert resp.status_code in (400, 422)


def test_dizimo_automatico_e_manual(cliente):
    padrao = cliente.get("/api/dizimo").json()
    assert padrao["modo"] == "automatico" and padrao["percentual"] == 10 and padrao["valor"] == 0

    # manual sobre a receita, com outro percentual
    r = cliente.put("/api/dizimo", json={"modo": "manual", "base": "receita", "percentual": "12,5"}).json()
    assert (r["modo"], r["base"], r["percentual"]) == ("manual", "receita", 12.5)

    # manual com valor fixo (guarda o percentual de antes)
    r = cliente.put("/api/dizimo", json={"modo": "manual", "base": "valor", "valor": "350,50"}).json()
    assert (r["modo"], r["base"], r["valor"], r["percentual"]) == ("manual", "valor", 350.5, 12.5)
    assert cliente.get("/api/dizimo").json()["valor"] == 350.5

    # voltar ao automático não apaga o que foi escolhido, só muda o modo
    r = cliente.put("/api/dizimo", json={"modo": "automatico"}).json()
    assert r["modo"] == "automatico" and r["valor"] == 350.5


def test_dizimo_rejeita_valores_invalidos(cliente):
    assert cliente.put("/api/dizimo", json={"modo": "manual", "base": "receita", "percentual": 150}).status_code == 400
    assert cliente.put("/api/dizimo", json={"modo": "manual", "base": "valor", "valor": -5}).status_code == 400
    assert cliente.put("/api/dizimo", json={"modo": "sei-la"}).status_code == 400


def _despesas(cliente):
    return [(d["descricao"], d["valor"]) for d in cliente.get("/api/lancamentos/despesas").json()]


def test_dizimo_vira_despesa_sozinho_e_acompanha_as_receitas(cliente):
    assert _despesas(cliente) == []  # sem receita, sem dízimo
    rid = cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": 5200}).json()["id"]
    assert _despesas(cliente) == [("Dízimo", 520)]
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Extra", "valor": 800})
    assert _despesas(cliente) == [("Dízimo", 600)]
    cliente.patch(f"/api/lancamentos/receitas/{rid}", json={"valor": 1000})
    assert _despesas(cliente) == [("Dízimo", 180)]
    cliente.delete(f"/api/lancamentos/receitas/{rid}")
    assert _despesas(cliente) == [("Dízimo", 80)]
    assert cliente.get("/api/painel").json()["resumo"]["despesas_manuais"] == 80


def test_dizimo_manual_tambem_vira_despesa(cliente):
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": 1000})
    cliente.put("/api/dizimo", json={"modo": "manual", "base": "receita", "percentual": 12.5})
    assert _despesas(cliente) == [("Dízimo", 125)]
    cliente.put("/api/dizimo", json={"modo": "manual", "base": "valor", "valor": "333,33"})
    assert _despesas(cliente) == [("Dízimo", 333.33)]
    cliente.put("/api/dizimo", json={"modo": "automatico"})
    assert _despesas(cliente) == [("Dízimo", 100)]


def test_dizimo_aproveita_o_diz_lancado_a_mao_sem_contar_duas_vezes(cliente):
    cliente.post("/api/lancamentos/despesas", json={"descricao": "DIZ.", "valor": 50, "recorrente": True})
    cliente.post("/api/lancamentos/despesas", json={"descricao": "Dizer adeus", "valor": 7})  # não é dízimo
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": 2000})
    assert _despesas(cliente) == [("Dízimo", 200), ("Dizer adeus", 7)]
    assert [d["recorrente"] for d in cliente.get("/api/lancamentos/despesas").json()][0] == 0  # a virada não copia


def test_dizimo_nao_duplica_ao_listar_varias_vezes(cliente):
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": 1000})
    for _ in range(3):
        cliente.get("/api/lancamentos/despesas")
        cliente.get("/api/painel")
    assert _despesas(cliente) == [("Dízimo", 100)]


def test_capital_giro_guarda_historico_e_mexe_so_no_saldo_do_mes(cliente):
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": 1000})
    saldo_antes = cliente.get("/api/painel").json()["resumo"]["saldo"]
    assert cliente.get("/api/capital-giro").json()["saldo"] == 0
    # guardar tira da conta
    assert cliente.post("/api/capital-giro/guardar", json={"valor": 200}).json()["saldo"] == 200
    assert cliente.get("/api/painel").json()["resumo"]["saldo"] == saldo_antes - 200
    # retirar devolve para a conta, sem criar linha em Receitas
    resp = cliente.post("/api/capital-giro/retirar", json={"valor": "50,50"}).json()
    assert resp["saldo"] == 149.5 and resp["efeito_no_mes"] == -149.5
    assert [m["tipo"] for m in resp["movimentos"]] == ["retirada", "guardado"]
    assert [r["descricao"] for r in cliente.get("/api/lancamentos/receitas").json()] == ["Salário"]
    assert cliente.get("/api/painel").json()["resumo"]["saldo"] == saldo_antes - 149.5
    # devolver o que tinha tirado desconta de novo
    cliente.post("/api/capital-giro/guardar", json={"valor": 50.5})
    assert cliente.get("/api/painel").json()["resumo"]["saldo"] == saldo_antes - 200
    assert len(cliente.get("/api/capital-giro").json()["movimentos"]) == 3
    # nada disso entra no dízimo nem nas despesas
    assert _despesas(cliente) == [("Dízimo", 100)]


def test_capital_giro_nao_deixa_retirar_mais_que_o_saldo_nem_valor_zero(cliente):
    cliente.post("/api/capital-giro/guardar", json={"valor": 100})
    assert cliente.post("/api/capital-giro/retirar", json={"valor": 100.01}).status_code == 400
    assert cliente.post("/api/capital-giro/retirar", json={"valor": 0}).status_code == 400
    assert cliente.post("/api/capital-giro/guardar", json={"valor": 0}).status_code == 400
    capital = cliente.get("/api/capital-giro").json()
    assert capital["saldo"] == 100 and len(capital["movimentos"]) == 1


def test_planejamento_mostra_tudo_que_cai_nos_proximos_meses(cliente):
    cliente.post("/api/compras", json={"cartao": "Inter", "item": "Curso", "valor_parcela": 100, "parcelas": "1/2"})
    cliente.post("/api/compras", json={"cartao": "Inter", "item": "Streaming", "valor_parcela": 30,
                                       "parcelas": "1/1", "recorrente": True})
    cliente.post("/api/lancamentos/despesas", json={"descricao": "Aluguel", "valor": 800, "recorrente": True})
    cliente.post("/api/lancamentos/despesas", json={"descricao": "Mercado", "valor": 500})  # à vista: não volta
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": 3000})
    p1, p2 = cliente.get("/api/planejamento").json()["parcelas_futuras"][:2]
    # mês 1: parcela 100 + assinatura 30 + aluguel 800 + dízimo 300
    assert p1["por_cartao"]["Inter"] == 130 and p1["despesas"] == 800 and p1["dizimo"] == 300
    assert p1["total"] == 1230
    assert p2["por_cartao"]["Inter"] == 30 and p2["total"] == 1130  # acabou a parcela do curso


def test_capital_giro_meta_fixa_e_pagar_a_retirada(cliente):
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": 1000})
    base = cliente.get("/api/painel").json()["resumo"]["saldo"]
    assert cliente.put("/api/capital-giro/meta", json={"valor": 1400}).json()["falta"] == 1400
    cliente.post("/api/capital-giro/guardar", json={"valor": 1000})
    r = cliente.post("/api/capital-giro/retirar", json={"valor": 300}).json()
    assert r["saldo"] == 700 and r["meta"] == 1400 and r["falta"] == 700 and r["a_repor"] == 300
    retirada = next(m for m in r["movimentos"] if m["tipo"] == "retirada")
    assert cliente.get("/api/painel").json()["resumo"]["saldo"] == base - 700
    # pagar: some da lista, volta para a reserva e desconta da conta
    r = cliente.post("/api/capital-giro/pagar", json={"id": retirada["id"]}).json()
    assert r["saldo"] == 1000 and r["a_repor"] == 0 and r["falta"] == 400
    assert [m["tipo"] for m in r["movimentos"]] == ["guardado", "guardado"]
    assert cliente.get("/api/painel").json()["resumo"]["saldo"] == base - 1000  # -1000 guardado; a retirada (+300) e a reposição (-300) se anulam
    # não dá para pagar duas vezes
    assert cliente.post("/api/capital-giro/pagar", json={"id": retirada["id"]}).status_code == 400
    assert cliente.put("/api/capital-giro/meta", json={"valor": -5}).status_code == 400


def test_painel_avisa_quando_ha_capital_de_giro_a_repor(cliente):
    assert cliente.get("/api/painel").json()["capital_giro_a_repor"] == 0
    cliente.post("/api/capital-giro/guardar", json={"valor": 500})
    cliente.post("/api/capital-giro/retirar", json={"valor": 120})
    painel = cliente.get("/api/painel").json()
    assert painel["capital_giro_a_repor"] == 120 and painel["capital_giro"] == 380


def test_capital_giro_excluir_retirada_apaga_sem_devolver_a_reserva(cliente):
    cliente.post("/api/lancamentos/receitas", json={"descricao": "Salário", "valor": 1000})
    cliente.post("/api/capital-giro/guardar", json={"valor": 400})
    antes = cliente.get("/api/painel").json()["resumo"]["saldo"]
    r = cliente.post("/api/capital-giro/retirar", json={"valor": 150}).json()
    assert r["saldo"] == 250 and r["a_repor"] == 150
    retirada = next(m for m in r["movimentos"] if m["tipo"] == "retirada")
    r = cliente.post("/api/capital-giro/excluir", json={"id": retirada["id"]}).json()
    assert r["saldo"] == 250 and r["a_repor"] == 0 and [m["tipo"] for m in r["movimentos"]] == ["guardado"]
    assert cliente.get("/api/painel").json()["resumo"]["saldo"] == antes
    assert cliente.post("/api/capital-giro/excluir", json={"id": retirada["id"]}).status_code == 400


def test_planejamento_soma_despesa_parcelada_ate_a_ultima_parcela(cliente):
    cliente.post("/api/lancamentos/despesas", json={"descricao": "Celular (6/8)", "valor": 397})
    cliente.post("/api/lancamentos/despesas", json={"descricao": "Uber", "valor": 14})
    meses = cliente.get("/api/planejamento").json()["parcelas_futuras"]
    assert [m["despesas"] for m in meses[:3]] == [397, 397, 0]


def test_caixinha_soma_por_pessoa(cliente):
    cliente.post("/api/caixinhas", json={"dono": "Eu", "nome": "Casal", "valor": 100})
    cid = cliente.get("/api/caixinhas").json()["caixinhas"][0]["id"]
    url = f"/api/caixinhas/{cid}"
    cliente.post(f"{url}/guardar", json={"valor": 50, "pessoa": "Ainoa"})
    cliente.post(f"{url}/guardar", json={"valor": 80, "pessoa": "Rafael"})
    cliente.post(f"{url}/guardar", json={"valor": 20, "pessoa": "ainoa"})
    assert cliente.post(f"{url}/retirar", json={"valor": 71, "pessoa": "Ainoa"}).status_code == 400
    assert cliente.post(f"{url}/retirar", json={"valor": 101}).status_code == 400  # só há 100 sem pessoa
    assert cliente.post(f"{url}/retirar", json={"valor": 30, "pessoa": "Rafael"}).json()["valor"] == 220
    caixa = cliente.get("/api/caixinhas").json()["caixinhas"][0]
    assert caixa["pessoas"] == [{"pessoa": "Ainoa", "total": 70}, {"pessoa": "Rafael", "total": 50},
                                {"pessoa": "Sem pessoa", "total": 100}]
    assert cliente.get(f"{url}/historico").json()[0]["pessoa"] == "Rafael"


def test_apagar_caixinha_leva_o_historico(cliente):
    cliente.post("/api/caixinhas", json={"dono": "Eu", "nome": "Fica", "valor": 10})
    cliente.post("/api/caixinhas", json={"dono": "Eu", "nome": "Sai", "valor": 20})
    ids = {c["nome"]: c["id"] for c in cliente.get("/api/caixinhas").json()["caixinhas"]}
    assert cliente.delete(f"/api/caixinhas/{ids['Sai']}").json() == {"ok": True}
    assert [c["nome"] for c in cliente.get("/api/caixinhas").json()["caixinhas"]] == ["Fica"]
    assert cliente.get(f"/api/caixinhas/{ids['Sai']}/historico").json() == []
    assert len(cliente.get(f"/api/caixinhas/{ids['Fica']}/historico").json()) == 1
    assert cliente.delete(f"/api/caixinhas/{ids['Sai']}").status_code == 400
