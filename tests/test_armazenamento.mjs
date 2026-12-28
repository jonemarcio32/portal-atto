// node --test tests/test_armazenamento.mjs  (IndexedDB simulado com fake-indexeddb)
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { IDBFactory } from "fake-indexeddb";

const require = createRequire(import.meta.url);
const raiz = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const S = require(path.join(raiz, "web/armazenamento.js"));
const arq = (nome, bytes, lm) => Object.assign(new Blob([new Uint8Array(bytes)]), { name: nome, lastModified: lm });

test("guarda a análise e reabre depois (mesmo 'aparelho')", async () => {
  const idb = new IDBFactory();
  assert.equal(await S.carregar(idb), null);
  const ok = await S.salvar(arq("a.sqlite", 10, 1000), "<html>A</html>", { nome: "a.sqlite", modificadoEm: 1000 }, idb);
  assert.equal(ok, true);
  const r = await S.carregar(idb);
  assert.equal(r.nome, "a.sqlite");
  assert.equal(r.html, "<html>A</html>");
  assert.equal(r.tamanho, 10);
  assert.equal(r.arquivo.size, 10);
});

test("uma análise nova substitui a anterior (só fica uma)", async () => {
  const idb = new IDBFactory();
  await S.salvar(arq("velha.sqlite", 5, 1000), "<html>V</html>", { nome: "velha.sqlite", modificadoEm: 1000 }, idb);
  await S.salvar(arq("nova.sqlite", 7, 2000), "<html>N</html>", { nome: "nova.sqlite", modificadoEm: 2000 }, idb);
  const r = await S.carregar(idb);
  assert.equal(r.nome, "nova.sqlite");
  assert.equal(r.html, "<html>N</html>");
});

test("apagar remove a análise guardada", async () => {
  const idb = new IDBFactory();
  await S.salvar(arq("a.sqlite", 3, 1), "<html/>", { nome: "a.sqlite", modificadoEm: 1 }, idb);
  await S.apagar(idb);
  assert.equal(await S.carregar(idb), null);
});

test("regra de substituição: nova, mais antiga (pede confirmação), mesma", () => {
  assert.equal(S.decidirSubstituicao(null, { nome: "x", modificadoEm: 5, tamanho: 1 }), "substituir");
  const salvo = { nome: "a.sqlite", modificadoEm: 2000, tamanho: 10 };
  assert.equal(S.decidirSubstituicao(salvo, { nome: "b.sqlite", modificadoEm: 3000, tamanho: 11 }), "substituir");
  assert.equal(S.decidirSubstituicao(salvo, { nome: "b.sqlite", modificadoEm: 1000, tamanho: 11 }), "confirmar");
  assert.equal(S.decidirSubstituicao(salvo, { nome: "a.sqlite", modificadoEm: 2000, tamanho: 10 }), "mesmo");
});

test("sem IndexedDB o portal segue funcionando (salvar devolve false)", async () => {
  const antes = globalThis.indexedDB;
  globalThis.indexedDB = undefined;
  assert.equal(await S.salvar(arq("a", 1, 1), "<html/>", {}, null), false);
  assert.equal(await S.carregar(null), null);
  globalThis.indexedDB = antes;
});
