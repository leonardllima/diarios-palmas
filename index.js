// Conector MCP "Diarios Palmas" — Cloudflare Worker sem dependências.
// Serve, só para leitura, o texto dos Diários Oficiais coletados pelo robô no GitHub.
// Endereço do conector: https://<seu-worker>.workers.dev/mcp
//
// Variáveis (Settings → Variables and Secrets):
//   GITHUB_REPO    usuario/repositorio   (obrigatória)
//   GITHUB_BRANCH  main                  (opcional)
//   GITHUB_TOKEN   token de leitura      (opcional, só se o repositório for privado — cadastre como Secret)

const VERSOES = ["2025-06-18", "2025-03-26", "2024-11-05"];
const MAX_PAGINAS_POR_CHAMADA = 20;

const TOOLS = [
  {
    name: "listar_edicoes",
    title: "Listar edições do Diário Oficial de Palmas",
    description:
      "Lista as edições e suplementos do Diário Oficial do Município de Palmas/TO já coletados, da mais recente para a mais antiga. Devolve id, edicao, data (AAAA-MM-DD), tipo, url do PDF original, total_paginas e escaneado.",
    inputSchema: {
      type: "object",
      properties: {
        desde: { type: "string", description: "Data inicial AAAA-MM-DD (opcional)" },
        ate: { type: "string", description: "Data final AAAA-MM-DD (opcional)" },
        limite: { type: "integer", description: "Máximo de itens (padrão 500)" },
      },
    },
    annotations: { readOnlyHint: true, openWorldHint: false },
  },
  {
    name: "texto_edicao",
    title: "Texto de uma edição, por páginas",
    description:
      "Devolve o texto extraído de uma edição (ex.: id '4087' ou suplemento '4087-S1'), página por página, no intervalo pedido (no máximo 20 páginas por chamada). Use total_paginas para pedir o restante.",
    inputSchema: {
      type: "object",
      properties: {
        id: { type: "string", description: "Id da edição, como em listar_edicoes" },
        pagina_inicial: { type: "integer", description: "Primeira página (padrão 1)" },
        pagina_final: { type: "integer", description: "Última página (padrão: inicial + 9)" },
      },
      required: ["id"],
    },
    annotations: { readOnlyHint: true, openWorldHint: false },
  },
];

async function lerGithub(env, caminho) {
  if (!env.GITHUB_REPO) throw new Error("Variável GITHUB_REPO não configurada no Worker.");
  const url = `https://raw.githubusercontent.com/${env.GITHUB_REPO}/${env.GITHUB_BRANCH || "main"}/${caminho}`;
  const headers = { "User-Agent": "diarios-palmas-mcp" };
  if (env.GITHUB_TOKEN) headers.Authorization = `token ${env.GITHUB_TOKEN}`;
  const r = await fetch(url, { headers, cf: { cacheTtl: 300, cacheEverything: true } });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`GitHub respondeu ${r.status} ao ler ${caminho}`);
  return r.json();
}

async function listarEdicoes(env, a) {
  const idx = await lerGithub(env, "dados/indice.json");
  if (!idx) throw new Error("Ainda não há edições coletadas (dados/indice.json não existe). Rode o robô no GitHub.");
  let l = idx.edicoes || [];
  if (a.desde) l = l.filter((e) => e.data >= String(a.desde));
  if (a.ate) l = l.filter((e) => e.data <= String(a.ate));
  const lim = Math.max(1, Math.min(2000, Number(a.limite) || 500));
  return { atualizado_em: idx.atualizado_em, data_inicio: idx.data_inicio, total: l.length, edicoes: l.slice(0, lim) };
}

async function textoEdicao(env, a) {
  const id = String(a.id || "").trim().toUpperCase();
  if (!/^\d{1,5}(-S\d{1,2})?$/.test(id)) throw new Error("id inválido. Use o formato '4087' ou '4087-S1'.");
  const d = await lerGithub(env, `dados/edicoes/${id}.json`);
  if (!d) throw new Error(`Edição ${id} não encontrada no acervo.`);
  const total = d.paginas.length;
  const ini = Math.max(1, Number(a.pagina_inicial) || 1);
  const fim = Math.min(total, Number(a.pagina_final) || ini + 9, ini + MAX_PAGINAS_POR_CHAMADA - 1);
  const paginas = [];
  for (let n = ini; n <= fim; n++) paginas.push({ n, texto: d.paginas[n - 1] });
  return {
    id: d.id, edicao: d.edicao, data: d.data, tipo: d.tipo, url: d.url,
    total_paginas: total, escaneado: d.escaneado, pagina_inicial: ini, pagina_final: fim, paginas,
  };
}

function resultado(obj) {
  return { content: [{ type: "text", text: JSON.stringify(obj) }], structuredContent: obj };
}

async function tratar(msg, env) {
  const { id, method, params = {} } = msg || {};
  const resp = (result) => ({ jsonrpc: "2.0", id, result });
  const erro = (code, message) => ({ jsonrpc: "2.0", id: id ?? null, error: { code, message } });
  if (!msg || msg.jsonrpc !== "2.0" || typeof method !== "string") return erro(-32600, "Requisição inválida");
  if (id === undefined || id === null) return null; // notificação: sem resposta

  switch (method) {
    case "initialize": {
      const pedida = params.protocolVersion;
      return resp({
        protocolVersion: VERSOES.includes(pedida) ? pedida : VERSOES[0],
        capabilities: { tools: { listChanged: false } },
        serverInfo: { name: "diarios-palmas", title: "Diários Oficiais de Palmas", version: "1.0.0" },
        instructions: "Leitura do acervo de Diários Oficiais do Município de Palmas/TO: use listar_edicoes e depois texto_edicao por intervalos de páginas.",
      });
    }
    case "ping":
      return resp({});
    case "tools/list":
      return resp({ tools: TOOLS });
    case "tools/call": {
      const args = params.arguments || {};
      try {
        if (params.name === "listar_edicoes") return resp(resultado(await listarEdicoes(env, args)));
        if (params.name === "texto_edicao") return resp(resultado(await textoEdicao(env, args)));
        return erro(-32602, `Ferramenta desconhecida: ${params.name}`);
      } catch (e) {
        return resp({ content: [{ type: "text", text: String(e.message || e) }], isError: true });
      }
    }
    case "resources/list":
      return resp({ resources: [] });
    case "prompts/list":
      return resp({ prompts: [] });
    default:
      return erro(-32601, `Método não suportado: ${method}`);
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/" && request.method === "GET")
      return new Response("Conector MCP Diários Oficiais de Palmas — endereço: /mcp\n", { headers: { "content-type": "text/plain; charset=utf-8" } });
    if (url.pathname !== "/mcp") return new Response("Não encontrado", { status: 404 });
    if (request.method === "GET") return new Response("Use POST", { status: 405, headers: { Allow: "POST" } });
    if (request.method === "DELETE") return new Response(null, { status: 204 });
    if (request.method !== "POST") return new Response("Método não permitido", { status: 405 });

    let corpo;
    try { corpo = await request.json(); }
    catch { return Response.json({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "JSON inválido" } }, { status: 400 }); }

    const lote = Array.isArray(corpo);
    const respostas = (await Promise.all((lote ? corpo : [corpo]).map((m) => tratar(m, env)))).filter(Boolean);
    if (!respostas.length) return new Response(null, { status: 202 });
    return Response.json(lote ? respostas : respostas[0], { headers: { "cache-control": "no-store" } });
  },
};
