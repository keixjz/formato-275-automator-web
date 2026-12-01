/**
 * Google Apps Script para conectar el Formato 275 Web con la hoja:
 * "275.1-R2 Registro de Tramites tipo l-ll-llI" -> pestaña "Tramites - T-I-2026" (gid=886131582).
 *
 * Cómo instalarlo en 1 minuto:
 * 1. Abre el Google Sheet -> menú Extensiones -> Apps Script.
 * 2. Pega todo este código y guarda.
 * 3. (Opcional recomendado) En Configuración del proyecto -> Propiedades de la secuencia de comandos,
 *    agrega SHEETS_WEBHOOK_SECRET con una clave secreta y pon la misma en Render.
 * 4. Haz clic en Implementar -> Nueva implementación -> Tipo: "Aplicación web".
 *    - Ejecutar como: "Yo" (tu cuenta editora de la hoja).
 *    - Quién tiene acceso: "Cualquier usuario".
 * 5. Copia la URL generada (termina en /exec) y pégala en Render en SHEETS_WEBHOOK_URL.
 */

const DEFAULT_SHEET_GID = 886131582;
const DEFAULT_SHEET_NAME = "Tramites - T-I-2026";

function normalizeHeader_(text) {
  return String(text || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

function getTargetSheet_(ss, sheetGid, sheetName) {
  const sheets = ss.getSheets();
  if (sheetGid !== null && sheetGid !== undefined && sheetGid !== "") {
    const gidNum = Number(sheetGid);
    for (let i = 0; i < sheets.length; i++) {
      if (sheets[i].getSheetId() === gidNum) {
        return sheets[i];
      }
    }
  }
  if (sheetName) {
    const byName = ss.getSheetByName(String(sheetName));
    if (byName) return byName;
  }
  return ss.getActiveSheet();
}

function findNextAvailableRow_(sheet, nameColIndex) {
  const maxRows = sheet.getMaxRows();
  if (maxRows < 2) return 2;
  const values = sheet.getRange(1, nameColIndex, maxRows, 1).getValues();
  let lastFilledRow = 1;
  for (let r = values.length - 1; r >= 1; r--) {
    if (String(values[r][0] || "").trim() !== "") {
      lastFilledRow = r + 1; // índice base 1
      break;
    }
  }
  return lastFilledRow + 1;
}

function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(15000);
  try {
    const payload = JSON.parse((e && e.postData && e.postData.contents) || "{}");
    const expectedSecret = PropertiesService.getScriptProperties().getProperty("SHEETS_WEBHOOK_SECRET") || "";
    if (expectedSecret && payload.secret !== expectedSecret) {
      return ContentService.createTextOutput(
        JSON.stringify({ ok: false, error: "Secret inválido" })
      ).setMimeType(ContentService.MimeType.JSON);
    }

    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const sheet = getTargetSheet_(
      ss,
      payload.sheet_gid !== undefined ? payload.sheet_gid : DEFAULT_SHEET_GID,
      payload.sheet_name || DEFAULT_SHEET_NAME
    );

    const lastCol = sheet.getLastColumn();
    const headers = sheet.getRange(1, 1, 1, lastCol).getValues()[0];
    const headerIndexMap = {};
    let nameColIndex = 2; // Columna B por defecto ("Apellidos y Nombres")

    for (let c = 0; c < headers.length; c++) {
      const norm = normalizeHeader_(headers[c]);
      if (!norm) continue;
      headerIndexMap[norm] = c + 1;
      if (norm === "apellidos y nombres") {
        nameColIndex = c + 1;
      }
    }

    const targetRow = findNextAvailableRow_(sheet, nameColIndex);
    if (targetRow > sheet.getMaxRows()) {
      sheet.insertRowsAfter(sheet.getMaxRows(), 10);
    }

    const columnsData = payload.columns || {};
    Object.keys(columnsData).forEach((colHeader) => {
      const colIdx = headerIndexMap[normalizeHeader_(colHeader)];
      if (!colIdx) return;

      const incomingVal = columnsData[colHeader];
      const cleanedVal = incomingVal === null || incomingVal === undefined ? "" : String(incomingVal).trim();

      // Si la fila ya tiene un ID preasignado (ej. IDEA-RT-XXXX) y no se escribió uno nuevo, se conserva.
      if (normalizeHeader_(colHeader) === "id" && !cleanedVal) {
        const existingId = String(sheet.getRange(targetRow, colIdx).getValue() || "").trim();
        if (existingId) return;
      }

      sheet.getRange(targetRow, colIdx).setValue(cleanedVal);
    });

    return ContentService.createTextOutput(
      JSON.stringify({
        ok: true,
        row: targetRow,
        sheet: sheet.getName(),
        gid: sheet.getSheetId()
      })
    ).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(
      JSON.stringify({ ok: false, error: String(err) })
    ).setMimeType(ContentService.MimeType.JSON);
  } finally {
    lock.releaseLock();
  }
}
