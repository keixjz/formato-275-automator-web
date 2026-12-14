"""Configuración centralizada de la aplicación y mapeo de campos del Formato 275."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
TEMPLATE_VAR_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
UNSAFE_COLUMN_RE = re.compile(r"[;\"'`\\\r\n\x00]|--")


def _validate_template_var(value: str) -> str:
    if not TEMPLATE_VAR_RE.match(value):
        raise ValueError(f"Nombre de variable de plantilla inválido: {value!r}")
    return value


def _validate_column_name(value: str) -> str:
    cleaned = value.strip()
    if not cleaned or UNSAFE_COLUMN_RE.search(cleaned):
        raise ValueError(f"Nombre de columna o tabla inválido: {value!r}")
    return cleaned


DEFAULT_DOC_TYPE = "275"


@dataclass(frozen=True)
class DocumentTypeConfig:
    """Configuración de una familia de documentos (plantilla, mapeo y reglas de salida)."""

    id: str
    label: str
    template_path: Path
    mapping_path: Path
    output_filename_pattern: str
    sync_to_sheets: bool = False

    def public_payload(self) -> dict[str, str | bool]:
        return {
            "id": self.id,
            "label": self.label,
            "sync_to_sheets": self.sync_to_sheets,
        }


class Settings(BaseSettings):
    """Variables de entorno para la aplicación."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'demo_alumnos.db').as_posix()}"
    template_path: Path = BASE_DIR / "templates" / "formato_275.docx"
    mapping_path: Path = BASE_DIR / "config" / "field_mapping.json"
    output_filename_pattern: str = "Formato_275_{apellidos_nombres}_{numero_ticket}.docx"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    max_search_results: int = 25
    app_version: str = ""  # si vacío, se usa RENDER_GIT_COMMIT o "dev"

    # Historial de documentos generados (GitHub privado en producción, local como respaldo)
    github_token: str = ""
    github_history_repo: str = "keixjz/formato-275-automator"
    github_history_branch: str = "history"
    github_history_dir: str = "generated_history"
    local_history_dir: Path = BASE_DIR / "data" / "history"
    history_retention_days: int = 40

    # Sincronización automática hacia Google Sheets (Service Account API v4 o Webhook Apps Script)
    sheets_spreadsheet_id: str = "1pU55248LRa9igDzhTQxnaJycN6tBLZ-ElErWWLliR1U"
    google_service_account_json: str = ""
    google_service_account_file: str = ""
    sheets_webhook_url: str = ""
    sheets_webhook_secret: str = ""
    sheets_target_gid: str = "886131582"
    sheets_target_sheet_name: str = "Tramites - T-I-2026"
    sheets_sync_disabled: bool = False

    def history_backend(self) -> Literal["github", "local"]:
        """Retorna 'github' si hay token configurado, o 'local' en caso contrario."""
        return "github" if self.github_token.strip() else "local"

    def resolve_path(self, path: Path) -> Path:
        """Resuelve rutas relativas respecto a la raíz del proyecto."""
        return path if path.is_absolute() else (BASE_DIR / path).resolve()

    def is_spreadsheet_source(self) -> bool:
        """Indica si database_url apunta a un archivo Excel (.xlsx) o CSV."""
        lower = self.database_url.lower()
        return lower.startswith(("excel://", "csv://")) or lower.endswith((".xlsx", ".csv"))

    def resolve_spreadsheet_path(self) -> Path:
        """Extrae y resuelve la ruta local de un origen excel:/// o csv:///."""
        raw = self.database_url
        for prefix in ("excel:///", "csv:///"):
            if raw.lower().startswith(prefix):
                raw = raw[len(prefix):]
                break
        return self.resolve_path(Path(raw))

    def effective_app_version(self) -> str:
        """Versión para cache-busting/detección de updates. Prioriza APP_VERSION, luego RENDER_GIT_COMMIT."""
        import os
        explicit = self.app_version.strip()
        if explicit:
            return explicit
        return os.getenv("RENDER_GIT_COMMIT", "").strip() or "dev"


def available_document_types() -> list[dict[str, str | bool]]:
    """Catálogo de formatos disponibles en el selector de la interfaz."""
    return [
        {"id": "275", "label": "Formato 275", "sync_to_sheets": True},
        {
            "id": "5000_tdc",
            "label": "Formato 5000 - Tripulante de Cabina (TDC)",
            "sync_to_sheets": False,
        },
        {
            "id": "5000_ppa",
            "label": "Formato 5000 - Piloto Privado (PPA)",
            "sync_to_sheets": False,
        },
        {
            "id": "5000_tma",
            "label": "Formato 5000 - Técnico de Mantenimiento Aeronáutico (TMA)",
            "sync_to_sheets": False,
        },
        {
            "id": "5000_ing",
            "label": "Formato 5000 - Inglés (ING)",
            "sync_to_sheets": False,
        },
    ]


def resolve_document_type(doc_type: str | None, settings: Settings) -> DocumentTypeConfig:
    """Resuelve plantilla/mapeo por tipo de documento. El 275 conserva su configuración original."""
    resolved = (doc_type or DEFAULT_DOC_TYPE).strip()
    if resolved == "275":
        return DocumentTypeConfig(
            id="275",
            label="Formato 275",
            template_path=settings.resolve_path(settings.template_path),
            mapping_path=settings.resolve_path(settings.mapping_path),
            output_filename_pattern=settings.output_filename_pattern,
            sync_to_sheets=True,
        )
    if resolved == "5000_tdc":
        return DocumentTypeConfig(
            id="5000_tdc",
            label="Formato 5000 - Tripulante de Cabina (TDC)",
            template_path=settings.resolve_path(Path("templates/formato_5000_tdc.docx")),
            mapping_path=settings.resolve_path(Path("config/field_mapping_5000_tdc.json")),
            output_filename_pattern="Formato_5000_TDC_{nombre_estudiante}_{numero_ticket}.docx",
            sync_to_sheets=False,
        )
    if resolved == "5000_ppa":
        return DocumentTypeConfig(
            id="5000_ppa",
            label="Formato 5000 - Piloto Privado (PPA)",
            template_path=settings.resolve_path(Path("templates/formato_5000_ppa.docx")),
            mapping_path=settings.resolve_path(Path("config/field_mapping_5000_ppa.json")),
            output_filename_pattern="Formato_5000_PPA_{nombre_estudiante}_{numero_ticket}.docx",
            sync_to_sheets=False,
        )
    if resolved == "5000_tma":
        return DocumentTypeConfig(
            id="5000_tma",
            label="Formato 5000 - Técnico de Mantenimiento Aeronáutico (TMA)",
            template_path=settings.resolve_path(Path("templates/formato_5000_tma.docx")),
            mapping_path=settings.resolve_path(Path("config/field_mapping_5000_tma.json")),
            output_filename_pattern="Formato_5000_TMA_{nombre_estudiante}_{numero_ticket}.docx",
            sync_to_sheets=False,
        )
    if resolved == "5000_ing":
        return DocumentTypeConfig(
            id="5000_ing",
            label="Formato 5000 - Inglés (ING)",
            template_path=settings.resolve_path(Path("templates/formato_5000_ing.docx")),
            mapping_path=settings.resolve_path(Path("config/field_mapping_5000_ing.json")),
            output_filename_pattern="Formato_5000_ING_{nombre_estudiante}_{numero_ticket}.docx",
            sync_to_sheets=False,
        )
    supported = ", ".join(item["id"] for item in available_document_types())
    raise ValueError(f"Tipo de documento no soportado: {resolved!r}. Válidos: {supported}")


class SourceConfig(BaseModel):
    """Configuración de la tabla/hoja y columnas de búsqueda en el origen de datos."""

    table_name: str
    id_column: str
    excel_sheet: str | None = None
    display_var: str | None = None
    subtitle_vars: list[str] = Field(default_factory=list)
    search_columns: list[str] = Field(min_length=1)
    order_by: str = ""

    @field_validator("table_name", "id_column")
    @classmethod
    def check_identifier(cls, value: str) -> str:
        return _validate_column_name(value)

    @field_validator("search_columns")
    @classmethod
    def check_search_columns(cls, columns: list[str]) -> list[str]:
        return [_validate_column_name(col) for col in columns]

    @field_validator("display_var")
    @classmethod
    def check_display_var(cls, value: str | None) -> str | None:
        return _validate_template_var(value) if value is not None else None

    @field_validator("subtitle_vars")
    @classmethod
    def check_subtitle_vars(cls, items: list[str]) -> list[str]:
        return [_validate_template_var(item) for item in items]

    def parsed_order_by(self) -> list[tuple[str, Literal["ASC", "DESC"]]]:
        """Convierte order_by ('Fecha del ticket DESC, Apellidos y Nombres ASC') en tuplas."""
        if not self.order_by.strip():
            return []
        clauses: list[tuple[str, Literal["ASC", "DESC"]]] = []
        for raw_part in self.order_by.split(","):
            part = raw_part.strip()
            if not part:
                continue
            pieces = part.rsplit(None, 1)
            if len(pieces) == 2 and pieces[1].upper() in ("ASC", "DESC"):
                col = _validate_column_name(pieces[0])
                direction = pieces[1].upper()
            else:
                col = _validate_column_name(part)
                direction = "ASC"
            clauses.append((col, direction))  # type: ignore[arg-type]
        return clauses


class TramiteProfile(BaseModel):
    """Valores por defecto que se aplican cuando el trámite no usa ciertos campos."""

    not_applicable: list[str] = Field(default_factory=list)
    copy_from: dict[str, str] = Field(default_factory=dict)
    note: str = ""


class ValidationConfig(BaseModel):
    """Reglas para detectar valores ambiguos o incompletos."""

    ambiguous_values: list[str] = Field(default_factory=list)
    # Valores que significan "no aplica": son válidos y nunca bloquean la generación.
    not_applicable_values: list[str] = Field(default_factory=list)


class FieldDefinition(BaseModel):
    """Mapeo individual entre una columna origen y una variable de Word 275."""

    template_var: str
    db_column: str
    label: str
    group: str = "Datos generales"
    type: Literal["text", "date", "number", "textarea", "select"] = "text"
    format: str | None = None
    required: bool = False
    check_ambiguous: bool = True
    options: list[str] = Field(default_factory=list)
    default: str = ""
    placeholder: str = ""
    aliases: list[str] = Field(default_factory=list)
    # auto_today: la fecha de emisión se calcula en el backend al generar.
    auto_today: bool = False
    # hidden: se usa en la plantilla/historial pero no se muestra en el formulario.
    hidden: bool = False

    @field_validator("template_var")
    @classmethod
    def check_template_var(cls, value: str) -> str:
        return _validate_template_var(value)

    @field_validator("db_column")
    @classmethod
    def check_db_column(cls, value: str) -> str:
        return _validate_column_name(value)


class FieldMappingConfig(BaseModel):
    """Estructura raíz del archivo config/field_mapping.json."""

    source: SourceConfig
    validation: ValidationConfig = Field(default_factory=ValidationConfig)
    fields: list[FieldDefinition] = Field(min_length=1)
    tramite_profiles: dict[str, TramiteProfile] = Field(default_factory=dict)

    def required_vars(self) -> list[str]:
        return [f.template_var for f in self.fields if f.required]

    def ambiguous_set(self) -> set[str]:
        return {item.strip().upper() for item in self.validation.ambiguous_values if item.strip()}

    def not_applicable_set(self) -> set[str]:
        """Valores tipo 'N/A' que representan 'no aplica' y son válidos."""
        return {
            item.strip().upper()
            for item in self.validation.not_applicable_values
            if item.strip()
        }

    def fields_by_var(self) -> dict[str, list[str]]:
        return {f.template_var: f.aliases for f in self.fields}


@lru_cache
def get_settings() -> Settings:
    return Settings()


def load_field_mapping(path: Path | None = None) -> FieldMappingConfig:
    """Carga y valida el mapeo centralizado desde disco."""
    settings = get_settings()
    target = path or settings.resolve_path(settings.mapping_path)
    if not target.exists():
        raise FileNotFoundError(f"No se encontró el archivo de mapeo: {target}")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return FieldMappingConfig.model_validate(raw)
