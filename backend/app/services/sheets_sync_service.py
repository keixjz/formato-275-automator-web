"""Sincronización automática de registros hacia Google Sheets vía Webhook Apps Script."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from ..config import FieldMappingConfig, Settings
from .docx_service import _format_spanish_long_date


@dataclass
class SheetsSyncResult:
    """Resultado de registrar una fila en Google Sheets."""

    synced: bool
    row: int | None = None
    sheet: str | None = None
    error: str | None = None


class GoogleSheetsSyncService:
    """Envía cada Formato 275 generado a la primera fila libre del Google Sheet."""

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
        """Convierte {template_var: valor} a {encabezado_google_sheet: valor_formateado}."""
        not_applicable = self.mapping.not_applicable_set()
        columns: dict[str, str] = {}

        for field in self.mapping.fields:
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


def build_sheets_sync_service(
    settings: Settings,
    mapping: FieldMappingConfig,
) -> GoogleSheetsSyncService:
    """Construye el servicio de sincronización a Google Sheets desde Settings."""
    return GoogleSheetsSyncService(
        webhook_url=settings.sheets_webhook_url,
        mapping=mapping,
        webhook_secret=settings.sheets_webhook_secret,
        sheet_gid=settings.sheets_target_gid,
        sheet_name=settings.sheets_target_sheet_name,
    )
