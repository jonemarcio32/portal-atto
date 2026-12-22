/* Portal ATTO — Leitura direta de SQLite do Painel de Variabilidade (v0.28.x) no navegador.
 *
 * Porte fiel de scripts/sqlite_para_portal.py (sem alterar regras de negócio).
 * Regras preservadas:
 * - Lê apenas a execução de maior id (ou options.execucao).
 * - Ignora tabelas cache_coleta, conferencia e validacao.
 * - Área em ha por projeção azimutal equivalente de Lambert centrada no talhão.
 * - Regiões R1..Rn (20 a 70 ha; padrão 3; entre 2 e 5).
 * - Ranking 1º, 2º, 3º por safra + cultura + cultivar (1º = maior amplitude); empate divide o lugar.
 * - Variação relativa % = amplitude / mediana * 100 (oculta quando |mediana| < 0,05).
 * - Ordem padrão: entrada prevista (mais próxima), fazenda, talhão.
 * - Nada é enviado a servidor e nada é salvo em localStorage.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.AttoSqliteLoader = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const SQLJS_VERSION = "1.12.0";
  const SQLJS_CDN_BASE = `https://cdn.jsdelivr.net/npm/sql.js@${SQLJS_VERSION}/dist/`;

  const REG_MIN_HA = 20.0;
  const REG_MAX_HA = 70.0;
  const REG_PADRAO = 3;
  const REG_MINIMO_MOTOR = 2;
  const REG_TETO_MOTOR = 5;

  function roundTo(val, decimals) {
    const f = Math.pow(10, decimals);
    return Math.round((val + Number.EPSILON) * f) / f;
  }

  function _br(x) {
    return Math.abs(x - Math.round(x)) < 1e-9
      ? String(Math.round(x))
      : x.toFixed(1).replace(".", ",");
  }

  function nRegioes(areaHa, minHa = REG_MIN_HA, maxHa = REG_MAX_HA, padrao = REG_PADRAO) {
    if (!areaHa || areaHa <= 0) return padrao;
    let n = Math.min(padrao, Math.floor(areaHa / minHa));
    n = Math.max(n, Math.ceil(areaHa / maxHa));
    return Math.max(REG_MINIMO_MOTOR, Math.min(REG_TETO_MOTOR, n));
  }

  function regNome(c) {
    return `R${parseInt(c, 10)}`;
  }

  function regRotulo(c, n) {
    if (c === 1) return `${regNome(c)} · mais adiantada (colhe primeiro)`;
    if (c === n) return `${regNome(c)} · mais atrasada`;
    return `${regNome(c)} · intermediária`;
  }

  function regAvisoArea(areaHa, minHa = REG_MIN_HA, maxHa = REG_MAX_HA) {
    if (areaHa === null || areaHa === undefined) return "";
    if (areaHa < minHa) {
      return `abaixo de ${_br(minHa)} ha (${_br(areaHa)} ha): junte com a região vizinha`;
    }
    if (areaHa > maxHa) {
      return `acima de ${_br(maxHa)} ha (${_br(areaHa)} ha): divida a região à mão`;
    }
    return "";
  }

  function mediana(vals) {
    if (!vals || !vals.length) return null;
    const v = vals.slice().sort((a, b) => a - b);
    const n = v.length;
    const mid = Math.floor(n / 2);
    return n % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2.0;
  }

  function calcularRanking(resultados, indice = "ndre", ignorarCultivar = false, tolGd = 100.0) {
    const campo = `amp_${indice}`;
    const blocos = new Map();
    const saida = {};

    for (const [t, r] of Object.entries(resultados)) {
      saida[t] = null;
      if (!r || !r.cena || r.cena[campo] === null || r.cena[campo] === undefined) {
        continue;
      }
      const nomes = [r.safra || "", r.cultura || ""];
      if (!ignorarCultivar) nomes.push(r.cultivar || "");
      const chave = nomes.map((n) => String(n).trim().toLowerCase()).join("\x1f");
      if (!blocos.has(chave)) blocos.set(chave, []);
      blocos.get(chave).push(t);
    }

    for (const ts of blocos.values()) {
      const valores = {};
      const gds = {};
      const gdsValidos = [];
      for (const t of ts) {
        valores[t] = resultados[t].cena[campo];
        const gd = resultados[t].cena.gd;
        gds[t] = gd === undefined ? null : gd;
        if (gds[t] !== null) gdsValidos.push(gds[t]);
      }
      const meio = mediana(gdsValidos);
      const r0 = resultados[ts[0]];
      const nomeBloco = [r0.safra || "", r0.cultura || "", ignorarCultivar ? "" : (r0.cultivar || "")]
        .filter(Boolean)
        .join(" · ");

      for (const t of ts) {
        let maiores = 0;
        for (const v of Object.values(valores)) {
          if (v > valores[t]) maiores += 1;
        }
        saida[t] = {
          lugar: 1 + maiores,
          de: ts.length,
          bloco: nomeBloco,
          fora_fase: gds[t] === null || meio === null || Math.abs(gds[t] - meio) > tolGd,
        };
      }
    }
    return saida;
  }

  function aneisDeGeometria(geom) {
    if (!geom) return [];
    if (typeof geom === "object" && !Array.isArray(geom)) {
      const g = geom.geojson || geom;
      const t = g.type;
      const c = g.coordinates;
      if (t === "Polygon" && Array.isArray(c) && Array.isArray(c[0])) return [c[0]];
      if (t === "MultiPolygon" && Array.isArray(c)) {
        return c.filter((p) => Array.isArray(p) && Array.isArray(p[0])).map((p) => p[0]);
      }
      return [];
    }
    if (Array.isArray(geom) && geom.length > 0 && Array.isArray(geom[0])) {
      if (typeof geom[0][0] === "number") return [geom];
      if (Array.isArray(geom[0][0]) && typeof geom[0][0][0] === "number") return [geom[0]];
    }
    return [];
  }

  function areaHaLambert(aneis) {
    if (!aneis || !aneis.length) return null;
    let sumLon = 0;
    let sumLat = 0;
    let count = 0;
    for (const a of aneis) {
      for (const p of a) {
        sumLon += p[0];
        sumLat += p[1];
        count += 1;
      }
    }
    if (!count) return null;

    const deg2rad = Math.PI / 180.0;
    const lon0 = (sumLon / count) * deg2rad;
    const lat0 = (sumLat / count) * deg2rad;
    const sinLat0 = Math.sin(lat0);
    const cosLat0 = Math.cos(lat0);
    const R = 6371008.8;
    let total = 0.0;

    for (const a of aneis) {
      const n = a.length;
      if (n < 3) continue;
      const xs = new Float64Array(n);
      const ys = new Float64Array(n);
      for (let i = 0; i < n; i += 1) {
        const lo = a[i][0] * deg2rad;
        const la = a[i][1] * deg2rad;
        const dlo = lo - lon0;
        const sinLa = Math.sin(la);
        const cosLa = Math.cos(la);
        const cosDlo = Math.cos(dlo);
        const k = Math.sqrt(2.0 / (1.0 + sinLat0 * sinLa + cosLat0 * cosLa * cosDlo));
        xs[i] = R * k * cosLa * Math.sin(dlo);
        ys[i] = R * k * (cosLat0 * sinLa - sinLat0 * cosLa * cosDlo);
      }
      let s = 0.0;
      for (let i = 0; i < n; i += 1) {
        const j = (i + 1) % n;
        s += xs[i] * ys[j] - xs[j] * ys[i];
      }
      total += Math.abs(s) / 2.0;
    }
    return roundTo(total / 10000.0, 2);
  }

  function varPct(amp, med) {
    if (amp === null || amp === undefined || med === null || med === undefined || Math.abs(med) < 0.05) {
      return null;
    }
    return roundTo((amp / med) * 100.0, 1);
  }

  function geometriaLeve(geom, casas = 5) {
    const aneis = aneisDeGeometria(geom);
    if (!aneis.length) return null;
    const f = Math.pow(10, casas);
    const arred = aneis.map((a) =>
      a.map((p) => [Math.round(p[0] * f) / f, Math.round(p[1] * f) / f])
    );
    if (arred.length === 1) {
      return { type: "Polygon", coordinates: [arred[0]] };
    }
    return { type: "MultiPolygon", coordinates: arred.map((a) => [a]) };
  }

  function converterDadosExecucao(execRow, resultadoRows, options = {}) {
    const comGeometria = options.comGeometria !== false;
    const { id: execucao, criado, data_corte: corte, versao, origem, parametros, entradas } = execRow;

    const ent = typeof entradas === "string" ? JSON.parse(entradas) : (entradas || {});
    const par = typeof parametros === "string" ? JSON.parse(parametros) : (parametros || {});

    const res = {};
    for (const [t, d] of resultadoRows) {
      res[t] = typeof d === "string" ? JSON.parse(d) : d;
    }

    const rk = calcularRanking(
      res,
      par.indice || "ndre",
      Boolean(par.ignorar_cultivar),
      par.tol_gd !== undefined && par.tol_gd !== null ? par.tol_gd : 100.0
    );

    const cadastro = ent.cadastro || {};
    const geometrias = ent.geometrias || {};
    const poligonos = ent.poligonos || {};
    const saida = [];

    for (const [t, r] of Object.entries(res)) {
      const cad = cadastro[t] || {};
      const geom = geometrias[t] || poligonos[t] || null;
      const aneis = aneisDeGeometria(geom);
      const area = areaHaLambert(aneis);
      const fazenda = r.fazenda || cad.fazenda || "";
      const e = r.entrada || {};
      const cal = r.calendario || {};
      const h = r.homogeneidade || {};
      const cena = r.cena || {};
      const nReg = nRegioes(area || 0.0);
      const aReg = area && nReg ? roundTo(area / nReg, 1) : null;
      const datasH = Array.isArray(h.datas) ? h.datas : [];
      const dataImagem = datasH.length ? datasH[datasH.length - 1] : null;

      const itensReg = [];
      for (let i = 1; i <= nReg; i += 1) {
        itensReg.push({
          codigo: regNome(i),
          rotulo: regRotulo(i, nReg),
          area_estimada_ha: aReg,
          aviso_area: regAvisoArea(aReg),
        });
      }

      saida.push({
        chave: `${fazenda}|${t}`.trim().toUpperCase(),
        regiao_agronomica: "",
        fazenda,
        talhao: t,
        propriedade: "",
        area_ha: area,
        manejo: "",
        cultura: r.cultura ?? null,
        cultivar: r.cultivar ?? null,
        ciclo_dias: r.ciclo ?? null,
        data_plantio: r.plantio ?? null,
        data_emergencia: cal.emergencia ?? null,
        data_colheita_planilha: null,
        safra: r.safra ?? null,
        entrada_prevista: {
          data: e.data ?? null,
          dias_restantes: e.dias_restantes ?? null,
          faixa_ini: e.faixa_ini ?? null,
          faixa_fim: e.faixa_fim ?? null,
          base: e.base ?? null,
          imagem_data: e.imagem_data ?? null,
          aviso: e.aviso || "",
        },
        homogeneidade: {
          indice: String(h.indice || "ndre").toUpperCase(),
          amp_ndre: h.amplitude ?? null,
          med_ndre: h.mediana ?? null,
          var_pct_ndre: varPct(h.amplitude, h.mediana),
          classe_ndre: h.classe ?? null,
          amp_ndmi: cena.amp_ndmi ?? null,
          med_ndmi: cena.ndmi_med ?? null,
          var_pct_ndmi: varPct(cena.amp_ndmi, cena.ndmi_med),
          data_imagem: dataImagem,
          pct_obs: h.cobertura ?? null,
          estado: h.estado ?? null,
          motivo: h.motivo ?? null,
        },
        regioes: {
          quantidade: nReg,
          min_ha: REG_MIN_HA,
          max_ha: REG_MAX_HA,
          itens: itensReg,
        },
        ranking: rk[t] ?? null,
        situacao: r.situacao ?? null,
        sentinela: r.sentinela ?? null,
        confianca: r.confianca ?? null,
        avisos: Array.isArray(r.avisos) ? r.avisos : [],
        geometry: comGeometria ? geometriaLeve(geom) : null,
      });
    }

    saida.sort((a, b) => {
      const da = a.entrada_prevista.data || "9999-12-31";
      const db = b.entrada_prevista.data || "9999-12-31";
      if (da !== db) return da < db ? -1 : 1;
      const fa = a.fazenda || "";
      const fb = b.fazenda || "";
      if (fa !== fb) return fa < fb ? -1 : 1;
      const ta = a.talhao || "";
      const tb = b.talhao || "";
      if (ta !== tb) return ta < tb ? -1 : 1;
      return 0;
    });

    const comImagem = saida.reduce(
      (acc, x) => acc + (x.homogeneidade.amp_ndre !== null && x.homogeneidade.amp_ndre !== undefined ? 1 : 0),
      0
    );

    const meta = {
      portal: "Portal ATTO — Agricultura Digital",
      plugin_origem: `Painel de Variabilidade v${versao} (SQLite)`,
      fonte: origem,
      safra: "2026/2027",
      data_corte: corte,
      execucao,
      execucao_criada: criado,
      gerado_em: new Date().toISOString().replace(/\.\d{3}Z$/, "+00:00"),
      total_talhoes: saida.length,
      com_imagem_gee: comImagem,
      sem_poligono: Array.isArray(ent.problemas) ? ent.problemas : [],
      regra_variacao_pct: "amplitude (P90 − P10) ÷ mediana; oculta se |mediana| < 0,05",
      regra_regioes_ha: `${Math.round(REG_MIN_HA)} a ${Math.round(REG_MAX_HA)} ha`,
    };

    return { meta, talhoes: saida };
  }

  function lerSqlJsDatabase(db, options = {}) {
    const onProgress = typeof options.onProgress === "function" ? options.onProgress : () => {};

    onProgress("Verificando tabelas do SQLite...");
    const tblRes = db.exec("SELECT name FROM sqlite_master WHERE type='table'");
    const tables = tblRes.length ? new Set(tblRes[0].values.map((r) => String(r[0]))) : new Set();

    if (!tables.has("execucao")) {
      throw new Error("Arquivo inválido: tabela 'execucao' não encontrada neste SQLite.");
    }
    if (!tables.has("resultado")) {
      throw new Error("Arquivo inválido: tabela 'resultado' não encontrada neste SQLite.");
    }

    let execId = options.execucao ?? null;
    if (execId === null || execId === undefined) {
      const maxRes = db.exec("SELECT max(id) FROM execucao");
      execId = maxRes.length && maxRes[0].values.length ? maxRes[0].values[0][0] : null;
    }
    if (execId === null || execId === undefined) {
      throw new Error("Nenhuma execução encontrada na tabela 'execucao'.");
    }

    onProgress(`Lendo metadados da execução #${execId}...`);
    const stmtEx = db.prepare(
      "SELECT id, criado, data_corte, versao, origem, parametros, entradas FROM execucao WHERE id = ?"
    );
    stmtEx.bind([execId]);
    if (!stmtEx.step()) {
      stmtEx.free();
      throw new Error(`Execução ${execId} não existe no SQLite.`);
    }
    const rowEx = stmtEx.get();
    stmtEx.free();

    const execRow = {
      id: rowEx[0],
      criado: rowEx[1],
      data_corte: rowEx[2],
      versao: rowEx[3],
      origem: rowEx[4],
      parametros: rowEx[5],
      entradas: rowEx[6],
    };

    onProgress("Lendo resultados dos talhões...");
    const stmtRes = db.prepare("SELECT talhao, dados FROM resultado WHERE execucao = ?");
    stmtRes.bind([execId]);
    const resultadoRows = [];
    while (stmtRes.step()) {
      resultadoRows.push(stmtRes.get());
    }
    stmtRes.free();

    onProgress(`Calculando áreas, regiões e ranking (${resultadoRows.length} talhões)...`);
    return converterDadosExecucao(execRow, resultadoRows, options);
  }

  let sqlJsPromise = null;
  function loadSqlJs(cdnBase = SQLJS_CDN_BASE) {
    if (sqlJsPromise) return sqlJsPromise;
    sqlJsPromise = new Promise((resolve, reject) => {
      if (typeof initSqlJs === "function") {
        resolve(initSqlJs({ locateFile: (file) => cdnBase + file }));
        return;
      }
      const script = document.createElement("script");
      script.src = `${cdnBase}sql-wasm.js`;
      script.async = true;
      script.onload = () => {
        if (typeof initSqlJs !== "function") {
          reject(new Error("Falha ao inicializar sql.js (WebAssembly)."));
          return;
        }
        resolve(initSqlJs({ locateFile: (file) => cdnBase + file }));
      };
      script.onerror = () => reject(new Error("Não foi possível carregar a biblioteca sql.js da CDN."));
      document.head.appendChild(script);
    });
    return sqlJsPromise;
  }

  async function lerArquivoSqlite(file, options = {}) {
    const onProgress = typeof options.onProgress === "function" ? options.onProgress : () => {};
    if (!file) throw new Error("Nenhum arquivo selecionado.");

    const sizeMb = file.size / (1024 * 1024);
    onProgress(`Inicializando leitor SQLite (WebAssembly)...`);
    const SQL = await loadSqlJs(options.cdnBase || SQLJS_CDN_BASE);

    let buffer = null;
    let bytes = null;
    let db = null;
    try {
      onProgress(`Lendo arquivo (${sizeMb.toFixed(1).replace(".", ",")} MB) em memória...`);
      try {
        buffer = await file.arrayBuffer();
      } catch (err) {
        throw new Error(
          `Não foi possível alocar memória para ler ${sizeMb.toFixed(0)} MB. Em celulares com pouca RAM, feche outras abas ou carregue pelo computador.`
        );
      }

      bytes = new Uint8Array(buffer);
      // Libera referência direta ao ArrayBuffer o quanto antes
      buffer = null;

      const magic = String.fromCharCode(...bytes.slice(0, 15));
      if (magic !== "SQLite format 3") {
        throw new Error("O arquivo selecionado não é um banco SQLite válido.");
      }

      try {
        db = new SQL.Database(bytes);
      } catch (err) {
        const msg = String((err && err.message) || err);
        if (/memory|alloc|abort/i.test(msg)) {
          throw new Error(
            "Memória insuficiente no navegador para abrir este SQLite. Feche outras abas ou utilize um computador."
          );
        }
        throw new Error("Falha ao abrir o banco SQLite: " + msg);
      }
      // Libera os bytes brutos após criar a instância SQLite
      bytes = null;

      const dados = lerSqlJsDatabase(db, { ...options, onProgress });
      return dados;
    } finally {
      if (db) {
        try { db.close(); } catch (_) { /* ignore */ }
      }
      buffer = null;
      bytes = null;
    }
  }

  return {
    SQLJS_VERSION,
    SQLJS_CDN_BASE,
    nRegioes,
    regNome,
    regRotulo,
    regAvisoArea,
    calcularRanking,
    aneisDeGeometria,
    areaHaLambert,
    varPct,
    geometriaLeve,
    converterDadosExecucao,
    lerSqlJsDatabase,
    lerArquivoSqlite,
  };
});
