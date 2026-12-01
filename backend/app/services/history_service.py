"""Almacenamiento y búsqueda del historial de documentos 275 (GitHub privado o disco local)."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from ..config import Settings
from ..database import normalize_text
from ..schemas import HistoryBackendType, HistoryItemDetailSchema, HistoryItemSummarySchema


class HistoryStoreProtocol(Protocol):
    """Contrato común para guardar, buscar y descargar documentos del historial."""

    backend_name: HistoryBackendType

    def save_document(
        self,
        filename: str,
        content: bytes,
        fields: dict[str, str],
    ) -> HistoryItemSummarySchema: ...

    def search(self, query: str = "", limit: int = 50) -> list[HistoryItemSummarySchema]: ...

    def get_entry(self, doc_id: str) -> HistoryItemDetailSchema | None: ...

    def get_document_bytes(self, doc_id: str) -> tuple[str, bytes] | None: ...


def _build_entry_record(
    doc_id: str,
    filename: str,
    size_bytes: int,
    fields: dict[str, str],
    doc_path: str,
    storage_backend: HistoryBackendType,
) -> dict[str, Any]:
    created_at = datetime.now(timezone.utc).isoformat()
    cleaned_fields = {str(k): "" if v is None else str(v).strip() for k, v in fields.items()}
    return {
        "id": doc_id,
        "filename": filename,
        "created_at": created_at,
        "apellidos_nombres": cleaned_fields.get("apellidos_nombres", ""),
        "cedula_identidad": cleaned_fields.get("cedula_identidad", ""),
        "nombre_tramite": cleaned_fields.get("nombre_tramite", ""),
        "tipo_tramite": cleaned_fields.get("tipo_tramite", ""),
        "sede_ciudad": cleaned_fields.get("sede_ciudad", ""),
        "numero_ticket": cleaned_fields.get("numero_ticket", ""),
        "fecha_ticket": cleaned_fields.get("fecha_ticket", ""),
        "caso": cleaned_fields.get("caso", ""),
        "estatus": cleaned_fields.get("estatus", ""),
        "size_bytes": size_bytes,
        "storage_backend": storage_backend,
        "doc_path": doc_path,
        "fields": cleaned_fields,
    }


def _to_summary(raw: dict[str, Any], default_backend: HistoryBackendType) -> HistoryItemSummarySchema:
    return HistoryItemSummarySchema(
        id=str(raw.get("id", "")),
        filename=str(raw.get("filename", "Formato_275.docx")),
        created_at=str(raw.get("created_at", "")),
        apellidos_nombres=str(raw.get("apellidos_nombres", "")),
        cedula_identidad=str(raw.get("cedula_identidad", "")),
        nombre_tramite=str(raw.get("nombre_tramite", "")),
        tipo_tramite=str(raw.get("tipo_tramite", "")),
        sede_ciudad=str(raw.get("sede_ciudad", "")),
        numero_ticket=str(raw.get("numero_ticket", "")),
        fecha_ticket=str(raw.get("fecha_ticket", "")),
        caso=str(raw.get("caso", "")),
        estatus=str(raw.get("estatus", "")),
        size_bytes=int(raw.get("size_bytes", 0)),
        storage_backend=raw.get("storage_backend", default_backend),
    )


def _to_detail(raw: dict[str, Any], default_backend: HistoryBackendType) -> HistoryItemDetailSchema:
    summary = _to_summary(raw, default_backend)
    raw_fields = raw.get("fields") or {}
    return HistoryItemDetailSchema(
        **summary.model_dump(),
        fields={str(k): str(v) for k, v in raw_fields.items()},
    )


def _filter_entries(
    entries: list[dict[str, Any]],
    query: str,
    limit: int,
    default_backend: HistoryBackendType,
) -> list[HistoryItemSummarySchema]:
    tokens = [normalize_text(tok) for tok in query.strip().split() if tok]
    sorted_entries = sorted(entries, key=lambda e: str(e.get("created_at", "")), reverse=True)

    results: list[HistoryItemSummarySchema] = []
    for entry in sorted_entries:
        if tokens:
            field_vals = " ".join(str(v) for v in (entry.get("fields") or {}).values())
            haystack = normalize_text(
                " ".join(
                    [
                        str(entry.get("id", "")),
                        str(entry.get("filename", "")),
                        str(entry.get("created_at", "")),
                        str(entry.get("apellidos_nombres", "")),
                        str(entry.get("cedula_identidad", "")),
                        str(entry.get("nombre_tramite", "")),
                        str(entry.get("tipo_tramite", "")),
                        str(entry.get("sede_ciudad", "")),
                        str(entry.get("numero_ticket", "")),
                        str(entry.get("caso", "")),
                        field_vals,
                    ]
                )
            )
            if not all(tok in haystack for tok in tokens):
                continue
        results.append(_to_summary(entry, default_backend))
        if len(results) >= limit:
            break
    return results


def _new_doc_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"{stamp}-{uuid.uuid4().hex[:6]}"


class LocalHistoryStore:
    """Almacén local en disco (usado en desarrollo cuando GITHUB_TOKEN no está configurado)."""

    backend_name: HistoryBackendType = "local"

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.docs_dir = base_dir / "docs"
        self.index_path = base_dir / "index.json"

    def _read_index(self) -> list[dict[str, Any]]:
        if not self.index_path.exists():
            return []
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _write_index(self, entries: list[dict[str, Any]]) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(
            json.dumps(entries, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def save_document(
        self,
        filename: str,
        content: bytes,
        fields: dict[str, str],
    ) -> HistoryItemSummarySchema:
        doc_id = _new_doc_id()
        rel_path = f"docs/{doc_id}/{filename}"
        target = self.base_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

        entry = _build_entry_record(
            doc_id=doc_id,
            filename=filename,
            size_bytes=len(content),
            fields=fields,
            doc_path=rel_path,
            storage_backend="local",
        )
        entries = self._read_index()
        entries.insert(0, entry)
        self._write_index(entries)
        return _to_summary(entry, "local")

    def search(self, query: str = "", limit: int = 50) -> list[HistoryItemSummarySchema]:
        return _filter_entries(self._read_index(), query=query, limit=limit, default_backend="local")

    def get_entry(self, doc_id: str) -> HistoryItemDetailSchema | None:
        for entry in self._read_index():
            if str(entry.get("id")) == str(doc_id):
                return _to_detail(entry, "local")
        return None

    def get_document_bytes(self, doc_id: str) -> tuple[str, bytes] | None:
        for entry in self._read_index():
            if str(entry.get("id")) == str(doc_id):
                rel_path = str(entry.get("doc_path", ""))
                file_path = (self.base_dir / rel_path).resolve()
                if not file_path.exists():
                    return None
                return str(entry.get("filename", "Formato_275.docx")), file_path.read_bytes()
        return None


class GitHubHistoryStore:
    """Almacén persistente en repositorio privado de GitHub vía Contents API."""

    backend_name: HistoryBackendType = "github"

    def __init__(
        self,
        token: str,
        repo: str,
        branch: str = "main",
        base_dir: str = "generated_history",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.token = token.strip()
        self.repo = repo.strip().strip("/")
        self.branch = branch.strip() or "main"
        self.base_dir = base_dir.strip("/") or "generated_history"
        self.transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url="https://api.github.com",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=20.0,
            transport=self.transport,
        )

    def _contents_url(self, repo_path: str) -> str:
        encoded_path = "/".join(quote(seg, safe="") for seg in repo_path.strip("/").split("/") if seg)
        return f"/repos/{self.repo}/contents/{encoded_path}"

    def _read_index(self, client: httpx.Client) -> tuple[list[dict[str, Any]], str | None]:
        index_repo_path = f"{self.base_dir}/index.json"
        resp = client.get(self._contents_url(index_repo_path), params={"ref": self.branch})
        if resp.status_code == 404:
            return [], None
        resp.raise_for_status()
        payload = resp.json()
        raw_b64 = payload.get("content", "")
        decoded = base64.b64decode(raw_b64).decode("utf-8")
        entries = json.loads(decoded)
        return (entries if isinstance(entries, list) else []), payload.get("sha")

    def _put_file(
        self,
        client: httpx.Client,
        repo_path: str,
        raw_bytes: bytes,
        message: str,
        sha: str | None = None,
    ) -> httpx.Response:
        body: dict[str, Any] = {
            "message": message,
            "content": base64.b64encode(raw_bytes).decode("ascii"),
            "branch": self.branch,
        }
        if sha:
            body["sha"] = sha
        return client.put(self._contents_url(repo_path), json=body)

    def save_document(
        self,
        filename: str,
        content: bytes,
        fields: dict[str, str],
    ) -> HistoryItemSummarySchema:
        doc_id = _new_doc_id()
        doc_repo_path = f"{self.base_dir}/docs/{doc_id}/{filename}"
        index_repo_path = f"{self.base_dir}/index.json"

        entry = _build_entry_record(
            doc_id=doc_id,
            filename=filename,
            size_bytes=len(content),
            fields=fields,
            doc_path=doc_repo_path,
            storage_backend="github",
        )

        with self._client() as client:
            put_doc = self._put_file(
                client,
                repo_path=doc_repo_path,
                raw_bytes=content,
                message=f"chore(history): guardar {filename} ({doc_id})",
            )
            put_doc.raise_for_status()

            # Actualiza index.json con reintento ante conflicto optimista (HTTP 409/422)
            for _attempt in range(3):
                entries, sha = self._read_index(client)
                updated_entries = [entry, *entries]
                index_bytes = json.dumps(updated_entries, ensure_ascii=False, indent=2).encode("utf-8")
                put_idx = self._put_file(
                    client,
                    repo_path=index_repo_path,
                    raw_bytes=index_bytes,
                    message=f"chore(history): indexar {filename} ({doc_id})",
                    sha=sha,
                )
                if put_idx.status_code in (409, 422):
                    continue
                put_idx.raise_for_status()
                return _to_summary(entry, "github")

            raise RuntimeError("Conflicto al actualizar el índice de historial en GitHub.")

    def search(self, query: str = "", limit: int = 50) -> list[HistoryItemSummarySchema]:
        with self._client() as client:
            entries, _ = self._read_index(client)
        return _filter_entries(entries, query=query, limit=limit, default_backend="github")

    def get_entry(self, doc_id: str) -> HistoryItemDetailSchema | None:
        with self._client() as client:
            entries, _ = self._read_index(client)
        for entry in entries:
            if str(entry.get("id")) == str(doc_id):
                return _to_detail(entry, "github")
        return None

    def get_document_bytes(self, doc_id: str) -> tuple[str, bytes] | None:
        with self._client() as client:
            entries, _ = self._read_index(client)
            target = next((e for e in entries if str(e.get("id")) == str(doc_id)), None)
            if target is None:
                return None

            doc_repo_path = str(target.get("doc_path", ""))
            resp = client.get(
                self._contents_url(doc_repo_path),
                params={"ref": self.branch},
                headers={"Accept": "application/vnd.github.raw+json"},
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return str(target.get("filename", "Formato_275.docx")), resp.content


def build_history_store(settings: Settings) -> HistoryStoreProtocol:
    """Selecciona almacenamiento persistente en GitHub privado o disco local."""
    if settings.history_backend() == "github":
        return GitHubHistoryStore(
            token=settings.github_token,
            repo=settings.github_history_repo,
            branch=settings.github_history_branch,
            base_dir=settings.github_history_dir,
        )
    return LocalHistoryStore(base_dir=settings.resolve_path(settings.local_history_dir))
