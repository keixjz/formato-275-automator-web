"""Esquemas Pydantic de entrada y salida de la API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FieldInputType = Literal["text", "date", "number", "textarea", "select"]
HistoryBackendType = Literal["github", "local"]


class DocumentTypeSchema(BaseModel):
    """Tipo de documento disponible en el selector de la interfaz."""

    id: str
    label: str
    sync_to_sheets: bool = False


class FieldMetadataSchema(BaseModel):
    """Definición de campo expuesta al frontend para construir el formulario."""

    template_var: str
    db_column: str
    label: str
    group: str
    type: FieldInputType
    required: bool
    check_ambiguous: bool = True
    options: list[str] = Field(default_factory=list)
    placeholder: str = ""
    default: str = ""
    auto_today: bool = False


class FieldValueSchema(BaseModel):
    """Valor extraído de un campo junto con su estado de validación."""

    key: str
    label: str
    group: str
    type: FieldInputType
    value: str
    required: bool
    check_ambiguous: bool = True
    options: list[str] = Field(default_factory=list)
    is_missing: bool
    is_ambiguous: bool
    source_column: str
    placeholder: str = ""


class StudentRecordSchema(BaseModel):
    """Registro normalizado del alumno y su solicitud para el Formato 275."""

    record_id: str
    display_name: str
    summary_subtitle: str
    fields: list[FieldValueSchema]
    missing_required_fields: list[str]
    ambiguous_fields: list[str]
    warnings: list[str]


class SearchResponseSchema(BaseModel):
    """Resultado de búsqueda con manejo explícito de homónimos o no encontrados."""

    query: str
    total_matches: int
    status: Literal["not_found", "single", "multiple"]
    records: list[StudentRecordSchema]


class ValidationRulesSchema(BaseModel):
    """Reglas de validación compartidas con el frontend."""

    ambiguous_values: list[str] = Field(default_factory=list)
    not_applicable_values: list[str] = Field(default_factory=list)
    tramite_profiles: dict[str, "TramiteProfileSchema"] = Field(default_factory=dict)


class TramiteProfileSchema(BaseModel):
    """Campos que no aplican para un trámite y valores que se copian de otros campos."""

    not_applicable: list[str] = Field(default_factory=list)
    copy_from: dict[str, str] = Field(default_factory=dict)
    note: str = ""


class GenerateDocumentRequest(BaseModel):
    """Petición para renderizar y descargar el documento Word 275."""

    record_id: str | None = None
    fields: dict[str, str] = Field(default_factory=dict)
    allow_incomplete: bool = False
    sync_to_sheets: bool = True


class HistoryItemSummarySchema(BaseModel):
    """Resumen de un documento Formato 275 almacenado en el historial."""

    id: str
    filename: str
    created_at: str
    apellidos_nombres: str = ""
    cedula_identidad: str = ""
    nombre_tramite: str = ""
    tipo_tramite: str = ""
    sede_ciudad: str = ""
    numero_ticket: str = ""
    fecha_ticket: str = ""
    caso: str = ""
    estatus: str = ""
    size_bytes: int = 0
    storage_backend: HistoryBackendType = "local"
    doc_type: str = "275"


class HistoryItemDetailSchema(HistoryItemSummarySchema):
    """Detalle completo de un documento del historial, incluyendo los campos usados."""

    fields: dict[str, str] = Field(default_factory=dict)


class HistorySearchResponseSchema(BaseModel):
    """Resultado de búsqueda o listado del historial de documentos generados."""

    query: str
    total_matches: int
    storage_backend: HistoryBackendType
    retention_days: int = 40
    items: list[HistoryItemSummarySchema]


class HealthResponseSchema(BaseModel):
    """Estado de salud del backend, base de datos y plantilla Word."""

    status: Literal["ok", "degraded"]
    database_connected: bool
    database_error: str | None = None
    template_exists: bool
    template_path: str
    template_variables: list[str] = Field(default_factory=list)
    mapped_variables: list[str] = Field(default_factory=list)
    unmapped_template_variables: list[str] = Field(default_factory=list)
    unused_mapping_variables: list[str] = Field(default_factory=list)
    history_backend: HistoryBackendType = "local"
    history_repo: str = ""
    history_retention_days: int = 40
    sheets_sync_enabled: bool = False
    sheets_target_sheet_name: str = ""
    app_version: str = "dev"
