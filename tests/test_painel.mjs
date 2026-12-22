// Testes do painel do plugin no portal (rodar: node --test tests/test_painel.mjs).
// Precisa de: python3, e `npm install --no-save pyodide@0.26.4 jsdom`.
// Variável opcional PYODIDE_INDEX: pasta com a distribuição do Pyodide (para rodar sem internet).
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const raiz = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "painel-"));
const sqlite = path.join(tmp, "demo.sqlite");
const zip = path.join(tmp, "plugin_painel.zip");
const refHtml = path.join(tmp, "ref.html");

const py = (args) => execFileSync("python3", ["-I", ...args], { cwd: raiz, stdio: "pipe" });
py([path.join(raiz, "scripts/criar_sqlite_demo.py"), sqlite]);
py([path.join(raiz, "scripts/empacotar_plugin.py"), zip]);
py([path.join(raiz, "scripts/gerar_painel_referencia.py"), sqlite, refHtml]);
const referencia = fs.readFileSync(refHtml, "utf-8");
const { adaptarHtml, PONTE } = require(path.join(raiz, "web/painel_loader.js"));

async function gerarComPyodide() {
  const { loadPyodide } = await import("pyodide");
  const opcoes = process.env.PYODIDE_INDEX ? { indexURL: process.env.PYODIDE_INDEX } : {};
  const pyodide = await loadPyodide(opcoes);
  await pyodide.loadPackage("sqlite3");
  pyodide.FS.mkdirTree("/plugin");
  const z = fs.readFileSync(zip);
  pyodide.unpackArchive(new Uint8Array(z.buffer, z.byteOffset, z.length).slice(), "zip", { extractDir: "/plugin" });
  pyodide.FS.mkdirTree("/dados");
  pyodide.FS.mount(pyodide.FS.filesystems.NODEFS, { root: tmp }, "/dados");
  return pyodide.runPython(
    "import sys\nsys.path.insert(0, '/plugin')\nimport adaptador_portal\nadaptador_portal.gerar_painel('/dados/demo.sqlite')"
  );
}

test("Pyodide gera o MESMO painel que o Python do plugin (3 execuções, 40 talhões)", async () => {
  const html = await gerarComPyodide();
  assert.equal(html, referencia);
  assert.match(html, /"todas":/);
});

test("o adaptador não grava nada no SQLite (somente leitura)", async () => {
  const antes = fs.readFileSync(sqlite);
  await gerarComPyodide();
  assert.ok(antes.equals(fs.readFileSync(sqlite)));
});

test("a ponte só acrescenta o bloco de avisos; o resto do painel fica intacto", () => {
  const adaptado = adaptarHtml(referencia);
  assert.equal(adaptado.replace(PONTE, ""), referencia);
});

test("painel no navegador simulado: abas do plugin presentes, sem erro de JavaScript, ações do QGIS só avisam", async () => {
  const { JSDOM, VirtualConsole } = await import("jsdom");
  const erros = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => erros.push(String(e.message || e)));
  const dom = new JSDOM(adaptarHtml(referencia), { runScripts: "dangerously", pretendToBeVisual: true, virtualConsole: vc });
  const doc = dom.window.document;
  const rotulos = [...doc.querySelectorAll("nav [data-aba]")].map((e) => e.textContent.trim());
  for (const aba of ["Hoje", "Análises", "Homogeneidade", "Ficha", "Regras"]) {
    assert.ok(rotulos.some((r) => r.startsWith(aba)), "falta a aba " + aba + " em " + rotulos.join("|"));
  }
  assert.deepEqual(erros, []);
  assert.equal(dom.window.pontePV.acao(JSON.stringify({ a: "recalcular" })), true);
  assert.match(doc.getElementById("atto-aviso").textContent, /QGIS|Earth Engine/);
});
