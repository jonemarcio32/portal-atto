#!/usr/bin/env node
// Confere localmente o leitor JS (web/sqlite_loader.js) contra o JSON de referência.
// Uso:
//   node scripts/conferir_sqlite_vs_referencia.mjs [caminho.sqlite] [referencia.json]
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const initSqlJs = require("sql.js");
const loader = require("../web/sqlite_loader.js");

const sqlitePath =
  process.argv[2] ||
  "C:\\Users\\jonemarcio.gomes\\Documents\\COLHEITA  2027\\RODADA_21-12-26\\painel_variabilidade_25-26_21-12.sqlite";
const refPath =
  process.argv[3] ||
  path.join(process.cwd(), "saida_variabilidade", "variabilidade_referencia_21-12.json");

const TOL_AREA_HA = 0.05;

function eqDeep(a, b) {
  return JSON.stringify(a) === JSON.stringify(b);
}

async function main() {
  if (!fs.existsSync(sqlitePath)) {
    console.error(`SQLite não encontrado: ${sqlitePath}`);
    process.exit(1);
  }
  if (!fs.existsSync(refPath)) {
    console.error(`JSON de referência não encontrado: ${refPath}`);
    process.exit(1);
  }

  const SQL = await initSqlJs();
  const bytes = fs.readFileSync(sqlitePath);
  const db = new SQL.Database(new Uint8Array(bytes));
  const jsOut = loader.lerSqlJsDatabase(db, { comGeometria: true });
  db.close();

  const ref = JSON.parse(fs.readFileSync(refPath, "utf-8"));

  const somaJs = jsOut.talhoes.reduce((s, t) => s + (t.area_ha || 0), 0);
  const somaRef = ref.talhoes.reduce((s, t) => s + (t.area_ha || 0), 0);

  console.log(`JS  : ${jsOut.talhoes.length} talhões | ${jsOut.meta.com_imagem_gee} com imagem | soma área = ${somaJs.toFixed(2)} ha`);
  console.log(`REF : ${ref.talhoes.length} talhões | ${ref.meta.com_imagem_gee} com imagem | soma área = ${somaRef.toFixed(2)} ha`);

  const erros = [];
  if (jsOut.talhoes.length !== ref.talhoes.length) {
    erros.push(`Total de talhões difere: JS=${jsOut.talhoes.length} vs REF=${ref.talhoes.length}`);
  }
  if (jsOut.meta.com_imagem_gee !== ref.meta.com_imagem_gee) {
    erros.push(`com_imagem_gee difere: JS=${jsOut.meta.com_imagem_gee} vs REF=${ref.meta.com_imagem_gee}`);
  }
  if (Math.abs(somaJs - somaRef) > TOL_AREA_HA) {
    erros.push(`Soma de área difere > ${TOL_AREA_HA} ha: JS=${somaJs.toFixed(2)} vs REF=${somaRef.toFixed(2)}`);
  }

  const mapRef = new Map(ref.talhoes.map((t) => [t.talhao, t]));
  const camposComparados = [
    "fazenda",
    "cultura",
    "cultivar",
    "ciclo_dias",
    "data_plantio",
    "data_emergencia",
    "safra",
    "entrada_prevista",
    "homogeneidade",
    "regioes",
    "ranking",
    "situacao",
    "sentinela",
    "confianca",
    "avisos",
  ];

  for (const tJs of jsOut.talhoes) {
    const tRef = mapRef.get(tJs.talhao);
    if (!tRef) {
      erros.push(`Talhão ausente na referência: ${tJs.talhao}`);
      continue;
    }
    const diffArea = Math.abs((tJs.area_ha || 0) - (tRef.area_ha || 0));
    if (diffArea > TOL_AREA_HA) {
      erros.push(`${tJs.talhao}: area_ha JS=${tJs.area_ha} vs REF=${tRef.area_ha}`);
    }
    for (const c of camposComparados) {
      if (!eqDeep(tJs[c], tRef[c])) {
        erros.push(`${tJs.talhao}.${c} difere`);
      }
    }
  }

  if (erros.length) {
    console.error(`DIVERGÊNCIAS (${erros.length}):`);
    erros.slice(0, 20).forEach((e) => console.error(" - " + e));
    process.exit(1);
  }
  console.log("CONFERÊNCIA OK: resultado idêntico à referência (tolerância 0,05 ha na área).");
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
