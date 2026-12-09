"""SQLite transactional storage with ArtifactVersion lineage and Outbox-style ledger."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from .domain import (
    ALL_CHANNELS,
    ArtifactStatus,
    ArtifactVersion,
    AssetImage,
    CreatedBy,
    ExtractedTable,
    InputMode,
    LedgerStatus,
    Project,
    PublishTask,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    input_mode TEXT NOT NULL,
    contains_patient_story INTEGER NOT NULL DEFAULT 0,
    overseas_authorized INTEGER NOT NULL DEFAULT 0,
    content_style TEXT NOT NULL DEFAULT 'interview_journal',
    preferred_xiumi_theme TEXT NOT NULL DEFAULT 'cyber_zen_clean',
    raw_title TEXT NOT NULL DEFAULT '',
    raw_text TEXT NOT NULL DEFAULT '',
    raw_paragraphs_json TEXT NOT NULL DEFAULT '[]',
    tables_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    image_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    scene_type TEXT NOT NULL DEFAULT 'general',
    visual_summary TEXT NOT NULL DEFAULT '',
    micro_label TEXT NOT NULL DEFAULT '',
    nearby_caption_hint TEXT NOT NULL DEFAULT '',
    near_paragraph_index INTEGER,
    approval_status TEXT NOT NULL DEFAULT 'APPROVED',
    has_clear_face INTEGER NOT NULL DEFAULT 0,
    extra_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS artifact_versions (
    version_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    version_no INTEGER NOT NULL,
    parent_version_id TEXT,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL DEFAULT 'MODEL',
    source_paragraph_ids_json TEXT NOT NULL DEFAULT '[]',
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_artifact_project_channel
ON artifact_versions(project_id, channel, is_active, version_no);

CREATE TABLE IF NOT EXISTS publish_ledger (
    project_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    effect_id TEXT NOT NULL,
    failure_reason TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_id, channel),
    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS run_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    span_id TEXT NOT NULL,
    parent_span_id TEXT,
    type TEXT NOT NULL,
    time TEXT NOT NULL,
    episode_id TEXT,
    data TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_run_log_episode ON run_log(episode_id, seq);

CREATE TABLE IF NOT EXISTS export_history (
    export_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT 'all',
    export_type TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    filename TEXT NOT NULL DEFAULT '',
    download_url TEXT NOT NULL DEFAULT '',
    file_path TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_export_history_project ON export_history(project_id, created_at DESC);
"""


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{datetime.now(UTC).microsecond // 1000:03d}Z"


class WorkbenchStore:
    """Thread-safe SQLite store serving both domain state and kernel RunLog."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        if str(db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(projects)").fetchall()}
            if "content_style" not in cols:
                self._conn.execute(
                    "ALTER TABLE projects ADD COLUMN content_style TEXT NOT NULL DEFAULT 'interview_journal'"
                )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Cursor]:
        with self._lock:
            cursor = self._conn.cursor()
            try:
                yield cursor
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                cursor.close()

    # ---------------------------------------------------------------- Projects

    def create_project(
        self,
        *,
        name: str,
        input_mode: InputMode = "confirmed",
        contains_patient_story: bool = False,
        overseas_authorized: bool = False,
        content_style: str = "interview_journal",
        preferred_xiumi_theme: str = "cyber_zen_clean",
    ) -> Project:
        now = utc_now_iso()
        project_id = f"proj_{uuid4().hex[:12]}"
        with self.transaction() as cur:
            cur.execute(
                """
                INSERT INTO projects (
                    project_id, name, input_mode, contains_patient_story,
                    overseas_authorized, content_style, preferred_xiumi_theme, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    name,
                    input_mode,
                    int(contains_patient_story),
                    int(overseas_authorized),
                    content_style or "interview_journal",
                    preferred_xiumi_theme or "cyber_zen_clean",
                    now,
                    now,
                ),
            )
            for channel in ALL_CHANNELS:
                cur.execute(
                    """
                    INSERT INTO publish_ledger (
                        project_id, channel, status, effect_id, failure_reason, notes, updated_at
                    ) VALUES (?, ?, 'DRAFT', ?, '', '', ?)
                    """,
                    (project_id, channel, f"eff_{project_id}_{channel}", now),
                )
            self._insert_audit(cur, project_id, "SYSTEM", "PROJECT_CREATED", {"name": name, "input_mode": input_mode}, now)
        project = self.get_project(project_id)
        assert project is not None
        return project

    def get_project(self, project_id: str) -> Project | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM projects WHERE project_id = ?", (project_id,)
            ).fetchone()
        return self._row_to_project(row) if row else None

    def list_projects(self) -> list[Project]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC"
            ).fetchall()
        return [self._row_to_project(r) for r in rows]

    def update_project_raw_input(
        self,
        project_id: str,
        *,
        raw_title: str,
        raw_text: str,
        raw_paragraphs: list[str],
        tables: list[ExtractedTable],
        input_mode: InputMode | None = None,
        contains_patient_story: bool | None = None,
        overseas_authorized: bool | None = None,
    ) -> Project:
        existing = self.get_project(project_id)
        if existing is None:
            raise KeyError(f"Unknown project: {project_id}")
        now = utc_now_iso()
        with self.transaction() as cur:
            cur.execute(
                """
                UPDATE projects
                SET raw_title = ?, raw_text = ?, raw_paragraphs_json = ?, tables_json = ?,
                    input_mode = ?, contains_patient_story = ?, overseas_authorized = ?, updated_at = ?
                WHERE project_id = ?
                """,
                (
                    raw_title,
                    raw_text,
                    json.dumps(raw_paragraphs, ensure_ascii=False),
                    json.dumps([t.model_dump() for t in tables], ensure_ascii=False),
                    input_mode or existing.input_mode,
                    int(existing.contains_patient_story if contains_patient_story is None else contains_patient_story),
                    int(existing.overseas_authorized if overseas_authorized is None else overseas_authorized),
                    now,
                    project_id,
                ),
            )
            self._insert_audit(
                cur,
                project_id,
                "SYSTEM",
                "INPUT_INGESTED",
                {"paragraphs": len(raw_paragraphs), "tables": len(tables)},
                now,
            )
        updated = self.get_project(project_id)
        assert updated is not None
        return updated

    def update_project_settings(
        self,
        project_id: str,
        *,
        overseas_authorized: bool | None = None,
        contains_patient_story: bool | None = None,
        preferred_xiumi_theme: str | None = None,
    ) -> Project:
        existing = self.get_project(project_id)
        if existing is None:
            raise KeyError(f"Unknown project: {project_id}")
        now = utc_now_iso()
        with self.transaction() as cur:
            cur.execute(
                """
                UPDATE projects
                SET overseas_authorized = ?, contains_patient_story = ?, preferred_xiumi_theme = ?, updated_at = ?
                WHERE project_id = ?
                """,
                (
                    int(existing.overseas_authorized if overseas_authorized is None else overseas_authorized),
                    int(existing.contains_patient_story if contains_patient_story is None else contains_patient_story),
                    preferred_xiumi_theme or existing.preferred_xiumi_theme,
                    now,
                    project_id,
                ),
            )
        updated = self.get_project(project_id)
        assert updated is not None
        return updated

    # ------------------------------------------------------------------ Assets

    def replace_project_images(self, project_id: str, images: list[AssetImage]) -> list[AssetImage]:
        with self.transaction() as cur:
            cur.execute("DELETE FROM assets WHERE project_id = ?", (project_id,))
            for img in images:
                cur.execute(
                    """
                    INSERT INTO assets (
                        image_id, project_id, filename, file_path, width, height,
                        scene_type, visual_summary, micro_label, nearby_caption_hint,
                        near_paragraph_index, approval_status, has_clear_face, extra_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        img.image_id,
                        project_id,
                        img.filename,
                        img.file_path,
                        img.width,
                        img.height,
                        img.scene_type,
                        img.visual_summary,
                        img.micro_label,
                        img.nearby_caption_hint,
                        img.near_paragraph_index,
                        img.approval_status,
                        int(img.has_clear_face),
                        json.dumps(img.extra, ensure_ascii=False),
                    ),
                )
        return self.list_images(project_id)

    def add_project_image(self, project_id: str, img: AssetImage) -> AssetImage:
        """Append a single manually uploaded image asset to a project without wiping existing images."""

        now = utc_now_iso()
        with self.transaction() as cur:
            cur.execute(
                """
                INSERT INTO assets (
                    image_id, project_id, filename, file_path, width, height,
                    scene_type, visual_summary, micro_label, nearby_caption_hint,
                    near_paragraph_index, approval_status, has_clear_face, extra_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    img.image_id,
                    project_id,
                    img.filename,
                    img.file_path,
                    img.width,
                    img.height,
                    img.scene_type,
                    img.visual_summary,
                    img.micro_label,
                    img.nearby_caption_hint,
                    img.near_paragraph_index,
                    img.approval_status,
                    int(img.has_clear_face),
                    json.dumps(img.extra, ensure_ascii=False),
                ),
            )
            self._insert_audit(
                cur,
                project_id,
                "HUMAN",
                "IMAGE_UPLOADED",
                {"image_id": img.image_id, "filename": img.filename},
                now,
            )
        return next(item for item in self.list_images(project_id) if item.image_id == img.image_id)

    def update_image_metadata(
        self,
        project_id: str,
        image_id: str,
        *,
        micro_label: str | None = None,
        approval_status: str | None = None,
        scene_type: str | None = None,
        visual_summary: str | None = None,
        has_clear_face: bool | None = None,
    ) -> AssetImage:
        images = {img.image_id: img for img in self.list_images(project_id)}
        if image_id not in images:
            raise KeyError(f"Unknown image {image_id} in project {project_id}")
        cur_img = images[image_id]
        with self.transaction() as cur:
            cur.execute(
                """
                UPDATE assets
                SET micro_label = ?, approval_status = ?, scene_type = ?, visual_summary = ?, has_clear_face = ?
                WHERE project_id = ? AND image_id = ?
                """,
                (
                    cur_img.micro_label if micro_label is None else micro_label,
                    cur_img.approval_status if approval_status is None else approval_status,
                    cur_img.scene_type if scene_type is None else scene_type,
                    cur_img.visual_summary if visual_summary is None else visual_summary,
                    int(cur_img.has_clear_face if has_clear_face is None else has_clear_face),
                    project_id,
                    image_id,
                ),
            )
        return next(img for img in self.list_images(project_id) if img.image_id == image_id)

    def list_images(self, project_id: str) -> list[AssetImage]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM assets WHERE project_id = ? ORDER BY rowid ASC", (project_id,)
            ).fetchall()
        return [
            AssetImage(
                image_id=r["image_id"],
                project_id=r["project_id"],
                filename=r["filename"],
                file_path=r["file_path"],
                width=r["width"],
                height=r["height"],
                scene_type=r["scene_type"],
                visual_summary=r["visual_summary"],
                micro_label=r["micro_label"],
                nearby_caption_hint=r["nearby_caption_hint"],
                near_paragraph_index=r["near_paragraph_index"],
                approval_status=r["approval_status"],
                has_clear_face=bool(r["has_clear_face"]),
                extra=json.loads(r["extra_json"] or "{}"),
            )
            for r in rows
        ]

    # ------------------------------------------------------- Artifact Versions

    def save_artifact_version(
        self,
        *,
        project_id: str,
        channel: str,
        payload: dict[str, Any],
        status: ArtifactStatus = "DRAFT",
        created_by: CreatedBy = "MODEL",
        source_paragraph_ids: list[str] | None = None,
    ) -> ArtifactVersion:
        now = utc_now_iso()
        version_id = f"ver_{uuid4().hex[:12]}"
        source_ids = list(source_paragraph_ids or [])
        with self.transaction() as cur:
            prev = cur.execute(
                """
                SELECT version_id, version_no FROM artifact_versions
                WHERE project_id = ? AND channel = ?
                ORDER BY version_no DESC LIMIT 1
                """,
                (project_id, channel),
            ).fetchone()
            next_no = (prev["version_no"] + 1) if prev else 1
            parent_id = prev["version_id"] if prev else None
            cur.execute(
                "UPDATE artifact_versions SET is_active = 0 WHERE project_id = ? AND channel = ?",
                (project_id, channel),
            )
            cur.execute(
                """
                INSERT INTO artifact_versions (
                    version_id, project_id, channel, version_no, parent_version_id,
                    status, is_active, created_by, source_paragraph_ids_json, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (
                    version_id,
                    project_id,
                    channel,
                    next_no,
                    parent_id,
                    status,
                    created_by,
                    json.dumps(source_ids, ensure_ascii=False),
                    json.dumps(payload, ensure_ascii=False),
                    now,
                ),
            )
            if channel in ALL_CHANNELS:
                ledger_status: LedgerStatus = "PENDING_REVIEW" if status == "CONFIRMED" else "DRAFT"
                cur.execute(
                    "UPDATE publish_ledger SET status = ?, updated_at = ? WHERE project_id = ? AND channel = ? AND status IN ('DRAFT', 'PENDING_REVIEW')",
                    (ledger_status, now, project_id, channel),
                )
            cur.execute("UPDATE projects SET updated_at = ? WHERE project_id = ?", (now, project_id))
            self._insert_audit(
                cur,
                project_id,
                created_by,
                "ARTIFACT_SAVED",
                {"channel": channel, "version_no": next_no, "status": status},
                now,
            )
        ver = self.get_active_artifact(project_id, channel)
        assert ver is not None
        return ver

    def get_active_artifact(self, project_id: str, channel: str) -> ArtifactVersion | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM artifact_versions
                WHERE project_id = ? AND channel = ? AND is_active = 1
                LIMIT 1
                """,
                (project_id, channel),
            ).fetchone()
        return self._row_to_artifact(row) if row else None

    def list_artifact_history(self, project_id: str, channel: str) -> list[ArtifactVersion]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM artifact_versions
                WHERE project_id = ? AND channel = ?
                ORDER BY version_no DESC
                """,
                (project_id, channel),
            ).fetchall()
        return [self._row_to_artifact(r) for r in rows]

    # ---------------------------------------------------------- Publish Ledger

    def get_publish_ledger(self, project_id: str) -> list[PublishTask]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM publish_ledger WHERE project_id = ? ORDER BY rowid ASC",
                (project_id,),
            ).fetchall()
        return [
            PublishTask(
                project_id=r["project_id"],
                channel=r["channel"],
                status=r["status"],
                effect_id=r["effect_id"],
                failure_reason=r["failure_reason"],
                notes=r["notes"],
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    def update_publish_status(
        self,
        project_id: str,
        channel: str,
        *,
        status: LedgerStatus,
        failure_reason: str = "",
        notes: str = "",
    ) -> PublishTask:
        now = utc_now_iso()
        with self.transaction() as cur:
            cur.execute(
                """
                UPDATE publish_ledger
                SET status = ?, failure_reason = ?, notes = ?, updated_at = ?
                WHERE project_id = ? AND channel = ?
                """,
                (status, failure_reason, notes, now, project_id, channel),
            )
            if cur.rowcount == 0:
                raise KeyError(f"Unknown ledger entry {project_id}/{channel}")
            self._insert_audit(
                cur,
                project_id,
                "HUMAN",
                "LEDGER_UPDATED",
                {"channel": channel, "status": status, "failure_reason": failure_reason},
                now,
            )
        return next(t for t in self.get_publish_ledger(project_id) if t.channel == channel)

    # ---------------------------------------------------------- Export History

    def record_export(
        self,
        project_id: str,
        *,
        channel: str = "all",
        export_type: str,
        title: str,
        filename: str = "",
        download_url: str = "",
        file_path: str = "",
        size_bytes: int = 0,
        summary: str = "",
        meta: dict[str, Any] | None = None,
        export_id: str | None = None,
    ) -> dict[str, Any]:
        """Persist a real export/delivery record for a project."""

        if self.get_project(project_id) is None:
            raise KeyError(f"Unknown project: {project_id}")
        eid = export_id or f"exp_{uuid4().hex[:12]}"
        now = utc_now_iso()
        meta_obj = dict(meta or {})
        with self.transaction() as cur:
            cur.execute(
                """
                INSERT INTO export_history (
                    export_id, project_id, channel, export_type, title, filename,
                    download_url, file_path, size_bytes, summary, meta_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eid,
                    project_id,
                    str(channel or "all"),
                    str(export_type),
                    str(title),
                    str(filename),
                    str(download_url),
                    str(file_path),
                    int(size_bytes or 0),
                    str(summary),
                    json.dumps(meta_obj, ensure_ascii=False),
                    now,
                ),
            )
            self._insert_audit(
                cur,
                project_id,
                "HUMAN",
                "EXPORT_RECORDED",
                {
                    "export_id": eid,
                    "channel": str(channel or "all"),
                    "export_type": str(export_type),
                    "filename": str(filename),
                },
                now,
            )
        return {
            "export_id": eid,
            "project_id": project_id,
            "channel": str(channel or "all"),
            "export_type": str(export_type),
            "title": str(title),
            "filename": str(filename),
            "download_url": str(download_url),
            "size_bytes": int(size_bytes or 0),
            "summary": str(summary),
            "meta": meta_obj,
            "created_at": now,
        }

    def list_exports(
        self,
        project_id: str,
        *,
        channel: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List persisted exports for a project in reverse chronological order."""

        with self._lock:
            if channel:
                rows = self._conn.execute(
                    """
                    SELECT * FROM export_history
                    WHERE project_id = ? AND channel = ?
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                    """,
                    (project_id, channel, int(limit)),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM export_history
                    WHERE project_id = ?
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                    """,
                    (project_id, int(limit)),
                ).fetchall()
        return [
            {
                "export_id": r["export_id"],
                "project_id": r["project_id"],
                "channel": r["channel"],
                "export_type": r["export_type"],
                "title": r["title"],
                "filename": r["filename"],
                "download_url": r["download_url"],
                "size_bytes": int(r["size_bytes"] or 0),
                "summary": r["summary"],
                "meta": json.loads(r["meta_json"] or "{}"),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def get_export_record(self, project_id: str, export_id: str) -> dict[str, Any] | None:
        """Fetch an export history row including its stored file_path for downloading."""

        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM export_history WHERE project_id = ? AND export_id = ?",
                (project_id, export_id),
            ).fetchone()
        if r is None:
            return None
        return {
            "export_id": r["export_id"],
            "project_id": r["project_id"],
            "channel": r["channel"],
            "export_type": r["export_type"],
            "title": r["title"],
            "filename": r["filename"],
            "download_url": r["download_url"],
            "file_path": r["file_path"],
            "size_bytes": int(r["size_bytes"] or 0),
            "summary": r["summary"],
            "meta": json.loads(r["meta_json"] or "{}"),
            "created_at": r["created_at"],
        }

    # --------------------------------------------------------------- Telemetry

    def list_run_log_rows(self, episode_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM run_log WHERE episode_id = ? ORDER BY seq ASC", (episode_id,)
            ).fetchall()
        return [
            {
                "seq": r["seq"],
                "trace_id": r["trace_id"],
                "span_id": r["span_id"],
                "parent_span_id": r["parent_span_id"],
                "type": r["type"],
                "time": r["time"],
                "episode_id": r["episode_id"],
                "data": json.loads(r["data"]),
            }
            for r in rows
        ]

    def list_audit_events(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit_events WHERE project_id = ? ORDER BY rowid DESC",
                (project_id,),
            ).fetchall()
        return [
            {
                "event_id": r["event_id"],
                "project_id": r["project_id"],
                "actor": r["actor"],
                "action": r["action"],
                "detail": json.loads(r["detail_json"] or "{}"),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # ---------------------------------------------------------------- Helpers

    @staticmethod
    def _insert_audit(
        cur: sqlite3.Cursor,
        project_id: str,
        actor: str,
        action: str,
        detail: dict[str, Any],
        now: str,
    ) -> None:
        cur.execute(
            """
            INSERT INTO audit_events (event_id, project_id, actor, action, detail_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                f"aud_{uuid4().hex[:12]}",
                project_id,
                actor,
                action,
                json.dumps(detail, ensure_ascii=False),
                now,
            ),
        )

    @staticmethod
    def _row_to_project(r: sqlite3.Row) -> Project:
        return Project(
            project_id=r["project_id"],
            name=r["name"],
            input_mode=r["input_mode"],
            contains_patient_story=bool(r["contains_patient_story"]),
            overseas_authorized=bool(r["overseas_authorized"]),
            content_style=(r["content_style"] if "content_style" in r.keys() and r["content_style"] else "interview_journal"),
            preferred_xiumi_theme=r["preferred_xiumi_theme"],
            raw_title=r["raw_title"],
            raw_text=r["raw_text"],
            raw_paragraphs=json.loads(r["raw_paragraphs_json"] or "[]"),
            tables=[ExtractedTable(**t) for t in json.loads(r["tables_json"] or "[]")],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    @staticmethod
    def _row_to_artifact(r: sqlite3.Row) -> ArtifactVersion:
        return ArtifactVersion(
            version_id=r["version_id"],
            project_id=r["project_id"],
            channel=r["channel"],
            version_no=r["version_no"],
            parent_version_id=r["parent_version_id"],
            status=r["status"],
            is_active=bool(r["is_active"]),
            created_by=r["created_by"],
            source_paragraph_ids=json.loads(r["source_paragraph_ids_json"] or "[]"),
            payload=json.loads(r["payload_json"]),
            created_at=r["created_at"],
        )
