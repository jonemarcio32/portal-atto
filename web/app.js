/* Portal ATTO — Agricultura Digital
 * Código frontend modular (ES/DOM puro, sem bundler, pronto para GitHub Pages).
 */
(function () {
  "use strict";

  const CFG = window.ATTO_CONFIG || {
    googleClientId: "",
    allowedEmails: [],
    environment: "local",
  };

  const state = {
    user: null,
    varData: null,
    varGeomsMounted: false,
    selectedTalhao: null,
    rusleData: null,
    map: null,
    mapLayers: [],
    gpsWatchId: null,
    gpsMarker: null,
    gpsCircle: null,
  };

  // ---------- Utilitários ----------
  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtDateBr(iso) {
    if (!iso || typeof iso !== "string") return "—";
    const p = iso.slice(0, 10).split("-");
    return p.length === 3 ? `${p[2]}/${p[1]}/${p[0]}` : iso;
  }

  function fmtDateTimeBr(iso) {
    if (!iso || typeof iso !== "string") return "—";
    const [d, t] = iso.split("T");
    const data = fmtDateBr(d);
    return t ? `${data} ${t.slice(0, 5)}` : data;
  }

  function fmtSituacao(s) {
    const mapa = {
      aguardando: "Aguardando",
      antes_emergencia: "Antes da emergência",
      na_janela: "Na janela",
      pronto: "Pronto",
      colhido: "Colhido",
      atrasado: "Atrasado",
    };
    if (!s) return "—";
    return mapa[s] || String(s).replace(/_/g, " ");
  }

  function fmtNum(val, dec = 1) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    return Number(val).toLocaleString("pt-BR", {
      minimumFractionDigits: dec,
      maximumFractionDigits: dec,
    });
  }

  function parseJwtPayload(token) {
    const parts = token.split(".");
    if (parts.length !== 3) return null;
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const json = decodeURIComponent(
      atob(base64)
        .split("")
        .map((c) => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2))
        .join("")
    );
    return JSON.parse(json);
  }

  function setNotice(el, msg, kind = "") {
    if (!el) return;
    el.textContent = msg;
    el.className = "notice" + (kind ? ` notice-${kind}` : "");
    if (!msg) el.classList.add("hidden");
  }

  // ---------- Autenticação Google ----------
  function isEmailAllowed(email) {
    const e = String(email || "").trim().toLowerCase();
    const list = (CFG.allowedEmails || []).map((x) => String(x).trim().toLowerCase()).filter(Boolean);
    return list.includes(e);
  }

  function enterApp(user) {
    state.user = user;
    $("user-email").textContent = user.email;
    $("auth-screen").classList.add("hidden");
    $("app-shell").classList.remove("hidden");
    try {
      sessionStorage.setItem("atto_user", JSON.stringify(user));
    } catch (_) { /* ignore */ }
    setTimeout(() => {
      if (state.map) state.map.invalidateSize();
    }, 150);
  }

  function logout() {
    state.user = null;
    try {
      sessionStorage.removeItem("atto_user");
    } catch (_) { /* ignore */ }
    if (window.google && window.google.accounts && window.google.accounts.id) {
      window.google.accounts.id.disableAutoSelect();
    }
    $("app-shell").classList.add("hidden");
    $("auth-screen").classList.remove("hidden");
    setNotice($("auth-message"), "");
  }

  function handleGoogleCredential(response) {
    try {
      const payload = parseJwtPayload(response.credential);
      if (!payload || !payload.email) {
        setNotice($("auth-message"), "Não foi possível validar o token Google.", "error");
        return;
      }
      if (!payload.email_verified) {
        setNotice($("auth-message"), "A conta Google informada não está verificada.", "error");
        return;
      }
      if (!isEmailAllowed(payload.email)) {
        setNotice(
          $("auth-message"),
          `Acesso negado para ${payload.email}. Este portal é restrito aos usuários autorizados da ATTO Sementes.`,
          "error"
        );
        return;
      }
      setNotice($("auth-message"), "");
      enterApp({ email: payload.email, name: payload.name || payload.email, mode: "google" });
    } catch (err) {
      setNotice($("auth-message"), "Falha ao processar login Google: " + err.message, "error");
    }
  }

  function initAuth() {
    try {
      const saved = sessionStorage.getItem("atto_user");
      if (saved) {
        const u = JSON.parse(saved);
        if (u && (u.mode === "local-preview" || isEmailAllowed(u.email))) {
          enterApp(u);
          return;
        }
      }
    } catch (_) { /* ignore */ }

    const hasClientId = Boolean(CFG.googleClientId && CFG.googleClientId.trim());
    if (!hasClientId) {
      $("local-preview-box").classList.remove("hidden");
      $("btn-local-enter").addEventListener("click", () => {
        enterApp({ email: "previa-local@atto", name: "Prévia local", mode: "local-preview" });
      });
      return;
    }

    const mountGsi = () => {
      if (!window.google || !window.google.accounts || !window.google.accounts.id) {
        setTimeout(mountGsi, 200);
        return;
      }
      window.google.accounts.id.initialize({
        client_id: CFG.googleClientId,
        callback: handleGoogleCredential,
        auto_select: false,
      });
      window.google.accounts.id.renderButton($("google-btn-container"), {
        theme: "outline",
        size: "large",
        text: "signin_with",
        shape: "rectangular",
        locale: "pt-BR",
        width: 300,
      });
    };
    mountGsi();
  }

  // ---------- Navegação por abas ----------
  function initTabs() {
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tab = btn.dataset.tab;
        document.querySelectorAll(".nav-tab").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
        if (tab === "mapa") {
          ensureMap();
          syncVarGeometriesToMap();
          setTimeout(() => state.map && state.map.invalidateSize(), 150);
        }
      });
    });
  }

  // ---------- Módulo 1: Painel de Variabilidade ----------
  function populateFilterOptions(talhoes) {
    const fazendas = [...new Set(talhoes.map((t) => t.fazenda).filter(Boolean))].sort();
    const cultivares = [...new Set(talhoes.map((t) => t.cultivar).filter(Boolean))].sort();
    const fill = (selId, items, labelAll) => {
      const sel = $(selId);
      const prev = sel.value;
      sel.innerHTML = `<option value="">${labelAll}</option>` +
        items.map((x) => `<option value="${escapeHtml(x)}">${escapeHtml(x)}</option>`).join("");
      if (items.includes(prev)) sel.value = prev;
    };
    fill("f-fazenda", fazendas, "Todas");
    fill("f-cultivar", cultivares, "Todas");
  }

  function formatHomogeneidadeCell(h) {
    if (!h || (h.amp_ndre === null || h.amp_ndre === undefined)) {
      return `<div class="cell-sub">Sem imagem S2</div>`;
    }
    const pct = h.var_pct_ndre !== null && h.var_pct_ndre !== undefined
      ? `<span class="pct-big">${fmtNum(h.var_pct_ndre, 1)}%</span>`
      : `<span class="pct-big">—</span>`;
    const cls = h.classe_ndre ? `<span class="tag">${escapeHtml(h.classe_ndre)}</span>` : "";
    return `${pct} ${cls}<div class="cell-sub">NDRE amp: ${fmtNum(h.amp_ndre, 3)} | med: ${fmtNum(h.med_ndre, 3)}</div>`;
  }

  function renderVariabilidade() {
    if (!state.varData || !Array.isArray(state.varData.talhoes)) return;
    const all = state.varData.talhoes;
    const meta = state.varData.meta || {};

    $("var-empty-state").classList.add("hidden");
    $("var-content").classList.remove("hidden");

    $("data-cutoff-bar").classList.remove("hidden");
    const execInfo = meta.execucao_criada
      ? `Execução #${meta.execucao ?? "?"} em ${fmtDateTimeBr(meta.execucao_criada)}`
      : (meta.gerado_em ? `Gerado em ${fmtDateTimeBr(meta.gerado_em)}` : "");
    $("cutoff-text").textContent =
      `Corte: ${fmtDateBr(meta.data_corte)} · ${all.length.toLocaleString("pt-BR")} talhões`;
    $("cutoff-source").textContent =
      [meta.plugin_origem || "Painel de Variabilidade", execInfo].filter(Boolean).join(" · ");

    const probs = Array.isArray(meta.sem_poligono) ? meta.sem_poligono : [];
    const probBox = $("var-problemas-box");
    if (probs.length > 0) {
      setNotice(probBox, `Atenção — talhões sem polígono / pendências: ${probs.join(" | ")}`, "warn");
    } else {
      setNotice(probBox, "");
    }

    const prox15 = all.filter((t) => {
      const d = t.entrada_prevista && t.entrada_prevista.dias_restantes;
      return d !== null && d !== undefined && d >= -2 && d <= 15;
    }).length;
    const areaTotal = all.reduce((s, t) => s + (Number(t.area_ha) || 0), 0);
    const comGee = all.filter((t) => t.homogeneidade && t.homogeneidade.amp_ndre !== null).length;

    $("m-total").textContent = all.length.toLocaleString("pt-BR");
    $("m-proximos").textContent = prox15.toLocaleString("pt-BR");
    $("m-area").textContent = fmtNum(areaTotal, 1);
    $("m-gee").textContent = comGee.toLocaleString("pt-BR");

    const q = $("f-busca").value.trim().toLowerCase();
    const ff = $("f-fazenda").value;
    const fc = $("f-cultivar").value;
    const ordem = $("f-ordem").value;

    let rows = all.filter((t) => {
      if (ff && t.fazenda !== ff) return false;
      if (fc && t.cultivar !== fc) return false;
      if (q) {
        const hay = `${t.fazenda} ${t.talhao} ${t.cultivar} ${t.regiao_agronomica}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    rows.sort((a, b) => {
      if (ordem === "ranking") {
        const ra = (a.ranking && a.ranking.lugar) || 999999;
        const rb = (b.ranking && b.ranking.lugar) || 999999;
        return ra - rb;
      }
      if (ordem === "area_desc") {
        return (Number(b.area_ha) || 0) - (Number(a.area_ha) || 0);
      }
      if (ordem === "fazenda") {
        return `${a.fazenda}|${a.talhao}`.localeCompare(`${b.fazenda}|${b.talhao}`);
      }
      const da = (a.entrada_prevista && a.entrada_prevista.data) || "9999-12-31";
      const db = (b.entrada_prevista && b.entrada_prevista.data) || "9999-12-31";
      return da.localeCompare(db);
    });

    const limit = 250;
    const slice = rows.slice(0, limit);
    $("var-tbody").innerHTML = slice.map((t) => {
      const ent = t.entrada_prevista || {};
      const dias = ent.dias_restantes;
      const diasTxt = dias === null || dias === undefined
        ? ""
        : (dias < 0 ? `${Math.abs(dias)} d atraso` : dias === 0 ? "Hoje" : `em ${dias} d`);
      const urgent = dias !== null && dias !== undefined && dias <= 15 && dias >= -2;
      const rk = t.ranking && t.ranking.lugar ? `${t.ranking.lugar}º / ${t.ranking.de}` : "—";
      const regs = (t.regioes && t.regioes.itens) || [];
      const regTags = regs.map((r) => `<span class="tag">${escapeHtml(r.codigo)}</span>`).join("");
      const sent = t.sentinela || null;
      const faixaTxt = ent.faixa_ini && ent.faixa_fim
        ? `Faixa: ${fmtDateBr(ent.faixa_ini).slice(0, 5)} a ${fmtDateBr(ent.faixa_fim).slice(0, 5)}`
        : "";
      const sitLabel = fmtSituacao(t.situacao);
      const sitClass = t.situacao === "na_janela" ? "tag-warn" : (t.situacao === "pronto" ? "tag-ok" : "");

      return `
        <tr>
          <td><span class="cell-main">${escapeHtml(rk)}</span></td>
          <td>
            <div class="entry-date">${fmtDateBr(ent.data)}</div>
            ${urgent ? `<span class="entry-urgent">${escapeHtml(diasTxt)}</span>` : `<div class="cell-sub">${escapeHtml(diasTxt)}</div>`}
            ${faixaTxt ? `<div class="cell-sub">${escapeHtml(faixaTxt)}</div>` : ""}
            <div class="cell-sub">Base: ${escapeHtml(ent.base || "—")}</div>
          </td>
          <td>
            <div class="cell-main">${escapeHtml(t.fazenda || "—")}</div>
            <div class="cell-sub">Talhão ${escapeHtml(t.talhao)}${t.propriedade ? " · " + escapeHtml(t.propriedade) : ""}</div>
          </td>
          <td>
            <div>${escapeHtml(t.cultivar || "—")}</div>
            <div class="cell-sub">Ciclo: ${escapeHtml(t.ciclo_dias || "—")} d</div>
          </td>
          <td class="num">${fmtNum(t.area_ha, 1)}</td>
          <td>
            ${t.situacao ? `<span class="tag ${sitClass}">${escapeHtml(sitLabel)}</span>` : `<span class="cell-sub">—</span>`}
            ${sent && sent.nome ? `<div class="cell-sub"><strong>${escapeHtml(sent.nome)}:</strong> ${escapeHtml(sent.acao || "")}</div>` : ""}
          </td>
          <td>
            <div>${regTags || "—"}</div>
            <div class="cell-sub">${regs.length ? `~${fmtNum(regs[0].area_estimada_ha, 1)} ha/região` : ""}</div>
          </td>
          <td>${formatHomogeneidadeCell(t.homogeneidade)}</td>
          <td>
            <button type="button" class="btn btn-secondary btn-sm btn-open-ficha" data-chave="${escapeHtml(t.chave)}">Ficha / PDF</button>
          </td>
        </tr>`;
    }).join("");

    $("var-count-foot").textContent = rows.length > limit
      ? `Mostrando ${limit} de ${rows.length} talhões filtrados. Refine os filtros para ver os demais.`
      : `Exibindo ${rows.length} de ${all.length} talhões.`;

    $("var-tbody").querySelectorAll(".btn-open-ficha").forEach((btn) => {
      btn.addEventListener("click", () => {
        const found = all.find((x) => x.chave === btn.dataset.chave);
        if (found) openFicha(found);
      });
    });
  }

  function applyVariabilidadeData(data, statusMsg) {
    state.varData = data;
    state.varGeomsMounted = false;
    populateFilterOptions(data.talhoes);
    renderVariabilidade();
    if (statusMsg) setNotice($("var-load-status"), statusMsg, "ok");
    // Geometria só entra no mapa quando a aba Mapa GPS estiver aberta (lazy load)
    const mapaAtivo = $("tab-mapa").classList.contains("active");
    if (mapaAtivo) syncVarGeometriesToMap();
  }

  function syncVarGeometriesToMap() {
    if (state.varGeomsMounted || !state.varData || !Array.isArray(state.varData.talhoes)) return;
    const withGeom = state.varData.talhoes.filter((t) => t.geometry);
    if (!withGeom.length) return;
    // Remove camada anterior de variabilidade se existir
    state.mapLayers = state.mapLayers.filter((entry) => {
      if (entry.name === "Talhões (Variabilidade)") {
        try { state.map.removeLayer(entry.layer); } catch (_) { /* ignore */ }
        return false;
      }
      return true;
    });
    const fc = {
      type: "FeatureCollection",
      features: withGeom.map((t) => ({
        type: "Feature",
        properties: {
          talhao: t.talhao,
          fazenda: t.fazenda,
          area_ha: t.area_ha,
          entrada_prevista: t.entrada_prevista && t.entrada_prevista.data,
          situacao: fmtSituacao(t.situacao),
          cultivar: t.cultivar,
        },
        geometry: t.geometry,
      })),
    };
    addGeoJsonToMap(fc, "Talhões (Variabilidade)", "#418622");
    state.varGeomsMounted = true;
  }

  async function loadVariabilidadeSqlite(file) {
    const statusEl = $("var-load-status");
    if (!window.AttoSqliteLoader || typeof window.AttoSqliteLoader.lerArquivoSqlite !== "function") {
      setNotice(statusEl, "Leitor SQLite não foi carregado corretamente. Recarregue a página.", "error");
      return;
    }
    try {
      setNotice(statusEl, `Abrindo ${file.name}...`);
      const data = await window.AttoSqliteLoader.lerArquivoSqlite(file, {
        comGeometria: true,
        onProgress: (msg) => setNotice(statusEl, msg),
      });
      applyVariabilidadeData(
        data,
        `SQLite "${file.name}" carregado: ${data.talhoes.length.toLocaleString("pt-BR")} talhões (${data.meta.com_imagem_gee} com imagem). Nada foi enviado a servidor.`
      );
    } catch (err) {
      setNotice(statusEl, "Erro ao abrir SQLite: " + err.message, "error");
    }
  }

  function loadVariabilidadeFile(file) {
    const statusEl = $("var-load-status");
    setNotice(statusEl, `Lendo JSON ${file.name}...`);
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const data = JSON.parse(String(reader.result));
        if (!data || !Array.isArray(data.talhoes)) {
          throw new Error("Formato inválido: esperado objeto com lista 'talhoes'.");
        }
        applyVariabilidadeData(
          data,
          `JSON "${file.name}" carregado: ${data.talhoes.length.toLocaleString("pt-BR")} talhões.`
        );
      } catch (err) {
        setNotice(statusEl, "Erro ao ler JSON de variabilidade: " + err.message, "error");
      }
    };
    reader.onerror = () => setNotice(statusEl, "Não foi possível ler o arquivo selecionado.", "error");
    reader.readAsText(file, "utf-8");
  }

  // ---------- Ficha do Talhão & PDF ----------
  function openFicha(t) {
    state.selectedTalhao = t;
    const ent = t.entrada_prevista || {};
    const h = t.homogeneidade || {};
    const regs = (t.regioes && t.regioes.itens) || [];
    const sent = t.sentinela || null;
    const avisos = Array.isArray(t.avisos) ? t.avisos : [];
    const faixaTxt = ent.faixa_ini && ent.faixa_fim
      ? `${fmtDateBr(ent.faixa_ini)} a ${fmtDateBr(ent.faixa_fim)}`
      : "—";

    $("ficha-title").textContent = `Talhão ${t.talhao} — ${t.fazenda || "Fazenda não informada"}`;
    $("ficha-sub").textContent = `Safra ${t.safra || "—"} · ${t.cultivar || "Cultivar não informada"} · ${fmtNum(t.area_ha, 1)} ha`;

    $("ficha-body").innerHTML = `
      <div class="kv-grid">
        <div class="kv-card"><span>Entrada prevista</span><strong>${fmtDateBr(ent.data)}</strong></div>
        <div class="kv-card"><span>Faixa de entrada</span><strong>${escapeHtml(faixaTxt)}</strong></div>
        <div class="kv-card"><span>Base / Dias restantes</span><strong>${escapeHtml(ent.base || "—")} · ${ent.dias_restantes ?? "—"} d</strong></div>
        <div class="kv-card"><span>Situação</span><strong>${escapeHtml(fmtSituacao(t.situacao))}</strong></div>
        <div class="kv-card"><span>Sentinela</span><strong>${sent && sent.nome ? escapeHtml(sent.nome) : "—"}</strong></div>
        <div class="kv-card"><span>Plantio / Emergência</span><strong>${fmtDateBr(t.data_plantio)} / ${fmtDateBr(t.data_emergencia)}</strong></div>
        <div class="kv-card"><span>Variação NDRE (%)</span><strong>${h.var_pct_ndre !== null && h.var_pct_ndre !== undefined ? fmtNum(h.var_pct_ndre, 1) + "%" : "—"}</strong></div>
        <div class="kv-card"><span>NDRE original (amp / med)</span><strong>${h.amp_ndre !== null && h.amp_ndre !== undefined ? `${fmtNum(h.amp_ndre, 3)} / ${fmtNum(h.med_ndre, 3)}` : "Sem imagem"}</strong></div>
        <div class="kv-card"><span>Confiança / Cobertura</span><strong>${escapeHtml(t.confianca || "—")} · ${h.pct_obs !== null && h.pct_obs !== undefined ? fmtNum(h.pct_obs, 0) + "%" : "—"}</strong></div>
      </div>

      ${sent && sent.acao ? `<div class="notice"><strong>Sentinela (${escapeHtml(sent.nome || "—")}):</strong> ${escapeHtml(sent.acao)}</div>` : ""}
      ${ent.aviso ? `<div class="notice notice-warn">${escapeHtml(ent.aviso)}</div>` : ""}
      ${avisos.length ? `
        <div class="notice">
          <strong>Avisos do cálculo:</strong>
          <ul class="avisos-list">${avisos.map((a) => `<li>${escapeHtml(a)}</li>`).join("")}</ul>
        </div>` : ""}

      <h4 style="margin: 12px 0 6px; color: #1D405A;">Regiões de colheita sugeridas (20 a 70 ha)</h4>
      <div class="table-wrap">
        <table class="data-table" style="min-width: 0;">
          <thead>
            <tr>
              <th>Região</th>
              <th>Descrição</th>
              <th class="num">Área est. (ha)</th>
              <th>Observação</th>
            </tr>
          </thead>
          <tbody>
            ${regs.map((r) => `
              <tr>
                <td><strong>${escapeHtml(r.codigo)}</strong></td>
                <td>${escapeHtml(r.rotulo)}</td>
                <td class="num">${fmtNum(r.area_estimada_ha, 1)}</td>
                <td>${escapeHtml(r.aviso_area || "Dentro da faixa")}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    `;
    $("ficha-modal").classList.remove("hidden");
  }

  function closeFicha() {
    $("ficha-modal").classList.add("hidden");
    state.selectedTalhao = null;
  }

  function downloadFichaPdf() {
    const t = state.selectedTalhao;
    if (!t) return;
    if (!window.jspdf || !window.jspdf.jsPDF) {
      alert("Biblioteca de PDF ainda está carregando. Tente novamente em alguns segundos.");
      return;
    }
    const { jsPDF } = window.jspdf;
    const doc = new jsPDF({ unit: "mm", format: "a4" });
    const ent = t.entrada_prevista || {};
    const h = t.homogeneidade || {};
    const regs = (t.regioes && t.regioes.itens) || [];

    // Cabeçalho ATTO
    doc.setFillColor(29, 64, 90);
    doc.rect(0, 0, 210, 24, "F");
    doc.setTextColor(255, 221, 0);
    doc.setFontSize(14);
    doc.setFont("helvetica", "bold");
    doc.text("PORTAL ATTO — FICHA DE TALHAO", 14, 11);
    doc.setTextColor(255, 255, 255);
    doc.setFontSize(9.5);
    doc.setFont("helvetica", "normal");
    doc.text(`Painel de Variabilidade | Safra ${t.safra || "-"}`, 14, 18);

    doc.setTextColor(27, 39, 51);
    let y = 36;
    doc.setFontSize(13);
    doc.setFont("helvetica", "bold");
    doc.text(`Talhao ${t.talhao} — ${t.fazenda || "-"}`, 14, y);
    y += 8;

    doc.setFontSize(10);
    doc.setFont("helvetica", "normal");
    const lines = [
      `Cultivar: ${t.cultivar || "-"} | Ciclo: ${t.ciclo_dias || "-"} dias | Area: ${fmtNum(t.area_ha, 1)} ha`,
      `Entrada prevista: ${fmtDateBr(ent.data)} (base: ${ent.base || "-"} | dias restantes: ${ent.dias_restantes ?? "-"})`,
      `Faixa de entrada: ${ent.faixa_ini && ent.faixa_fim ? fmtDateBr(ent.faixa_ini) + " a " + fmtDateBr(ent.faixa_fim) : "-"} | Situacao: ${fmtSituacao(t.situacao)}`,
      `Sentinela: ${t.sentinela && t.sentinela.nome ? t.sentinela.nome + " — " + (t.sentinela.acao || "") : "-"}`,
      `Plantio: ${fmtDateBr(t.data_plantio)} | Emergencia: ${fmtDateBr(t.data_emergencia)}`,
      `Homogeneidade (NDRE): ${h.var_pct_ndre !== null && h.var_pct_ndre !== undefined ? fmtNum(h.var_pct_ndre, 1) + "%" : "-"} (amp: ${h.amp_ndre !== null ? fmtNum(h.amp_ndre, 3) : "-"} | med: ${h.med_ndre !== null ? fmtNum(h.med_ndre, 3) : "-"})`,
    ];
    lines.forEach((ln) => {
      doc.text(ln, 14, y);
      y += 7;
    });

    if (ent.aviso) {
      y += 2;
      doc.setFontSize(9);
      doc.setTextColor(82, 98, 112);
      const splitAviso = doc.splitTextToSize(`Obs.: ${ent.aviso}`, 182);
      doc.text(splitAviso, 14, y);
      y += splitAviso.length * 5 + 3;
    }

    y += 4;
    doc.setTextColor(29, 64, 90);
    doc.setFontSize(11);
    doc.setFont("helvetica", "bold");
    doc.text("Regioes de colheita (20 a 70 ha)", 14, y);
    y += 7;
    doc.setFontSize(9.5);
    doc.setFont("helvetica", "normal");
    doc.setTextColor(27, 39, 51);
    regs.forEach((r) => {
      doc.text(`${r.codigo}: ${r.rotulo} — ~${fmtNum(r.area_estimada_ha, 1)} ha ${r.aviso_area ? "(" + r.aviso_area + ")" : ""}`, 14, y);
      y += 6;
    });

    doc.setFontSize(8);
    doc.setTextColor(110, 120, 130);
    doc.text("Estimativa de apoio logistico — confirmar condicoes em campo antes da entrada da colheitadeira.", 14, 286);

    const slug = `${t.fazenda || "fazenda"}_${t.talhao}`.replace(/[^a-zA-Z0-9_-]+/g, "_");
    doc.save(`ATTO_talhao_${slug}.pdf`);
  }

  // ---------- Módulo 2: RUSLE Conservacionista ----------
  function renderRusle(data) {
    state.rusleData = data;
    $("rusle-empty-state").classList.add("hidden");
    $("rusle-content").classList.remove("hidden");

    const talhao = data.talhao || (data.identificacao && data.identificacao.talhao) || "—";
    const fazenda = data.fazenda || (data.identificacao && data.identificacao.fazenda) || "";
    $("r-ident").textContent = fazenda ? `${fazenda} · ${talhao}` : talhao;

    const area = data.area_total_ha ?? (data.resumo && data.resumo.area_total_ha);
    $("r-area").textContent = fmtNum(area, 2);

    const cenarios = data.cenarios || (data.rusle && data.rusle.cenarios) || {};
    const sem = cenarios.SEM_CONSERVACAO || {};
    const otim = cenarios.OTIMIZADO || {};
    $("r-sem").textContent = fmtNum(sem.rusle_t_ha_ano, 2);
    $("r-otim").textContent = fmtNum(otim.rusle_t_ha_ano, 2);

    const nomesCenarios = {
      SEM_CONSERVACAO: "Sem conservação",
      MINIMO: "Mínimo",
      OTIMIZADO: "Otimizado",
      COMPLETO: "Completo",
      PERSONALIZADO: "Personalizado",
    };

    $("r-cenarios-body").innerHTML = Object.entries(cenarios).map(([k, v]) => `
      <tr>
        <td class="cell-main">${escapeHtml(nomesCenarios[k] || k)}</td>
        <td class="num">${fmtNum(v.rusle_t_ha_ano, 2)}</td>
        <td class="num">${fmtNum(v.vegetacao_ha, 2)}</td>
        <td class="num">${fmtNum(v.vegetacao_pct, 1)}%</td>
        <td class="num">${fmtNum(v.producao_ha, 2)}</td>
      </tr>`).join("");

    const zonas = data.zonas || (data.rusle && data.rusle.zonas) || {};
    $("r-zonas-body").innerHTML = Object.entries(zonas).map(([z, st]) => `
      <tr>
        <td class="cell-main">${escapeHtml(z)}</td>
        <td class="num">${fmtNum(st.area_ha, 2)}</td>
        <td class="num">${fmtNum(st.pct_talhao, 1)}%</td>
        <td class="num">${fmtNum(st.decliv_media_pct, 2)}%</td>
        <td class="num">${fmtNum(st.rusle_sem, 2)}</td>
        <td class="num">${fmtNum(st.rusle_com, 2)}</td>
      </tr>`).join("");

    $("rusle-raw-wrap").classList.remove("hidden");
    $("rusle-raw-json").textContent = JSON.stringify(data, null, 2);
  }

  function loadRusleJson(file) {
    const reader = new FileReader();
    reader.onload = () => {
      try {
        renderRusle(JSON.parse(String(reader.result)));
      } catch (err) {
        alert("Erro ao ler relatório RUSLE: " + err.message);
      }
    };
    reader.readAsText(file, "utf-8");
  }

  function loadRuslePngs(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    $("rusle-gallery-wrap").classList.remove("hidden");
    files.forEach((file) => {
      const url = URL.createObjectURL(file);
      const fig = document.createElement("figure");
      fig.className = "gallery-item";
      fig.innerHTML = `<img src="${url}" alt="${escapeHtml(file.name)}"><figcaption>${escapeHtml(file.name)}</figcaption>`;
      $("rusle-gallery").appendChild(fig);
    });
  }

  async function querySrtm(lat, lon) {
    const resEl = $("srtm-result");
    if (Number.isNaN(lat) || Number.isNaN(lon)) {
      setNotice(resEl, "Informe latitude e longitude válidas.", "error");
      return;
    }
    setNotice(resEl, "Consultando elevação SRTM/Copernicus na web...");
    try {
      const url = `https://api.open-meteo.com/v1/elevation?latitude=${encodeURIComponent(lat)}&longitude=${encodeURIComponent(lon)}`;
      const resp = await fetch(url);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const json = await resp.json();
      const elev = json && Array.isArray(json.elevation) ? json.elevation[0] : null;
      if (elev === null || elev === undefined) {
        throw new Error("Sem dado de elevação retornado para este ponto.");
      }
      setNotice(
        resEl,
        `Altitude SRTM estimada em (${lat.toFixed(5)}, ${lon.toFixed(5)}): ${fmtNum(elev, 1)} m.`,
        "ok"
      );
    } catch (err) {
      setNotice(resEl, "Não foi possível consultar o serviço SRTM agora: " + err.message, "error");
    }
  }

  // ---------- Módulo 3: Mapa interativo com GPS ----------
  function ensureMap() {
    if (state.map) return;
    if (!window.L) {
      setNotice($("gps-status"), "Biblioteca de mapa ainda está carregando.", "error");
      return;
    }
    state.map = L.map("map", { zoomControl: true }).setView([-14.235, -51.9253], 5);

    const osm = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 19,
    });
    const sat = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      { attribution: "&copy; Esri World Imagery", maxZoom: 19 }
    );
    sat.addTo(state.map);
    L.control.layers({ "Satélite": sat, "Mapa": osm }).addTo(state.map);
  }

  function addGeoJsonToMap(geojson, layerName, color = "#57AB27") {
    ensureMap();
    if (!state.map) return;
    const layer = L.geoJSON(geojson, {
      style: {
        color,
        weight: 2,
        fillColor: color,
        fillOpacity: 0.16,
      },
      onEachFeature: (feat, lyr) => {
        const p = feat.properties || {};
        const lines = Object.entries(p)
          .filter(([k, v]) => v !== null && v !== "" && k !== "tessellate" && k !== "extrude" && k !== "visibility")
          .slice(0, 8)
          .map(([k, v]) => `<strong>${escapeHtml(k)}:</strong> ${escapeHtml(v)}`);
        if (lines.length) lyr.bindPopup(lines.join("<br>"));
      },
    }).addTo(state.map);
    state.mapLayers.push({ name: layerName, layer });
    try {
      const b = layer.getBounds();
      if (b.isValid()) state.map.fitBounds(b, { padding: [24, 24] });
    } catch (_) { /* ignore */ }
  }

  function loadMapGeoJsons(fileList) {
    const palette = ["#57AB27", "#1D405A", "#B1C800", "#FFDD00"];
    Array.from(fileList || []).forEach((file, idx) => {
      const reader = new FileReader();
      reader.onload = () => {
        try {
          const gj = JSON.parse(String(reader.result));
          addGeoJsonToMap(gj, file.name, palette[idx % palette.length]);
          setNotice($("gps-status"), `Camada "${file.name}" carregada no mapa.`, "ok");
        } catch (err) {
          setNotice($("gps-status"), `Erro ao carregar ${file.name}: ${err.message}`, "error");
        }
      };
      reader.readAsText(file, "utf-8");
    });
  }

  function toggleGps() {
    ensureMap();
    const btn = $("btn-gps-toggle");
    const status = $("gps-status");

    if (state.gpsWatchId !== null) {
      navigator.geolocation.clearWatch(state.gpsWatchId);
      state.gpsWatchId = null;
      btn.textContent = "Ativar GPS";
      btn.classList.remove("btn-gps-active");
      setNotice(status, "Acompanhamento de GPS desativado.");
      return;
    }

    if (!navigator.geolocation) {
      setNotice(status, "Seu navegador não suporta geolocalização GPS.", "error");
      return;
    }

    setNotice(status, "Buscando sinal de GPS...");
    btn.textContent = "Desativar GPS";
    btn.classList.add("btn-gps-active");

    let firstFix = true;
    state.gpsWatchId = navigator.geolocation.watchPosition(
      (pos) => {
        const { latitude, longitude, accuracy } = pos.coords;
        const ll = [latitude, longitude];
        if (!state.gpsMarker) {
          state.gpsMarker = L.circleMarker(ll, {
            radius: 8,
            color: "#1D405A",
            weight: 3,
            fillColor: "#FFDD00",
            fillOpacity: 1,
          }).addTo(state.map).bindPopup("Sua posição atual");
          state.gpsCircle = L.circle(ll, {
            radius: accuracy,
            color: "#1D405A",
            weight: 1,
            fillOpacity: 0.08,
          }).addTo(state.map);
        } else {
          state.gpsMarker.setLatLng(ll);
          state.gpsCircle.setLatLng(ll).setRadius(accuracy);
        }
        if (firstFix) {
          state.map.setView(ll, Math.max(state.map.getZoom(), 15));
          firstFix = false;
        }
        setNotice(status, `GPS ativo: ${latitude.toFixed(5)}, ${longitude.toFixed(5)} (precisão ±${Math.round(accuracy)} m).`, "ok");
      },
      (err) => {
        setNotice(status, "Erro no GPS: " + err.message, "error");
      },
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 15000 }
    );
  }

  // ---------- Inicialização ----------
  function bindEvents() {
    $("btn-logout").addEventListener("click", logout);

    $("input-var-sqlite").addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) loadVariabilidadeSqlite(e.target.files[0]);
      e.target.value = "";
    });
    $("input-var-json").addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) loadVariabilidadeFile(e.target.files[0]);
      e.target.value = "";
    });
    ["f-busca", "f-fazenda", "f-cultivar", "f-ordem"].forEach((id) => {
      $(id).addEventListener("input", renderVariabilidade);
      $(id).addEventListener("change", renderVariabilidade);
    });

    $("btn-ficha-close").addEventListener("click", closeFicha);
    $("btn-ficha-close-2").addEventListener("click", closeFicha);
    $("btn-ficha-pdf").addEventListener("click", downloadFichaPdf);
    $("ficha-modal").addEventListener("click", (e) => {
      if (e.target === $("ficha-modal")) closeFicha();
    });

    $("input-rusle-json").addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) loadRusleJson(e.target.files[0]);
      e.target.value = "";
    });
    $("input-rusle-png").addEventListener("change", (e) => {
      loadRuslePngs(e.target.files);
      e.target.value = "";
    });

    $("btn-srtm-gps").addEventListener("click", () => {
      if (!navigator.geolocation) {
        setNotice($("srtm-result"), "Geolocalização não suportada neste navegador.", "error");
        return;
      }
      setNotice($("srtm-result"), "Obtendo coordenadas do GPS...");
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          $("srtm-lat").value = pos.coords.latitude.toFixed(5);
          $("srtm-lon").value = pos.coords.longitude.toFixed(5);
          querySrtm(pos.coords.latitude, pos.coords.longitude);
        },
        (err) => setNotice($("srtm-result"), "Erro ao obter GPS: " + err.message, "error"),
        { enableHighAccuracy: true, timeout: 10000 }
      );
    });
    $("btn-srtm-query").addEventListener("click", () => {
      querySrtm(parseFloat($("srtm-lat").value), parseFloat($("srtm-lon").value));
    });

    $("input-map-geojson").addEventListener("change", (e) => {
      loadMapGeoJsons(e.target.files);
      e.target.value = "";
    });
    $("btn-gps-toggle").addEventListener("click", toggleGps);
  }

  document.addEventListener("DOMContentLoaded", () => {
    initTabs();
    bindEvents();
    initAuth();
  });
})();
