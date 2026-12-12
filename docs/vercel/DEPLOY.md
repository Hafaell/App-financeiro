# Passo a passo: colocar no Vercel

O que **você** (Rafael) faz fora do código. O código da branch `Vercel` já está pronto para isso.

## 1. Supabase: rodar o script novo

No SQL Editor do Supabase, rode `supabase/migracoes/08_backups_web.sql` (uma vez). Ele cria a
tabela das cópias de segurança que o site salva antes de virar o mês. Sem ele o site funciona,
mas não deixa virar o mês (a cópia falharia e, por segurança, o mês não vira).

Confira também se os scripts `01`, `03`, `05`, `06` e `07` já rodaram (o histórico de caixinhas funcionando
no site indica que sim). O `05` é o que libera o cadastro de contas novas.

## 2. Conta e projeto no Vercel

1. Crie a conta em vercel.com entrando **com o GitHub**.
2. *Add New… > Project* e importe o repositório `hafaell/app-financeiro`.
   Se ele não aparecer, autorize o app do Vercel a ver esse repositório no GitHub.
3. Na tela de configuração:
   - **Framework Preset**: `Other` (o `vercel.json` já diz como montar).
   - **Root Directory**: deixe a raiz do repositório.
   - Abra **Environment Variables** e cadastre as do passo 3 **antes** de clicar em Deploy.
4. Depois de criado, em *Settings > Git*, defina **Production Branch** como `Vercel`.
   Assim, enviar código para `Develop` ou `master` **não** mexe no site.
   As outras branches ainda geram *previews*; se não quiser, use *Settings > Git > Ignored Build
   Step* com: `if [ "$VERCEL_GIT_COMMIT_REF" = "Vercel" ]; then exit 1; else exit 0; fi`

## 3. Variáveis de ambiente (Vercel > Settings > Environment Variables)

| Nome | Valor | Onde achar |
|---|---|---|
| `SUPABASE_URL` | `https://<ref>.supabase.co` | Supabase > Project Settings > API |
| `SUPABASE_CHAVE` | chave **pública** (anon / publishable) | mesmo lugar |
| `VITE_SUPABASE_URL` | igual a `SUPABASE_URL` | (o site só enxerga variáveis com `VITE_`) |
| `VITE_SUPABASE_CHAVE` | igual a `SUPABASE_CHAVE` | |
| `PLUGGY_CLIENT_ID` | client ID do Pluggy | dashboard.pluggy.ai |
| `PLUGGY_CLIENT_SECRET` | client secret do Pluggy (vence em 180 dias) | mesmo lugar |
| `PLUGGY_ITEM_IDS` | itemIds do Inter e do Nubank, separados por vírgula | mesmo lugar |
| `PLUGGY_EMAIL` | e-mail da sua conta no app: só ela usa as ferramentas do Pluggy | |

As variáveis `PLUGGY_*` só são necessárias para `pluggy_contas` e `pluggy_transacoes` (somente leitura)
e `pluggy_atualizar` (pede uma nova sincronização; o Pluggy recusa itens do conector MeuPluggy).
Não ative a lista de IPs permitidos no Pluggy: a Vercel não tem IP fixo.

O fuso de São Paulo é definido no `api/index.py` (o Vercel não deixa cadastrar `TZ`, nome
reservado); para outro fuso, use a variável `FINANCAS_FUSO`.

**Nunca** coloque a chave `service_role` / secreta no Vercel: o site não precisa dela, porque
toda leitura e gravação usa o login do próprio usuário (RLS).

As variáveis `VITE_` entram no site na hora do build: se mudar alguma, faça *Redeploy*.

## 4. Supabase: endereço do site (login e cadastro)

Depois do primeiro deploy, em *Authentication > URL Configuration*:
- **Site URL**: o endereço do site (ex.: `https://app-financeiro.vercel.app`).
- **Redirect URLs**: o mesmo endereço, e `https://*.vercel.app` se quiser login nos previews.

O link do e-mail de confirmação de cadastro leva para a **Site URL**. Se a confirmação de e-mail
estiver desligada (*Authentication > Providers > Email > Confirm email*), a conta nova já entra
direto.

## 5. Testar

1. Abra `https://<seu-site>/api/saude`: deve responder `{"ok":true,"fuso":"-03 -0300"}` (a API está no ar,
   no fuso de São Paulo).
2. Abra o site e entre com o e-mail e a senha da sua conta.
3. Lance algo no site e veja aparecer na Ayla (e vice-versa).

Se a tela disser "Falta configurar o site", faltam as variáveis `VITE_` (passo 3) ou o redeploy.
Se o login funcionar mas os dados não abrirem, confira `SUPABASE_URL` e `SUPABASE_CHAVE` e veja
o erro em *Vercel > Deployments > (o deploy) > Functions / Logs*.

## 6. Publicar mudanças

- Enviar commits para a branch `Vercel` publica sozinho.
- Para trazer correções da `Develop`: `git checkout Vercel && git merge Develop && git push`.
- Para voltar a uma versão anterior: Vercel > Deployments > (versão boa) > *Promote to Production*.

## 7. Rodar no seu PC

Sem Supabase, com dados de exemplo (bom para mexer no visual):

```
python -m pip install -e ".[dev]"
python -m controle_financeiro.web.local            # API em http://127.0.0.1:8000
cd web && npm install
npm run dev:local                                  # site em http://localhost:5173
```

Com os seus dados reais (cuidado: grava de verdade):

```
npm i -g vercel && vercel login && vercel link     # uma vez
vercel env pull web/.env.local                     # baixa as variáveis do passo 3
vercel dev                                         # site e API juntos em http://localhost:3000
```

## 8. O que continua no seu PC

O app desktop foi removido. A Ayla (servidor MCP) continua igual e usa os
mesmos dados. Lançar algo no site aparece para ela em ~1 s; o site confere mudanças de fora a
cada 15 s (e ao voltar para a aba).

As cópias antes da virada ficam em lugares diferentes: a Ayla salva em arquivo no PC e o site salva na tabela `backups` do Supabase
(Ferramentas > Cópias automáticas do site).

## 9. Claude no celular (servidor MCP pela internet)

O Claude do celular e do site fala com `https://<seu-site>/api/mcp`. O login é o OAuth do próprio
Supabase (recurso em beta, grátis). Faça uma vez, nesta ordem:

1. **Supabase > Authentication > OAuth Server**: ligue "OAuth 2.1 server capabilities" e em
   *Authorization Path* escreva `/oauth/consent`. (A *Site URL* em URL Configuration já é a do site.)
   Confira abrindo `https://<ref>.supabase.co/.well-known/oauth-authorization-server/auth/v1`: a lista
   `code_challenge_methods_supported` precisa conter `"S256"` (o Claude exige).
2. **Supabase > Authentication > OAuth Apps > New**: nome `Claude`, tipo público (sem secret), com a
   *Redirect URI* `https://claude.ai/api/mcp/auth_callback`. Anote o **Client ID**.
3. Teste antes em uma *prévia* (envie a branch `mcp-remoto` ao GitHub: o Vercel cria um endereço de teste;
   veja `/api/saude`, o JSON abaixo e que um POST em `/api/mcp` responde 401). O login completo só
   funciona depois do merge na branch `Vercel`, porque a Site URL do Supabase aponta para a produção.
   Publique (merge na `Vercel`) e confira `https://<seu-site>/.well-known/oauth-protected-resource`:
   deve mostrar um JSON com `resource` e `authorization_servers`.
4. **claude.ai > Settings > Connectors > Add custom connector**: URL `https://<seu-site>/api/mcp`;
   em *Advanced settings* escolha usar o seu próprio cliente OAuth e cole o Client ID do passo 2
   (secret em branco). Clique em Connect, entre com o e-mail e a senha do app e toque em **Permitir**.
5. O conector aparece sozinho no app do celular (mesma conta do Claude). Se usar o Claude Desktop com
   o servidor local da Ayla, deixe só um dos dois ligados para não duplicar as ferramentas.

Se o Claude disser que não achou o servidor de autorização: reveja o passo 1 e o endereço do passo 3.
