// node --test tests/test_drive.mjs  (sem rede: o fetch do Drive é simulado)
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const raiz = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const D = require(path.join(raiz, "web/drive_loader.js"));
const PASTA = "1AbCdEfGhIjKlMnOpQrStUv";

const json = (corpo, status = 200) => ({ ok: status < 400, status, json: async () => corpo, headers: new Map() });

test("pega o .sqlite mais recente da pasta e manda o token", async () => {
  let visto;
  const f = async (url, init) => {
    visto = { url, init };
    return json({ files: [{ id: "A1", name: "painel_21-12.sqlite", size: "100", modifiedTime: "2026-12-21T20:00:00Z" },
                           { id: "B2", name: "painel_14-12.sqlite", size: "90", modifiedTime: "2026-12-14T20:00:00Z" }] });
  };
  const r = await D.maisRecente("TOKEN", PASTA, f);
  assert.equal(r.id, "A1");
  assert.equal(visto.init.headers.Authorization, "Bearer TOKEN");
  const q = new URL(visto.url).searchParams;
  assert.match(q.get("q"), new RegExp(`'${PASTA}' in parents`));
  assert.equal(q.get("orderBy"), "modifiedTime desc");
  assert.equal(q.get("supportsAllDrives"), "true");
});

test("ignora arquivos que não são banco e avisa se a pasta está vazia", async () => {
  const f = async () => json({ files: [{ id: "X", name: "leia-me.txt" }] });
  await assert.rejects(() => D.maisRecente("T", PASTA, f), /nenhum arquivo \.sqlite/);
});

test("recusa identificador de pasta suspeito (sem injetar texto na consulta)", async () => {
  await assert.rejects(() => D.maisRecente("T", "x' or 'a'='a", async () => json({})), /inválido/);
  assert.equal(D.pastaValida(PASTA), true);
  assert.equal(D.pastaValida(""), false);
});

test("mensagens claras para sessão expirada e falta de permissão", async () => {
  await assert.rejects(() => D.maisRecente("T", PASTA, async () => json({}, 401)), /sessão do Google expirou/);
  await assert.rejects(() => D.maisRecente("T", PASTA, async () => json({ error: { message: "x" } }, 403)), /Sem permissão/);
});

test("baixa o arquivo em pedaços, informa progresso e devolve um File com o nome certo", async () => {
  const dados = [new Uint8Array([1, 2, 3, 4]), new Uint8Array([5, 6])];
  let i = 0;
  const f = async () => ({
    ok: true, status: 200, headers: new Map(),
    body: { getReader: () => ({ read: async () => (i < dados.length ? { done: false, value: dados[i++] } : { done: true }) }) },
  });
  const marcas = [];
  const arq = await D.baixar("T", { id: "A1", name: "painel_21-12.sqlite", size: "6" }, { onProgress: (p) => marcas.push(p) }, f);
  assert.equal(arq.name, "painel_21-12.sqlite");
  assert.equal(arq.size, 6);
  assert.deepEqual(marcas, [4 / 6, 1]);
});
