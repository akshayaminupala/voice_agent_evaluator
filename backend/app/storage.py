"""Persistence. artifacts/ holds the durable, reviewable files; SQLite is an index rebuilt from them."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, experiment_id TEXT, config TEXT, kind TEXT, created_at TEXT, manifest TEXT);
CREATE TABLE IF NOT EXISTS traces (trace_id TEXT PRIMARY KEY, run_id TEXT REFERENCES runs, scenario_id TEXT, repeat INTEGER, doc TEXT);
CREATE TABLE IF NOT EXISTS results (trace_id TEXT REFERENCES traces, kind TEXT, version TEXT, created_at TEXT, doc TEXT,
                                    PRIMARY KEY (trace_id, kind, version));
CREATE TABLE IF NOT EXISTS labels (id INTEGER PRIMARY KEY AUTOINCREMENT, trace_id TEXT, reviewer TEXT, verdict TEXT, reason TEXT,
                                   rubric_version TEXT, created_at TEXT, UNIQUE (trace_id, reviewer, created_at));
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=1) + "\n")
    temporary.replace(path)


class Store:
    """`results` holds both evaluator kinds: 'score' (deterministic) and 'judgment' (model). Versions are never overwritten."""

    def __init__(self, db_path: Path | None = None, artifacts: Path | None = None) -> None:
        self.db_path, self.artifacts = db_path or config.DB_PATH, artifacts or config.ARTIFACTS
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def _rows(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        with self._connect() as db:
            return db.execute(sql, args).fetchall()

    def _execute(self, sql: str, *args: Any) -> None:
        with self._connect() as db:
            db.execute(sql, args)

    def _run_dir(self, run_id: str) -> Path:
        return self.artifacts / "runs" / run_id

    # --- runs and traces
    def save_run(self, manifest: dict[str, Any], files: bool = True) -> None:
        if files:
            write_json(self._run_dir(manifest["run_id"]) / "manifest.json", manifest)
        self._execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?)", manifest["run_id"], manifest["experiment_id"],
                      manifest["config"], manifest["kind"], manifest["created_at"], json.dumps(manifest))

    def save_trace(self, trace: dict[str, Any], files: bool = True) -> None:
        path = self._run_dir(trace["run_id"]) / "traces" / f"{trace['trace_id']}.json"
        if files:
            if path.exists():
                raise FileExistsError(f"refusing to overwrite raw trace {trace['trace_id']}")
            write_json(path, trace)
        self._execute("INSERT OR IGNORE INTO traces VALUES (?,?,?,?,?)", trace["trace_id"], trace["run_id"],
                      trace["scenario_id"], trace["repeat"], json.dumps(trace))

    def runs(self) -> list[dict[str, Any]]:
        return [json.loads(r["manifest"]) for r in self._rows("SELECT manifest FROM runs ORDER BY created_at DESC, run_id")]

    def run(self, run_id: str) -> dict[str, Any] | None:
        rows = self._rows("SELECT manifest FROM runs WHERE run_id=?", run_id)
        return json.loads(rows[0]["manifest"]) if rows else None

    def traces(self, run_id: str) -> list[dict[str, Any]]:
        return [json.loads(r["doc"]) for r in self._rows("SELECT doc FROM traces WHERE run_id=? ORDER BY scenario_id, repeat", run_id)]

    def trace(self, trace_id: str) -> dict[str, Any] | None:
        rows = self._rows("SELECT doc FROM traces WHERE trace_id=?", trace_id)
        return json.loads(rows[0]["doc"]) if rows else None

    # --- evaluator results
    def save_result(self, run_id: str, trace_id: str, kind: str, version: str, doc: dict[str, Any], files: bool = True) -> None:
        if files:
            write_json(self._run_dir(run_id) / f"{kind}s" / version / f"{trace_id}.json", doc)
        self._execute("INSERT OR REPLACE INTO results VALUES (?,?,?,?,?)", trace_id, kind, version, now(), json.dumps(doc))

    def results(self, trace_id: str, kind: str) -> list[dict[str, Any]]:
        """Oldest version first."""
        return [{"version": r["version"], **json.loads(r["doc"])} for r in self._rows(
            "SELECT version, doc FROM results WHERE trace_id=? AND kind=? ORDER BY version", trace_id, kind)]

    def latest(self, kind: str) -> dict[str, dict[str, Any]]:
        rows = self._rows("SELECT trace_id, version, doc FROM results WHERE kind=? ORDER BY version", kind)
        return {r["trace_id"]: {"version": r["version"], **json.loads(r["doc"])} for r in rows}

    # --- human labels (append-only)
    def add_label(self, trace_id: str, reviewer: str, verdict: str, reason: str, rubric_version: str) -> None:
        self._execute("INSERT INTO labels (trace_id, reviewer, verdict, reason, rubric_version, created_at) VALUES (?,?,?,?,?,?)",
                      trace_id, reviewer, verdict, reason, rubric_version, now())
        write_json(self.artifacts / "calibration" / "human_labels.json", self.labels())

    def labels(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._rows(
            "SELECT trace_id, reviewer, verdict, reason, rubric_version, created_at FROM labels ORDER BY id")]

    # --- loading saved artifacts into an empty or stale database
    def sync(self) -> None:
        for manifest_path in sorted((self.artifacts / "runs").glob("*/manifest.json")):
            manifest = json.loads(manifest_path.read_text())
            self.save_run(manifest, files=False)
            have = {(r["trace_id"], "trace", "") for r in self._rows("SELECT trace_id FROM traces WHERE run_id=?", manifest["run_id"])}
            have |= {tuple(r) for r in self._rows("SELECT trace_id, kind, version FROM results")}
            for path in (manifest_path.parent / "traces").glob("*.json"):
                if (path.stem, "trace", "") not in have:
                    self.save_trace(json.loads(path.read_text()), files=False)
            for kind in ("score", "judgment"):
                for path in (manifest_path.parent / f"{kind}s").glob("*/*.json"):
                    if (path.stem, kind, path.parent.name) not in have:
                        self.save_result(manifest["run_id"], path.stem, kind, path.parent.name, json.loads(path.read_text()), files=False)
        labels = self.artifacts / "calibration" / "human_labels.json"
        if labels.exists():
            for l in json.loads(labels.read_text()):
                self._execute("INSERT OR IGNORE INTO labels (trace_id, reviewer, verdict, reason, rubric_version, created_at) "
                              "VALUES (?,?,?,?,?,?)",
                              l["trace_id"], l["reviewer"], l["verdict"], l["reason"], l["rubric_version"], l["created_at"])
