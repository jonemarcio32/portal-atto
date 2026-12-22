/* Worker do Portal ATTO: roda o código ORIGINAL do plugin Painel de Variabilidade (Python, via Pyodide) sobre o
 * SQLite escolhido pelo usuário e devolve o HTML do painel. Nada sai do navegador. */
"use strict";

const PYODIDE_URL = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/"; // versão fixa

let pronto = null;

function progresso(msg) {
  postMessage({ tipo: "progresso", msg: msg });
}

async function iniciar(opcoes) {
  const base = (opcoes && opcoes.pyodideUrl) || PYODIDE_URL;
  progresso("Baixando o Python do navegador (só na primeira vez)...");
  importScripts(base + "pyodide.js");
  const py = await loadPyodide({ indexURL: base });
  await py.loadPackage("sqlite3");
  progresso("Carregando o código original do plugin...");
  const resp = await fetch((opcoes && opcoes.pluginUrl) || "plugin_painel.zip");
  if (!resp.ok) throw new Error("Não consegui baixar plugin_painel.zip (HTTP " + resp.status + ").");
  py.FS.mkdirTree("/plugin");
  py.unpackArchive(await resp.arrayBuffer(), "zip", { extractDir: "/plugin" });
  py.runPython("import sys\nsys.path.insert(0, '/plugin')");
  return py;
}

async function gerar(dados) {
  if (!pronto) pronto = iniciar(dados.opcoes);
  const py = await pronto;
  // Cópia "preguiçosa" (não lê o arquivo inteiro para a memória) com nome simples e seguro.
  const arquivo = new File([dados.arquivo], "banco.sqlite");
  py.FS.mkdirTree("/dados");
  py.FS.mount(py.FS.filesystems.WORKERFS, { files: [arquivo] }, "/dados");
  try {
    progresso("Lendo o SQLite e montando o painel...");
    py.globals.set("_execucao", dados.execucao || null);
    const html = py.runPython(
      "import adaptador_portal\nadaptador_portal.gerar_painel('/dados/banco.sqlite', _execucao)"
    );
    return html;
  } finally {
    py.FS.unmount("/dados");
  }
}

self.onmessage = async function (ev) {
  const m = ev.data || {};
  if (m.tipo !== "gerar") return;
  try {
    const html = await gerar(m);
    postMessage({ tipo: "pronto", html: html });
  } catch (e) {
    pronto = pronto && pronto.catch ? pronto : null;
    postMessage({ tipo: "erro", msg: String((e && e.message) || e).split("\n").slice(-3).join(" ") });
  }
};
