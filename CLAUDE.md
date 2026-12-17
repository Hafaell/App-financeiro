# CLAUDE.md

Guia para a IA que trabalha neste repositório.

## O projeto

Site do Rafael para controlar cartões de crédito, empréstimos feitos com o cartão para outras pessoas, receitas, despesas e caixinhas. Dados no Supabase (PostgreSQL), isolados por conta (`user_id` + RLS).

Os mesmos dados são usados pelo site (`web/` + API) e pelo Claude, via servidor MCP `controle-financeiro`.

**Idioma:** código, interface, mensagens, comentários e commits em português do Brasil, com acentos. Valores no formato R$ 1.250,50.

## Regras de domínio

- **Compra:** lançamento de cartão (Inter, Nubank; cadastráveis) num mês, com `parcelas` (`3/12`; vazio = 1/1) e `valor_parcela`.
- **Empréstimo:** compra com `pessoa` preenchida. `pessoa` vazia ou "." é do próprio Rafael ("meu cartão"). **Pagamento** é o que a pessoa devolveu e abate o "em aberto".
- **Recorrente:** continua no mês seguinte sem avançar parcela. Não é empréstimo.
- **Data da compra (`data_compra`):** dia em que a compra (ou a despesa de débito/Pix) foi feita, opcional; `data_lancamento` é o dia em que entrou no app. Coluna do script `10_data_compra.sql`: quando vazia, fica fora dos INSERT/UPDATE, para o app funcionar sem o script. Na virada, parcela leva a data; recorrente vai sem.
- **Código do Pluggy (`pluggy_id`):** id da transação no Pluggy em compras, receitas e despesas, opcional e oculto no site; a checagem diária cruza por ele para mostrar só o que falta lançar. Pode repetir (parcelada, ou compra dividida entre pessoas). Script `11_pluggy_id.sql`, com a mesma regra da data: vazio fica fora do SQL. Na virada, parcela leva o código; recorrente e receitas vão sem.
- **Categorias:** só compras e despesas têm; receitas não. Podem ter orçamento mensal. Não crie categoria sem o usuário pedir.
- **Mês aberto:** só ele recebe lançamentos. Mês vazio = mês atual (o aberto mais recente).
- **Virada:** abre o mês seguinte copiando o atual. Recorrentes ficam, parcelas x<y avançam, x=y e à vista saem, receitas são copiadas, caixinhas não mudam. Antes salva uma cópia de todos os dados; se ela falhar, não vira.
- **Dízimo** (`nucleo/dizimo.py`): despesa "Dízimo" mantida pelo sistema em cada mês aberto. Automático = 10% das receitas; manual = outro percentual ou valor. Configuração em `meta` (`dizimo_*`). A virada não a copia; a sincronização cria a do mês novo. Uma "DIZ." ou "Dízimo" lançada à mão é aproveitada.

- **Capital de giro** (`nucleo/capital_giro.py`): container próprio dentro de Receitas e despesas, à parte das receitas; tabela `capital_giro` (script `12_capital_giro.sql`). Só guarda descrição e valor por mês. Soma ao saldo (`resumo["capital_giro"]`), **não** é receita, não entra no dízimo e não é copiado na virada. Não recrie reserva, meta, retirar/guardar nem registros em `meta`: foi removido assim de propósito.

## Comandos

```
python -m pip install -e ".[claude,dev]"               # instalar
python -m pytest                                       # testes
python -m pytest tests/test_financas.py::test_nome     # um teste
python -m pyflakes src tests                           # lint
python -m controle_financeiro.web.local                # API local com dados de exemplo (SQLite)
cd web && npm run dev:local                            # site contra a API local
cd web && npm run build                                # checa tipos e compila o site
python -m controle_financeiro.servidor_claude          # servidor MCP (stdio)
python -m controle_financeiro.servidor_claude entrar   # login do MCP (guarda só o refresh token)
```

> **Cuidado:** os testes usam SQLite temporário. Fora deles, `fin()` (`dados/contexto.py`) lê e grava no **Supabase real**. Avise o usuário antes de rodar script avulso com `fin()` e prefira só leitura.

## Arquitetura

`web/api.py` e `servidor_claude/` → `nucleo/servico.py` (`Financas`, fachada única) → `nucleo/<assunto>.py` → `dados/banco.py`

| Onde | O quê |
|---|---|
| `src/controle_financeiro/nucleo/` | regras de negócio, um módulo por assunto |
| `src/controle_financeiro/dados/` | bancos, esquema, conexão |
| `src/controle_financeiro/web/` | API FastAPI (`api/index.py` só a importa no Vercel) |
| `src/controle_financeiro/servidor_claude/` | MCP: `servidor.py` (ferramentas), `remoto.py` (pela internet, `/api/mcp`) |
| `web/src/` | Vite + React + TypeScript, sem biblioteca de componentes; `lib/`, `paginas/`, `componentes/` |
| `tests/`, `docs/vercel/`, `supabase/` | testes; deploy e rotas; scripts SQL |

**Funcionalidade nova:** módulo em `nucleo/` → método em `Financas` → rota em `web/api.py` (erros como `{"erro": ...}`) e/ou `@mcp.tool()` → front. Rota só para o que o site usa, com teste e linha em `docs/vercel/API.md`.

### Banco de dados

- `BancoSqlite` (testes/local), `BancoPostgres` (Supabase, com cópia em memória, fila offline e versão em `meta.versao`) e `BancoWeb` (`banco_web.py`: sem disco nem offline, um por requisição com o JWT do usuário; sem rede, 503). SQL escrito com `?`.
- **Mudar tabela:** editar `dados/esquema.py` (e `_preparar` no SQLite) **e** criar `supabase/migracoes/NN_*.sql` (ordem em `supabase/README.md`). Nunca edite scripts já existentes.
- `TABELAS_OPCIONAIS`: sem o script rodado no Supabase, só aquela função fica desligada.
- No Supabase, dentro de `transacao()` o `lastrowid` é o local. Se precisar do id novo, use `gravar()` antes de gravar o que depende dele.
- Desfazer exclusão: `Financas.recolocar` regrava com o mesmo id.
- Cópias antes da virada: no site vão para a tabela `backups` (`copias_no_banco=True`, via `consultar_direto`/`gravar_direto`); no MCP local, para arquivos criptografados em `%LOCALAPPDATA%\ControleFinanceiro`.

## MCP e skill assistente-financeiro ("Ayla")

- Ferramentas em `servidor_claude/servidor.py`; categorias e cartões passam por **nome**. Alterou ferramenta: reinicie o servidor.
- `remoto.py` serve as mesmas ferramentas em `/api/mcp` (Claude no celular e na web), com OAuth do Supabase; sem estado entre chamadas.
- A skill fica **fora deste repositório**, na conta do Claude. Criou ou renomeou ferramenta: avise que ela precisa ser atualizada.
- Apelidos: benzinho/amor/Ainoa → `Benzinho`; vô/avô → `Avô`; pai → `Pai`.
- Consultas nunca alteram dados; escritas só a pedido; nunca inventar dados; perguntar se pessoa, cartão, valor ou mês forem ambíguos; confirmar antes de apagar e checar duplicata antes de lançar.

## Ambiente

- Python: `FINANCAS_BANCO` (`postgres` padrão; `sqlite` nos testes), `FINANCAS_DB`, `FINANCAS_PASTA`, `FINANCAS_FUSO` (America/Sao_Paulo), `SUPABASE_URL`, `SUPABASE_CHAVE`, `SUPABASE_PREFIXO`.
- Pluggy (só leitura, `nucleo/pluggy.py`): `PLUGGY_CLIENT_ID`, `PLUGGY_CLIENT_SECRET`, `PLUGGY_ITEM_IDS` e `PLUGGY_EMAIL` (única conta que usa essas ferramentas pela internet).
- Site: `VITE_SUPABASE_URL`, `VITE_SUPABASE_CHAVE` (Vercel ou `web/.env.local`); `VITE_MODO_LOCAL=1` = sem login.
- `requirements.txt` é o que o Vercel instala; mantenha igual à base do `pyproject.toml`.
- Visual: cores e fonte nos tokens de `web/src/estilo.css`; celular primeiro.

## Fluxo de trabalho

- Trabalhe na `Develop`; `master` é a base. `Vercel` é a **produção**: `git merge Develop` nela.
- Commit e push só a pedido. Não reverta nem commite alterações que o usuário já tinha.
- Antes de entregar: `pyflakes`, `pytest` e, se mexeu no front, `npm run build`. O CI repete isso; um hook roda `pyflakes` a cada `.py` editado.
- Mudou regra de negócio: teste em `tests/test_financas.py` (banco compartilhado: nomes únicos e `pasta_backups=tmp_path`). Ferramentas MCP: `tests/test_servidor.py`.
- O app desktop (PySide6) foi removido; não recrie.

## Agentes (`.claude/agents/`)

- **programador:** regra de negócio, API, MCP, lógica do front, testes.
- **designer:** só o visual de `web/`.
- **banco-de-dados:** esquema, migrações, RLS, Supabase (pendências em `supabase/PENDENTES.md`).
