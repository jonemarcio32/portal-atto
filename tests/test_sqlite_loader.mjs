// Teste automatizado do leitor SQLite (web/sqlite_loader.js) usando SQLite sintético em memória.
// Executado no CI com: node --test tests/test_sqlite_loader.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const initSqlJs = require("sql.js");
const loader = require("../web/sqlite_loader.js");

function quadradoPoligono(lon0, lat0, dLon, dLat) {
  return {
    type: "Polygon",
    coordinates: [[
      [lon0, lat0],
      [lon0 + dLon, lat0],
      [lon0 + dLon, lat0 + dLat],
      [lon0, lat0 + dLat],
      [lon0, lat0],
    ]],
  };
}

function criarDbSintetico(SQL) {
  const db = new SQL.Database();
  db.run(`
    CREATE TABLE execucao (
      id INTEGER PRIMARY KEY,
      criado TEXT,
      data_corte TEXT,
      versao TEXT,
      origem TEXT,
      parametros TEXT,
      entradas TEXT
    );
    CREATE TABLE resultado (
      execucao INTEGER,
      talhao TEXT,
      dados TEXT
    );
  `);

  // ~0,01 grau x ~0,01 grau perto de -15° (~119 ha)
  const polyGrande = quadradoPoligono(-55.0, -15.0, 0.01, 0.01);
  // ~0,004 grau x ~0,004 grau perto de -15° (~19 ha -> deve pedir 2 regiões)
  const polyPequeno = quadradoPoligono(-55.1, -15.0, 0.004, 0.004);
  // ~0,02 grau x ~0,01 grau perto de -15° (~238 ha -> deve pedir 4 regiões)
  const polyMuitoGrande = quadradoPoligono(-55.2, -15.0, 0.02, 0.01);

  const entradas = {
    cadastro: {
      T1: { fazenda: "FAZENDA ALFA" },
      T2: { fazenda: "FAZENDA ALFA" },
      T3: { fazenda: "FAZENDA BETA" },
      T4: { fazenda: "FAZENDA GAMA" },
    },
    geometrias: {
      T1: polyGrande,
      T2: polyPequeno,
      T3: polyMuitoGrande,
      // T4 propositalmente sem polígono
    },
    problemas: ["1 talhão(ões) da planilha sem polígono: T4"],
  };

  const parametros = { indice: "ndre", ignorar_cultivar: false, tol_gd: 100.0 };

  db.run(
    "INSERT INTO execucao (id, criado, data_corte, versao, origem, parametros, entradas) VALUES (?,?,?,?,?,?,?)",
    [1, "2026-12-20T08:00:00", "2026-12-20", "0.28.5", "antiga", "{}", "{}"]
  );
  db.run(
    "INSERT INTO execucao (id, criado, data_corte, versao, origem, parametros, entradas) VALUES (?,?,?,?,?,?,?)",
    [
      2,
      "2026-12-21T19:52:12",
      "2026-12-21",
      "0.28.6",
      "Sentinel-2 + temperatura ERA5-Land",
      JSON.stringify(parametros),
      JSON.stringify(entradas),
    ]
  );

  const resultados = [
    [
      "T1",
      {
        safra: "26-27",
        cultura: "SOJA",
        cultivar: "CV1",
        ciclo: 110,
        plantio: "2026-09-15",
        fazenda: "FAZENDA ALFA",
        situacao: "na_janela",
        confianca: "alta",
        sentinela: { codigo: 2, nome: "Atenção", acao: "Vistoriar talhão." },
        avisos: ["Aviso de teste 1"],
        calendario: { emergencia: "2026-09-20" },
        entrada: {
          data: "2027-01-10",
          dias_restantes: 20,
          faixa_ini: "2027-01-05",
          faixa_fim: "2027-01-15",
          base: "imagem",
          imagem_data: "2026-12-18",
          aviso: "",
        },
        homogeneidade: {
          indice: "ndre",
          amplitude: 0.08,
          mediana: 0.8,
          classe: "Homogêneo",
          datas: ["2026-12-18"],
          cobertura: 95.0,
          estado: "calibracao",
          motivo: "teste",
        },
        cena: { amp_ndre: 0.08, amp_ndmi: 0.05, ndmi_med: 0.4, gd: 1500 },
      },
    ],
    [
      "T2",
      {
        safra: "26-27",
        cultura: "SOJA",
        cultivar: "CV1",
        ciclo: 110,
        plantio: "2026-09-10",
        fazenda: "FAZENDA ALFA",
        situacao: "aguardando",
        confianca: "media",
        sentinela: null,
        avisos: [],
        calendario: { emergencia: "2026-09-15" },
        entrada: {
          data: "2027-01-02",
          dias_restantes: 12,
          faixa_ini: "2026-12-28",
          faixa_fim: "2027-01-07",
          base: "calendario",
          imagem_data: null,
          aviso: "",
        },
        // Empate exato de amp_ndre com T1 (0.08) -> ambos devem ficar em 1º lugar
        // mediana = 0.04 (< 0.05) -> var_pct_ndre deve ser null
        homogeneidade: {
          indice: "ndre",
          amplitude: 0.08,
          mediana: 0.04,
          classe: "Homogêneo",
          datas: ["2026-12-15"],
          cobertura: 90.0,
          estado: "calibracao",
          motivo: "",
        },
        cena: { amp_ndre: 0.08, amp_ndmi: 0.03, ndmi_med: 0.02, gd: 1490 },
      },
    ],
    [
      "T3",
      {
        safra: "26-27",
        cultura: "SOJA",
        cultivar: "CV1",
        ciclo: 120,
        plantio: "2026-09-20",
        fazenda: "FAZENDA BETA",
        situacao: "aguardando",
        confianca: "baixa",
        sentinela: null,
        avisos: [],
        calendario: { emergencia: "2026-09-25" },
        entrada: {
          data: "2027-01-20",
          dias_restantes: 30,
          faixa_ini: null,
          faixa_fim: null,
          base: "calendario",
          imagem_data: null,
          aviso: "Sem imagem",
        },
        homogeneidade: { indice: "ndre", amplitude: null, mediana: null, datas: [] },
        cena: null, // sem cena
      },
    ],
    [
      "T4",
      {
        safra: "26-27",
        cultura: "SOJA",
        cultivar: "CV2",
        ciclo: 115,
        plantio: "2026-09-12",
        fazenda: "FAZENDA GAMA",
        situacao: "antes_emergencia",
        confianca: null,
        sentinela: null,
        avisos: [],
        calendario: { emergencia: "2026-09-18" },
        entrada: {
          data: "2027-01-05",
          dias_restantes: 15,
          base: "calendario",
        },
        homogeneidade: {},
        cena: null,
      },
    ],
  ];

  for (const [t, obj] of resultados) {
    db.run("INSERT INTO resultado (execucao, talhao, dados) VALUES (?,?,?)", [
      2,
      t,
      JSON.stringify(obj),
    ]);
  }
  return db;
}

test("lê execução mais recente, áreas, regiões, ranking com empate, var% oculta e ordem", async () => {
  const SQL = await initSqlJs();
  const db = criarDbSintetico(SQL);
  const out = loader.lerSqlJsDatabase(db, { comGeometria: true });
  db.close();

  assert.equal(out.meta.execucao, 2);
  assert.equal(out.meta.data_corte, "2026-12-21");
  assert.equal(out.meta.plugin_origem, "Painel de Variabilidade v0.28.6 (SQLite)");
  assert.equal(out.meta.total_talhoes, 4);
  assert.equal(out.meta.com_imagem_gee, 2);
  assert.deepEqual(out.meta.sem_poligono, ["1 talhão(ões) da planilha sem polígono: T4"]);

  // Ordem padrão por entrada prevista: T2 (02/01), T4 (05/01), T1 (10/01), T3 (20/01)
  assert.deepEqual(
    out.talhoes.map((t) => t.talhao),
    ["T2", "T4", "T1", "T3"]
  );

  const byId = Object.fromEntries(out.talhoes.map((t) => [t.talhao, t]));

  // Áreas (projeção de Lambert) e quantidade de regiões (20–70 ha)
  assert.ok(byId.T1.area_ha > 110 && byId.T1.area_ha < 130, `T1 área inesperada: ${byId.T1.area_ha}`);
  assert.equal(byId.T1.regioes.quantidade, 3);
  assert.ok(byId.T2.area_ha > 15 && byId.T2.area_ha < 25, `T2 área inesperada: ${byId.T2.area_ha}`);
  assert.equal(byId.T2.regioes.quantidade, 2);
  assert.ok(byId.T3.area_ha > 220 && byId.T3.area_ha < 260, `T3 área inesperada: ${byId.T3.area_ha}`);
  assert.equal(byId.T3.regioes.quantidade, 4);
  assert.equal(byId.T4.area_ha, null);
  assert.equal(byId.T4.geometry, null);

  // Ranking com empate (T1 e T2 com amp_ndre = 0.08 -> ambos em 1º de 2)
  assert.equal(byId.T1.ranking.lugar, 1);
  assert.equal(byId.T1.ranking.de, 2);
  assert.equal(byId.T2.ranking.lugar, 1);
  assert.equal(byId.T2.ranking.de, 2);
  assert.equal(byId.T3.ranking, null);

  // Variação % relativa (T1 = 10.0%; T2 oculta porque |mediana| = 0.04 < 0.05)
  assert.equal(byId.T1.homogeneidade.var_pct_ndre, 10.0);
  assert.equal(byId.T2.homogeneidade.var_pct_ndre, null);
  assert.equal(byId.T2.homogeneidade.var_pct_ndmi, null);

  // Campos extras trazidos do SQLite
  assert.equal(byId.T1.situacao, "na_janela");
  assert.equal(byId.T1.sentinela.nome, "Atenção");
  assert.deepEqual(byId.T1.avisos, ["Aviso de teste 1"]);
  assert.equal(byId.T1.entrada_prevista.faixa_ini, "2027-01-05");
  assert.equal(byId.T1.entrada_prevista.faixa_fim, "2027-01-15");
});

test("rejeita SQLite sem tabela resultado", async () => {
  const SQL = await initSqlJs();
  const db = new SQL.Database();
  db.run("CREATE TABLE execucao (id INTEGER PRIMARY KEY);");
  assert.throws(() => loader.lerSqlJsDatabase(db), /resultado/i);
  db.close();
});
