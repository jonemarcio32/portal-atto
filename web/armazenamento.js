/* Guarda no navegador (IndexedDB) a última análise SQLite aberta, até ser substituída por outra mais nova.
 * Guarda o arquivo (para reabrir/recalcular) e o painel já gerado (para mostrar na hora, sem esperar o Python).
 * Nada sai do aparelho. Uso: window.AttoStore.{salvar, carregar, apagar, decidirSubstituicao}. */
(function (raiz) {
  "use strict";

  const BANCO = "atto-portal";
  const LOJA = "analises";
  const CHAVE = "variabilidade-atual";

  function abrir(idb) {
    return new Promise((resolve, reject) => {
      const req = idb.open(BANCO, 1);
      req.onupgradeneeded = () => req.result.createObjectStore(LOJA);
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error || new Error("IndexedDB indisponível"));
    });
  }

  function operar(idb, modo, fn) {
    return abrir(idb).then(
      (db) =>
        new Promise((resolve, reject) => {
          const tx = db.transaction(LOJA, modo);
          const r = fn(tx.objectStore(LOJA));
          tx.oncomplete = () => {
            db.close();
            resolve(r && "result" in r ? r.result : undefined);
          };
          tx.onerror = tx.onabort = () => {
            db.close();
            reject(tx.error || new Error("Falha no armazenamento do navegador"));
          };
        })
    );
  }

  function idbPadrao() {
    return raiz.indexedDB || null;
  }

  // arquivo: File/Blob do SQLite; meta: { nome, modificadoEm (ms), origem }; html: painel já gerado
  async function salvar(arquivo, html, meta, idb) {
    idb = idb || idbPadrao();
    if (!idb) return false;
    const registro = {
      arquivo: arquivo,
      html: html,
      nome: (meta && meta.nome) || arquivo.name || "analise.sqlite",
      modificadoEm: (meta && meta.modificadoEm) || arquivo.lastModified || Date.now(),
      origem: (meta && meta.origem) || "computador",
      salvoEm: Date.now(),
      tamanho: arquivo.size,
    };
    try {
      await operar(idb, "readwrite", (s) => s.put(registro, CHAVE));
      if (raiz.navigator && raiz.navigator.storage && raiz.navigator.storage.persist) {
        raiz.navigator.storage.persist().catch(() => {});
      }
      return true;
    } catch (e) {
      return false; // cota cheia ou modo privado: o portal continua funcionando, só não guarda
    }
  }

  async function carregar(idb) {
    idb = idb || idbPadrao();
    if (!idb) return null;
    try {
      const r = await operar(idb, "readonly", (s) => s.get(CHAVE));
      return r || null;
    } catch (e) {
      return null;
    }
  }

  async function apagar(idb) {
    idb = idb || idbPadrao();
    if (!idb) return;
    try {
      await operar(idb, "readwrite", (s) => s.delete(CHAVE));
    } catch (e) {
      /* nada a fazer */
    }
  }

  // "substituir" | "confirmar" (o novo é mais antigo que o salvo) | "mesmo" (mesmo arquivo já salvo)
  function decidirSubstituicao(salvo, novo) {
    if (!salvo) return "substituir";
    if (salvo.nome === novo.nome && salvo.modificadoEm === novo.modificadoEm && salvo.tamanho === novo.tamanho) {
      return "mesmo";
    }
    if (novo.modificadoEm && salvo.modificadoEm && novo.modificadoEm < salvo.modificadoEm) return "confirmar";
    return "substituir";
  }

  const api = { salvar, carregar, apagar, decidirSubstituicao };
  raiz.AttoStore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
