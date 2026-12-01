"""Genera la plantilla Word (.docx) del Formato 275 con la estructura exacta del documento genérico."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = BASE_DIR / "templates" / "formato_275.docx"


def _remove_table_borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = OxmlElement(f"w:{edge}")
        tag.set(qn("w:val"), "none")
        borders.append(tag)
    tbl_pr.append(borders)


def _add_label_value_line(doc: Document, label: str, value_placeholder: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(3)
    run_label = p.add_run(label)
    run_label.bold = True
    p.add_run(value_placeholder)


def create_sample_template(output_path: Path = DEFAULT_TEMPLATE) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    # Encabezado: Sede y Fecha de Emisión
    header_p = doc.add_paragraph("{{ sede_ciudad }}, {{ fecha_emision }}")
    header_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    header_p.paragraph_format.space_after = Pt(10)

    # Trámite y Constancia de Caso
    tramite_p = doc.add_paragraph()
    tramite_p.paragraph_format.space_after = Pt(2)
    tramite_run = tramite_p.add_run("{{ tipo_tramite }} – {{ nombre_tramite }}.")
    tramite_run.bold = True
    tramite_run.font.size = Pt(12)

    caso_p = doc.add_paragraph()
    caso_p.paragraph_format.space_after = Pt(12)
    caso_run = caso_p.add_run("Constancia de {{ caso }}")
    caso_run.bold = True

    # Datos del Alumno
    sec_alumno = doc.add_paragraph()
    sec_alumno.paragraph_format.space_after = Pt(4)
    sec_alumno.add_run("Datos del Alumno:").bold = True

    _add_label_value_line(doc, "Nombre: ", "{{ apellidos_nombres }}.")
    _add_label_value_line(doc, "CI: ", "{{ cedula_identidad }}")
    _add_label_value_line(doc, "Contacto: ", "{{ numero_telefonico }}")
    _add_label_value_line(doc, "Grupo actual: ", "{{ grupo_actual }}")

    # Detalles de la solicitud
    sec_detalles = doc.add_paragraph()
    sec_detalles.paragraph_format.space_before = Pt(8)
    sec_detalles.paragraph_format.space_after = Pt(4)
    sec_detalles.add_run("Detalles de la solicitud:").bold = True

    _add_label_value_line(doc, "Numero de Ticket: ", "{{ numero_ticket }}")
    _add_label_value_line(doc, "Fecha de Ticket: ", "{{ fecha_ticket }}")
    _add_label_value_line(doc, "Numero de Pedido: ", "{{ pedido }}")
    _add_label_value_line(doc, "ID: ", "{{ id_registro }}")

    # Tabla académica / de cambio
    table = doc.add_table(rows=2, cols=5)
    table.style = "Table Grid"
    headers = ["Materia", "Instructor", "Fecha Tentativa", "Grupo", "Sede"]
    vars_row = [
        "{{ materia }}",
        "{{ instructor }}",
        "{{ fecha_tentativa }}",
        "{{ grupo_destino }}",
        "{{ sede_cambio }}",
    ]
    for idx, text in enumerate(headers):
        cell_p = table.rows[0].cells[idx].paragraphs[0]
        cell_p.add_run(text).bold = True
    for idx, placeholder in enumerate(vars_row):
        table.rows[1].cells[idx].text = placeholder

    # Observaciones
    obs_p = doc.add_paragraph()
    obs_p.paragraph_format.space_before = Pt(10)
    obs_p.paragraph_format.space_after = Pt(24)
    obs_p.add_run("Observaciones: ").bold = True
    obs_p.add_run("{{ observaciones }}.")

    # Bloque de firmas (sin bordes)
    sig_table = doc.add_table(rows=3, cols=2)
    _remove_table_borders(sig_table)
    left_lines = ["________________________", "{{ planificador_responsable }}", "Planificador"]
    right_lines = ["________________________", "{{ responsable }}", "{{ dto_responsable }}"]

    for row_idx in range(3):
        p_left = sig_table.rows[row_idx].cells[0].paragraphs[0]
        p_left.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_left.add_run(left_lines[row_idx])

        p_right = sig_table.rows[row_idx].cells[1].paragraphs[0]
        p_right.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_right.add_run(right_lines[row_idx])

    doc.save(str(output_path))
    return output_path


if __name__ == "__main__":
    created = create_sample_template()
    print(f"Plantilla Formato 275 creada en: {created}")
