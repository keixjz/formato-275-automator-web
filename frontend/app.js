// Valores de respaldo: el backend expone las reglas reales en /api/config/validation.
const DEFAULT_AMBIGUOUS_VALUES = [
  "PENDIENTE",
  "POR DEFINIR",
  "SIN DATO",
  "DESCONOCIDO",
  "-",
  "--",
  "?"
];

// "N/A" significa "no aplica" en el registro original: es un valor valido.
const DEFAULT_NOT_APPLICABLE_VALUES = [
  "N/A",
  "N.A.",
  "NA",
  "N-A",
  "NO APLICA",
  "NO APLICA."
];

const APP_VERSION = document.querySelector('meta[name="app-version"]')?.content?.trim() || "dev";
let _updateReloadScheduled = false;

const DOC_TYPE_STORAGE_KEY = "f275:doc-type";
const THEME_STORAGE_KEY = "f275:theme";
const STORAGE_KEYS_BY_DOC_TYPE = {
  "275": { draft: "f275:draft:v1", defaults: "f275:defaults:v1" },
  "5000_tdc": { draft: "f5000tdc:draft:v1", defaults: "f5000tdc:defaults:v1" },
  "5000_ppa": { draft: "f5000ppa:draft:v1", defaults: "f5000ppa:defaults:v1" },
  "5000_tma": { draft: "f5000tma:draft:v1", defaults: "f5000tma:defaults:v1" },
  "5000_ing": { draft: "f5000ing:draft:v1", defaults: "f5000ing:defaults:v1" },
};

function storageKeys() {
  return STORAGE_KEYS_BY_DOC_TYPE[state.docType] || {
    draft: `f:${state.docType}:draft:v1`,
    defaults: `f:${state.docType}:defaults:v1`,
  };
}

let _draftSaveTimer = null;

const SHEETS_URL = "https://docs.google.com/spreadsheets/d/1pU55248LRa9igDzhTQxnaJycN6tBLZ-ElErWWLliR1U/edit?pli=1&gid=886131582#gid=886131582";

const AUTO_OBSERVACIONES_POR_TRAMITE = {
  "Retiro Temporal": "Se hace constar que el alumno solicitó un Retiro Temporal mediante un ticket de soporte, así su trámite administrativo tipo I (Retiro Temporal)",
  "Retiro Definitivo": "Se hace constar que el alumno solicitó un Retiro Definitivo mediante un ticket de soporte, así su trámite administrativo tipo I (Retiro Definitivo)",
};

function toUpperSet(values) {
  return new Set((values || []).map((v) => String(v).trim().toUpperCase()).filter(Boolean));
}

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function normText(text) {
  return String(text ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

const FALLBACK_DOC_TYPES = [
  { id: "275", label: "Formato 275", sync_to_sheets: true },
  { id: "5000_tdc", label: "Formato 5000 - Tripulante de Cabina (TDC)", sync_to_sheets: false },
  { id: "5000_ppa", label: "Formato 5000 - Piloto Privado (PPA)", sync_to_sheets: false },
  { id: "5000_tma", label: "Formato 5000 - Técnico de Mantenimiento Aeronáutico (TMA)", sync_to_sheets: false },
  { id: "5000_ing", label: "Formato 5000 - Inglés (ING)", sync_to_sheets: false },
];

function currentDocType() {
  return state.documentTypes.find((t) => t.id === state.docType) ||
    FALLBACK_DOC_TYPES.find((t) => t.id === state.docType) ||
    FALLBACK_DOC_TYPES[0];
}

function docTypeLabel(id) {
  const found = state.documentTypes.find((t) => t.id === id) ||
    FALLBACK_DOC_TYPES.find((t) => t.id === id);
  return found ? found.label : (id || "Formato 275");
}

function formatHistoryDate(isoString) {
  if (!isoString) return "";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return isoString;
  return dt.toLocaleString("es-VE", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit"
  });
}

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return "";
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function loadJSONStorage(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw);
  } catch {
    return fallback;
  }
}

function saveJSONStorage(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // ignore storage errors
  }
}

function removeStorage(key) {
  try { localStorage.removeItem(key); } catch { /* ignore */ }
}

function hasMeaningfulDraftValues(values) {
  if (!values || typeof values !== "object") return false;
  return Object.values(values).some((v) => String(v ?? "").trim() !== "");
}

function scheduleDraftSave() {
  if (_draftSaveTimer) clearTimeout(_draftSaveTimer);
  _draftSaveTimer = setTimeout(saveDraftNow, 350);
}

function saveDraftNow() {
  if (!state.schemaFields.length) return;
  // Save draft only for manual/new form editing (not when editing a loaded history record)
  if (state.loadedHistoryId) return;
  const payload = {
    version: 1,
    docType: state.docType,
    savedAt: new Date().toISOString(),
    values: { ...state.editedValues },
    activeTramite: state.activeTramite || ""
  };
  if (!hasMeaningfulDraftValues(payload.values)) {
    removeStorage(storageKeys().draft);
    return;
  }
  saveJSONStorage(storageKeys().draft, payload);
}

function clearDraft() {
  state.draft = null;
  if (_draftSaveTimer) { clearTimeout(_draftSaveTimer); _draftSaveTimer = null; }
  removeStorage(storageKeys().draft);
  hideDraftBanner();
}

function hideDraftBanner() {
  if (els.draftBanner) els.draftBanner.classList.add("hidden");
}

function maybeShowDraftBanner() {
  if (!els.draftBanner) return;
  const draft = loadJSONStorage(storageKeys().draft, null);
  if (!draft || !hasMeaningfulDraftValues(draft.values)) {
    state.draft = null;
    hideDraftBanner();
    return;
  }
  state.draft = draft;
  const when = draft.savedAt ? formatHistoryDate(draft.savedAt) : "";
  els.draftBannerText.textContent = when
    ? `Hay un borrador guardado en este navegador (${when}).`
    : "Hay un borrador guardado en este navegador.";
  els.draftBanner.classList.remove("hidden");
}

function restoreDraft() {
  const draft = state.draft || loadJSONStorage(storageKeys().draft, null);
  if (!draft || !hasMeaningfulDraftValues(draft.values)) return;
  state.editedValues = { ...state.editedValues, ...(draft.values || {}) };
  state.activeTramite = draft.activeTramite || state.editedValues.nombre_tramite || state.editedValues.caso || "";
  renderFieldsForm(state.schemaFields);
  updateValidationUI();
  hideDraftBanner();
  showFeedback("ok", "Borrador restaurado", "Se recuperaron los datos guardados en este navegador.");
}

function loadDefaults() {
  state.defaults = {};
}

function applyTheme(theme) {
  const t = theme === "light" ? "light" : "dark";
  document.body.dataset.theme = t;
  saveJSONStorage(THEME_STORAGE_KEY, t);
  // Mostrar sol en modo claro, luna en modo oscuro
  if (els.themeIconSun) els.themeIconSun.classList.toggle("hidden", t !== "light");
  if (els.themeIconMoon) els.themeIconMoon.classList.toggle("hidden", t === "light");
  if (els.themeToggleBtn) {
    els.themeToggleBtn.setAttribute("aria-label", t === "light" ? "Tema claro seleccionado. Cambiar tema" : "Tema oscuro seleccionado. Cambiar tema");
    els.themeToggleBtn.title = t === "light" ? "Tema: claro" : "Tema: oscuro";
  }
  document.querySelectorAll(".theme-option").forEach((btn) => {
    const active = btn.getAttribute("data-theme") === t;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-checked", active ? "true" : "false");
  });
}

function initTheme() {
  const saved = loadJSONStorage(THEME_STORAGE_KEY, "dark");
  applyTheme(saved === "light" ? "light" : "dark");
}

function closeThemeMenu() {
  if (els.themeMenu) els.themeMenu.classList.add("hidden");
  if (els.themeToggleBtn) els.themeToggleBtn.setAttribute("aria-expanded", "false");
}

function toggleThemeMenu() {
  if (!els.themeMenu) return;
  const willOpen = els.themeMenu.classList.contains("hidden");
  if (willOpen) {
    closeDocTypeMenu();
    els.themeMenu.classList.remove("hidden");
    if (els.themeToggleBtn) els.themeToggleBtn.setAttribute("aria-expanded", "true");
  } else {
    closeThemeMenu();
  }
}

function docTypeBadgeText(id) {
  const str = String(id || "275");
  if (str === "275") return "275";
  if (str.startsWith("5000")) return "5000";
  return str.toUpperCase().slice(0, 6);
}

function docTypeSubtitle(type) {
  if (!type) return "";
  if (type.id === "275") return "Trámites generales · GitHub + Sheets";
  if (type.id === "5000_tdc") return "Retiro Temporal TDC · 10 materias";
  if (type.id === "5000_ppa") return "Retiro Temporal PPA · 12 materias";
  if (type.id === "5000_tma") return "Retiro Temporal TMA · 27 materias";
  if (type.id === "5000_ing") return "Retiro Temporal ING · 4 niveles";
  return type.sync_to_sheets ? "GitHub + Google Sheets" : "Historial privado (sin Sheets)";
}

function closeDocTypeMenu() {
  if (els.docTypeMenu) els.docTypeMenu.classList.add("hidden");
  if (els.docTypeDropdownBtn) els.docTypeDropdownBtn.setAttribute("aria-expanded", "false");
}

function toggleDocTypeMenu() {
  if (!els.docTypeMenu) return;
  const willOpen = els.docTypeMenu.classList.contains("hidden");
  if (willOpen) {
    closeThemeMenu();
    els.docTypeMenu.classList.remove("hidden");
    if (els.docTypeDropdownBtn) els.docTypeDropdownBtn.setAttribute("aria-expanded", "true");
  } else {
    closeDocTypeMenu();
  }
}

function renderDocTypeMenu() {
  if (!els.docTypeMenu) return;
  const types = state.documentTypes.length ? state.documentTypes : FALLBACK_DOC_TYPES;
  els.docTypeMenu.innerHTML = types
    .map((t) => {
      const active = t.id === state.docType;
      return `
        <button
          type="button"
          class="doc-type-option${active ? " active" : ""}"
          role="option"
          aria-selected="${active ? "true" : "false"}"
          data-doc-type="${escapeHtml(t.id)}"
        >
          <span class="doc-type-option-badge">${escapeHtml(docTypeBadgeText(t.id))}</span>
          <span class="doc-type-option-body">
            <span class="doc-type-option-title">${escapeHtml(t.label)}</span>
            <span class="doc-type-option-sub">${escapeHtml(docTypeSubtitle(t))}</span>
          </span>
          <svg class="doc-type-option-check" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>
        </button>
      `;
    })
    .join("");

  els.docTypeMenu.querySelectorAll(".doc-type-option").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const chosen = btn.getAttribute("data-doc-type");
      closeDocTypeMenu();
      if (chosen) await switchDocumentType(chosen);
    });
  });
}

function syncHistoryDocTypeFilterOptions() {
  if (!els.historyDocTypeFilter) return;
  const current = els.historyDocTypeFilter.value;
  const types = state.documentTypes.length ? state.documentTypes : FALLBACK_DOC_TYPES;
  els.historyDocTypeFilter.innerHTML = '<option value="">Todos los formatos</option>' +
    types.map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.label)}</option>`).join("");
  if (types.some((t) => t.id === current)) els.historyDocTypeFilter.value = current;
}

function syncHistoryTramiteFilterOptions() {
  if (!els.historyTramiteFilter) return;
  const current = els.historyTramiteFilter.value;
  const values = new Set();
  state.schemaFields.forEach((f) => {
    if ((f.key === "nombre_tramite" || f.key === "caso") && Array.isArray(f.options)) {
      f.options.forEach((o) => { if (String(o).trim()) values.add(String(o).trim()); });
    }
  });
  // Also include values from loaded history
  state.historyItems.forEach((it) => {
    const v = String(it.nombre_tramite || "").trim();
    if (v) values.add(v);
  });
  const sorted = Array.from(values).sort((a,b) => a.localeCompare(b, "es"));
  els.historyTramiteFilter.innerHTML = '<option value="">Todos los trámites</option>' +
    sorted.map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join("");
  if (sorted.includes(current)) els.historyTramiteFilter.value = current;
}

function getHistoryFilters() {
  return {
    q: (els.historySearchInput?.value || "").trim(),
    docType: (els.historyDocTypeFilter?.value || "").trim(),
    tramite: (els.historyTramiteFilter?.value || "").trim(),
    from: (els.historyDateFrom?.value || "").trim(),
    to: (els.historyDateTo?.value || "").trim(),
  };
}

function itemMatchesHistoryFilters(item, filters) {
  if (filters.docType) {
    const itemType = String(item.doc_type || "275");
    if (itemType !== filters.docType) return false;
  }
  if (filters.tramite) {
    const itemTramite = String(item.nombre_tramite || item.caso || "").trim();
    if (normText(itemTramite) !== normText(filters.tramite)) return false;
  }
  if (filters.from || filters.to) {
    const dt = item.created_at ? new Date(item.created_at) : null;
    if (!dt || Number.isNaN(dt.getTime())) return false;
    // compare using local date
    const y = dt.getFullYear();
    const m = String(dt.getMonth() + 1).padStart(2, "0");
    const d = String(dt.getDate()).padStart(2, "0");
    const localDate = `${y}-${m}-${d}`;
    if (filters.from && localDate < filters.from) return false;
    if (filters.to && localDate > filters.to) return false;
  }
  return true;
}

const state = {
  docType: "275",
  documentTypes: [],
  schemaFields: [],
  editedValues: {},
  validationActive: false,
  ambiguousValues: toUpperSet(DEFAULT_AMBIGUOUS_VALUES),
  notApplicableValues: toUpperSet(DEFAULT_NOT_APPLICABLE_VALUES),
  tramiteProfiles: {},
  activeTramite: "",
  historyItems: [],
  loadedHistoryId: null,
  draft: null,
  defaults: {},
  pending275Source: null
};

const els = {
  docTypeSelect: document.getElementById("docTypeSelect"),
  docTypeControl: document.getElementById("docTypeControl"),
  docTypeDropdownBtn: document.getElementById("docTypeDropdownBtn"),
  docTypeTriggerBadge: document.getElementById("docTypeTriggerBadge"),
  docTypeTriggerText: document.getElementById("docTypeTriggerText"),
  docTypeMenu: document.getElementById("docTypeMenu"),
  historyDocTypeFilter: document.getElementById("historyDocTypeFilter"),
  incompleteFormatLabel: document.getElementById("incompleteFormatLabel"),
  syncStatValue: document.getElementById("syncStatValue"),
  syncStatHint: document.getElementById("syncStatHint"),
  pageTitle: document.getElementById("pageTitle"),
  pageSubtitle: document.getElementById("pageSubtitle"),
  generateBothNote: document.getElementById("generateBothNote"),
  healthBar: document.getElementById("healthBar"),
  systemAlert: document.getElementById("systemAlert"),
  toggleHistoryBtn: document.getElementById("toggleHistoryBtn"),
  historyBtnCount: document.getElementById("historyBtnCount"),
  closeHistoryBtn: document.getElementById("closeHistoryBtn"),
  historySection: document.getElementById("historySection"),
  previewSection: document.getElementById("previewSection"),
  historySearchForm: document.getElementById("historySearchForm"),
  historySearchInput: document.getElementById("historySearchInput"),
  historySearchBtn: document.getElementById("historySearchBtn"),
  historyRefreshBtn: document.getElementById("historyRefreshBtn"),
  historyCount: document.getElementById("historyCount"),
  historyRetentionNote: document.getElementById("historyRetentionNote"),
  historyStorageBadge: document.getElementById("historyStorageBadge"),
  historyStatusBanner: document.getElementById("historyStatusBanner"),
  historyList: document.getElementById("historyList"),
  feedbackSection: document.getElementById("feedbackSection"),
  previewEyebrow: document.getElementById("previewEyebrow"),
  previewTitle: document.getElementById("previewTitle"),
  previewSubtitle: document.getElementById("previewSubtitle"),
  toggleVarTagsBtn: document.getElementById("toggleVarTagsBtn"),
  progressLabel: document.getElementById("progressLabel"),
  progressPercent: document.getElementById("progressPercent"),
  progressFill: document.getElementById("progressFill"),
  validationSummaryBadge: document.getElementById("validationSummaryBadge"),
  validationBanner: document.getElementById("validationBanner"),
  previewForm: document.getElementById("previewForm"),
  quickStudentSearch: document.getElementById("quickStudentSearch"),
  quickStudentSearchInput: document.getElementById("quickStudentSearchInput"),
  quickStudentDropdown: document.getElementById("quickStudentDropdown"),
  fieldsContainer: document.getElementById("fieldsContainer"),
  incompleteConfirmBox: document.getElementById("incompleteConfirmBox"),
  allowIncompleteCheckbox: document.getElementById("allowIncompleteCheckbox"),
  syncToSheetsBox: document.getElementById("syncToSheetsBox"),
  syncToSheetsCheckbox: document.getElementById("syncToSheetsCheckbox"),
  sheetsTargetLabel: document.getElementById("sheetsTargetLabel"),
  generateBothBox: document.getElementById("generateBothBox"),
  generateBothFormatLabel: document.getElementById("generateBothFormatLabel"),
  backTo275Btn: document.getElementById("backTo275Btn"),
  recordMetaText: document.getElementById("recordMetaText"),
  clearFieldsBtn: document.getElementById("clearFieldsBtn"),
  generateBtn: document.getElementById("generateBtn"),
  nextTo5000Btn: document.getElementById("nextTo5000Btn"),
  themeToggleBtn: document.getElementById("themeToggleBtn"),
  themeMenu: document.getElementById("themeMenu"),
  themeIconSun: document.getElementById("themeIconSun"),
  themeIconMoon: document.getElementById("themeIconMoon"),
  draftBanner: document.getElementById("draftBanner"),
  draftBannerText: document.getElementById("draftBannerText"),
  restoreDraftBtn: document.getElementById("restoreDraftBtn"),
  discardDraftBtn: document.getElementById("discardDraftBtn"),
  historyTramiteFilter: document.getElementById("historyTramiteFilter"),
  historyDateFrom: document.getElementById("historyDateFrom"),
  historyDateTo: document.getElementById("historyDateTo"),
  historyClearFiltersBtn: document.getElementById("historyClearFiltersBtn")
};

function setFieldValue(key, value) {
  const next = value ?? "";
  state.editedValues[key] = next;
  const wrap = els.fieldsContainer.querySelector(`[data-field-key="${key}"]`);
  if (!wrap) return;
  if (typeof wrap._syncMateriaCard === "function") {
    wrap._syncMateriaCard(next);
    return;
  }
  const select = wrap.querySelector("select");
  const input = wrap.querySelector("input:not(.date-picker-native), textarea");
  if (select) {
    if (next && ![...select.options].some((o) => o.value === next)) {
      const legacyOpt = document.createElement("option");
      legacyOpt.value = next;
      legacyOpt.textContent = next;
      select.appendChild(legacyOpt);
    }
    select.value = next;
    const customWrap = wrap.querySelector(".custom-input-wrap");
    if (customWrap) {
      select.classList.remove("hidden");
      customWrap.classList.add("hidden");
    }
  } else if (input) {
    input.value = next;
    if (typeof wrap._syncSuggestions === "function") wrap._syncSuggestions(next);
  }
}

function applyTramiteProfile(tramite) {
  state.activeTramite = tramite || "";

  const autoObs = AUTO_OBSERVACIONES_POR_TRAMITE[state.activeTramite];
  if (autoObs) {
    const currentObs = (state.editedValues.observaciones ?? "").trim();
    const autoValues = new Set(Object.values(AUTO_OBSERVACIONES_POR_TRAMITE));
    if (!currentObs || autoValues.has(currentObs)) {
      setFieldValue("observaciones", autoObs);
    }
  }

  const profile = state.tramiteProfiles[state.activeTramite];
  if (!profile) return;
  (profile.not_applicable || []).forEach((key) => {
    const current = (state.editedValues[key] ?? "").trim();
    if (!current || state.notApplicableValues.has(current.toUpperCase())) {
      setFieldValue(key, "N/A");
    }
  });
  Object.entries(profile.copy_from || {}).forEach(([target, source]) => {
    const current = (state.editedValues[target] ?? "").trim();
    const from = (state.editedValues[source] ?? "").trim();
    if (from && (!current || state.notApplicableValues.has(current.toUpperCase()))) {
      setFieldValue(target, from);
    }
  });
}

async function loadHealth(docType = state.docType) {
  try {
    const res = await fetch(`/api/health?doc_type=${encodeURIComponent(docType)}`, { cache: "no-store" });
    const data = await res.json();

    // Detección de actualización en vivo: si la versión del backend cambió, recargar automáticamente.
    const remoteVersion = String(data.app_version || "").trim();
    if (remoteVersion && APP_VERSION !== "dev" && remoteVersion !== APP_VERSION && !_updateReloadScheduled) {
      _updateReloadScheduled = true;
      showFeedback("ok", "Actualización disponible", "Se detectó una nueva versión. Actualizando la página...");
      setTimeout(() => window.location.reload(), 1200);
      return;
    }

    const shortLabel = docType === "275" ? "275" : docType.replaceAll("_", " ").toUpperCase();
    const tplPill = data.template_exists
      ? `<span class="status-chip chip-ok">Plantilla ${escapeHtml(shortLabel)}</span>`
      : `<span class="status-chip chip-danger">Falta plantilla ${escapeHtml(shortLabel)}</span>`;

    const histPill = data.history_backend === "github"
      ? '<span class="status-chip chip-ok">GitHub privado</span>'
      : '<span class="status-chip">Historial local</span>';

    const sheetsPill = data.sheets_sync_enabled
      ? '<span class="status-chip chip-ok">Google Sheets</span>'
      : "";

    els.healthBar.innerHTML = `${tplPill}${histPill}${sheetsPill}`;

    if (data.sheets_sync_enabled && els.syncToSheetsBox) {
      els.syncToSheetsBox.classList.remove("hidden");
      if (els.sheetsTargetLabel && data.sheets_target_sheet_name) {
        els.sheetsTargetLabel.textContent = data.sheets_target_sheet_name;
      }
    }

    const alerts = [];
    if (!data.template_exists) {
      alerts.push(`No se encontró la plantilla en ${data.template_path}`);
    }
    if (data.unmapped_template_variables?.length) {
      alerts.push(
        `Variables en la plantilla ${shortLabel} sin mapear: ${data.unmapped_template_variables.join(", ")}`
      );
    }

    if (alerts.length > 0) {
      els.systemAlert.textContent = alerts.join(" | ");
      els.systemAlert.classList.remove("hidden");
    } else {
      els.systemAlert.classList.add("hidden");
    }
  } catch {
    els.healthBar.innerHTML = '<span class="status-chip chip-danger">Sin conexión</span>';
  }
}

async function loadValidationRules(docType = state.docType) {
  try {
    const res = await fetch(`/api/config/validation?doc_type=${encodeURIComponent(docType)}`);
    if (!res.ok) return;
    const rules = await res.json();
    const ambiguous = toUpperSet(rules.ambiguous_values);
    const notApplicable = toUpperSet(rules.not_applicable_values);
    if (ambiguous.size > 0) state.ambiguousValues = ambiguous;
    if (notApplicable.size > 0) state.notApplicableValues = notApplicable;
    if (rules.tramite_profiles && typeof rules.tramite_profiles === "object") {
      state.tramiteProfiles = rules.tramite_profiles;
    }
  } catch {
    // Se mantienen los valores de respaldo locales.
  }
}

async function loadFieldSchema(docType = state.docType) {
  try {
    const res = await fetch(`/api/config/fields?doc_type=${encodeURIComponent(docType)}`);
    if (!res.ok) return;
    const fields = await res.json();
    state.schemaFields = fields.map((f) => ({
      key: f.template_var,
      label: f.label,
      group: f.group,
      type: f.type,
      value: f.default || "",
      required: f.required,
      check_ambiguous: f.check_ambiguous !== false,
      options: Array.isArray(f.options) ? f.options : [],
      placeholder: f.placeholder || "",
      default: f.default || "",
      auto_today: Boolean(f.auto_today)
    }));
    loadDefaults();
    syncHistoryTramiteFilterOptions();
  } catch {
    showFeedback("danger", "Error de conexión", "No se pudo cargar la configuración de campos.");
  }
}

function isRetiroTemporalSelected() {
  if (state.docType !== "275") return false;
  const tramite = normText(state.editedValues.nombre_tramite || "");
  if (tramite) return tramite === "retiro temporal";
  const fallback = normText(state.editedValues.caso || state.activeTramite || "");
  return fallback === "retiro temporal";
}

function resolve5000DocTypeFrom275(sourceValues) {
  const src = sourceValues || {};
  const haystack = normText([src.grupo_actual, src.grupo_destino, src.observaciones].filter(Boolean).join(" "));
  if (/\bing\b/.test(haystack) || haystack.includes("ingles") || haystack.includes("curso de ingles")) {
    return "5000_ing";
  }
  if (/\btma\b/.test(haystack) || haystack.includes("mantenimiento aeronautico") || haystack.includes("tecnico en mantenimiento")) {
    return "5000_tma";
  }
  if (/\bppa\b/.test(haystack) || haystack.includes("piloto privado") || haystack.includes("pilotos privados")) {
    return "5000_ppa";
  }
  if (/\btdc\b/.test(haystack) || haystack.includes("tripulante")) {
    return "5000_tdc";
  }
  return "5000_tdc";
}

function updateNextFormatButtonVisibility() {
  if (!els.nextTo5000Btn) return;
  const show = isRetiroTemporalSelected();
  const wrap = document.getElementById("nextTo5000Wrap");
  if (wrap) wrap.classList.toggle("hidden", !show);
  else els.nextTo5000Btn.classList.toggle("hidden", !show);
  if (show) {
    const targetId = resolve5000DocTypeFrom275(state.editedValues);
    const targetLabel = docTypeLabel(targetId);
    els.nextTo5000Btn.title = `Guarda los datos del 275 en este navegador y continúa a ${targetLabel}.`;
    els.nextTo5000Btn.setAttribute("aria-label", `Guardar 275 y continuar a ${targetLabel}`);
    const note = document.getElementById("nextTo5000Note");
    if (note) note.textContent = `Se copiarán: nombre, cédula, ticket, fecha, grupo y firmante.`;
  }
}

function build5000CarryOverFrom275(sourceValues) {
  const src = sourceValues || {};
  const take = (key) => {
    const val = String(src[key] ?? "").trim();
    if (!val || state.notApplicableValues.has(val.toUpperCase())) return "";
    return val;
  };
  const mapped = {};
  const nombre = take("apellidos_nombres");
  if (nombre) mapped.nombre_estudiante = nombre;
  const cedula = take("cedula_identidad");
  if (cedula) mapped.cedula_identidad = cedula;
  const ticket = take("numero_ticket");
  if (ticket) mapped.numero_ticket = ticket;
  const fechaTicket = take("fecha_ticket");
  if (fechaTicket) mapped.fecha_ticket = fechaTicket;
  const grupo = take("grupo_actual");
  if (grupo) mapped.grupo = grupo;

  const firmante = take("planificador_responsable");
  if (firmante) mapped.firmante = firmante;
  return mapped;
}

function applyCarryOverToCurrentForm(carryOver) {
  if (!carryOver || typeof carryOver !== "object") return;
  Object.entries(carryOver).forEach(([key, val]) => {
    if (state.schemaFields.some((f) => f.key === key)) {
      setFieldValue(key, val);
    }
  });
}

const GENERATE_ICON_SVG = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>';

function isCombined275And5000Active() {
  return state.docType !== "275" && Boolean(state.pending275Source && state.pending275Source.fields);
}

function updateGenerateBundleUI() {
  const combined = isCombined275And5000Active();
  if (els.generateBothBox) els.generateBothBox.classList.toggle("hidden", !combined);
  if (els.generateBothFormatLabel) els.generateBothFormatLabel.textContent = currentDocType().label;
  if (els.generateBothNote) {
    els.generateBothNote.textContent = "Se copiarán del 275: nombre, cédula, ticket, fecha de ticket, grupo y firmante. Revisa las materias antes de generar.";
  }
  if (els.generateBtn && !els.generateBtn.dataset.loading) {
    const label = combined ? `Generar 275 + ${docTypeBadgeText(state.docType)}` : "Generar .docx";
    els.generateBtn.innerHTML = `${GENERATE_ICON_SVG} ${label}`;
    els.generateBtn.title = combined
      ? "Descarga dos archivos: Formato 275 y el Formato 5000 actual."
      : `Descarga solo ${currentDocType().label}.`;
  }
  if (els.pageTitle) {
    const type = currentDocType();
    els.pageTitle.textContent = combined ? `Paso 2: ${type.label}` : `Generar ${type.label}`;
  }
}

function buildSynced275FieldsForBundle(pendingFields, current5000Values) {
  const merged = { ...(pendingFields || {}) };
  const curr = current5000Values || {};
  const syncPair = [
    ["apellidos_nombres", "nombre_estudiante"],
    ["cedula_identidad", "cedula_identidad"],
    ["numero_ticket", "numero_ticket"],
    ["fecha_ticket", "fecha_ticket"],
    ["grupo_actual", "grupo"],
    ["planificador_responsable", "firmante"],
  ];
  syncPair.forEach(([target275, src5000]) => {
    const v = String(curr[src5000] ?? "").trim();
    if (v) merged[target275] = v;
  });
  return merged;
}

async function goTo5000From275() {
  if (state.docType !== "275" || !isRetiroTemporalSelected()) return;
  clearFeedback();
  const pending275Source = {
    fields: { ...state.editedValues },
    syncToSheets: els.syncToSheetsCheckbox ? Boolean(els.syncToSheetsCheckbox.checked) : true,
    allowIncomplete: Boolean(els.allowIncompleteCheckbox?.checked),
  };
  const targetDocType = resolve5000DocTypeFrom275(state.editedValues);
  const carryOver = build5000CarryOverFrom275(state.editedValues);
  await switchDocumentType(targetDocType, { carryOverFrom275: carryOver, pending275Source });
}

async function backTo275FromBundle() {
  const pending = state.pending275Source;
  if (!pending) {
    await switchDocumentType("275");
    return;
  }
  const hasChanges = Boolean(state.schemaFields.length);
  if (hasChanges) {
    const ok = window.confirm("¿Volver al Formato 275? Se conservarán los datos copiados del 5000 (nombre, cédula, ticket, fecha, grupo y firmante).");
    if (!ok) return;
  }
  const mergedFields = buildSynced275FieldsForBundle(pending.fields, state.editedValues);
  await switchDocumentType("275", {
    restorePending275: {
      ...pending,
      fields: mergedFields,
    },
  });
}

function applyDocTypeToUI() {
  const type = currentDocType();
  if (els.docTypeSelect && els.docTypeSelect.value !== type.id) els.docTypeSelect.value = type.id;
  if (els.docTypeTriggerBadge) els.docTypeTriggerBadge.textContent = docTypeBadgeText(type.id);
  if (els.docTypeTriggerText) els.docTypeTriggerText.textContent = type.label;
  renderDocTypeMenu();
  if (els.incompleteFormatLabel) els.incompleteFormatLabel.textContent = type.label;
  const supportsSheets = Boolean(type.sync_to_sheets);
  if (els.syncToSheetsBox) els.syncToSheetsBox.classList.toggle("hidden", !supportsSheets);
  if (els.syncToSheetsCheckbox && !supportsSheets) els.syncToSheetsCheckbox.checked = false;
  if (els.syncStatValue) els.syncStatValue.textContent = supportsSheets ? "Historial + Sheets" : "Solo historial";
  if (els.syncStatHint) {
    els.syncStatHint.textContent = supportsSheets
      ? "Respaldo en GitHub y registro en Google Sheets."
      : "Respaldo en GitHub. Este formato no se registra en Sheets.";
  }
  if (els.pageTitle) {
    els.pageTitle.textContent = isCombined275And5000Active()
      ? `Paso 2: ${type.label}`
      : `Generar ${type.label}`;
  }
  if (els.pageSubtitle) {
    els.pageSubtitle.textContent = isCombined275And5000Active()
      ? "Revisa los datos del 5000. Al generar se descargarán 275 y 5000."
      : (type.id === "275"
          ? "Completa los datos y genera el Formato 275."
          : "Completa los datos y genera este formato (sin registro en Sheets).");
  }
  updateNextFormatButtonVisibility();
  updateGenerateBundleUI();
}

async function loadDocumentTypes() {
  let types = FALLBACK_DOC_TYPES;
  try {
    const res = await fetch("/api/config/document-types");
    if (res.ok) {
      const data = await res.json();
      if (Array.isArray(data) && data.length) types = data;
    }
  } catch {
    // Se usan los tipos de respaldo.
  }
  state.documentTypes = types;
  if (els.docTypeSelect) {
    els.docTypeSelect.innerHTML = types
      .map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.label)}</option>`)
      .join("");
  }
  renderDocTypeMenu();
  const saved = loadJSONStorage(DOC_TYPE_STORAGE_KEY, "275");
  const initial = types.some((t) => t.id === saved) ? saved : "275";
  await switchDocumentType(initial, { force: true });
}

async function switchDocumentType(docType, opts = {}) {
  const id = String(docType || "275");
  const isValid = state.documentTypes.some((t) => t.id === id) || FALLBACK_DOC_TYPES.some((t) => t.id === id);
  if (!isValid || (id === state.docType && !opts.force)) return;

  if (state.schemaFields.length && !state.loadedHistoryId) saveDraftNow();
  if (opts.pending275Source) {
    state.pending275Source = opts.pending275Source;
  } else if (id === "275" || opts.clearPending275) {
    state.pending275Source = null;
  }

  state.docType = id;
  saveJSONStorage(DOC_TYPE_STORAGE_KEY, id);
  hideDraftBanner();
  applyDocTypeToUI();

  await loadValidationRules(id);
  await loadFieldSchema(id);
  if (opts.carryOverFrom275) {
    enterManualMode();
    applyCarryOverToCurrentForm(opts.carryOverFrom275);
    saveDraftNow();
    updateValidationUI();
    els.recordMetaText.textContent = "Datos copiados del 275. Al generar se descargarán 275 y 5000.";
    showFeedback(
      "ok",
      "Datos copiados del Formato 275",
      `Se completaron: nombre, cédula, ticket, fecha, grupo y firmante. Revisa las materias y pulsa \"Generar 275 + ${docTypeBadgeText(state.docType)}\" para descargar ambos.`
    );
    els.previewSection?.scrollIntoView({ behavior: "smooth", block: "start" });
  } else if (opts.restorePending275) {
    enterManualMode();
    Object.entries(opts.restorePending275.fields || {}).forEach(([k, v]) => {
      if (state.schemaFields.some((f) => f.key === k)) {
        setFieldValue(k, v);
      }
    });
    if (els.syncToSheetsCheckbox) {
      els.syncToSheetsCheckbox.checked = Boolean(opts.restorePending275.syncToSheets);
    }
    state.activeTramite = state.editedValues.nombre_tramite || state.editedValues.caso || "";
    updateValidationUI();
    saveDraftNow();
    els.previewSection?.scrollIntoView({ behavior: "smooth", block: "start" });
  } else {
    if (!opts.keepValues) enterManualMode();
    maybeShowDraftBanner();
  }
  syncHistoryDocTypeFilterOptions();
  loadHealth(id);
}

function enterManualMode(opts = {}) {
  state.loadedHistoryId = null;
  state.validationActive = false;
  state.editedValues = {};
  state.activeTramite = "";
  state.schemaFields.forEach((f) => {
    state.editedValues[f.key] = f.default || "";
  });
  applyDocTypeToUI();

  if (els.allowIncompleteCheckbox) els.allowIncompleteCheckbox.checked = false;
  els.previewEyebrow.textContent = "Ingreso manual";
  els.previewTitle.textContent = `Datos para ${currentDocType().label}`;
  els.previewSubtitle.textContent = "";
  els.recordMetaText.textContent = "Origen: ingreso manual";

  renderFieldsForm(state.schemaFields);
  updateValidationUI();
  if (!opts.preserveDraftBanner) hideDraftBanner();
}

let _feedbackBlobUrls = [];

function revokeFeedbackBlobUrls() {
  _feedbackBlobUrls.forEach((u) => {
    try { URL.revokeObjectURL(u); } catch { /* ignore */ }
  });
  _feedbackBlobUrls = [];
}

function showFeedback(type, title, message, downloadLinks = []) {
  revokeFeedbackBlobUrls();
  const validLinks = Array.isArray(downloadLinks)
    ? downloadLinks.filter((d) => d && d.url && d.filename)
    : [];
  validLinks.forEach((d) => {
    if (String(d.url).startsWith("blob:")) _feedbackBlobUrls.push(d.url);
  });
  const actionsHtml = validLinks.length
    ? `<div class="draft-banner-actions" style="margin-top:10px">${validLinks
        .map(
          (d) =>
            `<a class="btn btn-primary btn-xs" href="${escapeHtml(d.url)}" download="${escapeHtml(d.filename)}">${escapeHtml(d.label || d.filename)}</a>`
        )
        .join("")}</div>`
    : "";

  els.feedbackSection.className = "card empty-state";
  els.feedbackSection.innerHTML = `
    <div class="banner banner-${type}" style="margin-bottom:0">
      <strong>${escapeHtml(title)}</strong><br/>
      <span>${escapeHtml(message)}</span>
      ${actionsHtml}
    </div>
  `;
  els.feedbackSection.classList.remove("hidden");
}

function clearFeedback() {
  revokeFeedbackBlobUrls();
  els.feedbackSection.classList.add("hidden");
  els.feedbackSection.innerHTML = "";
}

async function loadHistory(query = "") {
  if (els.historyStatusBanner) els.historyStatusBanner.classList.add("hidden");
  if (els.historySearchBtn) els.historySearchBtn.disabled = true;

  try {
    const params = new URLSearchParams();
    const q = String(query ?? "").trim();
    if (q) params.set("q", q);
    params.set("limit", "50");

    const res = await fetch(`/api/history?${params.toString()}`);
    const data = await res.json();

    if (!res.ok) {
      els.historyStorageBadge.className = "pill pill-danger";
      els.historyStorageBadge.textContent = "Error al leer historial";
      els.historyStatusBanner.className = "banner banner-danger";
      els.historyStatusBanner.textContent = data.detail || "No se pudo consultar el historial.";
      els.historyStatusBanner.classList.remove("hidden");
      els.historyList.innerHTML = "";
      els.historyCount.textContent = "0";
      return;
    }

    state.historyItems = data.items || [];
    const filters = getHistoryFilters();
    const filtered = applyHistoryFilters(state.historyItems);
    els.historyCount.textContent = String(filtered.length);
    if (!q && !filters.docType && !filters.tramite && !filters.from && !filters.to && els.historyBtnCount) {
      els.historyBtnCount.textContent = String(state.historyItems.length);
    }
    if (els.historyRetentionNote && data.retention_days > 0) {
      els.historyRetentionNote.textContent = `Los documentos se conservan automáticamente por ${data.retention_days} días y luego se eliminan para liberar espacio.`;
    }
    els.historyStorageBadge.className =
      data.storage_backend === "github" ? "pill pill-ok" : "pill";
    els.historyStorageBadge.textContent =
      data.storage_backend === "github" ? "Almacén: GitHub privado" : "Almacén: local";

    syncHistoryDocTypeFilterOptions();
    syncHistoryTramiteFilterOptions();
    renderHistoryList(filtered, q);
  } catch {
    els.historyStorageBadge.className = "pill pill-danger";
    els.historyStorageBadge.textContent = "Sin conexión";
    els.historyList.innerHTML =
      '<div class="history-empty">No se pudo conectar con el servidor para cargar el historial.</div>';
  } finally {
    if (els.historySearchBtn) els.historySearchBtn.disabled = false;
  }
}

function renderHistoryList(items, query) {
  const filters = getHistoryFilters ? getHistoryFilters() : { q: query || "", tramite: "", from: "", to: "" };
  const hasFilters = !!(filters.docType || filters.tramite || filters.from || filters.to);
  const safeQuery = String(query || "").trim();
  if (!items.length) {
    if (safeQuery || hasFilters) {
      els.historyList.innerHTML = `<div class="history-empty">No hay resultados con esos filtros.</div>`;
    } else {
      els.historyList.innerHTML = '<div class="history-empty">Aún no hay documentos generados en el historial. Llena el formulario para emitir el primero.</div>';
    }
    return;
  }

  els.historyList.innerHTML = items
    .map((item) => {
      const title = item.apellidos_nombres || item.filename;
      const typeLabel = docTypeLabel(item.doc_type);
      const tramiteLabel = item.nombre_tramite && item.nombre_tramite !== typeLabel ? item.nombre_tramite : "";
      const details = [
        typeLabel,
        item.cedula_identidad,
        tramiteLabel,
        item.sede_ciudad,
        item.numero_ticket ? `Ticket ${item.numero_ticket}` : "",
        formatHistoryDate(item.created_at),
        formatBytes(item.size_bytes)
      ]
        .filter(Boolean)
        .join(" · ");

      return `
        <article class="history-item">
          <div class="history-item-info">
            <div class="history-item-title">${escapeHtml(title)}</div>
            <div class="history-item-sub">${escapeHtml(details)}</div>
            <div class="history-item-file">${escapeHtml(item.filename)}</div>
          </div>
          <div class="history-item-actions">
            <button type="button" class="btn btn-ghost btn-sm js-load-history" data-id="${escapeHtml(item.id)}">
              Cargar
            </button>
            <button type="button" class="btn btn-ghost btn-sm js-duplicate-history" data-id="${escapeHtml(item.id)}" title="Cargar como nuevo registro (sin vincular al historial original)">
              Duplicar
            </button>
            <a class="btn btn-primary btn-sm" href="/api/history/${encodeURIComponent(item.id)}/download" download="${escapeHtml(item.filename)}">
              Descargar
            </a>
            <a class="btn btn-ghost btn-sm" href="${escapeHtml(SHEETS_URL)}" target="_blank" rel="noopener noreferrer" title="Abrir Google Sheets (registro de trámites 275)">
              Sheets
            </a>
            <button type="button" class="btn btn-ghost btn-sm btn-danger-ghost js-delete-history" data-id="${escapeHtml(item.id)}">
              Eliminar
            </button>
          </div>
        </article>
      `;
    })
    .join("");

  els.historyList.querySelectorAll(".js-load-history").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-id");
      if (id) loadHistoryIntoForm(id, { duplicate: false });
    });
  });
  els.historyList.querySelectorAll(".js-duplicate-history").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-id");
      if (id) loadHistoryIntoForm(id, { duplicate: true });
    });
  });

  els.historyList.querySelectorAll(".js-delete-history").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-id");
      if (id) deleteHistoryItem(id, btn);
    });
  });
}

async function loadHistoryIntoForm(docId, opts = {}) {
  clearFeedback();
  try {
    const res = await fetch(`/api/history/${encodeURIComponent(docId)}`);
    const detail = await res.json();
    if (!res.ok) {
      showFeedback("danger", "Error al cargar registro", detail.detail || "No encontrado en historial.");
      return;
    }

    state.pending275Source = null;
    const wantedType = String(detail.doc_type || "275");
    if (wantedType !== state.docType) {
      await switchDocumentType(wantedType, { keepValues: true, clearPending275: true });
    }

    state.loadedHistoryId = opts.duplicate ? null : detail.id;
    state.validationActive = true;
    state.editedValues = {};
    applyDocTypeToUI();

    state.schemaFields.forEach((f) => {
      let val = detail.fields?.[f.key] ?? "";
      if (f.type === "select" && val && Array.isArray(f.options)) {
        const matchedOpt = f.options.find((opt) => normText(opt) === normText(val));
        if (matchedOpt) val = matchedOpt;
      }
      state.editedValues[f.key] = val;
    });
    state.activeTramite =
      state.editedValues.nombre_tramite || state.editedValues.caso || "";

    els.allowIncompleteCheckbox.checked = false;
    if (opts.duplicate) {
      els.previewEyebrow.textContent = "Duplicado del historial";
      els.previewTitle.textContent = detail.apellidos_nombres || detail.filename;
      els.previewSubtitle.textContent = `Copiado de ${formatHistoryDate(detail.created_at)}. Se guardará como nuevo registro.`;
      els.recordMetaText.textContent = `Origen: duplicado de ${detail.id}`;
    } else {
      els.previewEyebrow.textContent = "Cargado desde historial";
      els.previewTitle.textContent = detail.apellidos_nombres || detail.filename;
      els.previewSubtitle.textContent = `Emitido ${formatHistoryDate(detail.created_at)}.`;
      els.recordMetaText.textContent = `Historial: ${detail.id}`;
    }

    renderFieldsForm(state.schemaFields);
    updateValidationUI();
    closeHistoryView();
    els.previewForm.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch {
    showFeedback("danger", "Error de red", "No se pudo cargar el registro del historial.");
  }
}

async function deleteHistoryItem(docId, btn) {
  if (!docId) return;
  const ok = window.confirm("¿Eliminar este registro del historial? Esta acción no se puede deshacer.");
  if (!ok) return;
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Eliminando...";
  try {
    const res = await fetch(`/api/history/${encodeURIComponent(docId)}`, { method: "DELETE" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showFeedback("danger", "No se pudo eliminar", data.detail || "Error al eliminar el registro.");
      return;
    }
    if (state.loadedHistoryId === docId) state.loadedHistoryId = null;
    await loadHistory(els.historySearchInput.value);
    showFeedback("ok", "Registro eliminado", "El documento fue eliminado del historial.");
  } catch {
    showFeedback("danger", "Error de red", "No se pudo eliminar el registro del historial.");
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

function suggestionInitials(name) {
  return String(name || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0] || "")
    .join("")
    .toUpperCase();
}

function createSuggestionCombobox(field, input) {
  const options = Array.isArray(field.options) ? field.options : [];
  const wrap = document.createElement("div");
  wrap.className = "suggest-combobox";
  wrap.dataset.suggestField = field.key;

  const inputWrap = document.createElement("div");
  inputWrap.className = "suggest-input-wrap";

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "suggest-toggle";
  toggle.setAttribute("aria-label", `Mostrar opciones de ${field.label}`);
  toggle.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>';

  const panel = document.createElement("div");
  panel.className = "suggest-panel hidden";
  panel.id = `suggestions_${field.key}`;
  panel.setAttribute("role", "listbox");
  panel.setAttribute("aria-label", `Opciones de ${field.label}`);

  const head = document.createElement("div");
  head.className = "suggest-panel-head";
  head.innerHTML = `<span>Opciones de ${escapeHtml(field.label)}</span><span class="suggest-count">${options.length}</span>`;

  const list = document.createElement("div");
  list.className = "suggest-list";

  const foot = document.createElement("div");
  foot.className = "suggest-panel-foot";
  foot.textContent = "Escribe para filtrar o usa un nombre personalizado.";

  panel.append(head, list, foot);
  inputWrap.append(input, toggle);
  wrap.append(inputWrap, panel);

  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-expanded", "false");
  input.setAttribute("aria-haspopup", "listbox");
  input.setAttribute("aria-controls", panel.id);
  input.autocomplete = "off";

  let visible = [];
  let activeIndex = -1;

  function setActive(next) {
    activeIndex = next;
    const nodes = Array.from(list.querySelectorAll(".suggest-option"));
    nodes.forEach((node, idx) => node.classList.toggle("active", idx === activeIndex));
    if (activeIndex >= 0 && nodes[activeIndex]) {
      input.setAttribute("aria-activedescendant", nodes[activeIndex].id);
      nodes[activeIndex].scrollIntoView({ block: "nearest" });
    } else {
      input.removeAttribute("aria-activedescendant");
    }
  }

  function renderOptions() {
    const query = normText(input.value);
    const matches = query
      ? options.filter((opt) => normText(opt).includes(query))
      : options.slice();

    list.innerHTML = "";
    visible = [];

    matches.forEach((opt) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "suggest-option";
      btn.id = `${panel.id}_opt_${visible.length}`;
      btn.setAttribute("role", "option");
      btn.dataset.value = opt;
      const isSelected = normText(opt) === normText(input.value);
      btn.setAttribute("aria-selected", String(isSelected));
      btn.innerHTML = `
        <span class="suggest-avatar">${escapeHtml(suggestionInitials(opt))}</span>
        <span class="suggest-option-text">
          <span class="suggest-option-name">${escapeHtml(opt)}</span>
          <span class="suggest-option-meta">${isSelected ? "Seleccionado" : "Seleccionar"}</span>
        </span>
        ${isSelected ? '<span class="suggest-check">✓</span>' : ""}
      `;
      btn.addEventListener("click", () => commit(opt));
      list.appendChild(btn);
      visible.push(opt);
    });

    const typed = input.value.trim();
    if (typed && !matches.some((opt) => normText(opt) === normText(typed))) {
      const custom = document.createElement("button");
      custom.type = "button";
      custom.className = "suggest-option suggest-custom";
      custom.id = `${panel.id}_opt_${visible.length}`;
      custom.setAttribute("role", "option");
      custom.dataset.value = typed;
      custom.innerHTML = `
        <span class="suggest-avatar">${escapeHtml(suggestionInitials(typed))}</span>
        <span class="suggest-option-text">
          <span class="suggest-option-name">Usar "${escapeHtml(typed)}"</span>
          <span class="suggest-option-meta">Nombre personalizado</span>
        </span>
      `;
      custom.addEventListener("click", () => commit(typed));
      list.appendChild(custom);
      visible.push(typed);
    }

    if (!visible.length) {
      const empty = document.createElement("div");
      empty.className = "suggest-empty";
      empty.textContent = "Sin coincidencias. Puedes escribir un nombre personalizado.";
      list.appendChild(empty);
    }

    setActive(-1);
  }

  function openPanel() {
    wrap.classList.add("is-open");
    panel.classList.remove("hidden");
    input.setAttribute("aria-expanded", "true");
    renderOptions();
  }

  function closePanel() {
    wrap.classList.remove("is-open");
    panel.classList.add("hidden");
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    activeIndex = -1;
  }

  function commit(value) {
    input.value = value;
    state.editedValues[field.key] = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    closePanel();
  }

  toggle.addEventListener("click", (event) => {
    event.stopPropagation();
    if (panel.classList.contains("hidden")) openPanel();
    else closePanel();
  });

  input.addEventListener("click", () => {
    if (panel.classList.contains("hidden")) openPanel();
  });

  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closePanel();
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (panel.classList.contains("hidden")) openPanel();
      setActive(Math.min(activeIndex + 1, visible.length - 1));
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      if (panel.classList.contains("hidden")) openPanel();
      setActive(Math.max(activeIndex - 1, 0));
      return;
    }
    if (event.key === "Enter" && !panel.classList.contains("hidden") && visible.length) {
      event.preventDefault();
      const target = activeIndex >= 0 ? visible[activeIndex] : (input.value.trim() || visible[0]);
      commit(target);
    }
  });

  wrap._closeSuggestions = closePanel;
  wrap._syncSuggestions = () => {
    if (!panel.classList.contains("hidden")) renderOptions();
  };

  return {
    container: wrap,
    onInput: () => {
      if (!panel.classList.contains("hidden")) renderOptions();
    }
  };
}

function createSelectControl(field) {
  const container = document.createElement("div");
  const select = document.createElement("select");
  select.id = `field_${field.key}`;
  select.name = field.key;

  const emptyOpt = document.createElement("option");
  emptyOpt.value = "";
  emptyOpt.textContent = "Seleccionar";
  select.appendChild(emptyOpt);

  const options = Array.isArray(field.options) ? field.options : [];
  options.forEach((optVal) => {
    const opt = document.createElement("option");
    opt.value = optVal;
    opt.textContent = optVal;
    select.appendChild(opt);
  });

  const currentVal = state.editedValues[field.key] ?? "";
  if (currentVal && !options.includes(currentVal)) {
    const legacyOpt = document.createElement("option");
    legacyOpt.value = currentVal;
    legacyOpt.textContent = currentVal;
    select.appendChild(legacyOpt);
  }

  const customOpt = document.createElement("option");
  customOpt.value = "__CUSTOM__";
  customOpt.textContent = "Otro...";
  select.appendChild(customOpt);

  select.value = currentVal;

  const customWrap = document.createElement("div");
  customWrap.className = "custom-input-wrap hidden";

  const customInput = document.createElement("input");
  customInput.type = "text";
  customInput.placeholder = "";

  const backBtn = document.createElement("button");
  backBtn.type = "button";
  backBtn.className = "btn btn-ghost btn-mini";
  backBtn.textContent = "Lista";

  customWrap.append(customInput, backBtn);

  select.addEventListener("change", () => {
    if (select.value === "__CUSTOM__") {
      select.classList.add("hidden");
      customWrap.classList.remove("hidden");
      customInput.value = "";
      state.editedValues[field.key] = "";
      customInput.focus();
    } else {
      state.editedValues[field.key] = select.value;
      if (field.key === "nombre_tramite" && !(state.editedValues.caso ?? "").trim()) {
        setFieldValue("caso", select.value);
      }
      if (field.key === "caso" && !(state.editedValues.nombre_tramite ?? "").trim()) {
        setFieldValue("nombre_tramite", select.value);
      }
      if (field.key === "nombre_tramite" || field.key === "caso") {
        applyTramiteProfile(select.value);
      } else if (state.activeTramite) {
        applyTramiteProfile(state.activeTramite);
      }
    }
    updateValidationUI();
    scheduleDraftSave();
  });

  customInput.addEventListener("input", () => {
    state.editedValues[field.key] = customInput.value;
    if (state.activeTramite) applyTramiteProfile(state.activeTramite);
    updateValidationUI();
  });

  backBtn.addEventListener("click", () => {
    customWrap.classList.add("hidden");
    select.classList.remove("hidden");
    select.value = "";
    state.editedValues[field.key] = "";
    updateValidationUI();
    scheduleDraftSave();
  });

  container.append(select, customWrap);
  return container;
}

function createDateControl(field) {
  const wrap = document.createElement("div");
  wrap.className = "date-input-wrap";

  const textInput = document.createElement("input");
  textInput.id = `field_${field.key}`;
  textInput.name = field.key;
  textInput.type = "text";
  textInput.value = state.editedValues[field.key] ?? "";
  textInput.placeholder = "";

  const nativePicker = document.createElement("input");
  nativePicker.type = "date";
  nativePicker.className = "date-picker-native";
  nativePicker.tabIndex = -1;
  nativePicker.setAttribute("aria-hidden", "true");

  const pickerBtn = document.createElement("button");
  pickerBtn.type = "button";
  pickerBtn.className = "date-picker-btn";
  pickerBtn.title = "Elegir fecha en calendario";
  pickerBtn.setAttribute("aria-label", `Elegir fecha para ${field.label}`);
  pickerBtn.innerHTML =
    '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>';

  pickerBtn.addEventListener("click", () => {
    if (typeof nativePicker.showPicker === "function") {
      nativePicker.showPicker();
    } else {
      nativePicker.click();
    }
  });

  nativePicker.addEventListener("change", () => {
    if (!nativePicker.value) return;
    const [yyyy, mm, dd] = nativePicker.value.split("-");
    const formatted = `${dd}/${mm}/${yyyy}`;
    textInput.value = formatted;
    state.editedValues[field.key] = formatted;
    updateValidationUI();
    scheduleDraftSave();
  });

  textInput.addEventListener("input", () => {
    state.editedValues[field.key] = textInput.value;
    updateValidationUI();
    scheduleDraftSave();
  });

  wrap.append(textInput, pickerBtn, nativePicker);
  return wrap;
}

function isMateriaField(field) {
  return state.docType !== "275" && /^materia_\d+$/i.test(String(field?.key || ""));
}

function parseMateriaState(rawValue, defaultVal) {
  const def = defaultVal || "Por cursar";
  const raw = String(rawValue ?? "").trim();
  if (!raw || normText(raw) === normText(def) || normText(raw) === "por cursar" || normText(raw) === "(por cursar)") {
    return { mode: "pending", inputText: "", storedValue: def, numeric: null };
  }
  const numMatch = raw.match(/^\s*(\d+(?:[.,]\d+)?)\s*(?:pts|puntos)?\s*$/i);
  if (numMatch) {
    const scoreStr = numMatch[1].replace(",", ".");
    const numVal = Number(scoreStr);
    return {
      mode: "score",
      inputText: numMatch[1],
      storedValue: `${numMatch[1]} PTS`,
      numeric: Number.isFinite(numVal) ? numVal : null
    };
  }
  return { mode: "score", inputText: raw, storedValue: raw, numeric: null };
}

function updateMateriasGroupSummary(groupEl) {
  if (!groupEl) return;
  const pill = groupEl.querySelector(".materia-summary-pill");
  if (!pill) return;
  const cards = Array.from(groupEl.querySelectorAll('.materia-card'));
  let withScore = 0;
  let pending = 0;
  cards.forEach((card) => {
    if (card.classList.contains("is-score-mode")) withScore += 1;
    else pending += 1;
  });
  pill.textContent = `${withScore} con nota · ${pending} por cursar`;
}

function createMateriaCard(field, groupEl) {
  const defaultText = field.default || "Por cursar";
  const card = document.createElement("div");
  card.className = "field-control materia-card";
  card.dataset.fieldKey = field.key;
  card.dataset.isMateriaCard = "1";

  const head = document.createElement("div");
  head.className = "materia-card-head";

  const titleWrap = document.createElement("div");
  titleWrap.className = "materia-title-wrap";

  const label = document.createElement("label");
  label.className = "materia-title";
  label.setAttribute("for", `field_${field.key}`);
  label.textContent = field.label;

  const varTag = document.createElement("span");
  varTag.className = "field-var-tag";
  varTag.textContent = `{{ ${field.key} }}`;
  titleWrap.append(label, varTag);

  const toggle = document.createElement("div");
  toggle.className = "materia-toggle";

  const btnPending = document.createElement("button");
  btnPending.type = "button";
  btnPending.className = "materia-toggle-btn is-pending";
  btnPending.textContent = "Por cursar";

  const btnScore = document.createElement("button");
  btnScore.type = "button";
  btnScore.className = "materia-toggle-btn is-score";
  btnScore.textContent = "Nota PTS";

  toggle.append(btnPending, btnScore);
  head.append(titleWrap, toggle);

  const body = document.createElement("div");
  body.className = "materia-card-body";

  const statusPill = document.createElement("span");
  statusPill.className = "materia-status-pill is-pending";

  const input = document.createElement("input");
  input.id = `field_${field.key}`;
  input.name = field.key;
  input.type = "text";
  input.className = "materia-score-input";
  input.setAttribute("inputmode", "decimal");
  input.placeholder = "Ej. 77";

  body.append(statusPill, input);
  card.append(head, body);

  function renderVisualState(parsed, forceMode = null) {
    const mode = forceMode || parsed.mode;
    const isScore = mode === "score";
    card.classList.toggle("is-score-mode", isScore);
    btnPending.classList.toggle("active", !isScore);
    btnScore.classList.toggle("active", isScore);

    if (!isScore) {
      statusPill.className = "materia-status-pill is-pending";
      statusPill.textContent = defaultText;
      if (document.activeElement !== input) input.value = "";
    } else {
      if (document.activeElement !== input) input.value = parsed.inputText;
      if (!parsed.inputText) {
        statusPill.className = "materia-status-pill is-pending";
        statusPill.textContent = "Escribe nota";
      } else if (parsed.numeric !== null && parsed.numeric >= 75) {
        statusPill.className = "materia-status-pill is-pass";
        statusPill.textContent = `${parsed.storedValue} ✓ Aprobado`;
      } else if (parsed.numeric !== null && parsed.numeric < 75) {
        statusPill.className = "materia-status-pill is-warn";
        statusPill.textContent = parsed.storedValue;
      } else {
        statusPill.className = "materia-status-pill is-pending";
        statusPill.textContent = parsed.storedValue;
      }
    }
    updateMateriasGroupSummary(groupEl);
  }

  btnPending.addEventListener("click", () => {
    state.editedValues[field.key] = defaultText;
    input.value = "";
    renderVisualState(parseMateriaState(defaultText, defaultText), "pending");
    updateValidationUI();
    scheduleDraftSave();
  });

  btnScore.addEventListener("click", () => {
    const currentParsed = parseMateriaState(state.editedValues[field.key], defaultText);
    renderVisualState(currentParsed, "score");
    input.focus();
    input.select();
  });

  input.addEventListener("focus", () => {
    if (!card.classList.contains("is-score-mode")) {
      const currentParsed = parseMateriaState(state.editedValues[field.key], defaultText);
      renderVisualState(currentParsed, "score");
    }
  });

  input.addEventListener("input", () => {
    const raw = input.value.trim();
    if (!raw) {
      state.editedValues[field.key] = defaultText;
      renderVisualState({ mode: "score", inputText: "", storedValue: "", numeric: null }, "score");
    } else {
      const parsed = parseMateriaState(raw, defaultText);
      state.editedValues[field.key] = parsed.storedValue;
      renderVisualState(parsed, parsed.mode);
    }
    updateValidationUI();
    scheduleDraftSave();
  });

  input.addEventListener("blur", () => {
    if (!input.value.trim()) {
      state.editedValues[field.key] = defaultText;
      renderVisualState(parseMateriaState(defaultText, defaultText), "pending");
      updateValidationUI();
      scheduleDraftSave();
    }
  });

  card._syncMateriaCard = (nextValue) => {
    const parsed = parseMateriaState(nextValue, defaultText);
    state.editedValues[field.key] = parsed.storedValue;
    renderVisualState(parsed, parsed.mode);
  };

  const initialParsed = parseMateriaState(state.editedValues[field.key], defaultText);
  state.editedValues[field.key] = initialParsed.storedValue;
  renderVisualState(initialParsed, initialParsed.mode);
  return card;
}

function renderFieldsForm(fields) {
  const groups = new Map();
  fields.forEach((field) => {
    if (!groups.has(field.group)) groups.set(field.group, []);
    groups.get(field.group).push(field);
  });

  els.fieldsContainer.innerHTML = "";

  groups.forEach((groupFields, groupName) => {
    const groupEl = document.createElement("div");
    groupEl.className = "field-group";

    const isMateriasGroup = groupFields.length > 0 && groupFields.every(isMateriaField);
    if (isMateriasGroup) {
      const headRow = document.createElement("div");
      headRow.className = "materia-group-header";

      const heading = document.createElement("h3");
      heading.textContent = groupName;

      const tools = document.createElement("div");
      tools.className = "materia-group-tools";

      const summaryPill = document.createElement("span");
      summaryPill.className = "materia-summary-pill";
      summaryPill.textContent = `0 con nota · ${groupFields.length} por cursar`;

      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "btn btn-ghost btn-xs";
      resetBtn.textContent = "Todas por cursar";
      resetBtn.addEventListener("click", () => {
        groupFields.forEach((gf) => setFieldValue(gf.key, gf.default || "Por cursar"));
        updateValidationUI();
        scheduleDraftSave();
      });

      tools.append(summaryPill, resetBtn);
      headRow.append(heading, tools);
      groupEl.appendChild(headRow);

      const grid = document.createElement("div");
      grid.className = "materias-grid";
      groupFields.forEach((field) => {
        grid.appendChild(createMateriaCard(field, groupEl));
      });
      groupEl.appendChild(grid);
      updateMateriasGroupSummary(groupEl);
      els.fieldsContainer.appendChild(groupEl);
      return;
    }

    const heading = document.createElement("h3");
    heading.textContent = groupName;
    groupEl.appendChild(heading);

    const grid = document.createElement("div");
    grid.className = "fields-grid";

    groupFields.forEach((field) => {
      const wrap = document.createElement("div");
      wrap.className = "field-control";
      if (field.type === "textarea") wrap.classList.add("full-width");
      wrap.dataset.fieldKey = field.key;

      const labelRow = document.createElement("div");
      labelRow.className = "field-label-row";

      const label = document.createElement("label");
      label.setAttribute("for", `field_${field.key}`);
      if (field.required) {
        label.innerHTML = `${escapeHtml(field.label)} <span class="req-star" title="Obligatorio">*</span>`;
      } else {
        label.textContent = field.label;
      }

      const varTag = document.createElement("span");
      varTag.className = "field-var-tag";
      varTag.textContent = `{{ ${field.key} }}`;

      labelRow.append(label, varTag);

      let controlEl;
      if (field.type === "select") {
        controlEl = createSelectControl(field);
      } else if (field.type === "date") {
        controlEl = createDateControl(field);
      } else {
        const input =
          field.type === "textarea"
            ? document.createElement("textarea")
            : document.createElement("input");

        input.id = `field_${field.key}`;
        input.name = field.key;
        input.value = state.editedValues[field.key] ?? "";
        input.placeholder = field.placeholder || "";
        if (field.type === "textarea") {
          input.rows = 2;
        } else {
          input.type = "text";
        }

        let comboboxApi = null;
        if (field.type !== "textarea" && Array.isArray(field.options) && field.options.length > 0) {
          comboboxApi = createSuggestionCombobox(field, input);
          controlEl = comboboxApi.container;
        } else {
          controlEl = input;
        }

        input.addEventListener("input", () => {
          state.editedValues[field.key] = input.value;
          if (state.activeTramite) applyTramiteProfile(state.activeTramite);
          if (comboboxApi) comboboxApi.onInput();
          updateValidationUI();
        });
      }

      const statusNote = document.createElement("span");
      statusNote.className = "field-status-note";

      wrap.append(labelRow, controlEl, statusNote);
      grid.appendChild(wrap);
    });

    groupEl.appendChild(grid);
    els.fieldsContainer.appendChild(groupEl);
  });
}

function updateProgressStrip(requiredTotal, requiredValid) {
  if (!els.progressLabel || !els.progressFill || !els.progressPercent) return;
  const pct = requiredTotal > 0 ? Math.round((requiredValid / requiredTotal) * 100) : 100;
  els.progressLabel.innerHTML = `Campos obligatorios: <strong>${requiredValid} / ${requiredTotal}</strong>`;
  els.progressPercent.textContent = `${pct}%`;
  els.progressFill.style.width = `${pct}%`;
  els.progressFill.classList.toggle("complete", requiredTotal > 0 && requiredValid === requiredTotal);
}

function evaluateCurrentFields() {
  const missingRequired = [];
  const ambiguousFields = [];
  let requiredTotal = 0;
  let requiredValid = 0;

  state.schemaFields.forEach((field) => {
    const val = (state.editedValues[field.key] ?? "").trim();
    const isMissing = val === "";
    const isNotApplicable = state.notApplicableValues.has(val.toUpperCase());
    const shouldCheckAmbiguous = field.check_ambiguous !== false;
    const isAmbiguous =
      shouldCheckAmbiguous &&
      !isMissing &&
      !isNotApplicable &&
      state.ambiguousValues.has(val.toUpperCase());

    if (field.required) {
      requiredTotal += 1;
      if (!isMissing && !isAmbiguous) requiredValid += 1;
    }

    const control = els.fieldsContainer.querySelector(`[data-field-key="${field.key}"]`);
    if (control) {
      const showErrors = state.validationActive;
      control.classList.toggle("is-missing", showErrors && isMissing && field.required);
      control.classList.toggle("is-ambiguous", showErrors && isAmbiguous);
      const note = control.querySelector(".field-status-note");
      if (note) {
        if (showErrors && isMissing && field.required) {
          note.textContent = "Campo obligatorio vacío";
          note.className = "field-status-note missing";
        } else if (showErrors && isAmbiguous) {
          note.textContent = "Valor ambiguo o pendiente — verifica antes de exportar";
          note.className = "field-status-note ambiguous";
        } else if (isNotApplicable) {
          note.textContent = "No aplica";
          note.className = "field-status-note na";
        } else {
          const profileNote =
            field.key === "nombre_tramite" || field.key === "caso"
              ? state.tramiteProfiles[val]?.note || ""
              : "";
          note.textContent = profileNote;
          note.className = profileNote ? "field-status-note profile" : "field-status-note";
        }
      }
    }

    if (isMissing && field.required) missingRequired.push(field.label);
    if (isAmbiguous) ambiguousFields.push(field.label);
  });

  updateProgressStrip(requiredTotal, requiredValid);
  return { missingRequired, ambiguousFields, requiredTotal, requiredValid };
}

function updateValidationUI() {
  updateNextFormatButtonVisibility();
  const { missingRequired, ambiguousFields, requiredTotal, requiredValid } = evaluateCurrentFields();
  const hasIssues = missingRequired.length > 0 || ambiguousFields.length > 0;

  if (!state.validationActive) {
    if (requiredTotal > 0 && requiredValid === requiredTotal && !hasIssues) {
      els.validationSummaryBadge.className = "pill pill-ok";
      els.validationSummaryBadge.textContent = "Listo para generar";
    } else {
      els.validationSummaryBadge.className = "pill";
      els.validationSummaryBadge.textContent = "Modo manual";
    }
    els.validationBanner.classList.add("hidden");
    els.incompleteConfirmBox.classList.add("hidden");
    els.generateBtn.disabled = false;
    return;
  }

  if (!hasIssues) {
    els.validationSummaryBadge.className = "pill pill-ok";
    els.validationSummaryBadge.textContent = "Listo para generar";
    els.validationBanner.className = "banner banner-ok";
    els.validationBanner.textContent =
      "Todos los campos obligatorios están completos y sin valores ambiguos.";
    els.validationBanner.classList.remove("hidden");
    els.incompleteConfirmBox.classList.add("hidden");
    els.allowIncompleteCheckbox.checked = false;
    els.generateBtn.disabled = false;
    return;
  }

  const messages = [];
  if (missingRequired.length) {
    messages.push(`Faltan: ${missingRequired.join(", ")}.`);
  }
  if (ambiguousFields.length) {
    messages.push(`Revisa: ${ambiguousFields.join(", ")}.`);
  }

  els.validationSummaryBadge.className = missingRequired.length
    ? "pill pill-danger"
    : "pill pill-warning";
  els.validationSummaryBadge.textContent = missingRequired.length
    ? "Datos incompletos"
    : "Campos ambiguos";

  els.validationBanner.className = missingRequired.length
    ? "banner banner-danger"
    : "banner banner-warning";
  els.validationBanner.textContent = `${messages.join(" ")} Puedes completarlos aqu? mismo antes de exportar.`;
  els.validationBanner.classList.remove("hidden");

  els.incompleteConfirmBox.classList.remove("hidden");
  els.generateBtn.disabled = !els.allowIncompleteCheckbox.checked;
}

function triggerDocxDownload(blob, filename, keepUrl = false) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  if (!keepUrl) {
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return url;
}

async function requestGenerateDocx(docType, fields, allowIncomplete, syncToSheets) {
  const res = await fetch(`/api/documents/${encodeURIComponent(docType)}/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      record_id: null,
      fields,
      allow_incomplete: Boolean(allowIncomplete),
      sync_to_sheets: Boolean(syncToSheets)
    })
  });

  if (!res.ok) {
    const errData = await res.json().catch(() => ({}));
    const msg = typeof errData.detail === "string"
      ? errData.detail
      : errData.detail?.message || "No se pudo generar el documento.";
    return { ok: false, errorMessage: msg };
  }

  const blob = await res.blob();
  return {
    ok: true,
    blob,
    filename: res.headers.get("X-Generated-Filename") || `${docType}.docx`,
    historySaved: res.headers.get("X-History-Saved") === "true",
    historyBackend: res.headers.get("X-History-Backend") || "local",
    historyError: res.headers.get("X-History-Error"),
    sheetsSynced: res.headers.get("X-Sheets-Synced"),
    sheetsRow: res.headers.get("X-Sheets-Row"),
    sheetsError: res.headers.get("X-Sheets-Error")
  };
}

async function handleGenerateDocx(event) {
  event.preventDefault();
  clearFeedback();

  state.validationActive = true;
  const { missingRequired, ambiguousFields } = evaluateCurrentFields();
  const hasIssues = missingRequired.length > 0 || ambiguousFields.length > 0;
  if (hasIssues && !els.allowIncompleteCheckbox.checked) {
    updateValidationUI();
    els.validationBanner.scrollIntoView({ behavior: "smooth", block: "nearest" });
    return;
  }

  const combined = isCombined275And5000Active();
  els.generateBtn.disabled = true;
  els.generateBtn.dataset.loading = "1";
  els.generateBtn.textContent = combined
    ? "Generando y guardando 275 + 5000..."
    : "Generando y guardando .docx...";

  try {
    if (combined) {
      const pending = state.pending275Source;
      const fields275 = buildSynced275FieldsForBundle(pending.fields, state.editedValues);
      const allowIncomplete275 = Boolean(pending.allowIncomplete || els.allowIncompleteCheckbox.checked);

      const res275 = await requestGenerateDocx("275", fields275, allowIncomplete275, pending.syncToSheets);
      if (!res275.ok) {
        showFeedback(
          "danger",
          "No se pudo generar el Formato 275",
          `${res275.errorMessage} Usa "? Volver al 275" para completar o revisar los campos del Formato 275.`
        );
        return;
      }

      const url275 = triggerDocxDownload(res275.blob, res275.filename, true);
      await new Promise((resolve) => setTimeout(resolve, 350));

      const res5000 = await requestGenerateDocx(
        state.docType,
        state.editedValues,
        Boolean(els.allowIncompleteCheckbox.checked),
        false
      );
      if (!res5000.ok) {
        showFeedback(
          "warning",
          `Formato 275 descargado, pero falló ${currentDocType().label}`,
          `Se descargó "${res275.filename}", pero ocurrió un error al generar el 5000: ${res5000.errorMessage}`,
          [{ label: "Descargar Formato 275 (.docx)", filename: res275.filename, url: url275 }]
        );
        await loadHistory(els.historySearchInput.value);
        return;
      }

      const url5000 = triggerDocxDownload(res5000.blob, res5000.filename, true);
      clearDraft();
      removeStorage(STORAGE_KEYS_BY_DOC_TYPE["275"].draft);

      const extraNotes = [];
      if (res275.sheetsSynced === "true") {
        extraNotes.push(
          res275.sheetsRow ? `y registrado en Google Sheets (fila ${res275.sheetsRow})` : "y registrado en Google Sheets"
        );
      } else if (res275.sheetsSynced === "false" && res275.sheetsError) {
        extraNotes.push(`(aviso Sheets: ${decodeURIComponent(res275.sheetsError)})`);
      }

      const bothSaved = res275.historySaved && res5000.historySaved;
      const targetLabel = res275.historyBackend === "github" || res5000.historyBackend === "github"
        ? "GitHub privado"
        : "almacén local";
      const sheetsText = extraNotes.length ? ` ${extraNotes.join(" ")}` : "";
      const downloadButtons = [
        { label: "Descargar Formato 275 (.docx)", filename: res275.filename, url: url275 },
        { label: `Descargar ${docTypeBadgeText(state.docType)} (.docx)`, filename: res5000.filename, url: url5000 }
      ];

      if (bothSaved) {
        showFeedback(
          "ok",
          `Ambos documentos generados y guardados (275 + ${currentDocType().label})`,
          `Descargados: ${res275.filename} y ${res5000.filename}. Guardados en ${targetLabel}${sheetsText}.`,
          downloadButtons
        );
      } else {
        const errs = [res275.historyError, res5000.historyError].filter(Boolean).map(decodeURIComponent);
        showFeedback(
          "warning",
          "Documentos descargados (aviso historial)",
          `Descargados: ${res275.filename} y ${res5000.filename}${sheetsText}. Aviso historial: ${errs.join("; ") || "sin respaldo completo"}.`,
          downloadButtons
        );
      }
      await loadHistory(els.historySearchInput.value);
      return;
    }

    const supportsSheets = Boolean(currentDocType().sync_to_sheets);
    const result = await requestGenerateDocx(
      state.docType,
      state.editedValues,
      Boolean(els.allowIncompleteCheckbox.checked),
      supportsSheets && els.syncToSheetsCheckbox ? Boolean(els.syncToSheetsCheckbox.checked) : false
    );

    if (!result.ok) {
      showFeedback("danger", `Error al generar ${currentDocType().label}`, result.errorMessage);
      return;
    }

    triggerDocxDownload(result.blob, result.filename);

    const extraNotes = [];
    if (result.sheetsSynced === "true") {
      extraNotes.push(
        result.sheetsRow ? `y agregado a Google Sheets (fila ${result.sheetsRow})` : "y agregado a Google Sheets"
      );
    } else if (result.sheetsSynced === "false" && result.sheetsError) {
      extraNotes.push(`(aviso Sheets: ${decodeURIComponent(result.sheetsError)})`);
    }

    if (result.historySaved) {
      const targetLabel = result.historyBackend === "github" ? "GitHub privado" : "almacén local";
      const sheetsText = extraNotes.length ? ` ${extraNotes.join(" ")}` : "";
      clearDraft();
      showFeedback(
        "ok",
        `${currentDocType().label} generado y guardado`,
        `Se descargó "${result.filename}", quedó respaldado en el historial (${targetLabel})${sheetsText}.`
      );
      await loadHistory(els.historySearchInput.value);
    } else {
      const reason = result.historyError ? decodeURIComponent(result.historyError) : "error desconocido";
      const sheetsText = extraNotes.length ? ` ${extraNotes.join(" ")}` : "";
      showFeedback(
        "warning",
        "Descargado (sin respaldo en historial)",
        `Se descargó "${result.filename}", pero no pudo guardarse en el historial: ${reason}${sheetsText}`
      );
    }
  } catch {
    showFeedback("danger", "Error de red", "No se pudo descargar el documento.");
  } finally {
    delete els.generateBtn.dataset.loading;
    updateGenerateBundleUI();
    updateValidationUI();
  }
}

function openHistoryView() {
  els.historySection.classList.remove("hidden");
  els.previewSection.classList.add("hidden");
  if (els.toggleHistoryBtn) { els.toggleHistoryBtn.setAttribute("aria-expanded", "true"); els.toggleHistoryBtn.classList.add("active"); }
  const navFormBtn = document.getElementById("navFormBtn");
  if (navFormBtn) navFormBtn.classList.remove("active");
  loadHistory(els.historySearchInput.value);
}

function closeHistoryView() {
  els.historySection.classList.add("hidden");
  els.previewSection.classList.remove("hidden");
  if (els.toggleHistoryBtn) { els.toggleHistoryBtn.setAttribute("aria-expanded", "false"); els.toggleHistoryBtn.classList.remove("active"); }
  const navFormBtn = document.getElementById("navFormBtn");
  if (navFormBtn) navFormBtn.classList.add("active");
}

if (els.toggleHistoryBtn) {
  els.toggleHistoryBtn.addEventListener("click", () => {
    if (els.historySection.classList.contains("hidden")) {
      openHistoryView();
    } else {
      closeHistoryView();
    }
  });
}

if (els.closeHistoryBtn) {
  els.closeHistoryBtn.addEventListener("click", closeHistoryView);
}

const navFormBtn = document.getElementById("navFormBtn");
if (navFormBtn) {
  navFormBtn.addEventListener("click", () => {
    closeHistoryView();
    els.previewSection?.scrollIntoView({ behavior: "smooth", block: "start" });
  });
}

if (els.toggleVarTagsBtn) {
  els.toggleVarTagsBtn.addEventListener("click", () => {
    const enabled = document.body.classList.toggle("show-var-tags");
    els.toggleVarTagsBtn.setAttribute("aria-pressed", enabled ? "true" : "false");
  });
}

els.historySearchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  loadHistory(els.historySearchInput.value);
});

els.historyRefreshBtn.addEventListener("click", () => {
  els.historySearchInput.value = "";
  loadHistory("");
});

els.allowIncompleteCheckbox.addEventListener("change", () => {
  updateValidationUI();
  scheduleDraftSave();
});

els.clearFieldsBtn.addEventListener("click", () => {
  state.pending275Source = null;
  if (els.quickStudentSearchInput) els.quickStudentSearchInput.value = "";
  closeQuickStudentDropdown();
  clearFeedback();
  clearDraft();
  enterManualMode();
});

if (els.restoreDraftBtn) {
  els.restoreDraftBtn.addEventListener("click", restoreDraft);
}
if (els.discardDraftBtn) {
  els.discardDraftBtn.addEventListener("click", () => {
    clearDraft();
    showFeedback("ok", "Borrador descartado", "Se eliminó el borrador guardado en este navegador.");
  });
}

// Tema (sol/luna)
initTheme();
if (els.themeToggleBtn) {
  els.themeToggleBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleThemeMenu();
  });
}
document.querySelectorAll(".theme-option").forEach((btn) => {
  btn.addEventListener("click", () => {
    const theme = btn.getAttribute("data-theme");
    applyTheme(theme);
    closeThemeMenu();
  });
});
function closeQuickStudentDropdown() {
  if (els.quickStudentDropdown) els.quickStudentDropdown.classList.add("hidden");
}

async function applyQuickStudentRecord(item) {
  if (!item || !item.id) return;
  closeQuickStudentDropdown();
  if (els.quickStudentSearchInput) {
    els.quickStudentSearchInput.value = item.apellidos_nombres || "";
  }
  try {
    const res = await fetch(`/api/history/${encodeURIComponent(item.id)}`);
    if (!res.ok) return;
    const detail = await res.json();
    const src = detail.fields || {};
    if (state.docType === "275") {
      if (detail.doc_type === "275") {
        state.schemaFields.forEach((f) => {
          if (src[f.key] !== undefined && src[f.key] !== "") {
            setFieldValue(f.key, src[f.key]);
          }
        });
      } else {
        const mapFrom5000 = {
          apellidos_nombres: src.nombre_estudiante || detail.apellidos_nombres,
          cedula_identidad: src.cedula_identidad || detail.cedula_identidad,
          numero_ticket: src.numero_ticket || detail.numero_ticket,
          fecha_ticket: src.fecha_ticket || detail.fecha_ticket,
          grupo_actual: src.grupo,
          planificador_responsable: src.firmante,
        };
        Object.entries(mapFrom5000).forEach(([k, v]) => {
          if (v) setFieldValue(k, v);
        });
      }
    } else {
      const mapTo5000 = {
        nombre_estudiante: src.nombre_estudiante || src.apellidos_nombres || detail.apellidos_nombres,
        cedula_identidad: src.cedula_identidad || detail.cedula_identidad,
        numero_ticket: src.numero_ticket || detail.numero_ticket,
        fecha_ticket: src.fecha_ticket || detail.fecha_ticket,
        grupo: src.grupo || src.grupo_actual,
        firmante: src.firmante || src.planificador_responsable,
      };
      Object.entries(mapTo5000).forEach(([k, v]) => {
        if (v) setFieldValue(k, v);
      });
      if (detail.doc_type === state.docType) {
        state.schemaFields.forEach((f) => {
          if (isMateriaField(f) && src[f.key]) setFieldValue(f.key, src[f.key]);
        });
      }
    }
    updateValidationUI();
    scheduleDraftSave();
    showFeedback("ok", "Datos cargados desde el historial", `Se autocompletaron los datos de ${item.apellidos_nombres || item.filename}.`);
  } catch {
    // ignore fetch error
  }
}

function renderQuickStudentDropdown(queryText) {
  if (!els.quickStudentDropdown) return;
  const q = normText(queryText);
  if (!q) {
    closeQuickStudentDropdown();
    return;
  }
  const seen = new Set();
  const matches = [];
  (state.historyItems || []).forEach((it) => {
    const name = String(it.apellidos_nombres || "").trim();
    const cedula = String(it.cedula_identidad || "").trim();
    const ticket = String(it.numero_ticket || "").trim();
    const haystack = normText(`${name} ${cedula} ${ticket}`);
    if (!haystack.includes(q)) return;
    const dedupKey = `${normText(name)}|${cedula}|${ticket}`;
    if (seen.has(dedupKey)) return;
    seen.add(dedupKey);
    matches.push(it);
  });

  if (!matches.length) {
    els.quickStudentDropdown.innerHTML = '<div class="quick-student-empty">Sin coincidencias en el historial reciente.</div>';
    els.quickStudentDropdown.classList.remove("hidden");
    return;
  }

  els.quickStudentDropdown.innerHTML = matches.slice(0, 6).map((it) => {
    const sub = [it.cedula_identidad, it.numero_ticket ? `Ticket #${it.numero_ticket}` : "", docTypeBadgeText(it.doc_type)]
      .filter(Boolean)
      .join(" · ");
    return `
      <button type="button" class="quick-student-item" role="option" data-history-id="${escapeHtml(it.id)}">
        <span class="quick-student-name">${escapeHtml(it.apellidos_nombres || it.filename)}</span>
        <span class="quick-student-sub">${escapeHtml(sub)}</span>
      </button>
    `;
  }).join("");
  els.quickStudentDropdown.classList.remove("hidden");

  els.quickStudentDropdown.querySelectorAll(".quick-student-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-history-id");
      const found = (state.historyItems || []).find((x) => String(x.id) === String(id));
      if (found) applyQuickStudentRecord(found);
    });
  });
}

if (els.quickStudentSearchInput) {
  els.quickStudentSearchInput.addEventListener("input", () => {
    renderQuickStudentDropdown(els.quickStudentSearchInput.value);
  });
  els.quickStudentSearchInput.addEventListener("focus", () => {
    if (els.quickStudentSearchInput.value.trim()) {
      renderQuickStudentDropdown(els.quickStudentSearchInput.value);
    }
  });
}

document.addEventListener("click", (e) => {
  if (els.themeMenu && !els.themeMenu.classList.contains("hidden")) {
    const wrap = els.themeToggleBtn?.closest(".theme-menu-wrap");
    if (wrap && !wrap.contains(e.target)) closeThemeMenu();
  }
  if (els.docTypeMenu && !els.docTypeMenu.classList.contains("hidden")) {
    if (els.docTypeControl && !els.docTypeControl.contains(e.target)) closeDocTypeMenu();
  }
  if (els.quickStudentDropdown && !els.quickStudentDropdown.classList.contains("hidden")) {
    if (els.quickStudentSearch && !els.quickStudentSearch.contains(e.target)) closeQuickStudentDropdown();
  }
  document.querySelectorAll(".suggest-combobox").forEach((cb) => {
    if (!cb.contains(e.target)) cb._closeSuggestions?.();
  });
});

function refreshHistoryWithFilters() {
  const filters = getHistoryFilters();
  renderHistoryList(applyHistoryFilters(state.historyItems), filters.q);
  syncHistoryTramiteFilterOptions();
}

function applyHistoryFilters(items) {
  const filters = getHistoryFilters();
  return (items || []).filter((item) => itemMatchesHistoryFilters(item, filters));
}

if (els.docTypeSelect) {
  els.docTypeSelect.addEventListener("change", () => switchDocumentType(els.docTypeSelect.value));
}
if (els.docTypeDropdownBtn) {
  els.docTypeDropdownBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleDocTypeMenu();
  });
}
if (els.nextTo5000Btn) {
  els.nextTo5000Btn.addEventListener("click", goTo5000From275);
}
if (els.backTo275Btn) {
  els.backTo275Btn.addEventListener("click", backTo275FromBundle);
}
if (els.historyDocTypeFilter) {
  els.historyDocTypeFilter.addEventListener("change", refreshHistoryWithFilters);
}
if (els.historyTramiteFilter) {
  els.historyTramiteFilter.addEventListener("change", refreshHistoryWithFilters);
}
if (els.historyDateFrom) {
  els.historyDateFrom.addEventListener("change", refreshHistoryWithFilters);
}
if (els.historyDateTo) {
  els.historyDateTo.addEventListener("change", refreshHistoryWithFilters);
}
if (els.historyClearFiltersBtn) {
  els.historyClearFiltersBtn.addEventListener("click", () => {
    if (els.historyDocTypeFilter) els.historyDocTypeFilter.value = "";
    if (els.historyTramiteFilter) els.historyTramiteFilter.value = "";
    if (els.historyDateFrom) els.historyDateFrom.value = "";
    if (els.historyDateTo) els.historyDateTo.value = "";
    refreshHistoryWithFilters();
  });
}

// Atajos: Ctrl+Enter genera, Esc cierra historial/menús
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (els.quickStudentDropdown && !els.quickStudentDropdown.classList.contains("hidden")) {
      closeQuickStudentDropdown();
      return;
    }
    if (els.docTypeMenu && !els.docTypeMenu.classList.contains("hidden")) {
      closeDocTypeMenu();
      els.docTypeDropdownBtn?.focus();
      return;
    }
    if (els.themeMenu && !els.themeMenu.classList.contains("hidden")) {
      closeThemeMenu();
      els.themeToggleBtn?.focus();
      return;
    }
    if (els.historySection && !els.historySection.classList.contains("hidden")) {
      closeHistoryView();
      return;
    }
  }
  const isCtrlEnter = (e.ctrlKey || e.metaKey) && e.key === "Enter";
  if (isCtrlEnter) {
    const formVisible = els.previewSection && !els.previewSection.classList.contains("hidden");
    if (formVisible && els.generateBtn && !els.generateBtn.disabled) {
      e.preventDefault();
      if (typeof els.previewForm.requestSubmit === "function") {
        els.previewForm.requestSubmit(els.generateBtn);
      } else {
        els.generateBtn.click();
      }
    }
  }
});

els.previewForm.addEventListener("submit", handleGenerateDocx);

loadHealth();
loadHistory();
loadDocumentTypes();

// Poll de versión para aplicar actualizaciones en vivo sin que el usuario tenga que refrescar.
setInterval(() => {
  if (document.visibilityState === "visible") {
    loadHealth();
  }
}, 30000);