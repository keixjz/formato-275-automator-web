"""Pruebas unitarias y de integración para el Formato 275 (SQLite, Excel y plantilla genérica)."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app.config import Settings, get_settings
from backend.app.database import build_engine, get_db
from backend.app.main import app
from scripts.create_sample_template import create_sample_template
from scripts.init_demo_db import init_demo_database, init_demo_excel


@pytest.fixture()
def test_client(tmp_path: Path):
    db_path = init_demo_database(tmp_path / "test_alumnos.db")
    tpl_path = create_sample_template(tmp_path / "formato_275.docx")

    engine = build_engine(f"sqlite:///{db_path.as_posix()}")
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    def override_get_settings():
        return Settings(
            database_url=f"sqlite:///{db_path.as_posix()}",
            template_path=tpl_path,
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = override_get_settings

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()


@pytest.fixture()
def excel_test_client(tmp_path: Path):
    xlsx_path = init_demo_excel(tmp_path / "test_alumnos.xlsx")
    tpl_path = create_sample_template(tmp_path / "formato_275.docx")

    def override_get_db():
        yield None

    def override_get_settings():
        return Settings(
            database_url=f"excel:///{xlsx_path.as_posix()}",
            template_path=tpl_path,
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = override_get_settings

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()


def _extract_docx_text(doc: Document) -> str:
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def test_health_and_template_variables_mapped(test_client: TestClient) -> None:
    res = test_client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["database_connected"] is True
    assert body["template_exists"] is True
    assert body["unmapped_template_variables"] == []
    assert len(body["mapped_variables"]) == 24


def test_validation_rules_endpoint_separates_ambiguous_from_not_applicable(
    test_client: TestClient,
) -> None:
    res = test_client.get("/api/config/validation")
    assert res.status_code == 200
    body = res.json()
    assert "N/A" not in body["ambiguous_values"]
    assert "PENDIENTE" in body["ambiguous_values"]
    assert "N/A" in body["not_applicable_values"]
    retiro = body["tramite_profiles"]["Retiro Temporal"]
    assert "materia" in retiro["not_applicable"]
    assert retiro["copy_from"]["sede_cambio"] == "sede_ciudad"
    assert "cambio" in retiro["note"].lower() or "retiro" in retiro["note"].lower()


def test_search_single_partial_without_accents(test_client: TestClient) -> None:
    res = test_client.get("/api/students/search", params={"q": "Ana Sofia"})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "single"
    assert body["total_matches"] == 1
    assert body["records"][0]["display_name"] == "Ramírez López Ana Sofía"


def test_search_multiple_homonyms(test_client: TestClient) -> None:
    res = test_client.get("/api/students/search", params={"q": "Maria Fernanda Lopez"})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "multiple"
    assert body["total_matches"] == 2


def test_search_not_found(test_client: TestClient) -> None:
    res = test_client.get("/api/students/search", params={"q": "Alumno Inexistente XYZ"})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "not_found"
    assert body["records"] == []


def test_incomplete_record_blocks_unless_fixed_and_renders_generic_275(test_client: TestClient) -> None:
    search = test_client.get("/api/students/search", params={"q": "Carlos Eduardo"}).json()
    record = search["records"][0]
    assert "Numero de Ticket" in record["missing_required_fields"]
    assert "Grupo Actual" in record["ambiguous_fields"]
    # "POR DEFINIR" sí es ambiguo.
    assert "Instructor" in record["ambiguous_fields"]
    # "N/A" significa "no aplica": es un valor válido y no debe marcarse como ambiguo.
    sede_cambio = next(f for f in record["fields"] if f["key"] == "sede_cambio")
    assert sede_cambio["value"].strip().upper() == "N/A"
    assert sede_cambio["is_ambiguous"] is False
    assert "Sede de Cambio" not in record["ambiguous_fields"]

    blocked = test_client.post(
        "/api/documents/275/generate",
        json={"record_id": record["record_id"], "fields": {}, "allow_incomplete": False},
    )
    assert blocked.status_code == 422

    fixed_fields = {f["key"]: f["value"] for f in record["fields"]}
    fixed_fields["numero_ticket"] = "TKT-2026-00999"
    fixed_fields["grupo_actual"] = "G-201"
    fixed_fields["instructor"] = "Prof. Luisa Navarro"

    ok = test_client.post(
        "/api/documents/275/generate",
        json={"record_id": record["record_id"], "fields": fixed_fields, "allow_incomplete": False},
    )
    assert ok.status_code == 200

    full_text = _extract_docx_text(Document(io.BytesIO(ok.content)))
    assert "Caracas, Noviembre 30, 2026" in full_text
    assert "Tramite Tipo III – Reingreso." in full_text
    assert "Constancia de Reingreso" in full_text
    assert "Nombre: Mendoza Ruiz Carlos Eduardo." in full_text
    assert "CI: V-27889012" in full_text
    assert "Numero de Ticket: TKT-2026-00999" in full_text
    assert "Prof. Luisa Navarro" in full_text
    assert "Carlos Torres" in full_text
    assert "Emilio Torrealba" in full_text
    assert "Coordinación" in full_text


def test_excel_source_handles_trailing_spaces_and_generates_docx(excel_test_client: TestClient) -> None:
    health = excel_test_client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["database_connected"] is True

    search = excel_test_client.get("/api/students/search", params={"q": "Ana Sofia"}).json()
    assert search["status"] == "single"
    record = search["records"][0]
    field_map = {f["key"]: f["value"] for f in record["fields"]}
    assert field_map["numero_telefonico"] == "412-5550192"
    assert field_map["grupo_actual"] == "TDC-92-LMV-C-CCS"
    assert field_map["instructor"] == "Prof. Ricardo Morales"

    res = excel_test_client.post(
        "/api/documents/275/generate",
        json={"record_id": record["record_id"], "fields": field_map, "allow_incomplete": True},
    )
    assert res.status_code == 200


def test_manual_entry_and_dropdown_options_metadata(test_client: TestClient) -> None:
    fields_res = test_client.get("/api/config/fields")
    assert fields_res.status_code == 200
    fields_data = fields_res.json()
    assert len(fields_data) == 24
    by_var = {f["template_var"]: f for f in fields_data}
    assert by_var["sede_ciudad"]["type"] == "select"
    assert set(by_var["sede_ciudad"]["options"]) == {
        "Barquisimeto",
        "Maracaibo",
        "Caracas",
        "San Cristóbal",
        "Cumaná",
        "Margarita",
        "Valencia",
    }
    assert by_var["dto_responsable"]["options"] == ["Coordinación", "Administración", "Estudiante"]
    assert by_var["tipo_tramite"]["options"] == ["Tramite Tipo I", "Tramite Tipo II", "Tramite Tipo III"]

    manual_payload = {
        "apellidos_nombres": "Pérez Gómez Luis Alberto",
        "cedula_identidad": "V-25123456",
        "numero_telefonico": "0412-0001122",
        "nombre_tramite": "Reparación",
        "grupo_actual": "G-101",
        "grupo_destino": "G-101-R",
        "sede_ciudad": "Caracas",
        "materia": "Física I",
        "instructor": "Prof. Marcos Díaz",
        "fecha_emision": "2026-11-30",
        "planificador_responsable": "Laura Méndez",
        "dto_responsable": "Control de Estudios",
        "responsable": "Carlos Rivas",
        "fecha_tentativa": "2026-12-05",
        "caso": "CAS-MANUAL-01",
        "pedido": "PED-9001",
        "id_registro": "9999",
        "numero_ticket": "TKT-MANUAL-01",
        "fecha_ticket": "2026-11-30",
        "sede_cambio": "",
        "observaciones": "Ingreso manual directo desde la interfaz",
        "tipo_tramite": "Académico",
        "notificacion_observaciones": "",
        "estatus": "Aprobado",
    }

    res = test_client.post(
        "/api/documents/275/generate",
        json={"record_id": None, "fields": manual_payload, "allow_incomplete": False},
    )
    assert res.status_code == 200
    doc_text = _extract_docx_text(Document(io.BytesIO(res.content)))
    assert "Nombre: Pérez Gómez Luis Alberto." in doc_text
    assert "Numero de Ticket: TKT-MANUAL-01" in doc_text


def test_official_template_renders_mergefields_dates_and_no_applica() -> None:
    """La plantilla oficial conserva logo/encabezado y acepta N/A según el trámite."""
    from backend.app.config import load_field_mapping
    from backend.app.services.docx_service import DocxGeneratorService

    template_path = Path(__file__).resolve().parents[1] / "templates" / "formato_275.docx"
    assert template_path.exists()
    service = DocxGeneratorService(template_path, load_field_mapping())

    values = {
        "apellidos_nombres": "Evelin Valentina Valera Torres",
        "cedula_identidad": "32.494.405",
        "numero_telefonico": "(412) 567-0811",
        "nombre_tramite": "Retiro Temporal",
        "grupo_actual": "TDC-92-LMV-B-BRM",
        "grupo_destino": "N/A",
        "sede_ciudad": "BARQUISIMETO",
        "materia": "N/A",
        "instructor": "N/A",
        "fecha_emision": "2026-11-27",
        "planificador_responsable": "Keiler Rojas",
        "dto_responsable": "Administración",
        "responsable": "Emilio Torrealba",
        "fecha_tentativa": "N/A",
        "caso": "Retiro Temporal",
        "pedido": "N/A",
        "id_registro": "IDEA-RT-7619",
        "numero_ticket": "7483",
        "fecha_ticket": "2026-10-23",
        "sede_cambio": "Barquisimeto",
        "observaciones": (
            "Se hace constar que la alumna solicitó un Retiro Temporal mediante un ticket "
            "de soporte por motivos personales."
        ),
        "tipo_tramite": "Tramite Tipo I",
        "notificacion_observaciones": "",
        "estatus": "",
    }

    missing, ambiguous = service.validate_payload(values)
    assert missing == []
    assert ambiguous == []

    output = service.render_docx(values)
    with zipfile.ZipFile(output) as zf:
        names = zf.namelist()
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        header_xml = zf.read("word/header1.xml").decode("utf-8")

    assert "word/header1.xml" in names
    assert "word/media/image1.png" in names
    assert "275.0-R3- Informe para de Trámites" in header_xml
    assert "MERGEFIELD" not in doc_xml
    assert "«" not in doc_xml and "»" not in doc_xml

    full_text = _extract_docx_text(Document(output))
    all_xml_text = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", doc_xml))
    assert "BARQUISIMETO, Noviembre 27, 2026" in full_text
    assert "Tramite Tipo I– Retiro Temporal." in full_text
    assert "Nombre: Evelin Valentina Valera Torres." in full_text
    assert "CI: 32.494.405" in full_text
    assert "Fecha de Ticket: Octubre 23, 2026" in full_text
    assert "Numero de Pedido: N/A" in full_text
    assert "Materia: N/A" in all_xml_text
    assert "Sede: Barquisimeto" in all_xml_text
    assert "Keiler Rojas" in full_text
