/* Portal ATTO — painel original do plugin dentro do navegador.
 * gerar(arquivoSqlite) -> HTML do painel (código Python do plugin, via Pyodide, em um Web Worker).
 * adaptarHtml(html)    -> acrescenta ao HTML a ponte que desativa, com aviso, o que só existe no QGIS/Earth Engine.
 */
(function (raiz) {
  "use strict";

  // Entra logo depois de <head>, antes de qualquer script do painel. O painel chama window.pontePV.acao(json)
  // para pedir coisas ao QGIS; no portal essas ações viram um aviso (exceto "selecionar", que só mexe no mapa do QGIS).
  const PONTE = [
    "<style>",
    "[data-a]:not([data-a=selecionar]){opacity:.45;cursor:not-allowed}",
    "#atto-aviso{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);background:#1D405A;color:#fff;",
    "padding:10px 14px;border-radius:8px;font:13px/1.4 'Segoe UI',Arial,sans-serif;max-width:92vw;z-index:99999;",
    "box-shadow:0 4px 14px rgba(0,0,0,.3)}",
    "</style>",
    "<script>(function(){",
    "var t;function aviso(m){var e=document.getElementById('atto-aviso');",
    "if(!e){e=document.createElement('div');e.id='atto-aviso';(document.body||document.documentElement).appendChild(e);}",
    "e.textContent=m;e.style.display='block';clearTimeout(t);t=setTimeout(function(){e.style.display='none';},6000);}",
    "window.pontePV={acao:function(j){var m={};try{m=JSON.parse(j);}catch(x){}",
    "if(m.a==='selecionar')return true;",
    "aviso('Esta ação usa o QGIS ou o Earth Engine e só está disponível no plugin. No portal, o painel é de consulta.');",
    "return true;}};",
    "})();<\/script>",
  ].join("");

  function adaptarHtml(html) {
    const i = html.indexOf("<head>");
    if (i < 0) throw new Error("HTML do painel sem <head>.");
    const fim = i + "<head>".length;
    return html.slice(0, fim) + PONTE + html.slice(fim);
  }

  let worker = null;

  function gerar(arquivo, opcoes) {
    opcoes = opcoes || {};
    return new Promise(function (resolve, reject) {
      if (!worker) worker = new Worker("pyodide_worker.js");
      const w = worker;
      w.onmessage = function (ev) {
        const m = ev.data || {};
        if (m.tipo === "progresso" && opcoes.onProgress) opcoes.onProgress(m.msg);
        else if (m.tipo === "pronto") resolve(adaptarHtml(m.html));
        else if (m.tipo === "erro") reject(new Error(m.msg));
      };
      w.onerror = function (e) {
        reject(new Error("Falha no processamento: " + (e.message || "erro no worker")));
      };
      w.postMessage({ tipo: "gerar", arquivo: arquivo, execucao: opcoes.execucao || null, opcoes: opcoes.worker || {} });
    });
  }

  const api = { gerar: gerar, adaptarHtml: adaptarHtml, PONTE: PONTE };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else raiz.AttoPainel = api;
})(typeof window !== "undefined" ? window : globalThis);
