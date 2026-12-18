const DATA_URL = "./data/properties.json";
const STATUS_URL = "./data/status.json";
const GH_OWNER = "claudioagiordanoMDP";
const GH_REPO = "MDP-propiedades-tracker";
const GH_BRANCH = "main";
const GH_SEEN_PATH = "docs/data/seen_properties.json";
const GH_API_URL = `https://api.github.com/repos/${GH_OWNER}/${GH_REPO}/contents/${GH_SEEN_PATH}`;
const GH_TOKEN_STORAGE_KEY = "mdp_gh_pat_v1";
const AUTO_RELOAD_MS = 5 * 60 * 1000;

const EXCLUDED_NEIGHBORHOODS_CLIENT_RX =
  /\b(?:playa\s+serena|chapadmalal|san\s+patricio|san\s+jacinto|sierras?\s+de\s+los\s+padres|la\s+florida|faro(?:\s+norte)?|(?:los\s+)?acantilados|(?:el\s+)?sosiego|mar\s+de\s+cobo|alfar|bosques?\s+(?:de\s+)?peralta\s+ramos|camet)\b/i;

function stripAccentsClient(str) {
  return String(str || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
}

function isExcludedPropertyClient(p) {
  const blob = stripAccentsClient(
    `${p.title || ""} ${p.address || ""} ${(p.url || "").replace(/[-/]/g, " ")}`
  );
  return EXCLUDED_NEIGHBORHOODS_CLIENT_RX.test(blob);
}

let allProperties = [];
let modalPhotos = [];
let modalPhotoIndex = 0;

let seenKeys = new Set();
let shortlistKeys = new Set();
let currentFileSha = null;
let saveQueue = Promise.resolve();

function getGhToken() {
  try {
    return (localStorage.getItem(GH_TOKEN_STORAGE_KEY) || "").trim();
  } catch {
    return "";
  }
}

function setGhToken(token) {
  try {
    if (token) {
      localStorage.setItem(GH_TOKEN_STORAGE_KEY, token.trim());
    } else {
      localStorage.removeItem(GH_TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignorar
  }
  updateGhAuthBadge();
}

function safeDecode(val) {
  try {
    return decodeURIComponent(val);
  } catch {
    return val;
  }
}

function normalizeSeenKey(url) {
  if (!url) return "";
  try {
    const raw = String(url).trim();
    const withProto = /^https?:\/\//i.test(raw) ? raw : `https://${raw}`;
    const u = new URL(withProto);
    const host = u.hostname.toLowerCase().replace(/^www\./, "");
    const path = safeDecode(u.pathname).replace(/\/+$/, "").toLowerCase();
    const search = safeDecode(u.search).toLowerCase();
    return `${host}${path}${search}`.trim();
  } catch {
    return safeDecode(String(url))
      .trim()
      .toLowerCase()
      .replace(/^https?:\/\//, "")
      .replace(/^www\./, "")
      .replace(/\/+$/, "");
  }
}

function utf8ToBase64(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}

function base64ToUtf8(b64) {
  const bin = atob(b64.replace(/\s+/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

function setSyncStatus(msg, isError = false) {
  if (!els.ghSyncStatus) return;
  els.ghSyncStatus.textContent = msg;
  els.ghSyncStatus.classList.toggle("error", isError);
}

function updateGhAuthBadge() {
  if (!els.btnGhAuth) return;
  const hasToken = Boolean(getGhToken());
  els.btnGhAuth.textContent = hasToken ? "🟢 GitHub conectado" : "🔑 Conectar GitHub";
  els.btnGhAuth.classList.toggle("connected", hasToken);
}

async function fetchSeenFromGitHub() {
  const token = getGhToken();
  const headers = { Accept: "application/vnd.github+json" };
  if (token) headers.Authorization = `Bearer ${token}`;

  // Leemos directo desde la API de GitHub para evitar caché de GitHub Pages y obtener el SHA real
  const resp = await fetch(`${GH_API_URL}?ref=${GH_BRANCH}&t=${Date.now()}`, {
    headers,
    cache: "no-store",
  });

  if (resp.status === 404) {
    currentFileSha = null;
    seenKeys = new Set();
    shortlistKeys = new Set();
    return;
  }
  if (!resp.ok) throw new Error(`GitHub API HTTP ${resp.status}`);

  const meta = await resp.json();
  currentFileSha = meta.sha || null;
  const decoded = base64ToUtf8(meta.content || "");
  const data = JSON.parse(decoded);

  const list = Array.isArray(data) ? data : data.seen_keys;
  const shortList = Array.isArray(data?.shortlist_keys) ? data.shortlist_keys : [];

  seenKeys = new Set((list || []).map(normalizeSeenKey).filter(Boolean));
  shortlistKeys = new Set(shortList.map(normalizeSeenKey).filter(Boolean));
}

function persistToGitHub() {
  const token = getGhToken();
  if (!token) {
    setSyncStatus("Conectá tu token de GitHub para guardar cambios.", true);
    if (els.ghAuthModal) els.ghAuthModal.classList.remove("hidden");
    return Promise.resolve();
  }

  saveQueue = saveQueue
    .then(async () => {
      setSyncStatus("Guardando en GitHub...");
      const payloadObj = {
        exported_at: new Date().toISOString(),
        seen_keys: [...seenKeys],
        shortlist_keys: [...shortlistKeys],
      };
      const contentB64 = utf8ToBase64(JSON.stringify(payloadObj, null, 2) + "\n");

      const putFile = async (sha) => {
        const body = {
          message: "chore: actualizar vistas y posibles opciones desde web",
          content: contentB64,
          branch: GH_BRANCH,
        };
        if (sha) body.sha = sha;

        return fetch(GH_API_URL, {
          method: "PUT",
          headers: {
            Accept: "application/vnd.github+json",
            Authorization: `Bearer ${token}`,
            "Content-Type": "application/json",
          },
          body: JSON.stringify(body),
        });
      };

      let resp = await putFile(currentFileSha);

      // Si otro proceso (ej. cron horario) cambió el archivo, refrescamos SHA y reintentamos
      if (resp.status === 409 || resp.status === 422) {
        const latestResp = await fetch(`${GH_API_URL}?ref=${GH_BRANCH}&t=${Date.now()}`, {
          headers: {
            Accept: "application/vnd.github+json",
            Authorization: `Bearer ${token}`,
          },
          cache: "no-store",
        });
        if (latestResp.ok) {
          const latestMeta = await latestResp.json();
          currentFileSha = latestMeta.sha || null;
          resp = await putFile(currentFileSha);
        }
      }

      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.message || `HTTP ${resp.status}`);
      }

      const result = await resp.json();
      currentFileSha = result?.content?.sha || currentFileSha;
      setSyncStatus("✓ Guardado en GitHub");
      setTimeout(() => setSyncStatus(""), 3000);
    })
    .catch((err) => {
      setSyncStatus(`Error al guardar en GitHub: ${err.message}`, true);
    });

  return saveQueue;
}

function isPropertySeen(url) {
  const norm = normalizeSeenKey(url);
  return norm ? seenKeys.has(norm) : false;
}

function isPropertyShortlisted(url) {
  const norm = normalizeSeenKey(url);
  return norm ? shortlistKeys.has(norm) : false;
}

function markAsSeen(url) {
  const norm = normalizeSeenKey(url);
  if (!norm || seenKeys.has(norm)) return;
  seenKeys.add(norm);
  renderTable();
  persistToGitHub();
}

function toggleSeen(url) {
  const norm = normalizeSeenKey(url);
  if (!norm) return;
  if (seenKeys.has(norm)) {
    seenKeys.delete(norm);
  } else {
    seenKeys.add(norm);
  }
  renderTable();
  persistToGitHub();
}

function toggleShortlist(url) {
  const norm = normalizeSeenKey(url);
  if (!norm) return;
  if (shortlistKeys.has(norm)) {
    shortlistKeys.delete(norm);
  } else {
    shortlistKeys.add(norm);
    seenKeys.add(norm);
  }
  renderTable();
  persistToGitHub();
}

const els = {
  lastUpdated: document.getElementById("last-updated"),
  statMatches: document.getElementById("stat-matches"),
  statAgencies: document.getElementById("stat-agencies"),
  statPages: document.getElementById("stat-pages"),
  statAvgPrice: document.getElementById("stat-avg-price"),
  searchInput: document.getElementById("search-input"),
  typeFilter: document.getElementById("type-filter"),
  seenFilter: document.getElementById("seen-filter"),
  sortSelect: document.getElementById("sort-select"),
  tabNew: document.getElementById("tab-new"),
  tabSeen: document.getElementById("tab-seen"),
  tabShortlist: document.getElementById("tab-shortlist"),
  tabAll: document.getElementById("tab-all"),
  countNew: document.getElementById("count-new"),
  countSeen: document.getElementById("count-seen"),
  countShortlist: document.getElementById("count-shortlist"),
  countAll: document.getElementById("count-all"),
  ghSyncStatus: document.getElementById("gh-sync-status"),
  tbody: document.getElementById("properties-tbody"),
  btnRefresh: document.getElementById("btn-refresh"),
  btnGhAuth: document.getElementById("btn-gh-auth"),
  ghAuthModal: document.getElementById("gh-auth-modal"),
  ghAuthClose: document.getElementById("gh-auth-close"),
  ghTokenInput: document.getElementById("gh-token-input"),
  btnGhSave: document.getElementById("btn-gh-save"),
  btnGhClear: document.getElementById("btn-gh-clear"),
  btnCoverage: document.getElementById("btn-coverage"),
  btnAddAgency: document.getElementById("btn-add-agency"),
  addAgencyModal: document.getElementById("add-agency-modal"),
  addAgencyClose: document.getElementById("add-agency-close"),
  newAgencyName: document.getElementById("new-agency-name"),
  newAgencyUrl: document.getElementById("new-agency-url"),
  newAgencySnippet: document.getElementById("new-agency-snippet"),
  btnCopySnippet: document.getElementById("btn-copy-snippet"),
  photoModal: document.getElementById("photo-modal"),
  photoModalClose: document.getElementById("photo-modal-close"),
  photoModalTitle: document.getElementById("photo-modal-title"),
  photoModalImg: document.getElementById("photo-modal-img"),
  photoPrev: document.getElementById("photo-prev"),
  photoNext: document.getElementById("photo-next"),
  photoCounter: document.getElementById("photo-counter"),
  coverageModal: document.getElementById("coverage-modal"),
  coverageModalClose: document.getElementById("coverage-modal-close"),
  coverageSummary: document.getElementById("coverage-summary"),
  coverageTbody: document.getElementById("coverage-tbody"),
};

function syncTabsWithSeenFilter() {
  const mode = els.seenFilter ? els.seenFilter.value : "unseen";
  const map = {
    unseen: els.tabNew,
    seen: els.tabSeen,
    shortlist: els.tabShortlist,
    all: els.tabAll,
  };
  [els.tabNew, els.tabSeen, els.tabShortlist, els.tabAll].filter(Boolean).forEach((btn) => {
    const active = btn === map[mode];
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
}

function setSeenMode(mode) {
  if (els.seenFilter) els.seenFilter.value = mode;
  syncTabsWithSeenFilter();
  renderTable();
}

function formatUSD(amount) {
  if (!amount && amount !== 0) return "Consultar";
  return "USD " + Number(amount).toLocaleString("es-AR");
}

function formatArgentinaDate(isoStr) {
  if (!isoStr) return "Sin datos";
  try {
    const dt = new Date(isoStr);
    return (
      new Intl.DateTimeFormat("es-AR", {
        timeZone: "America/Argentina/Buenos_Aires",
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }).format(dt) + " hs"
    );
  } catch {
    return isoStr;
  }
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function openPhotoModal(photos, title) {
  if (!photos || !photos.length) return;
  modalPhotos = photos;
  modalPhotoIndex = 0;
  els.photoModalTitle.textContent = title || "Fotos de la propiedad";
  renderModalPhoto();
  els.photoModal.classList.remove("hidden");
}

function renderModalPhoto() {
  els.photoModalImg.src = modalPhotos[modalPhotoIndex];
  els.photoCounter.textContent = `Foto ${modalPhotoIndex + 1} de ${modalPhotos.length}`;
  els.photoPrev.style.visibility = modalPhotos.length > 1 ? "visible" : "hidden";
  els.photoNext.style.visibility = modalPhotos.length > 1 ? "visible" : "hidden";
}

function updateSeenFilterCounts() {
  const total = allProperties.length;
  const seenCount = allProperties.filter((p) => isPropertySeen(p.url)).length;
  const unseenCount = total - seenCount;
  const shortlistCount = allProperties.filter((p) => isPropertyShortlisted(p.url)).length;

  if (els.countNew) els.countNew.textContent = unseenCount;
  if (els.countSeen) els.countSeen.textContent = seenCount;
  if (els.countShortlist) els.countShortlist.textContent = shortlistCount;
  if (els.countAll) els.countAll.textContent = total;
  if (els.statMatches) els.statMatches.textContent = unseenCount.toLocaleString("es-AR");

  if (!els.seenFilter) return;
  const optAll = els.seenFilter.querySelector('option[value="all"]');
  const optUnseen = els.seenFilter.querySelector('option[value="unseen"]');
  const optSeen = els.seenFilter.querySelector('option[value="seen"]');
  const optShort = els.seenFilter.querySelector('option[value="shortlist"]');
  if (optAll) optAll.textContent = `Todos los enlaces (${total})`;
  if (optUnseen) optUnseen.textContent = `Solo sin ver (${unseenCount})`;
  if (optSeen) optSeen.textContent = `Solo ya vistos (${seenCount})`;
  if (optShort) optShort.textContent = `Posibles opciones (${shortlistCount})`;
  syncTabsWithSeenFilter();
}

function renderTable() {
  updateSeenFilterCounts();
  const q = els.searchInput.value.trim().toLowerCase();
  const typeVal = els.typeFilter.value;
  const seenVal = els.seenFilter ? els.seenFilter.value : "unseen";
  const sortVal = els.sortSelect.value;

  const filtered = allProperties
    .filter((p) => {
      if (typeVal && p.property_type !== typeVal) return false;
      const isSeen = isPropertySeen(p.url);
      const isShort = isPropertyShortlisted(p.url);
      if (seenVal === "unseen" && isSeen) return false;
      if (seenVal === "seen" && !isSeen) return false;
      if (seenVal === "shortlist" && !isShort) return false;
      if (q) {
        const hay = `${p.address || ""} ${p.title || ""} ${p.seller || ""} ${p.agency_name || ""} ${p.property_type || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    })
    .sort((a, b) => {
      if (sortVal === "price-desc") return (b.price_usd || 0) - (a.price_usd || 0);
      if (sortVal === "area-desc") return (b.built_area_m2 || 0) - (a.built_area_m2 || 0);
      if (sortVal === "agency-asc") return (a.seller || "").localeCompare(b.seller || "", "es");
      return (a.price_usd || 0) - (b.price_usd || 0);
    });

  if (!filtered.length) {
    let emptyMsg = "No hay propiedades que coincidan con el filtro actual.";
    if (seenVal === "unseen") {
      emptyMsg = "No hay propiedades nuevas sin ver por ahora. Revisá la pestaña Vistas.";
    } else if (seenVal === "shortlist") {
      emptyMsg = "Todavía no marcaste ninguna propiedad como posible opción.";
    }
    els.tbody.innerHTML = `
      <tr>
        <td colspan="5" class="empty-state">${emptyMsg}</td>
      </tr>
    `;
    return;
  }

  els.tbody.innerHTML = filtered
    .map((p, idx) => {
      const photos = Array.isArray(p.photos) ? p.photos : [];
      const photoCell = photos.length
        ? `<button class="photo-thumb-btn" type="button" data-idx="${idx}" title="Ampliar fotos">
             <img src="${escapeHtml(photos[0])}" alt="Foto de ${escapeHtml(p.address)}" loading="lazy" />
             ${photos.length > 1 ? `<span class="photo-badge">+${photos.length - 1}</span>` : ""}
           </button>`
        : `<div class="no-photo">Sin foto</div>`;

      const showTitleSub =
        p.title && p.address && p.title.toLowerCase() !== p.address.toLowerCase();
      const isSeen = isPropertySeen(p.url);
      const isShort = isPropertyShortlisted(p.url);
      const fichaLink = p.agency_ficha_url
        ? `<a class="seller-link" href="${escapeHtml(p.agency_ficha_url)}" target="_blank" rel="noopener noreferrer">Ficha en directorio ↗</a>`
        : "";

      return `
        <tr class="${isSeen ? "is-seen" : ""} ${isShort ? "is-shortlist" : ""}">
          <td class="col-photos">${photoCell}</td>
          <td class="col-address">
            <div class="address-main">${escapeHtml(p.address || p.title)}</div>
            ${showTitleSub ? `<div class="address-sub">${escapeHtml(p.title)}</div>` : ""}
            <div class="meta-pills">
              <span class="meta-pill">${escapeHtml(p.property_type)}</span>
              <span class="meta-pill">${p.bedrooms} dorm.</span>
              <span class="meta-pill">${p.garages} coch.</span>
              <span class="meta-pill">${p.built_area_m2} m² cub.</span>
              <span class="meta-pill ok">Patio</span>
              <span class="meta-pill ok">Apto crédito</span>
            </div>
          </td>
          <td class="col-price">
            <div class="price-value">${formatUSD(p.price_usd)}</div>
          </td>
          <td class="col-seller">
            <div class="seller-name">${escapeHtml(p.seller || p.agency_name)}</div>
            ${fichaLink}
          </td>
          <td class="col-link">
            <div class="link-actions">
              <a class="btn-primary property-ext-link" href="${escapeHtml(p.url)}" data-url="${escapeHtml(p.url)}" target="_blank" rel="noopener noreferrer">
                Ver propiedad ↗
              </a>
              <button class="btn-seen-toggle ${isSeen ? "seen" : ""}" type="button" data-url="${escapeHtml(p.url)}" title="Guardar estado visto en GitHub">
                ${isSeen ? "✓ Visto" : "Marcar visto"}
              </button>
              <button class="btn-shortlist-toggle ${isShort ? "active" : ""}" type="button" data-url="${escapeHtml(p.url)}" title="Guardar como posible opción en GitHub">
                ${isShort ? "★ Posible opción" : "☆ Posible opción"}
              </button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");

  els.tbody.querySelectorAll(".photo-thumb-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = filtered[Number(btn.dataset.idx)];
      openPhotoModal(item.photos, item.address || item.title);
    });
  });

  els.tbody.querySelectorAll(".property-ext-link").forEach((link) => {
    const handler = () => markAsSeen(link.dataset.url);
    link.addEventListener("click", handler);
    link.addEventListener("auxclick", handler);
    link.addEventListener("contextmenu", handler);
  });

  els.tbody.querySelectorAll(".btn-seen-toggle").forEach((btn) => {
    btn.addEventListener("click", () => toggleSeen(btn.dataset.url));
  });

  els.tbody.querySelectorAll(".btn-shortlist-toggle").forEach((btn) => {
    btn.addEventListener("click", () => toggleShortlist(btn.dataset.url));
  });
}

async function loadProperties() {
  try {
    await fetchSeenFromGitHub();
  } catch (err) {
    setSyncStatus(`No se pudo leer seen_properties.json de GitHub (${err.message})`, true);
  }

  try {
    const resp = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();

    const rawList = Array.isArray(data.properties) ? data.properties : [];
    allProperties = rawList.filter((p) => !isExcludedPropertyClient(p));
    els.lastUpdated.textContent = formatArgentinaDate(data.updated_at);

    const st = data.stats || {};
    els.statAgencies.textContent = `${st.agencies_responded ?? 0} / ${st.agencies_scanned ?? 0}`;
    els.statPages.textContent = (st.property_pages_checked ?? 0).toLocaleString("es-AR");

    if (allProperties.length) {
      const avg = Math.round(
        allProperties.reduce((acc, p) => acc + (p.price_usd || 0), 0) / allProperties.length
      );
      els.statAvgPrice.textContent = formatUSD(avg);
    } else {
      els.statAvgPrice.textContent = "—";
    }

    renderTable();
  } catch (err) {
    els.tbody.innerHTML = `
      <tr>
        <td colspan="5" class="empty-state">
          No se pudieron cargar los datos todavía (${escapeHtml(err.message)}).
        </td>
      </tr>
    `;
  }
}

async function openCoverageModal() {
  els.coverageModal.classList.remove("hidden");
  els.coverageSummary.textContent = "Cargando detalle...";
  els.coverageTbody.innerHTML = "";

  try {
    const resp = await fetch(`${STATUS_URL}?t=${Date.now()}`, { cache: "no-store" });
    const data = await resp.json();
    const s = data.summary || {};
    els.coverageSummary.textContent =
      `Directorio Mar del Plata: ${s.directory_agencies_total ?? 0} inmobiliarias · ` +
      `${s.agencies_with_website ?? 0} con sitio propio · ` +
      `${s.agencies_responded ?? 0} respondieron en la última corrida.`;

    const rows = Array.isArray(data.agencies) ? data.agencies : [];
    els.coverageTbody.innerHTML = rows
      .map(
        (r) => `
          <tr>
            <td>${r.website ? `<a href="${escapeHtml(r.website)}" target="_blank" rel="noopener noreferrer">${escapeHtml(r.name)}</a>` : escapeHtml(r.name)}</td>
            <td>${escapeHtml(r.platform || "—")}</td>
            <td>${escapeHtml(r.status)}</td>
            <td>${r.checked ?? 0}</td>
            <td><strong>${r.matches ?? 0}</strong></td>
          </tr>
        `
      )
      .join("");
  } catch (err) {
    els.coverageSummary.textContent = `No se pudo cargar el detalle de cobertura (${err.message}).`;
  }
}

function updateAgencySnippet() {
  if (!els.newAgencySnippet) return;
  const name = (els.newAgencyName?.value || "").trim() || "Nombre Inmobiliaria";
  let url = (els.newAgencyUrl?.value || "").trim() || "https://www.ejemplo.com.ar/";
  if (url && !/^https?:\/\//i.test(url)) url = "https://" + url;
  els.newAgencySnippet.value = `  ,${JSON.stringify({ name, website: url })}`;
}

els.searchInput.addEventListener("input", renderTable);
els.typeFilter.addEventListener("change", renderTable);
if (els.seenFilter) {
  els.seenFilter.addEventListener("change", () => {
    syncTabsWithSeenFilter();
    renderTable();
  });
}
if (els.tabNew) els.tabNew.addEventListener("click", () => setSeenMode("unseen"));
if (els.tabSeen) els.tabSeen.addEventListener("click", () => setSeenMode("seen"));
if (els.tabShortlist) els.tabShortlist.addEventListener("click", () => setSeenMode("shortlist"));
if (els.tabAll) els.tabAll.addEventListener("click", () => setSeenMode("all"));
els.sortSelect.addEventListener("change", renderTable);
els.btnRefresh.addEventListener("click", loadProperties);
els.btnCoverage.addEventListener("click", openCoverageModal);

if (els.btnGhAuth && els.ghAuthModal) {
  els.btnGhAuth.addEventListener("click", () => {
    if (els.ghTokenInput) els.ghTokenInput.value = getGhToken();
    els.ghAuthModal.classList.remove("hidden");
  });
  els.ghAuthClose.addEventListener("click", () => els.ghAuthModal.classList.add("hidden"));
  els.btnGhSave.addEventListener("click", async () => {
    setGhToken(els.ghTokenInput.value);
    els.ghAuthModal.classList.add("hidden");
    await loadProperties();
  });
  els.btnGhClear.addEventListener("click", () => {
    setGhToken("");
    if (els.ghTokenInput) els.ghTokenInput.value = "";
    els.ghAuthModal.classList.add("hidden");
  });
}

if (els.btnAddAgency && els.addAgencyModal) {
  els.btnAddAgency.addEventListener("click", () => {
    updateAgencySnippet();
    els.addAgencyModal.classList.remove("hidden");
  });
  els.addAgencyClose.addEventListener("click", () => els.addAgencyModal.classList.add("hidden"));
  els.newAgencyName.addEventListener("input", updateAgencySnippet);
  els.newAgencyUrl.addEventListener("input", updateAgencySnippet);
  els.btnCopySnippet.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(els.newAgencySnippet.value);
      els.btnCopySnippet.textContent = "✓ Copiado";
      setTimeout(() => (els.btnCopySnippet.textContent = "Copiar línea"), 1800);
    } catch {
      els.newAgencySnippet.select();
    }
  });
}

els.photoModalClose.addEventListener("click", () => els.photoModal.classList.add("hidden"));
els.coverageModalClose.addEventListener("click", () => els.coverageModal.classList.add("hidden"));
els.photoPrev.addEventListener("click", () => {
  modalPhotoIndex = (modalPhotoIndex - 1 + modalPhotos.length) % modalPhotos.length;
  renderModalPhoto();
});
els.photoNext.addEventListener("click", () => {
  modalPhotoIndex = (modalPhotoIndex + 1) % modalPhotos.length;
  renderModalPhoto();
});

[els.photoModal, els.coverageModal, els.addAgencyModal, els.ghAuthModal].filter(Boolean).forEach((modal) => {
  modal.addEventListener("click", (e) => {
    if (e.target === modal) modal.classList.add("hidden");
  });
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    els.photoModal.classList.add("hidden");
    els.coverageModal.classList.add("hidden");
    if (els.addAgencyModal) els.addAgencyModal.classList.add("hidden");
    if (els.ghAuthModal) els.ghAuthModal.classList.add("hidden");
  }
});

if (els.seenFilter) els.seenFilter.value = "unseen";
updateGhAuthBadge();
loadProperties();
setInterval(loadProperties, AUTO_RELOAD_MS);