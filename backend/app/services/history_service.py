"""Almacenamiento y búsqueda del historial de documentos 275 (GitHub privado o disco local)."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from ..config import Settings
from ..database import normalize_text
from ..schemas import HistoryBackendType, HistoryItemDetailSchema, HistoryItemSummarySchema

DEFAULT_RETENTION_DAYS = 40


class HistoryStoreProtocol(Protocol):
    """Contrato común para guardar, buscar, depurar y descargar documentos del historial."""

    backend_name: HistoryBackendType

    def save_document(
        self,
        filename: str,
        content: bytes,
        fields: dict[str, str],
        doc_type: str = "275",
        doc_label: str = "",
    ) -> HistoryItemSummarySchema: ...

    def search(self, query: str = "", limit: int = 50) -> list[HistoryItemSummarySchema]: ...

    def get_entry(self, doc_id: str) -> HistoryItemDetailSchema | None: ...

    def get_document_bytes(self, doc_id: str) -> tuple[str, bytes] | None: ...

    def delete_document(self, doc_id: str) -> bool: ...

    def purge_expired(self) -> int: ...


def _parse_created_at(raw_ts: str) -> datetime | None:
    cleaned = (raw_ts or "").strip()
    if not cleaned:
        return None
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _split_expired_entries(
    entries: list[dict[str, Any]],
    retention_days: int,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Separa registros vigentes de los que superaron retention_days."""
    if retention_days <= 0:
        return list(entries), []

    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=retention_days)
    kept: list[dict[str, Any]] = []
    expired: list[dict[str, Any]] = []
    for entry in entries:
        created_dt = _parse_created_at(str(entry.get("created_at", "")))
        if created_dt is not None and created_dt < cutoff:
            expired.append(entry)
        else:
            kept.append(entry)
    return kept, expired


def _build_entry_record(
    doc_id: str,
    filename: str,
    size_bytes: int,
    fields: dict[str, str],
    doc_path: str,
    storage_backend: HistoryBackendType,
    doc_type: str = "275",
    doc_label: str = "",
) -> dict[str, Any]:
    created_at = datetime.now(timezone.utc).isoformat()
    cleaned_fields = {str(k): "" if v is None else str(v).strip() for k, v in fields.items()}
    return {
        "id": doc_id,
        "filename": filename,
        "created_at": created_at,
        "doc_type": doc_type or "275",
        "apellidos_nombres": (
            cleaned_fields.get("apellidos_nombres", "").strip()
            or cleaned_fields.get("nombre_estudiante", "")
        ),
        "cedula_identidad": cleaned_fields.get("cedula_identidad", ""),
        "nombre_tramite": cleaned_fields.get("nombre_tramite", "") or doc_label,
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
        doc_type=str(raw.get("doc_type", "275") or "275"),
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
                        str(entry.get("doc_type", "275")),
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
    """Almacén local en disco con purga automática tras retention_days días."""

    backend_name: HistoryBackendType = "local"

    def __init__(self, base_dir: Path, retention_days: int = DEFAULT_RETENTION_DAYS) -> None:
        self.base_dir = base_dir
        self.docs_dir = base_dir / "docs"
        self.index_path = base_dir / "index.json"
        self.retention_days = retention_days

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

    def _delete_local_files(self, expired: list[dict[str, Any]]) -> None:
        for entry in expired:
            rel_path = str(entry.get("doc_path", ""))
            if not rel_path:
                continue
            target = (self.base_dir / rel_path).resolve()
            if target.exists() and target.is_file():
                target.unlink()
            parent = target.parent
            if parent != self.docs_dir.resolve() and parent.exists() and not any(parent.iterdir()):
                parent.rmdir()

    def purge_expired(self) -> int:
        entries = self._read_index()
        kept, expired = _split_expired_entries(entries, self.retention_days)
        if not expired:
            return 0
        self._delete_local_files(expired)
        self._write_index(kept)
        return len(expired)

    def save_document(
        self,
        filename: str,
        content: bytes,
        fields: dict[str, str],
        doc_type: str = "275",
        doc_label: str = "",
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
            doc_type=doc_type,
            doc_label=doc_label,
        )
        kept, expired = _split_expired_entries(self._read_index(), self.retention_days)
        if expired:
            self._delete_local_files(expired)
        self._write_index([entry, *kept])
        return _to_summary(entry, "local")

    def search(self, query: str = "", limit: int = 50) -> list[HistoryItemSummarySchema]:
        kept, expired = _split_expired_entries(self._read_index(), self.retention_days)
        if expired:
            self._delete_local_files(expired)
            self._write_index(kept)
        return _filter_entries(kept, query=query, limit=limit, default_backend="local")

    def get_entry(self, doc_id: str) -> HistoryItemDetailSchema | None:
        kept, expired = _split_expired_entries(self._read_index(), self.retention_days)
        if expired:
            self._delete_local_files(expired)
            self._write_index(kept)
        for entry in kept:
            if str(entry.get("id")) == str(doc_id):
                return _to_detail(entry, "local")
        return None

    def get_document_bytes(self, doc_id: str) -> tuple[str, bytes] | None:
        kept, expired = _split_expired_entries(self._read_index(), self.retention_days)
        if expired:
            self._delete_local_files(expired)
            self._write_index(kept)
        for entry in kept:
            if str(entry.get("id")) == str(doc_id):
                rel_path = str(entry.get("doc_path", ""))
                file_path = (self.base_dir / rel_path).resolve()
                if not file_path.exists():
                    return None
                return str(entry.get("filename", "Formato_275.docx")), file_path.read_bytes()
        return None

    def delete_document(self, doc_id: str) -> bool:
        entries = self._read_index()
        kept, expired = _split_expired_entries(entries, self.retention_days)
        target = next((e for e in kept if str(e.get("id")) == str(doc_id)), None)
        if target is None:
            if expired:
                self._delete_local_files(expired)
                self._write_index(kept)
            return False
        remaining = [e for e in kept if str(e.get("id")) != str(doc_id)]
        self._delete_local_files([target, *expired])
        self._write_index(remaining)
        return True


class GitHubHistoryStore:
    """Almacén persistente en GitHub privado con limpieza automática tras retention_days días."""

    backend_name: HistoryBackendType = "github"

    def __init__(
        self,
        token: str,
        repo: str,
        branch: str = "history",
        base_dir: str = "generated_history",
        retention_days: int = DEFAULT_RETENTION_DAYS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.token = token.strip()
        self.repo = repo.strip().strip("/")
        self.branch = branch.strip() or "history"
        self.base_dir = base_dir.strip("/") or "generated_history"
        self.retention_days = retention_days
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

    def _delete_github_files(self, client: httpx.Client, expired: list[dict[str, Any]]) -> None:
        for entry in expired:
            doc_repo_path = str(entry.get("doc_path", "")).strip("/")
            if not doc_repo_path:
                continue
            get_resp = client.get(self._contents_url(doc_repo_path), params={"ref": self.branch})
            if get_resp.status_code == 404:
                continue
            get_resp.raise_for_status()
            file_sha = get_resp.json().get("sha")
            if not file_sha:
                continue
            del_resp = client.request(
                "DELETE",
                self._contents_url(doc_repo_path),
                json={
                    "message": f"chore(history): purgar {entry.get('filename', doc_repo_path)} (>{self.retention_days} días)",
                    "sha": file_sha,
                    "branch": self.branch,
                },
            )
            if del_resp.status_code != 404:
                del_resp.raise_for_status()

    def _update_index_without_expired(
        self,
        client: httpx.Client,
        new_entry: dict[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        index_repo_path = f"{self.base_dir}/index.json"
        purged_total = 0

        for _attempt in range(3):
            entries, sha = self._read_index(client)
            kept, expired = _split_expired_entries(entries, self.retention_days)
            if expired:
                self._delete_github_files(client, expired)
                purged_total += len(expired)

            if new_entry is None and not expired:
                return kept, 0

            updated_entries = [new_entry, *kept] if new_entry is not None else kept
            index_bytes = json.dumps(updated_entries, ensure_ascii=False, indent=2).encode("utf-8")
            put_idx = self._put_file(
                client,
                repo_path=index_repo_path,
                raw_bytes=index_bytes,
                message=(
                    f"chore(history): indexar {new_entry['filename']} ({new_entry['id']})"
                    if new_entry is not None
                    else f"chore(history): limpiar {len(expired)} registro(s) >{self.retention_days} días"
                ),
                sha=sha,
            )
            if put_idx.status_code in (409, 422):
                continue
            put_idx.raise_for_status()
            return updated_entries, purged_total

        raise RuntimeError("Conflicto al actualizar el índice de historial en GitHub.")

    def purge_expired(self) -> int:
        with self._client() as client:
            _, purged = self._update_index_without_expired(client, new_entry=None)
        return purged

    def save_document(
        self,
        filename: str,
        content: bytes,
        fields: dict[str, str],
        doc_type: str = "275",
        doc_label: str = "",
    ) -> HistoryItemSummarySchema:
        doc_id = _new_doc_id()
        doc_repo_path = f"{self.base_dir}/docs/{doc_id}/{filename}"

        entry = _build_entry_record(
            doc_id=doc_id,
            filename=filename,
            size_bytes=len(content),
            fields=fields,
            doc_path=doc_repo_path,
            storage_backend="github",
            doc_type=doc_type,
            doc_label=doc_label,
        )

        with self._client() as client:
            put_doc = self._put_file(
                client,
                repo_path=doc_repo_path,
                raw_bytes=content,
                message=f"chore(history): guardar {filename} ({doc_id})",
            )
            put_doc.raise_for_status()
            self._update_index_without_expired(client, new_entry=entry)

        return _to_summary(entry, "github")

    def search(self, query: str = "", limit: int = 50) -> list[HistoryItemSummarySchema]:
        with self._client() as client:
            kept, _ = self._update_index_without_expired(client, new_entry=None)
        return _filter_entries(kept, query=query, limit=limit, default_backend="github")

    def get_entry(self, doc_id: str) -> HistoryItemDetailSchema | None:
        with self._client() as client:
            kept, _ = self._update_index_without_expired(client, new_entry=None)
        for entry in kept:
            if str(entry.get("id")) == str(doc_id):
                return _to_detail(entry, "github")
        return None

    def get_document_bytes(self, doc_id: str) -> tuple[str, bytes] | None:
        with self._client() as client:
            kept, _ = self._update_index_without_expired(client, new_entry=None)
            target = next((e for e in kept if str(e.get("id")) == str(doc_id)), None)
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

    def delete_document(self, doc_id: str) -> bool:
        with self._client() as client:
            for _attempt in range(3):
                entries, sha = self._read_index(client)
                kept, expired = _split_expired_entries(entries, self.retention_days)
                target = next((e for e in kept if str(e.get("id")) == str(doc_id)), None)
                if expired:
                    self._delete_github_files(client, expired)
                if target is None:
                    if expired:
                        updated = kept
                        index_bytes = json.dumps(updated, ensure_ascii=False, indent=2).encode("utf-8")
                        put_idx = self._put_file(
                            client,
                            repo_path=f"{self.base_dir}/index.json",
                            raw_bytes=index_bytes,
                            message=f"chore(history): limpiar {len(expired)} registro(s) >{self.retention_days} días",
                            sha=sha,
                        )
                        if put_idx.status_code in (409, 422):
                            continue
                        put_idx.raise_for_status()
                    return False

                self._delete_github_files(client, [target])
                remaining = [e for e in kept if str(e.get("id")) != str(doc_id)]
                index_bytes = json.dumps(remaining, ensure_ascii=False, indent=2).encode("utf-8")
                put_idx = self._put_file(
                    client,
                    repo_path=f"{self.base_dir}/index.json",
                    raw_bytes=index_bytes,
                    message=f"chore(history): eliminar {target.get('filename', doc_id)} ({doc_id})",
                    sha=sha,
                )
                if put_idx.status_code in (409, 422):
                    continue
                put_idx.raise_for_status()
                return True
        raise RuntimeError("Conflicto al eliminar el documento del historial en GitHub.")


def build_history_store(settings: Settings) -> HistoryStoreProtocol:
    """Selecciona almacenamiento persistente en GitHub privado o disco local."""
    if settings.history_backend() == "github":
        return GitHubHistoryStore(
            token=settings.github_token,
            repo=settings.github_history_repo,
            branch=settings.github_history_branch,
            base_dir=settings.github_history_dir,
            retention_days=settings.history_retention_days,
        )
    return LocalHistoryStore(
        base_dir=settings.resolve_path(settings.local_history_dir),
        retention_days=settings.history_retention_days,
    )
