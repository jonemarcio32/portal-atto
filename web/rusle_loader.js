/* Portal ATTO — RUSLE Conservacionista no navegador: ponte entre a página e rusle_worker.js. */
(function (raiz) {
  "use strict";
  let worker = null;

  function chamar(msg, ouvintes) {
    return new Promise(function (resolve, reject) {
      if (!worker) worker = new Worker("rusle_worker.js");
      ouvintes = ouvintes || {};
      worker.onmessage = function (ev) {
        const m = ev.data || {};
        if (m.tipo === "progresso" && ouvintes.onProgress) ouvintes.onProgress(m.msg);
        else if (m.tipo === "percentual" && ouvintes.onPercent) ouvintes.onPercent(m.valor);
        else if (m.tipo === "log" && ouvintes.onLog) ouvintes.onLog(m.nivel, m.msg);
        else if (m.tipo === "listado") resolve(JSON.parse(m.json));
        else if (m.tipo === "pronto") resolve(m.resultado);
        else if (m.tipo === "erro") reject(new Error(m.msg));
      };
      worker.onerror = function (e) {
        reject(new Error("Falha no processamento: " + (e.message || "erro no worker (possível falta de memória; tente no computador)")));
      };
      worker.postMessage(msg);
    });
  }

  const api = {
    listar: function (mdt, geojson, ouv) { return chamar({ tipo: "listar", mdt: mdt, geojson: geojson }, ouv); },
    executar: function (mdt, geojson, indices, parametros, ouv) {
      return chamar({ tipo: "executar", mdt: mdt, geojson: geojson, indices: indices, parametros: parametros }, ouv);
    },
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else raiz.AttoRusle = api;
})(typeof window !== "undefined" ? window : globalThis);
