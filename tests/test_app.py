"""Pruebas unitarias y de integración para el Formato 275 (SQLite, Excel y plantilla genérica)."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app.config import Settings, get_settings
from backend.app.database import build_engine, get_db
from backend.app.main import app
from backend.app.services.docx_service import _format_spanish_long_date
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
            local_history_dir=tmp_path / "history",
            github_token="",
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
            local_history_dir=tmp_path / "history",
            github_token="",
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


def test_history_saves_searches_and_redownloads_generated_docx(test_client: TestClient) -> None:
    payload = {
        "apellidos_nombres": "Pérez Gómez Luis Alberto",
        "cedula_identidad": "V-25123456",
        "numero_telefonico": "0412-0001122",
        "nombre_tramite": "Reparacion",
        "grupo_actual": "G-101",
        "grupo_destino": "G-101-R",
        "sede_ciudad": "Caracas",
        "materia": "Física I",
        "instructor": "Prof. Marcos Díaz",
        "fecha_emision": "2026-11-30",
        "planificador_responsable": "Daiberson Segura",
        "dto_responsable": "Coordinación",
        "responsable": "Emilio Torrealba",
        "fecha_tentativa": "2026-12-05",
        "caso": "Reparacion",
        "pedido": "PED-9001",
        "id_registro": "IDEA-9999",
        "numero_ticket": "TKT-HIST-01",
        "fecha_ticket": "2026-11-30",
        "sede_cambio": "N/A",
        "observaciones": "Prueba de respaldo en historial",
        "tipo_tramite": "Tramite Tipo II",
        "notificacion_observaciones": "",
        "estatus": "Completado",
    }

    gen = test_client.post(
        "/api/documents/275/generate",
        json={"record_id": None, "fields": payload, "allow_incomplete": False},
    )
    assert gen.status_code == 200
    assert gen.headers["X-History-Saved"] == "true"
    assert gen.headers["X-History-Backend"] == "local"
    doc_id = gen.headers["X-History-Id"]

    listed = test_client.get("/api/history").json()
    assert listed["total_matches"] == 1
    assert listed["items"][0]["id"] == doc_id
    assert listed["items"][0]["apellidos_nombres"] == "Pérez Gómez Luis Alberto"

    # Búsqueda tolerante sin acentos y por ticket
    searched = test_client.get("/api/history", params={"q": "Perez TKT-HIST-01"}).json()
    assert searched["total_matches"] == 1
    assert searched["items"][0]["id"] == doc_id

    not_found = test_client.get("/api/history", params={"q": "Inexistente999"}).json()
    assert not_found["total_matches"] == 0

    detail = test_client.get(f"/api/history/{doc_id}")
    assert detail.status_code == 200
    assert detail.json()["fields"]["numero_ticket"] == "TKT-HIST-01"

    redownload = test_client.get(f"/api/history/{doc_id}/download")
    assert redownload.status_code == 200
    assert redownload.content == gen.content


def test_github_history_store_saves_searches_and_downloads() -> None:
    import base64
    import json
    import httpx
    from backend.app.services.history_service import GitHubHistoryStore

    repo_files: dict[str, tuple[str, bytes]] = {}
    conflict_once = {"done": False}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/contents/", 1)[1]
        if request.method == "GET":
            if path not in repo_files:
                return httpx.Response(404, json={"message": "Not Found"})
            sha, raw = repo_files[path]
            if request.headers.get("Accept") == "application/vnd.github.raw+json":
                return httpx.Response(200, content=raw)
            return httpx.Response(
                200,
                json={"sha": sha, "content": base64.b64encode(raw).decode("ascii")},
            )
        if request.method == "PUT":
            body = json.loads(request.content.decode("utf-8"))
            if path.endswith("index.json") and not conflict_once["done"] and path in repo_files:
                conflict_once["done"] = True
                return httpx.Response(409, json={"message": "SHA conflict"})
            raw = base64.b64decode(body["content"])
            new_sha = f"sha-{len(repo_files) + 1}"
            repo_files[path] = (new_sha, raw)
            return httpx.Response(201, json={"content": {"sha": new_sha}})
        return httpx.Response(405)

    store = GitHubHistoryStore(
        token="test-token",
        repo="keixjz/formato-275-automator",
        branch="main",
        base_dir="generated_history",
        transport=httpx.MockTransport(handler),
    )

    item1 = store.save_document(
        filename="Formato_275_Ana.docx",
        content=b"DOCX-BYTES-1",
        fields={"apellidos_nombres": "Ana Gómez", "numero_ticket": "101", "sede_ciudad": "Caracas"},
    )
    item2 = store.save_document(
        filename="Formato_275_Luis.docx",
        content=b"DOCX-BYTES-2",
        fields={"apellidos_nombres": "Luis Pérez", "numero_ticket": "102", "sede_ciudad": "Valencia"},
    )

    assert len(store.search("")) == 2
    found = store.search("Ana 101")
    assert len(found) == 1
    assert found[0].id == item1.id

    dl = store.get_document_bytes(item2.id)
    assert dl == ("Formato_275_Luis.docx", b"DOCX-BYTES-2")


def test_google_sheets_sync_formats_columns_follows_redirects_and_integrates_generate(
    test_client: TestClient,
) -> None:
    import json
    import httpx
    from backend.app.config import load_field_mapping
    from backend.app.main import get_sheets_sync_service
    from backend.app.services.sheets_sync_service import GoogleSheetsSyncService

    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/macros/s/demo/exec" and request.method == "POST":
            captured.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                302,
                headers={"Location": "https://script.googleusercontent.com/macros/echo?lib=1"},
            )
        if request.url.host == "script.googleusercontent.com":
            return httpx.Response(
                200,
                json={"ok": True, "row": 2603, "sheet": "Tramites - T-I-2026"},
            )
        return httpx.Response(404)

    sync_service = GoogleSheetsSyncService(
        webhook_url="https://script.google.com/macros/s/demo/exec",
        mapping=load_field_mapping(),
        webhook_secret="mi-secreto",
        sheet_gid="886131582",
        sheet_name="Tramites - T-I-2026",
        transport=httpx.MockTransport(handler),
    )

    app.dependency_overrides[get_sheets_sync_service] = lambda: sync_service
    try:
        health = test_client.get("/api/health").json()
        assert health["sheets_sync_enabled"] is True
        assert health["sheets_target_sheet_name"] == "Tramites - T-I-2026"

        payload = {
            "apellidos_nombres": "Castillo Betinez Bárbara Isabel",
            "cedula_identidad": "33064225",
            "numero_telefonico": "4122694027",
            "nombre_tramite": "Reparacion",
            "grupo_actual": "TDC-94-S-ABCD-BRM",
            "grupo_destino": "TDC-94-S-ABCD-BRM",
            "sede_ciudad": "Barquisimeto",
            "materia": "Derecho aeronáutico",
            "instructor": "Carlos Torres",
            "fecha_emision": "2026-12-01",
            "planificador_responsable": "Kelvin Paredes",
            "dto_responsable": "Coordinación",
            "responsable": "Camila Gimenez",
            "fecha_tentativa": "2026-12-14",
            "caso": "Reparacion",
            "pedido": "831729",
            "id_registro": "IDEA-RT-8255",
            "numero_ticket": "7812",
            "fecha_ticket": "2026-11-28",
            "sede_cambio": "N/A",
            "observaciones": "Prueba automática hacia Google Sheets",
            "tipo_tramite": "Tramite Tipo II",
            "notificacion_observaciones": "",
            "estatus": "Completado",
        }
        res = test_client.post(
            "/api/documents/275/generate",
            json={"record_id": None, "fields": payload, "allow_incomplete": False, "sync_to_sheets": True},
        )
        assert res.status_code == 200
        assert res.headers["X-Sheets-Synced"] == "true"
        assert res.headers["X-Sheets-Row"] == "2603"
        assert len(captured) == 1
        sent = captured[0]
        assert sent["secret"] == "mi-secreto"
        assert sent["sheet_gid"] == "886131582"
        assert sent["columns"]["Apellidos y Nombres"] == "Castillo Betinez Bárbara Isabel"
        assert sent["columns"]["Fecha De Emision"] == "Diciembre 1, 2026"
        assert sent["columns"]["Fecha del ticket"] == "Noviembre 28, 2026"
        assert sent["columns"]["Sede de Cambio"] == "N/A"
    finally:
        app.dependency_overrides.pop(get_sheets_sync_service, None)


def test_google_sheets_service_account_finds_next_row_and_preserves_prefilled_id() -> None:
    import json
    import httpx
    from backend.app.config import load_field_mapping
    from backend.app.services.sheets_sync_service import GoogleSheetsServiceAccountService

    batch_updates: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/v4/spreadsheets/SPREADSHEET123":
            return httpx.Response(
                200,
                json={
                    "sheets": [
                        {"properties": {"sheetId": 1290658677, "title": "Tramites", "gridProperties": {"rowCount": 900}}},
                        {"properties": {"sheetId": 886131582, "title": "Tramites - T-I-2026", "gridProperties": {"rowCount": 3591}}},
                    ]
                },
            )
        if request.method == "GET" and "!A1:AZ1" in path:
            return httpx.Response(
                200,
                json={
                    "values": [[
                        "",
                        "Apellidos y Nombres",
                        "Cedula de indentidad",
                        "Numero Telefonico ",
                        "Nombre de Tramite",
                        "Grupo Actual ",
                        "Grupo de (reparacion repitencia cambio reingreso)",
                        "Sede (Cuidad)",
                        "Materia",
                        "Instructor  ",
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
                    ]]
                },
            )
        if request.method == "GET" and "!B:B" in path:
            rows = [["Apellidos y Nombres"]] + [[""] for _ in range(2600)] + [["Bárbara Isabel Castillo Betinez"]]
            return httpx.Response(200, json={"values": rows})
        if request.method == "GET" and "!R2603" in path:
            return httpx.Response(200, json={"values": [["IDEA-RT-8255"]]})
        if request.method == "POST" and path.endswith("/values:batchUpdate"):
            batch_updates.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"totalUpdatedCells": 23})
        return httpx.Response(404)

    service = GoogleSheetsServiceAccountService(
        service_account_info={"client_email": "bot@test.iam.gserviceaccount.com"},
        spreadsheet_id="SPREADSHEET123",
        mapping=load_field_mapping(),
        sheet_gid="886131582",
        sheet_name="Tramites - T-I-2026",
        transport=httpx.MockTransport(handler),
        token_provider=lambda: "fake-oauth-token",
    )

    res = service.append_record(
        {
            "apellidos_nombres": "Nuevo Alumno Prueba",
            "cedula_identidad": "V-31000111",
            "nombre_tramite": "Reparacion",
            "grupo_actual": "TDC-95-CCS",
            "sede_ciudad": "Caracas",
            "fecha_emision": "2026-12-01",
            "id_registro": "",
            "numero_ticket": "8001",
            "fecha_ticket": "2026-12-01",
            "tipo_tramite": "Tramite Tipo II",
        }
    )

    assert res.synced is True
    assert res.row == 2603
    assert res.sheet == "Tramites - T-I-2026"
    assert len(batch_updates) == 1
    ranges = {item["range"]: item["values"][0][0] for item in batch_updates[0]["data"]}
    assert ranges["'Tramites - T-I-2026'!B2603"] == "Nuevo Alumno Prueba"
    assert ranges["'Tramites - T-I-2026'!K2603"] == "Diciembre 1, 2026"
    assert ranges["'Tramites - T-I-2026'!S2603"] == "8001"
    # El ID prellenado IDEA-RT-8255 se preserva cuando id_registro se deja vacío
    assert "'Tramites - T-I-2026'!R2603" not in ranges


def test_history_auto_purges_documents_older_than_40_days(tmp_path: Path) -> None:
    import base64
    import json
    from datetime import datetime, timedelta, timezone
    import httpx
    from backend.app.services.history_service import GitHubHistoryStore, LocalHistoryStore

    # 1. LocalHistoryStore: borra archivos y entradas > 40 días
    local_store = LocalHistoryStore(base_dir=tmp_path / "hist_local", retention_days=40)
    old_item = local_store.save_document("Viejo.docx", b"OLD", {"apellidos_nombres": "Alumno Viejo"})
    fresh_item = local_store.save_document("Nuevo.docx", b"NEW", {"apellidos_nombres": "Alumno Nuevo"})

    entries = local_store._read_index()
    old_ts = (datetime.now(timezone.utc) - timedelta(days=41)).isoformat()
    for e in entries:
        if e["id"] == old_item.id:
            e["created_at"] = old_ts
    local_store._write_index(entries)

    remaining = local_store.search("")
    assert [r.id for r in remaining] == [fresh_item.id]
    assert not (tmp_path / "hist_local" / "docs" / old_item.id / "Viejo.docx").exists()
    assert (tmp_path / "hist_local" / "docs" / fresh_item.id / "Nuevo.docx").exists()

    # 2. GitHubHistoryStore: ejecuta DELETE /contents/... sobre documentos > 40 días
    repo_files: dict[str, tuple[str, bytes]] = {}
    deleted_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/contents/", 1)[1]
        if request.method == "GET":
            if path not in repo_files:
                return httpx.Response(404, json={"message": "Not Found"})
            sha, raw = repo_files[path]
            return httpx.Response(200, json={"sha": sha, "content": base64.b64encode(raw).decode("ascii")})
        if request.method == "PUT":
            body = json.loads(request.content.decode("utf-8"))
            raw = base64.b64decode(body["content"])
            new_sha = f"sha-{len(repo_files) + 1}"
            repo_files[path] = (new_sha, raw)
            return httpx.Response(201, json={"content": {"sha": new_sha}})
        if request.method == "DELETE":
            deleted_paths.append(path)
            repo_files.pop(path, None)
            return httpx.Response(200, json={"commit": {"sha": "del-sha"}})
        return httpx.Response(405)

    gh_store = GitHubHistoryStore(
        token="tok",
        repo="keixjz/formato-275-automator",
        branch="history",
        base_dir="generated_history",
        retention_days=40,
        transport=httpx.MockTransport(handler),
    )
    gh_old = gh_store.save_document("ViejoGH.docx", b"OLD-GH", {"apellidos_nombres": "Viejo GH"})
    # Envejece la entrada en el índice mockeado
    idx_sha, idx_raw = repo_files["generated_history/index.json"]
    idx_data = json.loads(idx_raw.decode("utf-8"))
    idx_data[0]["created_at"] = old_ts
    repo_files["generated_history/index.json"] = (idx_sha, json.dumps(idx_data).encode("utf-8"))

    # Al guardar uno nuevo o buscar, debe purgar el viejo vía DELETE
    gh_new = gh_store.save_document("NuevoGH.docx", b"NEW-GH", {"apellidos_nombres": "Nuevo GH"})
    current = gh_store.search("")
    assert [c.id for c in current] == [gh_new.id]
    assert f"generated_history/docs/{gh_old.id}/ViejoGH.docx" in deleted_paths


def _tdc_fields() -> dict[str, str]:
    return {
        "nombre_estudiante": "Isberlyn Derimar Moreno Matute",
        "cedula_identidad": "31.120.876",
        "numero_ticket": "7926",
        "fecha_ticket": "2026-12-12",
        "grupo": "TDC-95-LMV-D-VLN",
        "firmante": "Keiler Rojas",
        "materia_03": "77 PTS",
        "materia_05": "84 PTS",
    }


def test_document_types_and_tdc_field_schema(test_client: TestClient) -> None:
    types = test_client.get("/api/config/document-types")
    assert types.status_code == 200
    assert [item["id"] for item in types.json()] == ["275", "5000_tdc"]
    assert next(item for item in types.json() if item["id"] == "5000_tdc")["sync_to_sheets"] is False

    fields = test_client.get("/api/config/fields", params={"doc_type": "5000_tdc"})
    assert fields.status_code == 200
    vars_ = [item["template_var"] for item in fields.json()]
    assert "fecha_emision" not in vars_  # campo automático, no se muestra en el formulario
    for index in range(1, 11):
        assert f"materia_{index:02d}" in vars_
    assert "nombre_estudiante" in vars_
    assert "numero_ticket" in vars_

    rules = test_client.get("/api/config/validation", params={"doc_type": "5000_tdc"})
    assert rules.status_code == 200
    body = rules.json()
    assert "N/A" not in body["ambiguous_values"]
    assert "PENDIENTE" in body["ambiguous_values"]
    assert body["tramite_profiles"] == {}


def test_tdc_health_uses_tdc_template_without_sheets(test_client: TestClient) -> None:
    res = test_client.get("/api/health", params={"doc_type": "5000_tdc"})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["template_exists"] is True
    assert "formato_5000_tdc.docx" in body["template_path"]
    assert body["unmapped_template_variables"] == []
    assert body["sheets_sync_enabled"] is False


def test_generate_5000_tdc_renders_and_does_not_sync_sheets(test_client: TestClient) -> None:
    res = test_client.post(
        "/api/documents/5000_tdc/generate",
        json={"fields": _tdc_fields(), "sync_to_sheets": True},
    )
    assert res.status_code == 200
    assert res.headers["X-Document-Type"] == "5000_tdc"
    assert "X-Sheets-Synced" not in res.headers
    assert "Formato_5000_TDC" in res.headers["X-Generated-Filename"]

    text = _extract_docx_text(Document(io.BytesIO(res.content)))
    today = datetime.now().strftime("%Y-%m-%d")
    expected_date = _format_spanish_long_date(today).lower()
    assert f"Barquisimeto, {expected_date}" in text
    assert "Isberlyn Derimar Moreno Matute" in text
    assert "31.120.876" in text
    assert "7926" in text
    assert "TDC-95-LMV-D-VLN" in text
    assert "77 PTS" in text
    assert "84 PTS" in text
    assert "Por cursar" in text
    assert "Keiler Rojas" in text
    assert "Solicitante" in text

    history = test_client.get("/api/history").json()["items"]
    saved = next(item for item in history if item["id"] == res.headers["X-History-Id"])
    assert saved["doc_type"] == "5000_tdc"


def test_tdc_validation_blocks_missing_required_and_ambiguous(test_client: TestClient) -> None:
    incomplete = dict(_tdc_fields())
    incomplete.pop("numero_ticket")
    res = test_client.post(
        "/api/documents/5000_tdc/generate",
        json={"fields": incomplete, "allow_incomplete": False},
    )
    assert res.status_code == 422
    assert "Número de ticket" in res.json()["detail"]["missing_required_fields"]

    ambiguous = dict(_tdc_fields())
    ambiguous["grupo"] = "PENDIENTE"
    res = test_client.post(
        "/api/documents/5000_tdc/generate",
        json={"fields": ambiguous, "allow_incomplete": False},
    )
    assert res.status_code == 422
    assert "Grupo al que corresponde" in res.json()["detail"]["ambiguous_fields"]

    not_applicable = dict(_tdc_fields())
    not_applicable["materia_01"] = "N/A"
    res = test_client.post(
        "/api/documents/5000_tdc/generate",
        json={"fields": not_applicable, "allow_incomplete": False},
    )
    assert res.status_code == 200


def test_275_alias_keeps_doc_type_default(test_client: TestClient) -> None:
    search = test_client.get("/api/students/search", params={"q": "Ana Sofia"}).json()
    record = search["records"][0]
    fields = {f["key"]: f["value"] for f in record["fields"]}
    for key in ("numero_ticket", "grupo_actual", "instructor"):
        if not fields.get(key) or fields[key].strip().upper() in {"PENDIENTE", "POR DEFINIR"}:
            fields[key] = "Dato corregido"
    res = test_client.post(
        "/api/documents/275/generate",
        json={"fields": fields, "record_id": record["record_id"]},
    )
    assert res.status_code == 200
    assert res.headers["X-Document-Type"] == "275"
    history = test_client.get("/api/history").json()["items"]
    saved = next(item for item in history if item["id"] == res.headers["X-History-Id"])
    assert saved["doc_type"] == "275"


def test_frontend_exposes_next_to_5000_sync_for_retiro_temporal(test_client: TestClient) -> None:
    index_res = test_client.get("/")
    assert index_res.status_code == 200
    assert 'id="saveDefaultsBtn"' not in index_res.text
    assert 'id="clearDefaultsBtn"' not in index_res.text
    clear_idx = index_res.text.index('id="clearFieldsBtn"')
    next_idx = index_res.text.index('id="nextTo5000Btn"')
    gen_idx = index_res.text.index('id="generateBtn"')
    assert clear_idx < next_idx < gen_idx

    js_res = test_client.get("/static/app.js")
    assert js_res.status_code == 200
    assert "isRetiroTemporalSelected" in js_res.text
    assert "build5000TdcCarryOverFrom275" in js_res.text
    assert "goTo5000From275" in js_res.text
