/* Portal ATTO — SQLite mais recente de uma pasta do Google Drive.
 * O usuário entra com a conta Google dele (somente leitura); quem já tem acesso à pasta no Drive consegue abrir.
 * Nada fica guardado: o arquivo vai para a memória do navegador, é aberto e descartado ao fechar a página. */
(function (raiz) {
  "use strict";

  const API = "https://www.googleapis.com/drive/v3/files";
  const ESCOPO = "https://www.googleapis.com/auth/drive.readonly";

  function pastaValida(id) {
    return typeof id === "string" && /^[A-Za-z0-9_-]{10,}$/.test(id);
  }

  async function checar(resp, quando) {
    if (resp.ok) return resp;
    let detalhe = "";
    try {
      detalhe = ((await resp.json()).error || {}).message || "";
    } catch (e) {
      /* sem corpo */
    }
    if (resp.status === 401) throw new Error("A sessão do Google expirou. Clique de novo para entrar.");
    if (resp.status === 403) {
      throw new Error(
        "Sem permissão para esta pasta do Drive (" + quando + "). Peça acesso à pasta com a conta que você usou no login." +
          (detalhe ? " Detalhe: " + detalhe : "")
      );
    }
    if (resp.status === 404) throw new Error("Pasta ou arquivo não encontrado no Drive (" + quando + ").");
    throw new Error("Erro do Drive (" + resp.status + ") " + quando + (detalhe ? ": " + detalhe : ""));
  }

  /** Arquivo .sqlite/.db mais recente da pasta -> {id, name, size, modifiedTime}. */
  async function maisRecente(token, pastaId, fetchFn) {
    const f = fetchFn || raiz.fetch.bind(raiz);
    if (!pastaValida(pastaId)) throw new Error("Identificador da pasta do Drive inválido na configuração do portal.");
    const q =
      "'" + pastaId + "' in parents and trashed = false and (name contains '.sqlite' or name contains '.db')";
    const url =
      API + "?q=" + encodeURIComponent(q) +
      "&orderBy=" + encodeURIComponent("modifiedTime desc") +
      "&pageSize=10&supportsAllDrives=true&includeItemsFromAllDrives=true" +
      "&fields=" + encodeURIComponent("files(id,name,size,modifiedTime)");
    const resp = await checar(await f(url, { headers: { Authorization: "Bearer " + token } }), "listando a pasta");
    const lista = ((await resp.json()).files || []).filter((x) => /\.(sqlite3?|db)$/i.test(x.name));
    if (!lista.length) throw new Error("Não há nenhum arquivo .sqlite na pasta do Drive.");
    return lista[0];
  }

  /** Baixa o arquivo -> File. onProgress(0..1) quando o tamanho é conhecido. */
  async function baixar(token, arquivo, opcoes, fetchFn) {
    opcoes = opcoes || {};
    const f = fetchFn || raiz.fetch.bind(raiz);
    const url = API + "/" + encodeURIComponent(arquivo.id) + "?alt=media&supportsAllDrives=true";
    const resp = await checar(await f(url, { headers: { Authorization: "Bearer " + token } }), "baixando o arquivo");
    const total = Number(arquivo.size) || Number(resp.headers.get("content-length")) || 0;
    const pedacos = [];
    let lido = 0;
    if (resp.body && resp.body.getReader) {
      const leitor = resp.body.getReader();
      for (;;) {
        const { done, value } = await leitor.read();
        if (done) break;
        pedacos.push(value);
        lido += value.length;
        if (opcoes.onProgress && total) opcoes.onProgress(Math.min(1, lido / total));
      }
    } else {
      pedacos.push(new Uint8Array(await resp.arrayBuffer()));
    }
    return new raiz.File(pedacos, arquivo.name, { type: "application/vnd.sqlite3" });
  }

  const api = { maisRecente: maisRecente, baixar: baixar, pastaValida: pastaValida, ESCOPO: ESCOPO };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else raiz.AttoDrive = api;
})(typeof window !== "undefined" ? window : globalThis);
