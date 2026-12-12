"""Ferramentas do Pluggy com respostas simuladas: nenhuma chamada sai para a internet."""
import json
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from controle_financeiro.dados.banco import criar_banco
from controle_financeiro.dados.contexto import desfazer_financas_remoto, usar_financas_remoto
from controle_financeiro.nucleo import pluggy
from controle_financeiro.nucleo.servico import Financas
from controle_financeiro.servidor_claude.remoto import registrar_mcp, validar_token_supabase

servidor = pytest.importorskip("controle_financeiro.servidor_claude.servidor")

SEGREDO = "segredo-que-nao-pode-vazar"


class Resposta:
    def __init__(self, status, corpo):
        self.status_code, self._corpo = status, corpo

    def json(self):
        return self._corpo


def _t(id_, data, valor, tipo="DEBIT", **extras):
    return {"id": id_, "date": data, "description": id_, "amount": valor, "type": tipo,
            "currencyCode": "BRL", "status": "POSTED", **extras}


class PluggyFalso:
    def __init__(self):
        self.chamadas = []
        self.falha = {}  # caminho -> Resposta
        self.falha_patch = {}  # caminho -> Resposta (só para PATCH)
        self.corpos_patch = []

    def __call__(self, metodo, url, timeout, headers=None, json=None):
        partes = urlsplit(url)
        consulta = {k: v[0] for k, v in parse_qs(partes.query).items()}
        self.chamadas.append((metodo, partes.path, consulta))
        assert partes.netloc == "api.pluggy.ai" and timeout
        if partes.path in self.falha:
            return self.falha[partes.path]
        if partes.path == "/auth":
            return Resposta(200, {"apiKey": "chave-temporaria"})
        assert headers == {"X-API-KEY": "chave-temporaria"}
        if metodo == "PATCH":
            assert partes.path.startswith("/items/") and not partes.query
            self.corpos_patch.append(json)
            return self.falha_patch.get(partes.path) or Resposta(
                200, {"status": "UPDATING", "executionStatus": "CREATED",
                      "lastUpdatedAt": "2026-12-09T10:00:00Z", "error": None})
        assert metodo == "GET"
        if partes.path.startswith("/items/"):
            nome = {"i-inter": "Banco Inter", "i-nu": "Nubank"}[partes.path.split("/")[-1]]
            return Resposta(200, {"connector": {"name": nome}, "status": "UPDATED",
                                  "executionStatus": "SUCCESS", "lastUpdatedAt": "2026-12-09T10:00:00Z"})
        if partes.path == "/accounts":
            if consulta["itemId"] == "i-inter":
                contas = [{"id": "conta", "type": "BANK", "name": "Conta", "balance": 100.0}]
            else:
                contas = [{"id": "cartao", "type": "CREDIT", "name": "Roxo", "balance": 3000.0,
                           "creditData": {"balanceCloseDate": "2026-12-20", "balanceDueDate": "2026-12-27"}}]
            return Resposta(200, {"results": contas, "totalPages": 1})
        if partes.path == "/bills":
            return Resposta(200, {"totalPages": 1, "results": [
                {"id": "f1", "dueDate": "2026-12-27T00:00:00", "billClosingDate": "2026-12-20T00:00:00",
                 "totalAmount": 800.0}]})
        assert partes.path == "/v2/transactions" and "pageSize" not in consulta and "page" not in consulta
        if consulta["accountId"] == "conta":
            if "after" not in consulta:
                return Resposta(200, {"next": "?accountId=conta&after=abc", "results": [
                    _t("pix-saiu", "2026-12-05T00:00:00Z", -50.0,
                       paymentData={"receiver": {"name": "Maria"}, "payer": {"name": "Eu"}})]})
            return Resposta(200, {"next": None, "results": [
                _t("pix-entrou", "2026-12-01T00:00:00Z", 80.0, "CREDIT",
                   paymentData={"payer": {"name": "João"}}),
                _t("fora", "2026-12-11T00:00:00Z", -1.0),
                _t("virada-utc", "2026-12-11T01:30:00Z", -2.0)]})
        return Resposta(200, {"next": None, "results": [
            _t("dolar", "2026-12-02T00:00:00Z", 10.0, "CREDIT", currencyCode="USD",
               amountInAccountCurrency=55.5,
               creditCardMetadata={"installmentNumber": 2, "totalInstallments": 3}),
            _t("estorno", "2026-12-03T00:00:00Z", -20.0, "CREDIT")]})


@pytest.fixture
def falso(monkeypatch, tmp_path):
    for nome, valor in (("PLUGGY_CLIENT_ID", "id-cliente"), ("PLUGGY_CLIENT_SECRET", SEGREDO),
                        ("PLUGGY_ITEM_IDS", "i-inter, i-nu"), ("PLUGGY_EMAIL", "dono@exemplo.com")):
        monkeypatch.setenv(nome, valor)
    f = PluggyFalso()
    monkeypatch.setattr(pluggy.requests, "request", f)
    monkeypatch.setattr(pluggy, "_chave", {"dono": None, "valor": None, "ate": 0.0})
    app = Financas(criar_banco("teste"), pasta_backups=tmp_path)
    monkeypatch.setattr(servidor, "fin", lambda: app)
    f.app = app
    return f


def test_contas_separa_fatura_do_saldo_total(falso):
    r = servidor.pluggy_contas()
    inter, nubank = r["itens"]
    assert inter["banco"] == "Inter" and inter["contas"][0]["saldo"] == 100.0
    cartao = nubank["contas"][0]
    assert cartao["saldo_total"] == 3000.0 and cartao["faturas"][0]["valor"] == 800.0
    assert cartao["faturas"][0]["fechamento"] == "2026-12-20"
    assert cartao["ciclo_atual"]["vencimento"] == "2026-12-27"
    assert "chave-temporaria" not in json.dumps(r) and SEGREDO not in json.dumps(r)


def test_transacoes_pagina_converte_moeda_e_ordena(falso):
    r = servidor.pluggy_transacoes("2026-12-01", "2026-12-10")
    por_id = {t["id"]: t for t in r["transacoes"]}
    assert [t["id"] for t in r["transacoes"]] == ["pix-entrou", "dolar", "estorno", "pix-saiu", "virada-utc"]
    assert r["completo"] and r["avisos"] == []
    assert por_id["virada-utc"]["data"] == "2026-12-10"  # 22h30 em São Paulo
    assert por_id["pix-saiu"]["natureza"] == "débito" and por_id["pix-saiu"]["nome"] == "Maria"
    assert por_id["pix-entrou"]["natureza"] == "crédito" and por_id["pix-entrou"]["nome"] == "João"
    dolar = por_id["dolar"]
    assert dolar["valor"] == 55.5 and dolar["valor_original"] == 10.0 and dolar["moeda_original"] == "USD"
    assert dolar["natureza"] == "débito" and dolar["parcela"] == "2/3" and dolar["tipo_conta"] == "cartão"
    assert por_id["estorno"]["natureza"] == "crédito" and por_id["estorno"]["valor"] == 20.0


def test_filtro_de_banco_e_chave_reaproveitada_so_com_leitura(falso):
    r = servidor.pluggy_transacoes("2026-12-01", "2026-12-10", "nubank")
    assert {t["banco"] for t in r["transacoes"]} == {"Nubank"}
    servidor.pluggy_contas()
    assert [c[1] for c in falso.chamadas].count("/auth") == 1
    assert {(m, p == "/auth") for m, p, _ in falso.chamadas} == {("POST", True), ("GET", False)}


@pytest.mark.parametrize("de, ate, banco", [("01/12/2026", "2026-12-10", ""),
                                            ("2026-12-10", "2026-12-01", ""),
                                            ("2026-12-01", "2026-12-10", "Itaú")])
def test_parametros_invalidos(falso, de, ate, banco):
    with pytest.raises(ValueError):
        servidor.pluggy_transacoes(de, ate, banco)
    assert falso.chamadas == []


def test_credencial_faltando(falso, monkeypatch):
    monkeypatch.delenv("PLUGGY_CLIENT_SECRET")
    with pytest.raises(ValueError, match="PLUGGY_CLIENT_SECRET"):
        servidor.pluggy_contas()


@pytest.mark.parametrize("status, trecho", [(401, "credenciais"), (503, "problemas"), (429, "Muitas")])
def test_erros_do_pluggy_sem_expor_as_chaves(falso, status, trecho):
    falso.falha["/auth"] = Resposta(status, {"message": SEGREDO})
    with pytest.raises(ValueError, match=trecho) as erro:
        servidor.pluggy_contas()
    assert SEGREDO not in str(erro.value)


def test_pluggy_fora_do_ar(falso, monkeypatch):
    def cair(*a, **k):
        raise requests.ConnectionError(SEGREDO)

    monkeypatch.setattr(pluggy.requests, "request", cair)
    with pytest.raises(ValueError, match="fora do ar") as erro:
        servidor.pluggy_contas()
    assert SEGREDO not in str(erro.value)


def test_item_nao_encontrado_nao_derruba_os_outros(falso):
    falso.falha["/items/i-inter"] = Resposta(404, {"codeDescription": "ITEM_NOT_FOUND"})
    assert "não encontrado" in servidor.pluggy_contas()["itens"][0]["erro"]
    r = servidor.pluggy_transacoes("2026-12-01", "2026-12-10")
    assert not r["completo"] and "não encontrado" in r["avisos"][0]


@pytest.mark.parametrize("email", ["outra@exemplo.com", ""])
def test_pela_internet_so_o_dono_le(falso, email):
    ficha = usar_financas_remoto(falso.app, email)
    try:
        with pytest.raises(ValueError, match="não tem acesso"):
            servidor.pluggy_contas()
    finally:
        desfazer_financas_remoto(ficha)
    assert falso.chamadas == []


def test_pela_internet_o_dono_le_e_sem_pluggy_email_ninguem(falso, monkeypatch):
    ficha = usar_financas_remoto(falso.app, "Dono@Exemplo.com")
    try:
        assert servidor.pluggy_contas()["itens"]
        monkeypatch.delenv("PLUGGY_EMAIL")
        with pytest.raises(ValueError, match="PLUGGY_EMAIL"):
            servidor.pluggy_contas()
    finally:
        desfazer_financas_remoto(ficha)


@pytest.mark.parametrize("resposta, esperado", [
    (Resposta(200, {"email": "dono@exemplo.com"}), "dono@exemplo.com"),
    (Resposta(200, {}), True),
    (Resposta(401, {}), False)])
def test_validacao_do_token_devolve_o_email(monkeypatch, resposta, esperado):
    monkeypatch.setattr(requests, "get", lambda *a, **k: resposta)
    assert validar_token_supabase("https://abc.supabase.co", "chave")("token") == esperado


@pytest.mark.parametrize("usuario, liberado", [("dono@exemplo.com", True), (True, False)])
def test_pelo_api_mcp_o_email_chega_a_ferramenta(falso, usuario, liberado):
    site = FastAPI()
    registrar_mcp(site, lambda token: falso.app, lambda token: usuario)
    resposta = TestClient(site).post(
        "/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": "pluggy_contas", "arguments": {}}},
        headers={"Accept": "application/json, text/event-stream", "Authorization": "Bearer t"})
    resultado = resposta.json()["result"]
    assert resultado.get("isError", False) is not liberado
    assert ("não tem acesso" in resultado["content"][0]["text"]) is not liberado


def _patches(falso):
    return [p for m, p, _ in falso.chamadas if m == "PATCH"]


def test_atualizar_pede_sincronizacao_dos_dois_com_corpo_vazio(falso):
    r = servidor.pluggy_atualizar()
    assert [(i["banco"], i["pedido_aceito"], i["status"]) for i in r["itens"]] == [
        ("Inter", True, "UPDATING"), ("Nubank", True, "UPDATING")]
    assert _patches(falso) == ["/items/i-inter", "/items/i-nu"] and falso.corpos_patch == [{}, {}]
    assert "erro" not in r["itens"][0]
    assert "chave-temporaria" not in json.dumps(r) and SEGREDO not in json.dumps(r)


def test_atualizar_so_um_banco(falso):
    r = servidor.pluggy_atualizar("nubank")
    assert [i["banco"] for i in r["itens"]] == ["Nubank"] and _patches(falso) == ["/items/i-nu"]


def test_recusa_do_meupluggy_volta_como_veio_e_nao_para_o_outro(falso):
    falso.falha_patch["/items/i-inter"] = Resposta(
        400, {"code": 400, "codeDescription": "MEU_PLUGGY_ITEM_UPDATE_NOT_ALLOWED",
              "message": "MeuPluggy item cant be updated"})
    falso.falha_patch["/items/i-nu"] = Resposta(
        409, {"codeDescription": "CLIENT_IS_UPDATING_BEFORE_ALLOWED_FREQUENCY",
              "message": "Client updates on this item are allowed at most every 8 hours"})
    inter, nubank = servidor.pluggy_atualizar()["itens"]
    assert inter == {"item_id": "i-inter", "banco": "Inter", "pedido_aceito": False, "status": None,
                     "http": 400, "codigo": "MEU_PLUGGY_ITEM_UPDATE_NOT_ALLOWED",
                     "erro": "MeuPluggy item cant be updated"}
    assert nubank["http"] == 409 and nubank["erro"].startswith("Client updates on this item")


def test_atualizar_item_com_erro_de_login(falso):
    falso.falha_patch["/items/i-nu"] = Resposta(200, {
        "status": "LOGIN_ERROR", "executionStatus": "USER_AUTHORIZATION_EXPIRED",
        "error": {"code": "USER_AUTHORIZATION_EXPIRED", "message": "Autorização vencida"}})
    nubank = servidor.pluggy_atualizar("Nubank")["itens"][0]
    assert nubank["status"] == "LOGIN_ERROR" and nubank["erro"] == "Autorização vencida"


def test_atualizar_credenciais_recusadas_sem_expor_as_chaves(falso):
    falso.falha_patch["/items/i-inter"] = Resposta(401, {"message": SEGREDO})
    with pytest.raises(ValueError, match="credenciais") as erro:
        servidor.pluggy_atualizar("Inter")
    assert SEGREDO not in str(erro.value)


def test_atualizar_banco_invalido_nao_chama_o_pluggy(falso):
    with pytest.raises(ValueError, match="Banco inválido"):
        servidor.pluggy_atualizar("Itaú")
    assert falso.chamadas == []


def test_pela_internet_so_o_dono_atualiza(falso):
    ficha = usar_financas_remoto(falso.app, "outra@exemplo.com")
    try:
        with pytest.raises(ValueError, match="não tem acesso"):
            servidor.pluggy_atualizar()
    finally:
        desfazer_financas_remoto(ficha)
    assert falso.chamadas == []
