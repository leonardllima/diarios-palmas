# diarios-palmas

Acervo automático do texto dos Diários Oficiais do Município de Palmas/TO, usado pelo app "Auditoria Diário Oficial Palmas".

- `coletar.py` — baixa as edições novas e extrai o texto de cada página (roda pelo GitHub Actions, 2x por dia).
- `dados/indice.json` — lista das edições coletadas.
- `dados/edicoes/<id>.json` — texto por página de cada edição (`4087`) ou suplemento (`4087-S1`).
- `worker/index.js` — conector MCP (Cloudflare Worker) que entrega o acervo ao app.

Instruções completas em `GUIA.md`.
