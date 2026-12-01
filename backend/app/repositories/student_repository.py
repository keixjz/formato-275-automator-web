"""Repositorios de consulta de alumnos (SQL dinámico y Excel/CSV) con detección de faltantes/ambiguos."""

from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

import openpyxl
import sqlalchemy as sa
from sqlalchemy.orm import Session

from ..config import FieldDefinition, FieldMappingConfig, Settings
from ..database import normalize_text
from ..schemas import FieldValueSchema, StudentRecordSchema


class StudentRepositoryProtocol(Protocol):
    """Contrato común para fuentes SQL y hojas de cálculo."""

    def search(self, query: str, limit: int = 25) -> list[StudentRecordSchema]: ...

    def get_by_id(self, record_id: str) -> StudentRecordSchema | None: ...


class _BaseStudentMapper:
    """Lógica compartida para mapear filas crudas a StudentRecordSchema y validar campos."""

    def __init__(self, mapping: FieldMappingConfig) -> None:
        self.mapping = mapping

    def _map_row(self, row: dict[str, Any], fallback_row_index: int | None = None) -> StudentRecordSchema:
        ambiguous_set = self.mapping.ambiguous_set()
        not_applicable_set = self.mapping.not_applicable_set()
        normalized_lookup = {normalize_text(k): v for k, v in row.items()}

        def _get_col(col_name: str) -> Any:
            if col_name in row:
                return row[col_name]
            return normalized_lookup.get(normalize_text(col_name))

        mapped_fields: list[FieldValueSchema] = []
        missing_required: list[str] = []
        ambiguous_fields: list[str] = []
        warnings: list[str] = []
        values_by_var: dict[str, str] = {}

        for field_def in self.mapping.fields:
            raw_val = _get_col(field_def.db_column)
            formatted_val = self._format_value(raw_val, field_def)

            is_missing = formatted_val.strip() == ""
            # "N/A" y similares significan "no aplica": son un valor válido.
            is_not_applicable = formatted_val.strip().upper() in not_applicable_set
            is_ambiguous = (
                field_def.check_ambiguous
                and (not is_missing)
                and (not is_not_applicable)
                and (formatted_val.strip().upper() in ambiguous_set)
            )

            if is_missing and field_def.default:
                formatted_val = field_def.default
                is_missing = formatted_val.strip() == ""

            if is_missing and field_def.required:
                missing_required.append(field_def.label)
            if is_ambiguous:
                ambiguous_fields.append(field_def.label)

            values_by_var[field_def.template_var] = formatted_val
            mapped_fields.append(
                FieldValueSchema(
                    key=field_def.template_var,
                    label=field_def.label,
                    group=field_def.group,
                    type=field_def.type,
                    value=formatted_val,
                    required=field_def.required,
                    check_ambiguous=field_def.check_ambiguous,
                    options=field_def.options,
                    is_missing=is_missing,
                    is_ambiguous=is_ambiguous,
                    source_column=field_def.db_column,
                    placeholder=field_def.placeholder,
                )
            )

        if missing_required:
            warnings.append(
                f"Faltan {len(missing_required)} campo(s) obligatorio(s): {', '.join(missing_required)}."
            )
        if ambiguous_fields:
            warnings.append(
                f"Hay {len(ambiguous_fields)} campo(s) con valor ambiguo o pendiente: {', '.join(ambiguous_fields)}."
            )

        raw_id = _get_col(self.mapping.source.id_column)
        if raw_id is None or str(raw_id).strip() == "":
            record_id = f"ROW-{fallback_row_index}" if fallback_row_index is not None else "SIN_ID"
        else:
            record_id = str(raw_id).strip()

        display_var = self.mapping.source.display_var or self.mapping.fields[0].template_var
        display_name = values_by_var.get(display_var) or f"Registro #{record_id}"

        subtitle_keys = self.mapping.source.subtitle_vars or [
            f.template_var for f in self.mapping.fields[1:5]
        ]
        subtitle_parts = [values_by_var.get(key, "") for key in subtitle_keys if values_by_var.get(key)]

        return StudentRecordSchema(
            record_id=record_id,
            display_name=display_name,
            summary_subtitle=" · ".join(subtitle_parts) if subtitle_parts else f"ID {record_id}",
            fields=mapped_fields,
            missing_required_fields=missing_required,
            ambiguous_fields=ambiguous_fields,
            warnings=warnings,
        )

    @staticmethod
    def _sort_by_relevance(records: list[StudentRecordSchema], query: str) -> list[StudentRecordSchema]:
        normalized_query = normalize_text(query)
        records.sort(
            key=lambda rec: (
                0 if normalize_text(rec.display_name) == normalized_query else 1,
                0 if normalize_text(rec.display_name).startswith(normalized_query) else 1,
            )
        )
        return records

    @staticmethod
    def _format_value(raw_val: Any, field_def: FieldDefinition) -> str:
        if raw_val is None:
            return ""
        if field_def.type == "date":
            target_fmt = (field_def.format or "%d/%m/%Y").strip()
            if isinstance(raw_val, (datetime, date)):
                dt = raw_val if isinstance(raw_val, datetime) else datetime.combine(raw_val, datetime.min.time())
            else:
                text_val = str(raw_val).strip()
                dt = None
                for iso_fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y", "%d-%m-%Y"):
                    try:
                        dt = datetime.strptime(text_val[:19], iso_fmt)
                        break
                    except ValueError:
                        continue
                if dt is None:
                    return text_val
            if target_fmt.lower() in {"date_long_es", "date_long_es_upper"}:
                from ..services.docx_service import _format_spanish_long_date

                formatted = _format_spanish_long_date(dt.strftime("%Y-%m-%d"))
                return formatted.upper() if target_fmt.lower() == "date_long_es_upper" else formatted
            try:
                return dt.strftime(target_fmt)
            except Exception:
                return dt.strftime("%d/%m/%Y")
        if isinstance(raw_val, float) and raw_val.is_integer():
            return str(int(raw_val))
        return str(raw_val).strip()


class SqlStudentRepository(_BaseStudentMapper):
    """Consulta registros de alumnos en cualquier base SQL mediante SQLAlchemy Core."""

    def __init__(self, db: Session, mapping: FieldMappingConfig) -> None:
        super().__init__(mapping)
        self.db = db
        self.table = self._build_virtual_table()

    def _build_virtual_table(self) -> sa.Table:
        column_names: list[str] = [self.mapping.source.id_column]
        for col in self.mapping.source.search_columns:
            if col not in column_names:
                column_names.append(col)
        for field in self.mapping.fields:
            if field.db_column not in column_names:
                column_names.append(field.db_column)
        for col, _ in self.mapping.source.parsed_order_by():
            if col not in column_names:
                column_names.append(col)

        return sa.table(
            self.mapping.source.table_name,
            *[sa.column(name) for name in column_names],
        )

    def _is_sqlite(self) -> bool:
        return self.db.get_bind().dialect.name == "sqlite"

    def _column_match_expr(self, column: sa.ColumnElement[Any], token: str) -> sa.ColumnElement[bool]:
        if self._is_sqlite():
            return sa.func.NORM_TEXT(column).like(f"%{normalize_text(token)}%")
        return sa.func.lower(sa.cast(column, sa.String)).like(f"%{token.lower()}%")

    def search(self, query: str, limit: int = 25) -> list[StudentRecordSchema]:
        tokens = [tok for tok in query.strip().split() if tok]
        if not tokens:
            return []

        stmt = sa.select(*self.table.c)
        token_predicates = [
            sa.or_(*[self._column_match_expr(self.table.c[col], tok) for col in self.mapping.source.search_columns])
            for tok in tokens
        ]
        stmt = stmt.where(sa.and_(*token_predicates))

        order_clauses = []
        for col_name, direction in self.mapping.source.parsed_order_by():
            col_expr = self.table.c[col_name]
            order_clauses.append(col_expr.desc() if direction == "DESC" else col_expr.asc())
        if order_clauses:
            stmt = stmt.order_by(*order_clauses)

        rows = self.db.execute(stmt.limit(limit)).mappings().all()
        records = [self._map_row(dict(row)) for row in rows]
        return self._sort_by_relevance(records, query)

    def get_by_id(self, record_id: str) -> StudentRecordSchema | None:
        id_col = self.table.c[self.mapping.source.id_column]
        stmt = sa.select(*self.table.c).where(sa.cast(id_col, sa.String) == str(record_id))
        row = self.db.execute(stmt).mappings().first()
        return self._map_row(dict(row)) if row is not None else None


class SpreadsheetStudentRepository(_BaseStudentMapper):
    """Consulta registros directamente desde archivos Excel (.xlsx) o CSV."""

    def __init__(self, file_path: Path, mapping: FieldMappingConfig) -> None:
        super().__init__(mapping)
        self.file_path = file_path

    def _load_rows(self) -> list[tuple[int, dict[str, Any]]]:
        if not self.file_path.exists():
            raise FileNotFoundError(f"No se encontró el archivo de datos: {self.file_path}")

        suffix = self.file_path.suffix.lower()
        if suffix == ".csv":
            with self.file_path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                return [(idx, dict(row)) for idx, row in enumerate(reader, start=2)]

        if suffix == ".xlsx":
            wb = openpyxl.load_workbook(self.file_path, read_only=True, data_only=True)
            try:
                sheet_name = self.mapping.source.excel_sheet
                ws = wb[sheet_name] if sheet_name and sheet_name in wb.sheetnames else wb.active
                rows_iter = ws.iter_rows(values_only=True)
                headers_raw = next(rows_iter, None)
                if not headers_raw:
                    return []
                headers = [str(h).strip() if h is not None else "" for h in headers_raw]
                loaded: list[tuple[int, dict[str, Any]]] = []
                for row_idx, values in enumerate(rows_iter, start=2):
                    if values is None or all(v is None or str(v).strip() == "" for v in values):
                        continue
                    row_dict = {
                        headers[i]: values[i]
                        for i in range(min(len(headers), len(values)))
                        if headers[i]
                    }
                    loaded.append((row_idx, row_dict))
                return loaded
            finally:
                wb.close()

        raise ValueError(f"Formato de archivo no soportado: {self.file_path.suffix}")

    def search(self, query: str, limit: int = 25) -> list[StudentRecordSchema]:
        tokens = [normalize_text(tok) for tok in query.strip().split() if tok]
        if not tokens:
            return []

        matches: list[StudentRecordSchema] = []
        for row_idx, row in self._load_rows():
            norm_lookup = {normalize_text(k): normalize_text(v) for k, v in row.items()}
            search_values = [
                norm_lookup.get(normalize_text(col), "")
                for col in self.mapping.source.search_columns
            ]
            if all(any(tok in val for val in search_values) for tok in tokens):
                matches.append(self._map_row(row, fallback_row_index=row_idx))
                if len(matches) >= limit:
                    break

        return self._sort_by_relevance(matches, query)

    def get_by_id(self, record_id: str) -> StudentRecordSchema | None:
        for row_idx, row in self._load_rows():
            mapped = self._map_row(row, fallback_row_index=row_idx)
            if mapped.record_id == str(record_id):
                return mapped
        return None


def build_student_repository(
    settings: Settings,
    db: Session | None,
    mapping: FieldMappingConfig,
) -> StudentRepositoryProtocol:
    """Fábrica que selecciona el repositorio SQL o de hoja de cálculo según .env."""
    if settings.is_spreadsheet_source():
        return SpreadsheetStudentRepository(
            file_path=settings.resolve_spreadsheet_path(),
            mapping=mapping,
        )
    if db is None:
        raise RuntimeError("Se esperaba una sesión SQLAlchemy activa para la base de datos.")
    return SqlStudentRepository(db=db, mapping=mapping)
