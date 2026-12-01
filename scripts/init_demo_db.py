"""Inicializa SQLite y Excel de demostración con las 24 columnas exactas del Formato 275."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import openpyxl

BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = BASE_DIR / "data" / "demo_alumnos.db"
XLSX_PATH = BASE_DIR / "data" / "demo_alumnos.xlsx"

COLUMNS = [
    "Apellidos y Nombres",
    "Cedula de indentidad",
    "Numero Telefonico",
    "Nombre de Tramite",
    "Grupo Actual",
    "Grupo de (reparacion repitencia cambio reingreso)",
    "Sede (Cuidad)",
    "Materia",
    "Instructor",
    "Fecha De Emision",
    "Planificador Responsable",
    "Dto responsable",
    "Responsable",
    "Fecha Tentativa (evauacion o inicio )",
    "Caso",
    "Pedido",
    "ID",
    "Numero de Ticket",
    "Fecha del ticket",
    "Sede de Cambio",
    "Observaciones",
    "Tipo de Tramite",
    "Notificacion (observaciones)",
    "Estatus",
]

SAMPLE_ROWS = [
    (
        "Ramírez López Ana Sofía",
        "V-28456123",
        "412-5550192",
        "Cambio de grupo",
        "TDC-92-LMV-C-CCS",
        "TDC-92-LMV-D-CCS",
        "Caracas",
        "Derecho aeronáutico",
        "Prof. Ricardo Morales",
        "2026-11-30",
        "Daiberson Segura",
        "Coordinación",
        "Emilio Torrealba",
        "2026-12-07",
        "Cambio de grupo",
        "#791548",
        "IDEA-RT-6210",
        "#4146",
        "2026-11-28",
        "N/A",
        "Se hace constar que la alumna solicita cambio de grupo por horario laboral.",
        "Tramite Tipo II",
        "Notificar vía correo institucional al confirmar cupo.",
        "Completado",
    ),
    (
        "López Hernández María Fernanda",
        "V-29112450",
        "414-5558321",
        "Reparacion",
        "TDC-88-LMV-A-MAR",
        "TDC-88-LMV-A-MAR",
        "Maracaibo",
        "Higiene y Medicina",
        "Prof. Elena Suárez",
        "2026-11-29",
        "Estefany Rivero",
        "Administración",
        "Marianna Avila",
        "2026-12-10",
        "Reparacion",
        "#771053",
        "IDEA-RT-6211",
        "#2628",
        "2026-11-24",
        "N/A",
        "Cumple con asistencia mínima reglamentaria.",
        "Tramite Tipo II",
        "Enviar fecha exacta de evaluación.",
        "En proceso",
    ),
    (
        "López Castillo María Fernanda",
        "V-30445981",
        "424-5551940",
        "Cambio de Sede",
        "TDC-93-LMV-D-BQM",
        "TDC-93-LMV-D-VAL",
        "Barquisimeto",
        "Adoctrinamiento",
        "Prof. Javier Peña",
        "2026-11-30",
        "Olmar Zerpa",
        "Coordinación",
        "Camila Gimenez",
        "2026-12-05",
        "Cambio de Sede",
        "#772110",
        "IDEA-RT-6212",
        "#4415",
        "2026-11-29",
        "Valencia",
        "Traslado solicitado por cambio de residencia.",
        "Tramite Tipo III",
        "Validar disponibilidad en sede Valencia.",
        "Completado",
    ),
    (
        "Mendoza Ruiz Carlos Eduardo",
        "V-27889012",
        "",
        "Reingreso",
        "PENDIENTE",
        "",
        "Caracas",
        "Ingles",
        "POR DEFINIR",
        "2026-11-30",
        "Carlos Torres",
        "Coordinación",
        "Emilio Torrealba",
        "",
        "Reingreso",
        "",
        "IDEA-RT-6213",
        "",
        "2026-11-30",
        "N/A",
        "Falta asignar número de ticket y confirmar grupo actual.",
        "Tramite Tipo III",
        "Solicitar al alumno comprobante de solvencia.",
        "En proceso",
    ),
]


def init_demo_database(db_path: Path = DB_PATH) -> Path:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    quoted_cols = ", ".join(f'"{col}" TEXT' for col in COLUMNS)
    placeholders = ", ".join("?" for _ in COLUMNS)
    insert_cols = ", ".join(f'"{col}"' for col in COLUMNS)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(f"CREATE TABLE solicitudes_alumnos ({quoted_cols})")
        conn.executemany(
            f"INSERT INTO solicitudes_alumnos ({insert_cols}) VALUES ({placeholders})",
            SAMPLE_ROWS,
        )
        conn.commit()
    finally:
        conn.close()

    return db_path


def init_demo_excel(xlsx_path: Path = XLSX_PATH) -> Path:
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Solicitudes"

    # Conserva espacios finales similares al archivo original del usuario para probar tolerancia
    excel_headers = [
        "Numero Telefonico " if col == "Numero Telefonico"
        else "Grupo Actual " if col == "Grupo Actual"
        else "Instructor  " if col == "Instructor"
        else col
        for col in COLUMNS
    ]
    ws.append(excel_headers)
    for row in SAMPLE_ROWS:
        ws.append(list(row))

    wb.save(xlsx_path)
    return xlsx_path


if __name__ == "__main__":
    db_created = init_demo_database()
    xlsx_created = init_demo_excel()
    print(f"Base de datos SQLite demo creada en: {db_created}")
    print(f"Archivo Excel demo creado en: {xlsx_created}")
