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
          setTimeout(() => state.map && state.map.invalidateSize(), 150);
        }
      });
    });
  }

  // ---------- Módulo 1: Painel de Variabilidade (painel original do plugin, via Pyodide) ----------
  let varFrameUrl = null;

  function showVariabilidadeHtml(html, nomeArquivo) {
    if (varFrameUrl) URL.revokeObjectURL(varFrameUrl);
    varFrameUrl = URL.createObjectURL(new Blob([html], { type: "text/html" }));
    const frame = $("var-frame");
    frame.src = varFrameUrl;
    frame.classList.remove("hidden");
    $("var-empty-state").classList.add("hidden");
    const corte = (html.match(/"corte":"(\d{4}-\d{2}-\d{2})"/) || [])[1];
    if (corte) {
      $("data-cutoff-bar").classList.remove("hidden");
      $("cutoff-text").textContent = "Análise com corte em " + fmtDateBr(corte);
      $("cutoff-source").textContent = nomeArquivo || "";
    }
  }

  // Entrada com Google já feita; aqui só pedimos permissão de LEITURA do Drive (token temporário, não é guardado).
  function pedirTokenDrive() {
    return new Promise((resolve, reject) => {
      if (!window.google || !window.google.accounts || !window.google.accounts.oauth2) {
        reject(new Error("Biblioteca de login do Google não carregada. Recarregue a página."));
        return;
      }
      const cliente = window.google.accounts.oauth2.initTokenClient({
        client_id: CFG.googleClientId,
        scope: window.AttoDrive.ESCOPO,
        login_hint: state.user && state.user.email,
        callback: (resp) => {
          if (resp && resp.access_token) resolve(resp.access_token);
          else reject(new Error((resp && (resp.error_description || resp.error)) || "Permissão do Drive não concedida."));
        },
        error_callback: (err) => reject(new Error((err && err.message) || "Permissão do Drive não concedida.")),
      });
      cliente.requestAccessToken({ prompt: "" });
    });
  }

  async function loadVariabilidadeDrive() {
    const statusEl = $("var-load-status");
    const btn = $("btn-var-drive");
    try {
      btn.disabled = true;
      setNotice(statusEl, "Pedindo acesso de leitura ao Drive...");
      const token = await pedirTokenDrive();
      setNotice(statusEl, "Procurando a análise mais recente na pasta do Drive...");
      const arq = await window.AttoDrive.maisRecente(token, CFG.driveFolderId);
      const mb = (Number(arq.size) / 1048576).toFixed(0);
      const arquivo = await window.AttoDrive.baixar(token, arq, {
        onProgress: (p) => setNotice(statusEl, `Baixando ${arq.name} (${mb} MB): ${Math.round(p * 100)}%`),
      });
      const html = await window.AttoPainel.gerar(arquivo, { onProgress: (msg) => setNotice(statusEl, msg) });
      showVariabilidadeHtml(html, arq.name);
      const guardou = await guardarAnalise(arquivo, html, { nome: arq.name, modificadoEm: Date.parse(arq.modifiedTime) || Date.now(), origem: "drive" });
      setNotice(
        statusEl,
        `"${arq.name}" (atualizado no Drive em ${fmtDateBr(arq.modifiedTime)}) carregado.` + (guardou ? " Fica salva neste aparelho até você abrir uma mais nova." : ""),
        "ok"
      );
    } catch (err) {
      setNotice(statusEl, "Drive: " + err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  // ---- Análise guardada no navegador (IndexedDB) até ser trocada por uma mais nova ----
  async function guardarAnalise(arquivo, html, meta) {
    if (!window.AttoStore) return false;
    const ok = await window.AttoStore.salvar(arquivo, html, meta);
    if (ok) mostrarAnaliseGuardada(meta.nome, meta.modificadoEm);
    return ok;
  }

  function mostrarAnaliseGuardada(nome, modificadoEm) {
    const el = $("var-saved");
    if (!el) return;
    el.classList.remove("hidden");
    $("var-saved-text").textContent =
      `Análise guardada neste aparelho: ${nome} (arquivo de ${new Date(modificadoEm).toLocaleString("pt-BR", { timeZone: "America/Cuiaba" })}). ` +
      "Ela abre sozinha nas próximas visitas e só é trocada quando você carregar outra mais nova.";
  }

  async function restaurarVariabilidade() {
    if (!window.AttoStore) return;
    const salvo = await window.AttoStore.carregar();
    if (!salvo || !salvo.html) return;
    showVariabilidadeHtml(salvo.html, salvo.nome);
    mostrarAnaliseGuardada(salvo.nome, salvo.modificadoEm);
  }

  async function esquecerAnalise() {
    if (!window.confirm("Remover a análise guardada neste aparelho? O arquivo original continua onde está.")) return;
    await window.AttoStore.apagar();
    $("var-saved").classList.add("hidden");
    $("var-frame").classList.add("hidden");
    $("var-empty-state").classList.remove("hidden");
    $("data-cutoff-bar").classList.add("hidden");
  }

  async function loadVariabilidadeSqlite(file) {
    const statusEl = $("var-load-status");
    if (!window.AttoPainel || typeof window.AttoPainel.gerar !== "function") {
      setNotice(statusEl, "O motor do painel não foi carregado. Recarregue a página.", "error");
      return;
    }
    try {
      const novo = { nome: file.name, modificadoEm: file.lastModified, tamanho: file.size };
      const salvo = window.AttoStore ? await window.AttoStore.carregar() : null;
      const decisao = window.AttoStore ? window.AttoStore.decidirSubstituicao(salvo, novo) : "substituir";
      if (decisao === "confirmar") {
        const quando = (ms) => new Date(ms).toLocaleString("pt-BR", { timeZone: "America/Cuiaba" });
        const ok = window.confirm(
          `O arquivo escolhido (${quando(file.lastModified)}) é MAIS ANTIGO que a análise guardada (${quando(salvo.modificadoEm)}).\n\nSubstituir mesmo assim?`
        );
        if (!ok) return;
      }
      setNotice(statusEl, `Abrindo ${file.name}...`);
      const html = await window.AttoPainel.gerar(file, { onProgress: (msg) => setNotice(statusEl, msg) });
      showVariabilidadeHtml(html, file.name);
      const guardou = await guardarAnalise(file, html, { nome: file.name, modificadoEm: file.lastModified, origem: "computador" });
      setNotice(
        statusEl,
        `"${file.name}" carregado.` + (guardou ? " Ficou guardada neste aparelho e substitui a anterior." : " Não foi possível guardar neste navegador (modo privado ou sem espaço)."),
        "ok"
      );
    } catch (err) {
      setNotice(statusEl, "Erro ao abrir o SQLite: " + err.message, "error");
    }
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


  // ---------- RUSLE no navegador (código original do plugin via Pyodide) ----------
  const rusleEstado = { mdt: null, geojson: null, talhoes: [] };

  function rusleAviso(texto, tipo) {
    const el = $("rusle-status");
    el.classList.remove("hidden");
    setNotice(el, texto, tipo || "info");
  }

  function rusleAtualizarBotoes() {
    $("btn-rusle-listar").disabled = !(rusleEstado.mdt && rusleEstado.geojson);
  }

  function rusleDesenharLista() {
    const filtro = ($("rusle-busca").value || "").trim().toLowerCase();
    const caixa = $("rusle-talhoes");
    const marcados = new Set(Array.from(caixa.querySelectorAll("input:checked")).map((i) => i.value));
    caixa.innerHTML = "";
    rusleEstado.talhoes.forEach((t) => {
      const rotulo = `${t.fazenda || "(sem fazenda)"} — talhão ${t.talhao || t.idx}`;
      if (filtro && rotulo.toLowerCase().indexOf(filtro) < 0) return;
      const l = document.createElement("label");
      l.innerHTML = `<input type="checkbox" value="${t.idx}" ${marcados.has(String(t.idx)) ? "checked" : ""}> ${escapeHtml(rotulo)} <small>${t.ha_no_mdt} ha no MDT${t.ha_no_mdt + 0.5 < t.ha_total ? " (parcial)" : ""}</small>`;
      caixa.appendChild(l);
    });
  }

  function rusleParametros() {
    const n = (id) => Number($(id).value);
    return {
      PARAM_R: n("rp-R"), PARAM_K: n("rp-K"), PARAM_C: n("rp-C"), PARAM_SOIL_GROUP: n("rp-solo"),
      PARAM_CORD_WIDTH: n("rp-cord"), PARAM_SPECIES: $("rp-especie").value,
      PARAM_FLOW_THRESHOLD: n("rp-fluxo"), PARAM_WIDTH_HIGH: n("rp-wh"), PARAM_WIDTH_MOD: n("rp-wm"),
      PARAM_WIDTH_LOW: n("rp-wl"), PARAM_SCENARIO_ZONES: $("rp-zonas").value, PARAM_SCENARIO_RISKS: $("rp-riscos").value,
    };
  }

  async function rusleListar() {
    $("btn-rusle-listar").disabled = true;
    rusleAviso("Lendo o MDT e os limites (a primeira vez baixa o Python do navegador, ~30 MB)...", "info");
    try {
      const r = await window.AttoRusle.listar(rusleEstado.mdt, rusleEstado.geojson, { onProgress: (m) => rusleAviso(m, "info") });
      rusleEstado.talhoes = r.talhoes;
      if (!r.talhoes.length) {
        rusleAviso("Nenhum talhão do GeoJSON cai dentro do MDT escolhido. Confira se são da mesma região.", "error");
        $("rusle-talhoes-wrap").classList.add("hidden");
      } else {
        rusleAviso(`MDT ${r.mdt.largura}×${r.mdt.altura} px (${r.mdt.resolucao_m.toFixed(2)} m, ${r.mdt.crs}). ${r.talhoes.length} talhão(ões) dentro do MDT — marque os que deseja calcular.`, "ok");
        $("rusle-talhoes-wrap").classList.remove("hidden");
        rusleDesenharLista();
      }
    } catch (err) {
      rusleAviso("Não consegui ler os arquivos: " + err.message, "error");
    } finally {
      rusleAtualizarBotoes();
    }
  }

  function baixarBytes(bytes, nome, tipo) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([bytes], { type: tipo || "application/octet-stream" }));
    a.download = nome;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
  }

  async function rusleRodar() {
    const indices = Array.from($("rusle-talhoes").querySelectorAll("input:checked")).map((i) => Number(i.value));
    if (!indices.length) { rusleAviso("Marque pelo menos um talhão.", "error"); return; }
    if (indices.length > 5 && !confirm(indices.length + " talhões podem levar vários minutos e muita memória. Continuar?")) return;
    const log = $("rusle-log");
    log.classList.remove("hidden");
    log.textContent = "";
    $("btn-rusle-rodar").disabled = true;
    $("rusle-downloads").classList.add("hidden");
    $("rusle-downloads").innerHTML = "";
    const inicio = Date.now();
    rusleAviso("Calculando... isso leva cerca de 1 minuto por talhão. Não feche a aba.", "info");
    try {
      const r = await window.AttoRusle.executar(rusleEstado.mdt, rusleEstado.geojson, indices, rusleParametros(), {
        onProgress: (m) => rusleAviso(m, "info"),
        onPercent: (p) => { $("rusle-contagem").textContent = p + "%"; },
        onLog: (nivel, m) => { log.textContent += (nivel === "aviso" ? "⚠ " : nivel === "erro" ? "✖ " : "") + m + "\n"; log.scrollTop = log.scrollHeight; },
      });
      const nomes = Object.keys(r.arquivos);
      const dec = new TextDecoder("utf-8");
      const jsons = nomes.filter((n) => /relatorio_simulacao\.json$/.test(n)).sort();
      if (jsons.length) renderRusle(JSON.parse(dec.decode(r.arquivos[jsons[0]])));
      $("rusle-gallery").innerHTML = "";
      const pngs = nomes.filter((n) => /\.png$/i.test(n)).sort();
      if (pngs.length) $("rusle-gallery-wrap").classList.remove("hidden");
      pngs.forEach((n) => {
        const url = URL.createObjectURL(new Blob([r.arquivos[n]], { type: "image/png" }));
        const fig = document.createElement("figure");
        fig.className = "gallery-item";
        fig.innerHTML = `<img src="${url}" alt="${escapeHtml(n)}"><figcaption>${escapeHtml(n)}</figcaption>`;
        $("rusle-gallery").appendChild(fig);
      });
      const dl = $("rusle-downloads");
      dl.classList.remove("hidden");
      const botao = (texto, fn) => { const b = document.createElement("button"); b.type = "button"; b.className = "btn btn-secondary"; b.textContent = texto; b.addEventListener("click", fn); dl.appendChild(b); };
      botao("Baixar tudo (.zip)", () => baixarBytes(r.zip, "resultado_rusle.zip", "application/zip"));
      nomes.filter((n) => /\.gpkg$/i.test(n)).forEach((n) => botao("Baixar " + n.split("/").pop() + " (QGIS)", () => baixarBytes(r.arquivos[n], n.split("/").pop())));
      rusleAviso(`Pronto em ${Math.round((Date.now() - inicio) / 1000)} s. Resultado abaixo; o .zip tem GeoPackage, mapas, relatório e rasters.`, "ok");
      $("rusle-content").scrollIntoView({ behavior: "smooth" });
    } catch (err) {
      rusleAviso("O cálculo falhou: " + err.message, "error");
    } finally {
      $("btn-rusle-rodar").disabled = false;
    }
  }

  function initRusleCalculo() {
    $("input-rusle-mdt").addEventListener("change", (e) => {
      rusleEstado.mdt = (e.target.files && e.target.files[0]) || null;
      $("rusle-mdt-nome").textContent = rusleEstado.mdt ? "MDT: " + rusleEstado.mdt.name : "1. Escolher MDT (.tif)";
      $("rusle-talhoes-wrap").classList.add("hidden");
      rusleAtualizarBotoes();
    });
    $("input-rusle-gj").addEventListener("change", (e) => {
      rusleEstado.geojson = (e.target.files && e.target.files[0]) || null;
      $("rusle-gj-nome").textContent = rusleEstado.geojson ? "Limites: " + rusleEstado.geojson.name : "2. Escolher limites (.geojson)";
      $("rusle-talhoes-wrap").classList.add("hidden");
      rusleAtualizarBotoes();
    });
    $("btn-rusle-listar").addEventListener("click", rusleListar);
    $("rusle-busca").addEventListener("input", rusleDesenharLista);
    $("btn-rusle-rodar").addEventListener("click", rusleRodar);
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

    if (window.AttoDrive && window.AttoDrive.pastaValida(CFG.driveFolderId)) {
      $("btn-var-drive").classList.remove("hidden");
      $("btn-var-drive").addEventListener("click", loadVariabilidadeDrive);
    }
    $("btn-var-forget").addEventListener("click", esquecerAnalise);
    $("input-var-sqlite").addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) loadVariabilidadeSqlite(e.target.files[0]);
      e.target.value = "";
    });

    initRusleCalculo();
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
    restaurarVariabilidade();
    initAuth();
  });
})();
