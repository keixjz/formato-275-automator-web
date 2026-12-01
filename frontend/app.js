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

function toUpperSet(values) {
  return new Set((values || []).map((v) => String(v).trim().toUpperCase()).filter(Boolean));
}

function setFieldValue(key, value) {
  const next = value ?? "";
  state.editedValues[key] = next;
  const wrap = els.fieldsContainer.querySelector(`[data-field-key="${key}"]`);
  if (!wrap) return;
  const select = wrap.querySelector("select");
  const input = wrap.querySelector("input, textarea");
  if (select) {
    if (next && ![...select.options].some((o) => o.value === next)) {
      const legacyOpt = document.createElement("option");
      legacyOpt.value = next;
      legacyOpt.textContent = `${next} (actual)`;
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
  }
}

function applyTramiteProfile(tramite) {
  state.activeTramite = tramite || "";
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

const state = {
  schemaFields: [],
  matches: [],
  activeRecord: null,
  editedValues: {},
  validationActive: false,
  ambiguousValues: toUpperSet(DEFAULT_AMBIGUOUS_VALUES),
  notApplicableValues: toUpperSet(DEFAULT_NOT_APPLICABLE_VALUES),
  tramiteProfiles: {},
  activeTramite: ""
};

const els = {
  healthBar: document.getElementById("healthBar"),
  systemAlert: document.getElementById("systemAlert"),
  searchForm: document.getElementById("searchForm"),
  searchInput: document.getElementById("searchInput"),
  searchBtn: document.getElementById("searchBtn"),
  clearBtn: document.getElementById("clearBtn"),
  feedbackSection: document.getElementById("feedbackSection"),
  disambiguationSection: document.getElementById("disambiguationSection"),
  matchesCount: document.getElementById("matchesCount"),
  matchesList: document.getElementById("matchesList"),
  previewSection: document.getElementById("previewSection"),
  previewEyebrow: document.getElementById("previewEyebrow"),
  previewTitle: document.getElementById("previewTitle"),
  previewSubtitle: document.getElementById("previewSubtitle"),
  validationSummaryBadge: document.getElementById("validationSummaryBadge"),
  validationBanner: document.getElementById("validationBanner"),
  previewForm: document.getElementById("previewForm"),
  fieldsContainer: document.getElementById("fieldsContainer"),
  incompleteConfirmBox: document.getElementById("incompleteConfirmBox"),
  allowIncompleteCheckbox: document.getElementById("allowIncompleteCheckbox"),
  recordMetaText: document.getElementById("recordMetaText"),
  resetValuesBtn: document.getElementById("resetValuesBtn"),
  clearFieldsBtn: document.getElementById("clearFieldsBtn"),
  generateBtn: document.getElementById("generateBtn")
};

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

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();

    const dbPill = data.database_connected
      ? '<span class="pill pill-ok">Base de datos conectada</span>'
      : '<span class="pill pill-danger">Error de base de datos</span>';

    const tplPill = data.template_exists
      ? '<span class="pill pill-ok">Plantilla 275 lista</span>'
      : '<span class="pill pill-danger">Falta plantilla 275</span>';

    els.healthBar.innerHTML = `${dbPill}${tplPill}`;

    const alerts = [];
    if (!data.database_connected && data.database_error) {
      alerts.push(`Base de datos: ${data.database_error}`);
    }
    if (!data.template_exists) {
      alerts.push(`No se encontró la plantilla en ${data.template_path}`);
    }
    if (data.unmapped_template_variables?.length) {
      alerts.push(
        `Variables en la plantilla 275 sin mapear en field_mapping.json: ${data.unmapped_template_variables.join(", ")}`
      );
    }

    if (alerts.length > 0) {
      els.systemAlert.textContent = alerts.join(" | ");
      els.systemAlert.classList.remove("hidden");
    } else {
      els.systemAlert.classList.add("hidden");
    }
  } catch {
    els.healthBar.innerHTML = '<span class="pill pill-danger">Backend sin conexión</span>';
  }
}

async function loadValidationRules() {
  try {
    const res = await fetch("/api/config/validation");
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

async function loadFieldSchema() {
  try {
    const res = await fetch("/api/config/fields");
    if (!res.ok) return;
    const fields = await res.json();
    state.schemaFields = fields.map((f) => ({
      key: f.template_var,
      label: f.label,
      group: f.group,
      type: f.type,
      value: "",
      required: f.required,
      check_ambiguous: f.check_ambiguous !== false,
      options: Array.isArray(f.options) ? f.options : [],
      placeholder: f.placeholder || ""
    }));
    enterManualMode();
  } catch {
    showFeedback("danger", "Error de conexión", "No se pudo cargar la configuración de campos.");
  }
}

function enterManualMode() {
  state.activeRecord = null;
  state.validationActive = false;
  state.editedValues = {};
  state.activeTramite = "";
  state.schemaFields.forEach((f) => {
    state.editedValues[f.key] = "";
  });

  els.allowIncompleteCheckbox.checked = false;
  els.previewEyebrow.textContent = "Llenado manual o autocompletado";
  els.previewTitle.textContent = "Datos para generar el Formato 275";
  els.previewSubtitle.textContent =
    "Completa los campos directamente aquí o usa el buscador superior para cargar un alumno.";
  els.recordMetaText.textContent = "Origen: ingreso manual directo";
  els.resetValuesBtn.classList.add("hidden");

  renderFieldsForm(state.schemaFields);
  updateValidationUI();
}

function showFeedback(type, title, message) {
  els.feedbackSection.className = "card empty-state";
  els.feedbackSection.innerHTML = `
    <div class="banner banner-${type}" style="margin-bottom:0">
      <strong>${escapeHtml(title)}</strong><br/>
      <span>${escapeHtml(message)}</span>
    </div>
  `;
  els.feedbackSection.classList.remove("hidden");
}

function clearFeedback() {
  els.feedbackSection.classList.add("hidden");
  els.feedbackSection.innerHTML = "";
}

function resetAll() {
  state.matches = [];
  els.searchInput.value = "";
  clearFeedback();
  els.disambiguationSection.classList.add("hidden");
  enterManualMode();
  els.searchInput.focus();
}

async function handleSearch(event) {
  event.preventDefault();
  const query = els.searchInput.value.trim();
  if (!query) return;

  clearFeedback();
  els.disambiguationSection.classList.add("hidden");
  els.searchBtn.disabled = true;
  els.searchBtn.textContent = "Buscando...";

  try {
    const res = await fetch(`/api/students/search?q=${encodeURIComponent(query)}`);
    const data = await res.json();

    if (!res.ok) {
      showFeedback("danger", "No se pudo realizar la búsqueda", data.detail || "Error en el servidor.");
      return;
    }

    state.matches = data.records || [];

    if (data.status === "not_found") {
      showFeedback(
        "warning",
        `Sin coincidencias para "${query}"`,
        "No se encontró en la base de datos. Puedes intentar con otro término o llenar los campos manualmente abajo para generar el Formato 275."
      );
      return;
    }

    if (data.status === "single") {
      selectRecord(state.matches[0]);
      return;
    }

    renderDisambiguationList(state.matches);
  } catch {
    showFeedback("danger", "Error de red", "No fue posible comunicarse con el servidor.");
  } finally {
    els.searchBtn.disabled = false;
    els.searchBtn.textContent = "Buscar alumno";
  }
}

function renderDisambiguationList(records) {
  els.matchesCount.textContent = String(records.length);
  els.matchesList.innerHTML = records
    .map((rec) => {
      const hasIssues = rec.missing_required_fields.length > 0 || rec.ambiguous_fields.length > 0;
      const badge = hasIssues
        ? '<span class="pill pill-warning">Revisar datos</span>'
        : '<span class="pill pill-ok">Completo</span>';
      return `
        <button type="button" class="match-item" data-record-id="${escapeHtml(rec.record_id)}">
          <div>
            <div class="match-title">${escapeHtml(rec.display_name)}</div>
            <div class="match-sub">${escapeHtml(rec.summary_subtitle)}</div>
          </div>
          ${badge}
        </button>
      `;
    })
    .join("");

  els.matchesList.querySelectorAll(".match-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-record-id");
      const found = state.matches.find((r) => r.record_id === id);
      if (found) {
        els.matchesList.querySelectorAll(".match-item").forEach((el) => el.classList.remove("selected"));
        btn.classList.add("selected");
        selectRecord(found);
      }
    });
  });

  els.disambiguationSection.classList.remove("hidden");
}

function selectRecord(record) {
  state.activeRecord = record;
  state.validationActive = true;
  state.editedValues = {};
  record.fields.forEach((f) => {
    // Si es un campo de lista y coincide ignorando tildes/mayúsculas, usa la opción registrada
    let initialVal = f.value ?? "";
    if (f.type === "select" && initialVal && Array.isArray(f.options)) {
      const matchedOpt = f.options.find((opt) => normText(opt) === normText(initialVal));
      if (matchedOpt) initialVal = matchedOpt;
    }
    state.editedValues[f.key] = initialVal;
  });
  state.activeTramite =
    state.editedValues.nombre_tramite || state.editedValues.caso || "";
  els.allowIncompleteCheckbox.checked = false;

  els.previewEyebrow.textContent = "Registro cargado desde base de datos · Revisión previa";
  els.previewTitle.textContent = record.display_name;
  els.previewSubtitle.textContent = record.summary_subtitle;
  els.recordMetaText.textContent = `ID interno de registro: ${record.record_id}`;
  els.resetValuesBtn.classList.remove("hidden");

  renderFieldsForm(record.fields);
  updateValidationUI();
}

function getCurrentFieldsDefinition() {
  return state.activeRecord ? state.activeRecord.fields : state.schemaFields;
}

function createSelectControl(field) {
  const container = document.createElement("div");
  const select = document.createElement("select");
  select.id = `field_${field.key}`;
  select.name = field.key;

  const emptyOpt = document.createElement("option");
  emptyOpt.value = "";
  emptyOpt.textContent = "-- Seleccionar --";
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
    legacyOpt.textContent = `${currentVal} (actual)`;
    select.appendChild(legacyOpt);
  }

  const customOpt = document.createElement("option");
  customOpt.value = "__CUSTOM__";
  customOpt.textContent = "Otro (escribir manualmente)...";
  select.appendChild(customOpt);

  select.value = currentVal;

  const customWrap = document.createElement("div");
  customWrap.className = "custom-input-wrap hidden";

  const customInput = document.createElement("input");
  customInput.type = "text";
  customInput.placeholder = `Escribir ${field.label}...`;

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
        // Actualiza copias como Sede de Cambio cuando cambia el campo origen.
        applyTramiteProfile(state.activeTramite);
      }
    }
    updateValidationUI();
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
    if (state.validationActive) updateValidationUI();
  });

  container.append(select, customWrap);
  return container;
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
      label.textContent = field.required ? `${field.label} *` : field.label;

      const varTag = document.createElement("span");
      varTag.className = "field-var-tag";
      varTag.textContent = `{{ ${field.key} }}`;

      labelRow.append(label, varTag);

      let controlEl;
      if (field.type === "select") {
        controlEl = createSelectControl(field);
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

        if (field.type !== "textarea" && Array.isArray(field.options) && field.options.length > 0) {
          const listId = `datalist_${field.key}`;
          const datalist = document.createElement("datalist");
          datalist.id = listId;
          field.options.forEach((optVal) => {
            const opt = document.createElement("option");
            opt.value = optVal;
            datalist.appendChild(opt);
          });
          input.setAttribute("list", listId);
          wrap.appendChild(datalist);
        }

        input.addEventListener("input", () => {
          state.editedValues[field.key] = input.value;
          if (state.activeTramite) applyTramiteProfile(state.activeTramite);
          updateValidationUI();
        });

        controlEl = input;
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

function evaluateCurrentFields() {
  const missingRequired = [];
  const ambiguousFields = [];
  const fields = getCurrentFieldsDefinition();

  fields.forEach((field) => {
    const val = (state.editedValues[field.key] ?? "").trim();
    const isMissing = val === "";
    const isNotApplicable = state.notApplicableValues.has(val.toUpperCase());
    const shouldCheckAmbiguous = field.check_ambiguous !== false;
    const isAmbiguous =
      shouldCheckAmbiguous &&
      !isMissing &&
      !isNotApplicable &&
      state.ambiguousValues.has(val.toUpperCase());

    const control = els.fieldsContainer.querySelector(`[data-field-key="${field.key}"]`);
    if (control) {
      const showErrors = state.validationActive;
      control.classList.toggle("is-missing", showErrors && isMissing && field.required);
      control.classList.toggle("is-ambiguous", showErrors && isAmbiguous);
      const note = control.querySelector(".field-status-note");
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

    if (isMissing && field.required) missingRequired.push(field.label);
    if (isAmbiguous) ambiguousFields.push(field.label);
  });

  return { missingRequired, ambiguousFields };
}

function updateValidationUI() {
  const { missingRequired, ambiguousFields } = evaluateCurrentFields();
  const hasIssues = missingRequired.length > 0 || ambiguousFields.length > 0;

  if (!state.validationActive) {
    els.validationSummaryBadge.className = "pill";
    els.validationSummaryBadge.textContent = "Modo manual";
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
    messages.push(`Faltan ${missingRequired.length} campo(s) obligatorio(s): ${missingRequired.join(", ")}.`);
  }
  if (ambiguousFields.length) {
    messages.push(`Valores ambiguos/pendientes en: ${ambiguousFields.join(", ")}.`);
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
  els.validationBanner.textContent = `${messages.join(" ")} Puedes completarlos aquí mismo antes de exportar.`;
  els.validationBanner.classList.remove("hidden");

  els.incompleteConfirmBox.classList.remove("hidden");
  els.generateBtn.disabled = !els.allowIncompleteCheckbox.checked;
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

  els.generateBtn.disabled = true;
  els.generateBtn.textContent = "Generando .docx...";

  try {
    const res = await fetch("/api/documents/275/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        record_id: state.activeRecord ? state.activeRecord.record_id : null,
        fields: state.editedValues,
        allow_incomplete: Boolean(els.allowIncompleteCheckbox.checked)
      })
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      const msg = typeof errData.detail === "string"
        ? errData.detail
        : errData.detail?.message || "No se pudo generar el documento.";
      showFeedback("danger", "Error al generar Formato 275", msg);
      return;
    }

    const blob = await res.blob();
    const filename = res.headers.get("X-Generated-Filename") || "Formato_275.docx";
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  } catch {
    showFeedback("danger", "Error de red", "No se pudo descargar el documento Word.");
  } finally {
    els.generateBtn.textContent = "Generar y descargar Formato 275 (.docx)";
    updateValidationUI();
  }
}

els.searchForm.addEventListener("submit", handleSearch);
els.clearBtn.addEventListener("click", resetAll);
els.allowIncompleteCheckbox.addEventListener("change", updateValidationUI);
els.resetValuesBtn.addEventListener("click", () => {
  if (state.activeRecord) selectRecord(state.activeRecord);
});
els.clearFieldsBtn.addEventListener("click", () => {
  clearFeedback();
  enterManualMode();
});
els.previewForm.addEventListener("submit", handleGenerateDocx);

loadHealth();
loadValidationRules().then(loadFieldSchema);
