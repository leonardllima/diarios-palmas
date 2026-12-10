# Guia de instalação — Acervo automático dos Diários Oficiais de Palmas

São três partes, nesta ordem:

1. **GitHub** — um robô baixa os Diários todos os dias e guarda o texto de cada página.
2. **Cloudflare** — um conector entrega esse texto ao app de auditoria.
3. **Claude** — adicionar o conector na sua conta e na da secretária.

Tempo estimado: 30 a 40 minutos, mais o tempo da primeira coleta, que roda sozinha.

Conteúdo do pacote:

```
diarios-palmas/
├── .github/workflows/coletar.yml   ← agenda do robô (2x por dia)
├── coletar.py                      ← o robô
├── requirements.txt
├── dados/                          ← onde o robô grava o acervo
└── worker/
    ├── index.js                    ← o conector (Cloudflare)
    └── wrangler.toml               ← só se for publicar pelo terminal
```

---

## Parte 1 — GitHub (o robô)

### 1.1 Criar o repositório
1. Entre em github.com, clique em **New repository** (botão "+" no canto superior direito).
2. Em **Repository name**, digite `diarios-palmas`.
3. Escolha **Public**. O acervo contém apenas o texto de publicações oficiais, que já são públicas. Se preferir privado, veja a seção "Repositório privado" no fim do guia.
4. Clique em **Create repository**.

### 1.2 Subir os arquivos
1. Na página do repositório novo, clique em **uploading an existing file**.
2. Descompacte o zip e arraste para a página **o conteúdo** da pasta `diarios-palmas`: `coletar.py`, `requirements.txt` e as pastas `dados` e `worker`. Depois clique em **Commit changes**.
3. A pasta `.github` costuma ficar oculta no computador, então crie esse arquivo à mão:
   - Clique em **Add file › Create new file**.
   - No nome, digite exatamente `.github/workflows/coletar.yml`. As barras criam as pastas.
   - Cole o conteúdo do arquivo `coletar.yml` do pacote e clique em **Commit changes**.

### 1.3 Dar permissão para o robô salvar
1. No repositório, abra **Settings › Actions › General**.
2. Em **Workflow permissions**, marque **Read and write permissions** e clique em **Save**.

### 1.4 Rodar a primeira coleta
1. Abra a aba **Actions**. Se aparecer um aviso, clique em **I understand my workflows, go ahead and enable them**.
2. Clique em **Coletar Diários Oficiais de Palmas** e depois em **Run workflow**.
3. Deixe a data `2026-03-01` e clique em **Run workflow**. Essa data cobre a recriação da Secretaria da Mulher e o anúncio da nova titular, em março de 2026.
4. Clique na execução para acompanhar o andamento. Cada edição baixada aparece numa linha `+ 4087 (2026-12-07, 25 páginas)`.
5. Ao terminar, devem existir no repositório o arquivo `dados/indice.json` e a pasta `dados/edicoes/`.

Depois disso o robô roda sozinho às 06:17 e às 23:47 (horário de Brasília) e baixa só o que faltar.

**Se der erro:**

| O que aparece no registro | O que fazer |
|---|---|
| `Nenhuma edição reconhecida na primeira página da listagem` | O site mudou o formato da página. Me envie o registro da execução: ele traz um diagnóstico com os links encontrados. |
| Várias linhas `! ... falhou (...) nova tentativa` e no fim `não foi possível baixar` | O site de Palmas pode estar bloqueando os servidores do GitHub. Rode o robô no seu PC (seção "Plano B"). |
| `Permission denied` ou erro no passo "Salvar no repositório" | Refaça o item 1.3. |

---

## Parte 2 — Cloudflare (o conector)

### 2.1 Criar o Worker pelo painel (sem terminal)
1. Entre em dash.cloudflare.com (a conta gratuita serve).
2. No menu, abra **Workers & Pages › Create › Create Worker** (ou **Start with Hello World**).
3. Dê o nome `diarios-palmas-mcp` e clique em **Deploy**.
4. Clique em **Edit code**. Apague todo o código de exemplo e cole o conteúdo de `worker/index.js`. Clique em **Deploy**.

### 2.2 Configurar as variáveis
1. No Worker, abra **Settings › Variables and Secrets › Add**.
2. Adicione, como **Text**:
   - `GITHUB_REPO` = `SEU-USUARIO/diarios-palmas`. Use o seu usuário do GitHub.
   - `GITHUB_BRANCH` = `main`
3. Clique em **Deploy** (ou **Save and deploy**).

### 2.3 Testar
Abra no navegador o endereço do Worker, que aparece no painel. Ele é parecido com:

```
https://diarios-palmas-mcp.SEU-SUBDOMINIO.workers.dev/
```

Deve aparecer o texto: *"Conector MCP Diários Oficiais de Palmas — endereço: /mcp"*.

O endereço do conector é o mesmo, terminado em **/mcp**:

```
https://diarios-palmas-mcp.SEU-SUBDOMINIO.workers.dev/mcp
```

> **Alternativa pelo terminal:** edite `GITHUB_REPO` em `worker/wrangler.toml`, entre na pasta `worker` e rode `npx wrangler deploy`.

---

## Parte 3 — Claude (adicionar o conector)

### 3.1 Na sua conta
1. Em claude.ai, abra **Configurações › Conectores** e escolha **Adicionar conector personalizado**.
2. Preencha:
   - **Nome:** `Diarios Palmas`, exatamente assim, sem acento. O app procura o conector por esse nome.
   - **URL:** o endereço terminado em `/mcp` do item 2.3.
   - Não é preciso configurar autenticação.
3. Salve.

Conector personalizado exige plano pago do Claude. Em plano Team ou Enterprise, normalmente quem adiciona é o administrador da organização, uma única vez para todos.

### 3.2 Na conta da secretária
Repita o item 3.1 na conta dela, a menos que o conector já tenha sido adicionado para a organização inteira. Ela também precisa receber o link do app com permissão de edição, pelo botão **Share** do app.

### 3.3 Usar
1. Abra o app **Auditoria Diário Oficial Palmas**. No topo da aba "Nova análise" aparece **Edições coletadas automaticamente**.
2. Na primeira vez, o Claude pede permissão para o app usar o conector. Permita.
3. O app marca cada edição como **Pendente** ou **Auditada**:
   - **Auditar** roda a auditoria de uma edição.
   - **Auditar N pendente(s)** roda todas as pendentes do filtro, da mais antiga para a mais nova, para o histórico acumular na ordem certa.
   - **Ver relatório** abre uma edição já auditada.
4. Cada auditoria usa o limite de uso do Claude de quem roda. Para a carga inicial, filtre por mês (campos "De" e "até") e audite aos poucos.
5. Anexar o PDF manualmente continua funcionando, logo abaixo da lista.

---

## Manutenção e opções

**Mudar a data inicial:** em Actions › Run workflow, informe outra data. As edições já baixadas não são baixadas de novo.

**Ver se o robô está rodando:** a aba Actions mostra cada execução. A lista do app informa a data da última coleta.

**Repositório privado:**
1. No GitHub, crie um token em **Settings › Developer settings › Fine-grained tokens**, só com permissão **Contents: Read-only** e só para este repositório.
2. No Worker, adicione esse token como **Secret** com o nome `GITHUB_TOKEN`.

**Plano B — robô no seu PC** (se o site bloquear o GitHub):
1. Instale Python 3 e o poppler. No Windows, baixe "poppler for Windows" e coloque a pasta `bin` no PATH.
2. Clone o repositório e, dentro dele, rode:
   ```
   pip install -r requirements.txt
   set DATA_INICIO=2026-03-01
   python coletar.py
   git add dados && git commit -m "Diários" && git push
   ```
3. Para automatizar, agende esses comandos no Agendador de Tarefas do Windows. O conector e o app continuam iguais.

**Limites conhecidos:**
- Edições escaneadas (só imagem) aparecem como "Sem texto" e não são auditadas automaticamente.
- O robô foi testado com páginas simuladas no formato da listagem pública do site, porque daqui não consigo acessar o site de Palmas. Se a primeira execução não reconhecer as edições, o registro traz o diagnóstico para o ajuste.
