"""Leitura das contas do dono do app no Pluggy (https://docs.pluggy.ai), para conferir transações.

Quase tudo é SOMENTE LEITURA: o POST /auth só troca as credenciais por uma chave temporária.
A única exceção é atualizar(), que pede ao Pluggy uma nova sincronização (PATCH /items/{id}, corpo
vazio). Nada aqui cria, apaga ou muda dados no Pluggy, e nada é gravado no banco do app.

As credenciais vêm só das variáveis de ambiente e nunca aparecem em respostas, erros ou logs.
"""
import hashlib
import os
import re
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests

URL = "https://api.pluggy.ai"
ESPERA = 10               # segundos por chamada (o Vercel corta a requisição em 30 s)
VALIDADE_CHAVE = 110 * 60  # o apiKey vale 2 h; troca um pouco antes
BANCOS = {"Inter": r"\binter\b", "Nubank": r"\b(nubank|nu pagamentos|nu)\b"}
TIPOS_CONTA = {"BANK": "conta", "CREDIT": "cartão"}

_chave = {"dono": None, "valor": None, "ate": 0.0}


class ErroPluggy(ValueError):
    """Erro com mensagem pronta para o usuário (sem credenciais)."""


class ErroDoRecurso(ErroPluggy):
    """Problema em um item ou conta específica: os outros continuam sendo lidos."""

    def __init__(self, mensagem: str, status: int = 0):
        super().__init__(mensagem)
        self.status = status


# ----- configuração e chamadas -----

def _variavel(nome: str) -> str:
    valor = (os.environ.get(nome) or "").strip()
    if not valor:
        raise ErroPluggy(f"Falta configurar a variável de ambiente {nome}.")
    return valor


def _itens() -> list[str]:
    ids = [i.strip() for i in _variavel("PLUGGY_ITEM_IDS").split(",") if i.strip()]
    if not ids:
        raise ErroPluggy("PLUGGY_ITEM_IDS está vazia: informe os itemIds separados por vírgula.")
    return list(dict.fromkeys(ids))


def _enviar(metodo: str, caminho: str, **extras):
    try:
        return requests.request(metodo, URL + caminho, timeout=ESPERA, **extras)
    except requests.RequestException:
        raise ErroPluggy("Não consegui falar com o Pluggy (fora do ar ou sem rede). "
                         "Tente de novo em instantes.") from None


def _corpo(resposta) -> dict:
    try:
        corpo = resposta.json()
    except ValueError:
        return {}
    return corpo if isinstance(corpo, dict) else {}


def _erro(resposta) -> ErroPluggy:
    status = resposta.status_code
    codigo = str(_corpo(resposta).get("codeDescription") or "")
    if codigo == "CLIENT_SECRET_EXPIRED":
        return ErroPluggy("O client secret do Pluggy venceu. Gere um novo no painel do Pluggy e "
                          "atualize PLUGGY_CLIENT_SECRET.")
    if codigo == "CLIENT_IP_NOT_ALLOWED":
        return ErroPluggy("O Pluggy recusou o endereço de IP do servidor: desative a lista de IPs "
                          "permitidos no painel do Pluggy (a Vercel não tem IP fixo).")
    if status == 401:
        return ErroPluggy("O Pluggy recusou as credenciais. Confira PLUGGY_CLIENT_ID e PLUGGY_CLIENT_SECRET.")
    if status == 429:
        return ErroPluggy("Muitas consultas ao Pluggy. Espere um minuto e tente de novo.")
    if status >= 500:
        return ErroPluggy(f"O Pluggy está com problemas no momento (erro {status}). Tente mais tarde.")
    detalhe = f" {codigo}" if codigo else ""
    return ErroDoRecurso(f"O Pluggy recusou a consulta (erro {status}{detalhe}).", status)


def _api_key(renovar: bool = False) -> str:
    cliente, segredo = _variavel("PLUGGY_CLIENT_ID"), _variavel("PLUGGY_CLIENT_SECRET")
    dono = hashlib.sha256(f"{cliente}\n{segredo}".encode()).hexdigest()
    if not renovar and _chave["dono"] == dono and time.monotonic() < _chave["ate"]:
        return _chave["valor"]
    resposta = _enviar("POST", "/auth", json={"clientId": cliente, "clientSecret": segredo})
    if resposta.status_code in (400, 401, 403):
        erro = _erro(resposta)
        if isinstance(erro, ErroDoRecurso):
            erro = ErroPluggy("O Pluggy recusou as credenciais. Confira PLUGGY_CLIENT_ID e PLUGGY_CLIENT_SECRET.")
        raise erro
    valor = _corpo(resposta).get("apiKey") if resposta.status_code == 200 else None
    if not valor:
        raise _erro(resposta) if resposta.status_code != 200 else ErroPluggy("O Pluggy não devolveu a chave de acesso.")
    _chave.update(dono=dono, valor=valor, ate=time.monotonic() + VALIDADE_CHAVE)
    return valor


def _com_chave(metodo: str, caminho: str, **extras):
    resposta = _enviar(metodo, caminho, headers={"X-API-KEY": _api_key()}, **extras)
    if resposta.status_code in (401, 403):  # a chave pode ter vencido antes da hora: tenta uma nova
        resposta = _enviar(metodo, caminho, headers={"X-API-KEY": _api_key(renovar=True)}, **extras)
    return resposta


def _get(caminho: str) -> dict:
    resposta = _com_chave("GET", caminho)
    if resposta.status_code != 200:
        raise _erro(resposta)
    return _corpo(resposta)


def _paginas(caminho: str, **parametros) -> list[dict]:
    """Endpoints com page/totalPages (contas e faturas)."""
    resultados, pagina = [], 1
    while True:
        dados = _get(f"{caminho}?{urlencode({**parametros, 'page': pagina})}")
        resultados += dados.get("results") or []
        if pagina >= (dados.get("totalPages") or 1):
            return resultados
        pagina += 1


def _por_cursor(caminho: str, **parametros) -> list[dict]:
    """GET /v2/transactions: segue o campo next até acabar.
    A API rejeita parâmetro desconhecido, então não envie page nem pageSize aqui."""
    consulta, vistos, resultados = urlencode(parametros), set(), []
    while consulta not in vistos:
        vistos.add(consulta)
        dados = _get(f"{caminho}?{consulta}")
        resultados += dados.get("results") or []
        proximo = dados.get("next")
        if not proximo:
            return resultados
        # Só a query string é aproveitada: a chave nunca é enviada para outro endereço.
        consulta = proximo.split("?", 1)[-1]
    raise ErroPluggy("O Pluggy repetiu a mesma página de transações; tente de novo.")


# ----- leitura -----

def _fuso():
    try:
        return ZoneInfo(os.environ.get("FINANCAS_FUSO") or "America/Sao_Paulo")
    except (KeyError, ValueError):  # Windows sem a base de fusos: horário de Brasília (sem verão)
        return timezone(timedelta(hours=-3))


def _data(texto) -> str | None:
    """Data AAAA-MM-DD no fuso do app. Meia-noite UTC é só uma data (converter tiraria um dia)."""
    if not texto:
        return None
    texto = str(texto)
    if len(texto) <= 10 or re.match(r"^\d{4}-\d\d-\d\dT00:00(:00(\.0+)?)?(Z|\+00:00)?$", texto):
        return texto[:10]
    momento = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    if momento.tzinfo:
        momento = momento.astimezone(_fuso())
    return momento.date().isoformat()


def _sem_acento(texto) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower())
                   if not unicodedata.combining(c))


def _banco(item: dict, contas: list[dict]) -> str:
    """'Inter' ou 'Nubank' pelo nome do conector (ou das contas, em conectores agregadores)."""
    conector = (item.get("connector") or {}).get("name") or ""
    for textos in ([conector], [f"{c.get('name')} {c.get('marketingName')}" for c in contas]):
        for banco, padrao in BANCOS.items():
            if any(re.search(padrao, _sem_acento(t)) for t in textos):
                return banco
    return conector or "Desconhecido"


def _item(item_id: str) -> tuple[dict, list[dict]]:
    try:
        item = _get(f"/items/{item_id}")
        return item, _paginas("/accounts", itemId=item_id)
    except ErroDoRecurso as erro:
        if erro.status == 404:
            raise ErroDoRecurso(f"Item {item_id} não encontrado no Pluggy. Confira PLUGGY_ITEM_IDS.") from None
        raise


def _fatura(bruta: dict) -> dict:
    return {"id": bruta.get("id"),
            "fechamento": _data(bruta.get("billClosingDate")),
            "vencimento": _data(bruta.get("dueDate")),
            "valor": bruta.get("totalAmount"),
            "pagamento_minimo": bruta.get("minimumPaymentAmount"),
            "moeda": bruta.get("totalAmountCurrencyCode")}


def _conta(bruta: dict) -> dict:
    tipo = TIPOS_CONTA.get(bruta.get("type"), bruta.get("type"))
    conta = {"id": bruta.get("id"), "tipo": tipo,
             "nome": bruta.get("marketingName") or bruta.get("name"),
             "moeda": bruta.get("currencyCode")}
    if bruta.get("type") != "CREDIT":
        return {**conta, "saldo": bruta.get("balance")}
    credito = bruta.get("creditData") or {}
    conta.update(saldo_total=bruta.get("balance"),
                 limite=credito.get("creditLimit"),
                 limite_disponivel=credito.get("availableCreditLimit"),
                 ciclo_atual={"fechamento": _data(credito.get("balanceCloseDate")),
                              "vencimento": _data(credito.get("balanceDueDate"))})
    try:
        faturas = sorted((_fatura(f) for f in _paginas("/bills", accountId=bruta.get("id"))),
                         key=lambda f: f["vencimento"] or "", reverse=True)
    except ErroDoRecurso as erro:
        return {**conta, "faturas": [], "aviso": f"Não consegui ler as faturas: {erro}"}
    conta["faturas"] = faturas
    if not faturas:
        conta["aviso"] = ("O Pluggy não devolveu faturas para este cartão. saldo_total é o total "
                          "devido (inclui parcelas), não a fatura do mês.")
    return conta


def contas() -> dict:
    """Itens configurados, com as contas e (nos cartões) as faturas."""
    itens = []
    for item_id in _itens():
        try:
            item, brutas = _item(item_id)
        except ErroDoRecurso as erro:
            itens.append({"item_id": item_id, "erro": str(erro)})
            continue
        resumo = {"item_id": item_id,
                  "banco": _banco(item, brutas),
                  "conector": (item.get("connector") or {}).get("name"),
                  "status": item.get("status"),
                  "status_da_sincronizacao": item.get("executionStatus"),
                  "ultima_atualizacao": item.get("lastUpdatedAt")}
        problema = item.get("error")
        if problema:
            resumo["problema"] = problema.get("message") or problema.get("code")
        resumo["contas"] = [_conta(c) for c in brutas]
        itens.append(resumo)
    return {"itens": itens,
            "observacao": "Nos cartões, 'faturas' traz o valor de cada fatura; 'saldo_total' é tudo "
                          "o que se deve no cartão. A fatura ainda aberta pode não estar na lista. "
                          "Os dados são os da última atualização de cada item."}


def _transacao(bruta: dict, banco: str, conta: dict) -> dict:
    valor = bruta.get("amount") or 0
    moeda = bruta.get("currencyCode") or "BRL"
    # No cartão o sinal manda (positivo = compra); na conta vale o type (DEBIT = saiu).
    if conta.get("type") == "CREDIT":
        debito = valor > 0 if valor else bruta.get("type") == "DEBIT"
    else:
        debito = bruta.get("type") == "DEBIT" if bruta.get("type") else valor < 0
    estrangeira = moeda != "BRL"
    convertido = bruta.get("amountInAccountCurrency") if estrangeira else valor
    pagamento = bruta.get("paymentData") or {}
    outro = pagamento.get("receiver" if debito else "payer") or {}
    cartao = bruta.get("creditCardMetadata") or {}
    parcela, parcelas = cartao.get("installmentNumber"), cartao.get("totalInstallments")
    saida = {"id": bruta.get("id"),
             "banco": banco,
             "tipo_conta": TIPOS_CONTA.get(conta.get("type"), conta.get("type")),
             "data": _data(bruta.get("date")),
             "descricao": bruta.get("description") or bruta.get("descriptionRaw"),
             "valor": None if convertido is None else round(abs(convertido), 2),
             "natureza": "débito" if debito else "crédito",
             "categoria": bruta.get("category"),
             "nome": outro.get("name"),
             "parcela": f"{parcela}/{parcelas}" if parcela and parcelas and parcelas > 1 else None,
             "pendente": bruta.get("status") == "PENDING"}
    if estrangeira:
        saida["moeda_original"] = moeda
        saida["valor_original"] = round(abs(valor), 2)
        if convertido is None:
            saida["aviso"] = "O Pluggy não informou o valor em reais desta transação."
    return saida


def _periodo(de: str, ate: str) -> tuple[date, date]:
    datas = []
    for nome, texto in (("de", de), ("ate", ate)):
        try:
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", (texto or "").strip()):
                raise ValueError
            datas.append(date.fromisoformat(texto.strip()))
        except ValueError:
            raise ErroPluggy(f"Data '{nome}' inválida: use AAAA-MM-DD.") from None
    if datas[0] > datas[1]:
        raise ErroPluggy("A data 'de' é posterior à data 'ate'.")
    return datas[0], datas[1]


def _banco_alvo(banco: str) -> str | None:
    alvo = next((b for b in BANCOS if b.lower() == (banco or "").strip().lower()), None)
    if (banco or "").strip() and not alvo:
        raise ErroPluggy("Banco inválido: use 'Inter', 'Nubank' ou deixe vazio.")
    return alvo


def transacoes(de: str, ate: str, banco: str = "") -> dict:
    """Transações de todas as contas no período (datas inclusivas), da mais antiga para a mais nova."""
    inicio, fim = _periodo(de, ate)
    alvo = _banco_alvo(banco)
    lista, avisos, encontrados, lidos, completo = [], [], [], 0, True
    for item_id in _itens():
        try:
            item, brutas = _item(item_id)
        except ErroDoRecurso as erro:
            avisos.append(str(erro))
            completo = False
            continue
        nome = _banco(item, brutas)
        encontrados.append(nome)
        if alvo and nome != alvo:
            continue
        lidos += 1
        if item.get("status") != "UPDATED":
            avisos.append(f"{nome}: item com status {item.get('status')}; os dados podem estar "
                          f"desatualizados (última atualização: {item.get('lastUpdatedAt')}).")
        for conta in brutas:
            try:
                # Um dia a mais no fim: a data vem em UTC e o corte certo é feito logo abaixo.
                resultado = _por_cursor("/v2/transactions", accountId=conta.get("id"),
                                        dateFrom=inicio.isoformat(),
                                        dateTo=(fim + timedelta(days=1)).isoformat())
            except ErroDoRecurso as erro:
                avisos.append(f"{nome}, conta {conta.get('name')}: {erro}")
                completo = False
                continue
            for bruta in resultado:
                t = _transacao(bruta, nome, conta)
                if t["data"] and inicio.isoformat() <= t["data"] <= fim.isoformat():
                    lista.append(t)
    if not lidos:
        if alvo and encontrados:
            avisos.append(f"Nenhum item é do {alvo}. Bancos encontrados: {', '.join(encontrados)}.")
        raise ErroPluggy(" ".join(avisos) or "Nenhum item para consultar.")
    lista.sort(key=lambda t: (t["data"], t["banco"], t["id"] or ""))
    return {"transacoes": lista, "quantidade": len(lista),
            "completo": completo,
            "avisos": avisos}


# ----- pedido de atualização (a única chamada que não é leitura) -----

def _pedir_atualizacao(item_id: str) -> dict:
    """PATCH /items/{id} com corpo vazio: o Pluggy sincroniza de novo com as credenciais guardadas.
    Recusa do Pluggy volta com a mensagem dele como veio (ex.: item do MeuPluggy, limite de
    frequência, atualização já em andamento)."""
    resposta = _com_chave("PATCH", f"/items/{item_id}", json={})
    corpo = _corpo(resposta)
    if resposta.status_code == 200:
        problema = corpo.get("error") or {}
        saida = {"pedido_aceito": True,
                 "status": corpo.get("status"),
                 "status_da_sincronizacao": corpo.get("executionStatus"),
                 "ultima_atualizacao": corpo.get("lastUpdatedAt")}
        if problema:
            saida["erro"] = problema.get("message") or problema.get("code")
        return saida
    if resposta.status_code in (401, 403):
        raise ErroPluggy("O Pluggy recusou as credenciais. Confira PLUGGY_CLIENT_ID e PLUGGY_CLIENT_SECRET.")
    mensagem = corpo.get("message")
    return {"pedido_aceito": False,
            "status": None,
            "http": resposta.status_code,
            "codigo": corpo.get("codeDescription") or corpo.get("code"),
            "erro": str(mensagem) if mensagem else str(_erro(resposta))}


def atualizar(banco: str = "") -> dict:
    """Pede ao Pluggy para sincronizar de novo os itens (todos, ou só os do banco informado)."""
    alvo = _banco_alvo(banco)
    itens, encontrados = [], []
    for item_id in _itens():
        try:
            item, brutas = _item(item_id)
        except ErroDoRecurso as erro:
            itens.append({"item_id": item_id, "banco": None, "pedido_aceito": False,
                          "status": None, "erro": str(erro)})
            continue
        nome = _banco(item, brutas)
        encontrados.append(nome)
        if alvo and nome != alvo:
            continue
        itens.append({"item_id": item_id, "banco": nome, **_pedir_atualizacao(item_id)})
    if alvo and not any(i["banco"] == alvo for i in itens):
        raise ErroPluggy(f"Nenhum item é do {alvo}. Bancos encontrados: "
                         f"{', '.join(encontrados) or 'nenhum'}.")
    return {"itens": itens,
            "observacao": "A sincronização roda em segundo plano no Pluggy. Confira em alguns "
                          "minutos com pluggy_contas (ultima_atualizacao). Itens do conector "
                          "MeuPluggy costumam ser recusados: o próprio MeuPluggy os atualiza "
                          "uma vez por dia."}
