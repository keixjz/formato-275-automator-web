"""Sincronización automática de registros hacia Google Sheets (Service Account API v4 o Webhook)."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.parse import quote

import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account

from ..config import FieldMappingConfig, Settings
from .docx_service import _format_spanish_long_date

SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"


@dataclass
class SheetsSyncResult:
    """Resultado de registrar una fila en Google Sheets."""

    synced: bool
    row: int | None = None
    sheet: str | None = None
    error: str | None = None


class SheetsSyncProtocol(Protocol):
    """Contrato común para sincronizar trámites hacia Google Sheets."""

    @property
    def enabled(self) -> bool: ...

    def append_record(self, values: dict[str, str]) -> SheetsSyncResult: ...


def _normalize_header(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", str(text or ""))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped).strip().lower()


def _col_index_to_a1(col_idx: int) -> str:
    """Convierte índice base 1 (1 -> A, 2 -> B, 27 -> AA) a letra A1."""
    letters: list[str] = []
    n = col_idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _quote_sheet_title(title: str) -> str:
    escaped = title.replace("'", "''")
    return f"'{escaped}'"


def build_columns_payload(mapping: FieldMappingConfig, values: dict[str, str]) -> dict[str, str]:
    """Convierte {template_var: valor} a {encabezado_google_sheet: valor_formateado}."""
    not_applicable = mapping.not_applicable_set()
    columns: dict[str, str] = {}

    for field in mapping.fields:
        raw = (values.get(field.template_var) or "").strip() or field.default
        if not raw:
            columns[field.db_column] = ""
            continue
        if raw.upper() in not_applicable:
            columns[field.db_column] = raw
            continue
        if field.type == "date":
            columns[field.db_column] = _format_spanish_long_date(raw)
        else:
            columns[field.db_column] = raw

    return columns


class GoogleSheetsServiceAccountService:
    """Escribe directamente en Google Sheets API v4 usando credenciales de Service Account."""

    def __init__(
        self,
        service_account_info: dict[str, Any],
        spreadsheet_id: str,
        mapping: FieldMappingConfig,
        sheet_gid: str = "886131582",
        sheet_name: str = "Tramites - T-I-2026",
        transport: httpx.BaseTransport | None = None,
        token_provider: Callable[[], str] | None = None,
    ) -> None:
        self.service_account_info = service_account_info
        self.spreadsheet_id = spreadsheet_id.strip()
        self.mapping = mapping
        self.sheet_gid = sheet_gid.strip()
        self.sheet_name = sheet_name.strip()
        self.transport = transport
        self._token_provider = token_provider
        self._credentials = (
            None
            if token_provider is not None or not service_account_info
            else service_account.Credentials.from_service_account_info(
                service_account_info,
                scopes=[SHEETS_SCOPE],
            )
        )

    @property
    def enabled(self) -> bool:
        return bool(self.spreadsheet_id and (self._credentials is not None or self._token_provider is not None))

    def _get_access_token(self) -> str:
        if self._token_provider is not None:
            return self._token_provider()
        assert self._credentials is not None
        if not self._credentials.valid or not self._credentials.token:
            self._credentials.refresh(GoogleAuthRequest())
        return str(self._credentials.token)

    def _client(self) -> httpx.Client:
        token = self._get_access_token()
        return httpx.Client(
            base_url="https://sheets.googleapis.com/v4",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
            timeout=20.0,
            transport=self.transport,
        )

    def _resolve_target_sheet(self, client: httpx.Client) -> tuple[int, str, int]:
        resp = client.get(
            f"/spreadsheets/{self.spreadsheet_id}",
            params={"fields": "sheets(properties(sheetId,title,gridProperties))"},
        )
        resp.raise_for_status()
        sheets = resp.json().get("sheets", [])
        if not sheets:
            raise RuntimeError("El Google Sheet no contiene pestañas.")

        gid_int = int(self.sheet_gid) if self.sheet_gid.isdigit() else None
        chosen = None
        if gid_int is not None:
            chosen = next(
                (s["properties"] for s in sheets if s.get("properties", {}).get("sheetId") == gid_int),
                None,
            )
        if chosen is None and self.sheet_name:
            chosen = next(
                (
                    s["properties"]
                    for s in sheets
                    if _normalize_header(s.get("properties", {}).get("title", ""))
                    == _normalize_header(self.sheet_name)
                ),
                None,
            )
        if chosen is None:
            chosen = sheets[0]["properties"]

        sheet_id = int(chosen["sheetId"])
        title = str(chosen["title"])
        row_count = int(chosen.get("gridProperties", {}).get("rowCount", 1000))
        return sheet_id, title, row_count

    def _find_next_available_row(
        self,
        client: httpx.Client,
        sheet_title: str,
        name_col_letter: str,
    ) -> int:
        rng = quote(f"{_quote_sheet_title(sheet_title)}!{name_col_letter}:{name_col_letter}", safe="!':")
        resp = client.get(f"/spreadsheets/{self.spreadsheet_id}/values/{rng}")
        resp.raise_for_status()
        col_values = resp.json().get("values", [])
        last_filled_row = 1
        for idx, row in enumerate(col_values, start=1):
            if idx == 1:
                continue
            val = str(row[0]).strip() if row else ""
            if val:
                last_filled_row = idx
        return last_filled_row + 1

    def _read_single_cell(self, client: httpx.Client, sheet_title: str, cell_a1: str) -> str:
        rng = quote(f"{_quote_sheet_title(sheet_title)}!{cell_a1}", safe="!':")
        resp = client.get(f"/spreadsheets/{self.spreadsheet_id}/values/{rng}")
        resp.raise_for_status()
        rows = resp.json().get("values", [])
        if rows and rows[0]:
            return str(rows[0][0]).strip()
        return ""

    def append_record(self, values: dict[str, str]) -> SheetsSyncResult:
        """Encuentra la primera fila disponible y actualiza sus columnas vía API v4."""
        if not self.enabled:
            return SheetsSyncResult(synced=False, error="Service Account de Google Sheets no configurado.")

        columns_payload = build_columns_payload(self.mapping, values)
        with self._client() as client:
            sheet_id, sheet_title, row_count = self._resolve_target_sheet(client)

            header_rng = quote(f"{_quote_sheet_title(sheet_title)}!A1:AZ1", safe="!':")
            hdr_resp = client.get(f"/spreadsheets/{self.spreadsheet_id}/values/{header_rng}")
            hdr_resp.raise_for_status()
            hdr_rows = hdr_resp.json().get("values", [])
            if not hdr_rows or not hdr_rows[0]:
                raise RuntimeError(f"La pestaña '{sheet_title}' no tiene encabezados en la fila 1.")

            header_map: dict[str, str] = {}
            name_col_letter = "B"
            for idx, raw_hdr in enumerate(hdr_rows[0], start=1):
                norm = _normalize_header(str(raw_hdr))
                if not norm:
                    continue
                letter = _col_index_to_a1(idx)
                header_map[norm] = letter
                if norm == "apellidos y nombres":
                    name_col_letter = letter

            target_row = self._find_next_available_row(client, sheet_title, name_col_letter)
            if target_row > row_count:
                expand_resp = client.post(
                    f"/spreadsheets/{self.spreadsheet_id}:batchUpdate",
                    json={
                        "requests": [
                            {
                                "appendDimension": {
                                    "sheetId": sheet_id,
                                    "dimension": "ROWS",
                                    "length": 25,
                                }
                            }
                        ]
                    },
                )
                expand_resp.raise_for_status()

            batch_data: list[dict[str, Any]] = []
            for col_header, cell_value in columns_payload.items():
                norm_col = _normalize_header(col_header)
                col_letter = header_map.get(norm_col)
                if not col_letter:
                    continue

                if norm_col == "id" and not cell_value:
                    existing_id = self._read_single_cell(
                        client, sheet_title, f"{col_letter}{target_row}"
                    )
                    if existing_id:
                        continue

                batch_data.append(
                    {
                        "range": f"{_quote_sheet_title(sheet_title)}!{col_letter}{target_row}",
                        "values": [[cell_value]],
                    }
                )

            if not batch_data:
                raise RuntimeError("No coincidió ninguna columna con los encabezados de Google Sheets.")

            update_resp = client.post(
                f"/spreadsheets/{self.spreadsheet_id}/values:batchUpdate",
                json={
                    "valueInputOption": "USER_ENTERED",
                    "data": batch_data,
                },
            )
            update_resp.raise_for_status()

        return SheetsSyncResult(synced=True, row=target_row, sheet=sheet_title)


class GoogleSheetsSyncService:
    """Envía cada Formato 275 generado a un Web App de Google Apps Script (respaldo)."""

    def __init__(
        self,
        webhook_url: str,
        mapping: FieldMappingConfig,
        webhook_secret: str = "",
        sheet_gid: str = "886131582",
        sheet_name: str = "Tramites - T-I-2026",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.webhook_url = webhook_url.strip()
        self.mapping = mapping
        self.webhook_secret = webhook_secret.strip()
        self.sheet_gid = sheet_gid.strip()
        self.sheet_name = sheet_name.strip()
        self.transport = transport

    @property
    def enabled(self) -> bool:
        return bool(self.webhook_url)

    def build_columns_payload(self, values: dict[str, str]) -> dict[str, str]:
        return build_columns_payload(self.mapping, values)

    def append_record(self, values: dict[str, str]) -> SheetsSyncResult:
        """Envía el registro al Web App de Google Apps Script siguiendo redirecciones 302."""
        if not self.enabled:
            return SheetsSyncResult(synced=False, error="Webhook de Google Sheets no configurado.")

        body = {
            "secret": self.webhook_secret,
            "sheet_gid": self.sheet_gid,
            "sheet_name": self.sheet_name,
            "columns": self.build_columns_payload(values),
        }

        with httpx.Client(follow_redirects=True, timeout=20.0, transport=self.transport) as client:
            resp = client.post(self.webhook_url, json=body)
            resp.raise_for_status()
            data = resp.json()

        if not data.get("ok"):
            raise RuntimeError(data.get("error") or "Error desconocido en Google Apps Script")

        row_val = data.get("row")
        return SheetsSyncResult(
            synced=True,
            row=int(row_val) if row_val is not None else None,
            sheet=str(data.get("sheet") or self.sheet_name),
        )


def _load_service_account_info(settings: Settings) -> dict[str, Any] | None:
    raw_json = settings.google_service_account_json.strip()
    if raw_json:
        return json.loads(raw_json)
    file_setting = settings.google_service_account_file.strip()
    if file_setting:
        resolved = settings.resolve_path(Path(file_setting))
        if resolved.exists():
            return json.loads(resolved.read_text(encoding="utf-8"))
    return None


class DisabledSheetsSyncService:
    """No-op para tests/desarrollo: evita escribir datos de prueba en la hoja real."""

    def __init__(self, reason: str = "disabled") -> None:
        self.reason = reason

    @property
    def enabled(self) -> bool:
        return False

    def append_record(self, values: dict[str, str]) -> SheetsSyncResult:
        return SheetsSyncResult(synced=False, error=self.reason)


def build_sheets_sync_service(
    settings: Settings,
    mapping: FieldMappingConfig,
) -> SheetsSyncProtocol:
    """Prioriza Service Account API v4 y usa Webhook Apps Script como respaldo."""
    import os

    if settings.sheets_sync_disabled:
        return DisabledSheetsSyncService("Sincronización con Sheets deshabilitada por configuración.")

    # Guardia: no escribir en Sheets durante pytest, salvo override explícito.
    if os.getenv("PYTEST_CURRENT_TEST") and os.getenv("ALLOW_SHEETS_SYNC_IN_TESTS") != "1":
        return DisabledSheetsSyncService("Sincronización con Sheets deshabilitada durante tests.")

    sa_info = _load_service_account_info(settings)
    if sa_info:
        return GoogleSheetsServiceAccountService(
            service_account_info=sa_info,
            spreadsheet_id=settings.sheets_spreadsheet_id,
            mapping=mapping,
            sheet_gid=settings.sheets_target_gid,
            sheet_name=settings.sheets_target_sheet_name,
        )
    return GoogleSheetsSyncService(
        webhook_url=settings.sheets_webhook_url,
        mapping=mapping,
        webhook_secret=settings.sheets_webhook_secret,
        sheet_gid=settings.sheets_target_gid,
        sheet_name=settings.sheets_target_sheet_name,
    )
