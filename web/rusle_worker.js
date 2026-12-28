/* Worker do RUSLE Conservacionista no Portal ATTO: roda o código ORIGINAL do plugin (Python, via Pyodide) sobre o
 * MDT (GeoTIFF) e o limite dos talhões (GeoJSON) escolhidos pelo usuário. Nada sai do navegador. */
"use strict";

const PYODIDE_URL = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/";
let pronto = null;

function progresso(msg) { postMessage({ tipo: "progresso", msg: msg }); }

async function iniciar(opcoes) {
  const base = (opcoes && opcoes.pyodideUrl) || PYODIDE_URL;
  progresso("Baixando o Python do navegador (só na primeira vez)...");
  importScripts(base + "pyodide.js");
  const py = await loadPyodide({ indexURL: base });
  progresso("Carregando bibliotecas científicas (numpy, scipy, shapely, matplotlib)...");
  await py.loadPackage(["numpy", "scipy", "shapely", "pyproj", "matplotlib", "pillow", "contourpy", "sqlite3"]);
  progresso("Carregando o código original do plugin RUSLE...");
  const resp = await fetch((opcoes && opcoes.pluginUrl) || "plugin_rusle.zip");
  if (!resp.ok) throw new Error("Não consegui baixar plugin_rusle.zip (HTTP " + resp.status + ").");
  py.FS.mkdirTree("/rusle");
  py.unpackArchive(await resp.arrayBuffer(), "zip", { extractDir: "/rusle" });
  py.runPython("import sys\nsys.path.insert(0, '/rusle')");
  return py;
}

async function comArquivos(py, dados, fn) {
  const mdt = new File([dados.mdt], "mdt.tif");
  const gj = new File([dados.geojson], "talhoes.geojson");
  py.FS.mkdirTree("/entrada");
  py.FS.mount(py.FS.filesystems.WORKERFS, { files: [mdt, gj] }, "/entrada");
  try { return await fn(); } finally { py.FS.unmount("/entrada"); }
}

async function listar(dados) {
  if (!pronto) pronto = iniciar(dados.opcoes);
  const py = await pronto;
  return comArquivos(py, dados, function () {
    progresso("Conferindo quais talhões estão dentro do MDT...");
    return py.runPython(
      "import json, rusle_web\njson.dumps(rusle_web.listar_talhoes('/entrada/mdt.tif', '/entrada/talhoes.geojson'))");
  });
}

async function executar(dados) {
  if (!pronto) pronto = iniciar(dados.opcoes);
  const py = await pronto;
  return comArquivos(py, dados, function () {
    py.globals.set("_indices", dados.indices);
    py.globals.set("_params", JSON.stringify(dados.parametros || {}));
    py.globals.set("_cb", function (nivel, msg) {
      if (nivel === "progresso") postMessage({ tipo: "percentual", valor: Number(msg) });
      else if (nivel !== "info" || String(msg).charAt(0) !== "[" || String(msg).indexOf("[Mapas]") === 0 ||
               String(msg).indexOf("[Cordões]") === 0 || String(msg).indexOf("[Talvegues] Por risco") === 0)
        postMessage({ tipo: "log", nivel: nivel, msg: String(msg).slice(0, 300) });
    });
    py.runPython(
      "import json, shutil, rusle_web\n" +
      "shutil.rmtree('/saida', ignore_errors=True)\n" +
      "_r = rusle_web.executar('/entrada/mdt.tif', '/entrada/talhoes.geojson', list(_indices), " +
      "json.loads(_params), '/saida/resultado', _cb)\n" +
      "_arquivos = json.dumps(_r['arquivos'])");
    const arquivos = JSON.parse(py.globals.get("_arquivos"));
    const saida = { arquivos: {}, zip: py.FS.readFile("/saida/resultado_rusle.zip") };
    arquivos.forEach(function (rel) {
      if (/\.(json|txt|png|gpkg|tif)$/i.test(rel)) saida.arquivos[rel] = py.FS.readFile("/saida/resultado/" + rel);
    });
    return saida;
  });
}

self.onmessage = async function (ev) {
  const m = ev.data || {};
  try {
    if (m.tipo === "listar") postMessage({ tipo: "listado", json: await listar(m) });
    else if (m.tipo === "executar") {
      const r = await executar(m);
      const transf = [r.zip.buffer].concat(Object.keys(r.arquivos).map(function (k) { return r.arquivos[k].buffer; }));
      postMessage({ tipo: "pronto", resultado: r }, transf);
    }
  } catch (e) {
    pronto = null;
    postMessage({ tipo: "erro", msg: String((e && e.message) || e).split("\n").slice(-3).join(" ") });
  }
};
