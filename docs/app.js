const DATA_URL = "./data/properties.json";
const STATUS_URL = "./data/status.json";
const SERVER_SEEN_URL = "./data/seen_properties.json";
const AUTO_RELOAD_MS = 5 * 60 * 1000;
const SEEN_STORAGE_KEY = "mdp_seen_property_urls_v1";
const SEEN_COOKIE_NAME = "mdp_seen_hashes_v1";
const FILTER_STORAGE_KEY = "mdp_ui_filters_v1";
const IDB_NAME = "mdp_propiedades_db";
const IDB_STORE = "kv";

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

function openSeenDB() {
  return new Promise((resolve) => {
    if (!window.indexedDB) return resolve(null);
    try {
      const req = indexedDB.open(IDB_NAME, 1);
      req.onupgradeneeded = () => {
        if (!req.result.objectStoreNames.contains(IDB_STORE)) {
          req.result.createObjectStore(IDB_STORE);
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

async function idbGetSeen() {
  const db = await openSeenDB();
  if (!db) return [];
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(IDB_STORE, "readonly");
      const req = tx.objectStore(IDB_STORE).get(SEEN_STORAGE_KEY);
      req.onsuccess = () => resolve(Array.isArray(req.result) ? req.result : []);
      req.onerror = () => resolve([]);
    } catch {
      resolve([]);
    }
  });
}

async function idbSetSeen(keysArr) {
  const db = await openSeenDB();
  if (!db) return;
  try {
    const tx = db.transaction(IDB_STORE, "readwrite");
    tx.objectStore(IDB_STORE).put(keysArr, SEEN_STORAGE_KEY);
  } catch {
    // Ignorar
  }
}

let allProperties = [];
let modalPhotos = [];
let modalPhotoIndex = 0;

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

function hashKey(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(36);
}

function readSeenCookie() {
  try {
    const match = document.cookie
      .split("; ")
      .find((row) => row.startsWith(SEEN_COOKIE_NAME + "="));
    if (!match) return new Set();
    const raw = decodeURIComponent(match.split("=").slice(1).join("="));
    return new Set(raw ? raw.split(",").filter(Boolean) : []);
  } catch {
    return new Set();
  }
}

function writeSeenCookie(hashesSet) {
  try {
    const arr = [...hashesSet].slice(-400);
    const val = encodeURIComponent(arr.join(","));
    document.cookie = `${SEEN_COOKIE_NAME}=${val}; max-age=31536000; path=/; SameSite=Lax`;
  } catch {
    // Ignorar
  }
}

function loadSeenState() {
  const keys = new Set();
  const hashes = readSeenCookie();
  try {
    const raw = localStorage.getItem(SEEN_STORAGE_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    if (Array.isArray(arr)) {
      arr.forEach((item) => {
        const norm = normalizeSeenKey(item);
        if (norm) {
          keys.add(norm);
          hashes.add(hashKey(norm));
        }
      });
    }
  } catch {
    // Continuar con cookie
  }
  return { keys, hashes };
}

let seenState = loadSeenState();

async function mergeServerSeenKeys() {
  try {
    const resp = await fetch(`${SERVER_SEEN_URL}?t=${Date.now()}`, { cache: "no-store" });
    if (!resp.ok) return;
    const data = await resp.json();
    const list = Array.isArray(data) ? data : data.seen_keys;
    if (!Array.isArray(list)) return;

    let added = false;
    list.forEach((item) => {
      const norm = normalizeSeenKey(item);
      if (norm && !seenState.keys.has(norm)) {
        seenState.keys.add(norm);
        seenState.hashes.add(hashKey(norm));
        added = true;
      }
    });
    if (added) saveSeenState();
  } catch {
    // Ignorar si aún no existe
  }
}

function isPropertySeen(url) {
  const norm = normalizeSeenKey(url);
  if (!norm) return false;
  return seenState.keys.has(norm) || seenState.hashes.has(hashKey(norm));
}

function saveSeenState() {
  const keysArr = [...seenState.keys];
  try {
    localStorage.setItem(SEEN_STORAGE_KEY, JSON.stringify(keysArr));
  } catch {
    // Ignorar
  }
  writeSeenCookie(seenState.hashes);
  idbSetSeen(keysArr);
}

function markAsSeen(url) {
  const norm = normalizeSeenKey(url);
  if (!norm) return;
  const h = hashKey(norm);
  if (seenState.keys.has(norm) && seenState.hashes.has(h)) return;
  seenState.keys.add(norm);
  seenState.hashes.add(h);
  saveSeenState();
  renderTable();
}

function toggleSeen(url) {
  const norm = normalizeSeenKey(url);
  if (!norm) return;
  const h = hashKey(norm);
  if (seenState.keys.has(norm) || seenState.hashes.has(h)) {
    seenState.keys.delete(norm);
    seenState.hashes.delete(h);
  } else {
    seenState.keys.add(norm);
    seenState.hashes.add(h);
  }
  saveSeenState();
  renderTable();
}

function saveUiFilters() {
  try {
    localStorage.setItem(
      FILTER_STORAGE_KEY,
      JSON.stringify({
        seen: els.seenFilter ? els.seenFilter.value : "unseen",
        type: els.typeFilter ? els.typeFilter.value : "",
        sort: els.sortSelect ? els.sortSelect.value : "price-asc",
      })
    );
  } catch {
    // Ignorar
  }
}

function restoreUiFilters() {
  if (els.seenFilter) els.seenFilter.value = "unseen";
  try {
    const raw = localStorage.getItem(FILTER_STORAGE_KEY);
    if (!raw) return;
    const saved = JSON.parse(raw);
    if (saved.type && els.typeFilter) els.typeFilter.value = saved.type;
    if (saved.sort && els.sortSelect) els.sortSelect.value = saved.sort;
  } catch {
    // Ignorar
  }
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
  tabAll: document.getElementById("tab-all"),
  countNew: document.getElementById("count-new"),
  countSeen: document.getElementById("count-seen"),
  countAll: document.getElementById("count-all"),
  tbody: document.getElementById("properties-tbody"),
  btnRefresh: document.getElementById("btn-refresh"),
  btnCoverage: document.getElementById("btn-coverage"),
  btnAddAgency: document.getElementById("btn-add-agency"),
  btnExportSeen: document.getElementById("btn-export-seen"),
  btnImportSeen: document.getElementById("btn-import-seen"),
  importSeenFile: document.getElementById("import-seen-file"),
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
  const map = { unseen: els.tabNew, seen: els.tabSeen, all: els.tabAll };
  [els.tabNew, els.tabSeen, els.tabAll].filter(Boolean).forEach((btn) => {
    const active = btn === map[mode];
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
}

function setSeenMode(mode) {
  if (els.seenFilter) els.seenFilter.value = mode;
  syncTabsWithSeenFilter();
  saveUiFilters();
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

  if (els.countNew) els.countNew.textContent = unseenCount;
  if (els.countSeen) els.countSeen.textContent = seenCount;
  if (els.countAll) els.countAll.textContent = total;

  if (!els.seenFilter) return;
  const optAll = els.seenFilter.querySelector('option[value="all"]');
  const optUnseen = els.seenFilter.querySelector('option[value="unseen"]');
  const optSeen = els.seenFilter.querySelector('option[value="seen"]');
  if (optAll) optAll.textContent = `Todos los enlaces (${total})`;
  if (optUnseen) optUnseen.textContent = `Solo sin ver (${unseenCount})`;
  if (optSeen) optSeen.textContent = `Solo ya vistos (${seenCount})`;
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
      if (seenVal === "unseen" && isSeen) return false;
      if (seenVal === "seen" && !isSeen) return false;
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
    els.tbody.innerHTML = `
      <tr>
        <td colspan="5" class="empty-state">
          ${
            seenVal === "unseen"
              ? "No hay propiedades nuevas sin ver por ahora. Revisá la pestaña Vistas."
              : "No hay propiedades que coincidan con el filtro actual."
          }
        </td>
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
      const fichaLink = p.agency_ficha_url
        ? `<a class="seller-link" href="${escapeHtml(p.agency_ficha_url)}" target="_blank" rel="noopener noreferrer">Ficha en directorio ↗</a>`
        : "";

      return `
        <tr class="${isSeen ? "is-seen" : ""}">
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
              <button class="btn-seen-toggle ${isSeen ? "seen" : ""}" type="button" data-url="${escapeHtml(p.url)}" title="Marcar o desmarcar como visto">
                ${isSeen ? "✓ Visto" : "Marcar visto"}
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
}

async function loadProperties() {
  seenState = loadSeenState();
  const idbKeys = await idbGetSeen();
  if (idbKeys.length) {
    let merged = false;
    idbKeys.forEach((k) => {
      const norm = normalizeSeenKey(k);
      if (norm && !seenState.keys.has(norm)) {
        seenState.keys.add(norm);
        seenState.hashes.add(hashKey(norm));
        merged = true;
      }
    });
    if (merged) saveSeenState();
  }

  await mergeServerSeenKeys();

  try {
    const resp = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();

    const rawList = Array.isArray(data.properties) ? data.properties : [];
    allProperties = rawList.filter((p) => !isExcludedPropertyClient(p));
    els.lastUpdated.textContent = formatArgentinaDate(data.updated_at);

    const st = data.stats || {};
    const unseenTotal = allProperties.filter((p) => !isPropertySeen(p.url)).length;
    els.statMatches.textContent = unseenTotal.toLocaleString("es-AR");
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
els.typeFilter.addEventListener("change", () => {
  saveUiFilters();
  renderTable();
});
if (els.seenFilter) {
  els.seenFilter.addEventListener("change", () => {
    syncTabsWithSeenFilter();
    saveUiFilters();
    renderTable();
  });
}
if (els.tabNew) els.tabNew.addEventListener("click", () => setSeenMode("unseen"));
if (els.tabSeen) els.tabSeen.addEventListener("click", () => setSeenMode("seen"));
if (els.tabAll) els.tabAll.addEventListener("click", () => setSeenMode("all"));
els.sortSelect.addEventListener("change", () => {
  saveUiFilters();
  renderTable();
});
els.btnRefresh.addEventListener("click", loadProperties);
els.btnCoverage.addEventListener("click", openCoverageModal);

if (els.btnExportSeen) {
  els.btnExportSeen.addEventListener("click", () => {
    const payload = {
      exported_at: new Date().toISOString(),
      seen_keys: [...seenState.keys],
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "vistos-mdp.json";
    a.click();
    URL.revokeObjectURL(a.href);
  });
}

if (els.btnImportSeen && els.importSeenFile) {
  els.btnImportSeen.addEventListener("click", () => els.importSeenFile.click());
  els.importSeenFile.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const list = Array.isArray(parsed) ? parsed : parsed.seen_keys;
      if (Array.isArray(list)) {
        list.forEach((item) => {
          const norm = normalizeSeenKey(item);
          if (norm) {
            seenState.keys.add(norm);
            seenState.hashes.add(hashKey(norm));
          }
        });
        saveSeenState();
        renderTable();
      }
    } catch {
      alert("El archivo seleccionado no es un respaldo válido de vistos.");
    } finally {
      els.importSeenFile.value = "";
    }
  });
}

window.addEventListener("storage", (e) => {
  if (e.key === SEEN_STORAGE_KEY) {
    seenState = loadSeenState();
    renderTable();
  }
});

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

[els.photoModal, els.coverageModal, els.addAgencyModal].filter(Boolean).forEach((modal) => {
  modal.addEventListener("click", (e) => {
    if (e.target === modal) modal.classList.add("hidden");
  });
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    els.photoModal.classList.add("hidden");
    els.coverageModal.classList.add("hidden");
    if (els.addAgencyModal) els.addAgencyModal.classList.add("hidden");
  }
});

restoreUiFilters();
loadProperties();
setInterval(loadProperties, AUTO_RELOAD_MS);