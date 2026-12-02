"""Punto de entrada FastAPI para la automatización del Formato 275."""

from __future__ import annotations

import io
import logging
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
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
    HistoryItemDetailSchema,
    HistorySearchResponseSchema,
    SearchResponseSchema,
    StudentRecordSchema,
    TramiteProfileSchema,
    ValidationRulesSchema,
)
from .services.docx_service import DocxGeneratorService
from .services.history_service import HistoryStoreProtocol, build_history_store
from .services.sheets_sync_service import SheetsSyncProtocol, build_sheets_sync_service

logger = logging.getLogger(__name__)
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(
    title="Automatización Documental — Formato 275",
    version="1.1.0",
    description="Generación de Word (.docx) Formato 275 e historial persistente en GitHub.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "X-Generated-Filename",
        "Content-Disposition",
        "X-History-Saved",
        "X-History-Id",
        "X-History-Backend",
        "X-History-Error",
        "X-Sheets-Synced",
        "X-Sheets-Row",
        "X-Sheets-Error",
    ],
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


def get_history_store(settings: Settings = Depends(get_settings)) -> HistoryStoreProtocol:
    return build_history_store(settings)


def get_sheets_sync_service(
    settings: Settings = Depends(get_settings),
    mapping: FieldMappingConfig = Depends(get_mapping),
) -> SheetsSyncProtocol:
    return build_sheets_sync_service(settings=settings, mapping=mapping)


def _docx_download_headers(filename: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    encoded_filename = quote(filename)
    headers = {
        "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{encoded_filename}",
        "X-Generated-Filename": filename,
    }
    if extra:
        headers.update(extra)
    return headers


@app.get("/api/health", response_model=HealthResponseSchema)
def health_check(
    settings: Settings = Depends(get_settings),
    db: Session | None = Depends(get_db),
    docx_service: DocxGeneratorService = Depends(get_docx_service),
    sheets_sync: SheetsSyncProtocol = Depends(get_sheets_sync_service),
) -> HealthResponseSchema:
    """Verifica conexión a datos, plantilla 275, variables, historial y Google Sheets."""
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
        history_backend=settings.history_backend(),
        history_repo=settings.github_history_repo if settings.history_backend() == "github" else "local",
        history_retention_days=settings.history_retention_days,
        sheets_sync_enabled=sheets_sync.enabled,
        sheets_target_sheet_name=settings.sheets_target_sheet_name,
        app_version=settings.effective_app_version(),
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


@app.get("/api/history", response_model=HistorySearchResponseSchema)
def list_or_search_history(
    q: str = Query(default="", description="Texto para filtrar el historial de documentos"),
    limit: int = Query(default=50, ge=1, le=200),
    settings: Settings = Depends(get_settings),
    history_store: HistoryStoreProtocol = Depends(get_history_store),
) -> HistorySearchResponseSchema:
    """Lista o busca documentos Formato 275 generados previamente (purgando vencidos >40 días)."""
    try:
        items = history_store.search(query=q, limit=limit)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Error al consultar el historial ({history_store.backend_name}): {exc}",
        ) from exc

    return HistorySearchResponseSchema(
        query=q,
        total_matches=len(items),
        storage_backend=history_store.backend_name,
        retention_days=settings.history_retention_days,
        items=items,
    )


@app.post("/api/history/cleanup")
def cleanup_expired_history(
    settings: Settings = Depends(get_settings),
    history_store: HistoryStoreProtocol = Depends(get_history_store),
) -> dict[str, int | str]:
    """Elimina manualmente documentos con más de history_retention_days días."""
    try:
        purged = history_store.purge_expired()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Error al depurar el historial: {exc}",
        ) from exc
    return {
        "purged_count": purged,
        "retention_days": settings.history_retention_days,
        "storage_backend": history_store.backend_name,
    }


@app.get("/api/history/{doc_id}", response_model=HistoryItemDetailSchema)
def get_history_item(
    doc_id: str,
    history_store: HistoryStoreProtocol = Depends(get_history_store),
) -> HistoryItemDetailSchema:
    """Obtiene los campos completos de un documento del historial para reutilizarlo."""
    try:
        entry = history_store.get_entry(doc_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Error al consultar el historial: {exc}",
        ) from exc

    if entry is None:
        raise HTTPException(status_code=404, detail="Documento no encontrado en el historial.")
    return entry


@app.get("/api/history/{doc_id}/download")
def download_history_document(
    doc_id: str,
    history_store: HistoryStoreProtocol = Depends(get_history_store),
) -> StreamingResponse:
    """Descarga nuevamente un archivo .docx ya generado desde el historial."""
    try:
        result = history_store.get_document_bytes(doc_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Error al descargar el documento del historial: {exc}",
        ) from exc

    if result is None:
        raise HTTPException(status_code=404, detail="Archivo no encontrado en el historial.")

    filename, raw_bytes = result
    return StreamingResponse(
        io.BytesIO(raw_bytes),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=_docx_download_headers(filename),
    )


@app.delete("/api/history/{doc_id}")
def delete_history_document(
    doc_id: str,
    history_store: HistoryStoreProtocol = Depends(get_history_store),
) -> dict[str, Any]:
    """Elimina un documento del historial y su archivo asociado."""
    try:
        deleted = history_store.delete_document(doc_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Error al eliminar el documento del historial: {exc}",
        ) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Documento no encontrado en el historial.")
    return {"id": doc_id, "deleted": True}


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
    history_store: HistoryStoreProtocol = Depends(get_history_store),
    sheets_sync: SheetsSyncProtocol = Depends(get_sheets_sync_service),
) -> StreamingResponse:
    """Valida los campos, genera el .docx del Formato 275 y lo guarda en el historial."""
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

    docx_bytes = docx_stream.getvalue()
    filename = docx_service.build_output_filename(settings.output_filename_pattern, merged_values)

    history_headers: dict[str, str] = {"X-History-Backend": history_store.backend_name}
    try:
        saved = history_store.save_document(
            filename=filename,
            content=docx_bytes,
            fields=merged_values,
        )
        history_headers["X-History-Saved"] = "true"
        history_headers["X-History-Id"] = saved.id
    except Exception as exc:  # noqa: BLE001
        logger.warning("No se pudo guardar el documento en el historial: %s", exc)
        history_headers["X-History-Saved"] = "false"
        history_headers["X-History-Error"] = quote(str(exc)[:200])

    if payload.sync_to_sheets and sheets_sync.enabled:
        try:
            sync_res = sheets_sync.append_record(merged_values)
            history_headers["X-Sheets-Synced"] = "true" if sync_res.synced else "false"
            if sync_res.row is not None:
                history_headers["X-Sheets-Row"] = str(sync_res.row)
        except Exception as exc:  # noqa: BLE001
            logger.warning("No se pudo registrar la fila en Google Sheets: %s", exc)
            history_headers["X-Sheets-Synced"] = "false"
            history_headers["X-Sheets-Error"] = quote(str(exc)[:200])

    return StreamingResponse(
        io.BytesIO(docx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=_docx_download_headers(filename, extra=history_headers),
    )


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index(settings: Settings = Depends(get_settings)) -> HTMLResponse:
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend no encontrado.")
    html = index_path.read_text(encoding="utf-8")
    # Inyectar version de app para cache-busting automático y detección de updates en vivo.
    version = settings.effective_app_version()
    html = html.replace("__APP_VERSION__", version)
    return HTMLResponse(content=html, headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"})
