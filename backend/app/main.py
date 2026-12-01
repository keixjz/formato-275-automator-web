"""Punto de entrada FastAPI para la automatización del Formato 275."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .config import BASE_DIR, FieldMappingConfig, Settings, get_settings, load_field_mapping
from .database import check_data_source_health, get_db
from .repositories.student_repository import StudentRepositoryProtocol, build_student_repository
from .schemas import (
    FieldMetadataSchema,
    GenerateDocumentRequest,
    HealthResponseSchema,
    SearchResponseSchema,
    StudentRecordSchema,
    TramiteProfileSchema,
    ValidationRulesSchema,
)
from .services.docx_service import DocxGeneratorService

FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(
    title="Automatización Documental — Formato 275",
    version="1.0.0",
    description="Búsqueda de alumnos, validación operativa y generación de Word (.docx) Formato 275.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Generated-Filename", "Content-Disposition"],
)


def get_mapping(settings: Settings = Depends(get_settings)) -> FieldMappingConfig:
    try:
        return load_field_mapping(settings.resolve_path(settings.mapping_path))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Error en field_mapping.json: {exc}") from exc


def get_repository(
    settings: Settings = Depends(get_settings),
    db: Session | None = Depends(get_db),
    mapping: FieldMappingConfig = Depends(get_mapping),
) -> StudentRepositoryProtocol:
    return build_student_repository(settings=settings, db=db, mapping=mapping)


def get_docx_service(
    settings: Settings = Depends(get_settings),
    mapping: FieldMappingConfig = Depends(get_mapping),
) -> DocxGeneratorService:
    return DocxGeneratorService(
        template_path=settings.resolve_path(settings.template_path),
        mapping=mapping,
    )


@app.get("/api/health", response_model=HealthResponseSchema)
def health_check(
    settings: Settings = Depends(get_settings),
    db: Session | None = Depends(get_db),
    docx_service: DocxGeneratorService = Depends(get_docx_service),
) -> HealthResponseSchema:
    """Verifica conexión a base de datos/archivo, plantilla 275 y coherencia de variables."""
    db_ok, db_err = check_data_source_health(settings, db)
    inspection = docx_service.inspect_template()
    is_ok = db_ok and inspection.template_exists
    return HealthResponseSchema(
        status="ok" if is_ok else "degraded",
        database_connected=db_ok,
        database_error=db_err,
        template_exists=inspection.template_exists,
        template_path=str(inspection.template_path),
        template_variables=inspection.template_variables,
        mapped_variables=inspection.mapped_variables,
        unmapped_template_variables=inspection.unmapped_template_variables,
        unused_mapping_variables=inspection.unused_mapping_variables,
    )


@app.get("/api/config/validation", response_model=ValidationRulesSchema)
def get_validation_rules(
    mapping: FieldMappingConfig = Depends(get_mapping),
) -> ValidationRulesSchema:
    """Expone las reglas de validación para que el frontend no las duplique."""
    return ValidationRulesSchema(
        ambiguous_values=mapping.validation.ambiguous_values,
        not_applicable_values=mapping.validation.not_applicable_values,
        tramite_profiles={
            name: TramiteProfileSchema(
                not_applicable=profile.not_applicable,
                copy_from=profile.copy_from,
                note=profile.note,
            )
            for name, profile in mapping.tramite_profiles.items()
        },
    )


@app.get("/api/config/fields", response_model=list[FieldMetadataSchema])
def list_mapped_fields(
    mapping: FieldMappingConfig = Depends(get_mapping),
) -> list[FieldMetadataSchema]:
    """Devuelve la metadata de campos configurada para construir formularios dinámicos."""
    return [
        FieldMetadataSchema(
            template_var=f.template_var,
            db_column=f.db_column,
            label=f.label,
            group=f.group,
            type=f.type,
            required=f.required,
            check_ambiguous=f.check_ambiguous,
            options=f.options,
            placeholder=f.placeholder,
        )
        for f in mapping.fields
    ]


@app.get("/api/students/search", response_model=SearchResponseSchema)
def search_students(
    q: str = Query(..., min_length=1, description="Nombre parcial, completo, cédula, ID o ticket"),
    limit: int | None = Query(default=None, ge=1, le=100),
    settings: Settings = Depends(get_settings),
    repo: StudentRepositoryProtocol = Depends(get_repository),
) -> SearchResponseSchema:
    """Busca alumnos en el origen de datos manejando coincidencias parciales y homónimos."""
    effective_limit = limit or settings.max_search_results
    try:
        records = repo.search(q, limit=effective_limit)
    except (SQLAlchemyError, FileNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Error al consultar la fuente de datos: {exc}",
        ) from exc

    if not records:
        status = "not_found"
    elif len(records) == 1:
        status = "single"
    else:
        status = "multiple"

    return SearchResponseSchema(
        query=q,
        total_matches=len(records),
        status=status,
        records=records,
    )


@app.get("/api/students/{record_id}", response_model=StudentRecordSchema)
def get_student(
    record_id: str,
    repo: StudentRepositoryProtocol = Depends(get_repository),
) -> StudentRecordSchema:
    """Obtiene el detalle completo de un registro para revisión previa."""
    try:
        record = repo.get_by_id(record_id)
    except (SQLAlchemyError, FileNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Error al consultar la fuente de datos: {exc}",
        ) from exc

    if record is None:
        raise HTTPException(status_code=404, detail="Alumno o solicitud no encontrada.")
    return record


@app.post("/api/documents/275/generate")
def generate_document_275(
    payload: GenerateDocumentRequest,
    settings: Settings = Depends(get_settings),
    repo: StudentRepositoryProtocol = Depends(get_repository),
    docx_service: DocxGeneratorService = Depends(get_docx_service),
) -> StreamingResponse:
    """Valida los campos y genera el archivo .docx del Formato 275 listo para descarga."""
    merged_values: dict[str, str] = {}

    if payload.record_id is not None:
        try:
            record = repo.get_by_id(payload.record_id)
        except (SQLAlchemyError, FileNotFoundError, ValueError) as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Error al consultar la fuente de datos: {exc}",
            ) from exc
        if record is None:
            raise HTTPException(status_code=404, detail="Registro de alumno no encontrado.")
        merged_values = {f.key: f.value for f in record.fields}

    for key, value in payload.fields.items():
        merged_values[key] = "" if value is None else str(value).strip()

    missing_required, ambiguous_fields = docx_service.validate_payload(merged_values)
    if (missing_required or ambiguous_fields) and not payload.allow_incomplete:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "El registro tiene campos obligatorios faltantes o valores ambiguos.",
                "missing_required_fields": missing_required,
                "ambiguous_fields": ambiguous_fields,
            },
        )

    try:
        docx_stream = docx_service.render_docx(merged_values)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=500,
            detail=f"Error al renderizar la plantilla Word 275: {exc}",
        ) from exc

    filename = docx_service.build_output_filename(settings.output_filename_pattern, merged_values)
    encoded_filename = quote(filename)
    headers = {
        "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{encoded_filename}",
        "X-Generated-Filename": filename,
    }
    return StreamingResponse(
        docx_stream,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=headers,
    )


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend no encontrado.")
    return FileResponse(str(index_path))
