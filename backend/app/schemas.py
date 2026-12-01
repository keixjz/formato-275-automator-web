"""Esquemas Pydantic de entrada y salida de la API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FieldInputType = Literal["text", "date", "number", "textarea", "select"]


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
