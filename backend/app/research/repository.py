from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any


class ResearchRepository:
    """Persistent backtest versions and blind-training decisions."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS backtest_runs (
                    id TEXT PRIMARY KEY,
                    strategy_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    start_date TEXT,
                    end_date TEXT,
                    parameters_json TEXT NOT NULL,
                    summary_json TEXT NOT NULL,
                    yearly_json TEXT NOT NULL,
                    signals_json TEXT NOT NULL DEFAULT
                        '{"items":[],"page":1,"pageSize":50,"total":0}'
                );
                CREATE INDEX IF NOT EXISTS idx_backtests_strategy_created
                    ON backtest_runs(strategy_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS training_sessions (
                    id TEXT PRIMARY KEY,
                    strategy_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    start_date TEXT,
                    end_date TEXT,
                    mode TEXT NOT NULL CHECK(mode IN ('random','chronological')),
                    seed INTEGER NOT NULL,
                    current_index INTEGER NOT NULL DEFAULT 0,
                    total_samples INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active'
                        CHECK(status IN ('active','completed'))
                );
                CREATE INDEX IF NOT EXISTS idx_training_strategy_created
                    ON training_sessions(strategy_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS training_decisions (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES training_sessions(id),
                    sample_id TEXT NOT NULL,
                    strategy_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    signal_date TEXT NOT NULL,
                    decision TEXT NOT NULL CHECK(decision IN ('buy','skip')),
                    confidence INTEGER NOT NULL CHECK(confidence BETWEEN 1 AND 5),
                    reasons_json TEXT NOT NULL,
                    risk_note TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    position_pct REAL,
                    created_at TEXT NOT NULL,
                    UNIQUE(session_id, sample_id)
                );
                CREATE INDEX IF NOT EXISTS idx_decisions_session
                    ON training_decisions(session_id, created_at);

                CREATE TABLE IF NOT EXISTS data_jobs (
                    id TEXT PRIMARY KEY,
                    dataset TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed')),
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    message TEXT NOT NULL DEFAULT '',
                    result_json TEXT
                );
                """
            )
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(backtest_runs)").fetchall()
            }
            if "signals_json" not in columns:
                connection.execute(
                    """
                    ALTER TABLE backtest_runs
                    ADD COLUMN signals_json TEXT NOT NULL
                    DEFAULT '{"items":[],"page":1,"pageSize":50,"total":0}'
                    """
                )

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")

    def save_backtest(
        self,
        *,
        strategy_id: str,
        start_date: str | None,
        end_date: str | None,
        parameters: dict[str, Any],
        summary: dict[str, Any],
        yearly: list[dict[str, Any]],
        signals: dict[str, Any],
    ) -> dict[str, Any]:
        run_id = uuid.uuid4().hex
        created_at = self._now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO backtest_runs(
                    id,strategy_id,created_at,start_date,end_date,
                    parameters_json,summary_json,yearly_json,signals_json
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (
                    run_id,
                    strategy_id,
                    created_at,
                    start_date,
                    end_date,
                    json.dumps(parameters, ensure_ascii=False),
                    json.dumps(summary, ensure_ascii=False),
                    json.dumps(yearly, ensure_ascii=False),
                    json.dumps(signals, ensure_ascii=False),
                ),
            )
        return {
            "runId": run_id,
            "strategyId": strategy_id,
            "createdAt": created_at,
            "startDate": start_date,
            "endDate": end_date,
            "parameters": parameters,
            "summary": summary,
            "yearly": yearly,
            "signals": signals,
        }

    def get_backtest(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM backtest_runs WHERE id=?", (run_id,)).fetchone()
        return self._backtest_row(row) if row else None

    def list_backtests(self, strategy_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM backtest_runs"
        parameters: tuple[object, ...] = ()
        if strategy_id:
            query += " WHERE strategy_id=?"
            parameters = (strategy_id,)
        query += " ORDER BY created_at DESC"
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._backtest_row(row) for row in rows]

    @staticmethod
    def _backtest_row(row: sqlite3.Row) -> dict[str, Any]:
        parameters = json.loads(row["parameters_json"])
        result = {
            "runId": row["id"],
            "strategyId": row["strategy_id"],
            "createdAt": row["created_at"],
            "startDate": row["start_date"],
            "endDate": row["end_date"],
            "parameters": parameters,
            "summary": json.loads(row["summary_json"]),
            "yearly": json.loads(row["yearly_json"]),
            "signals": json.loads(row["signals_json"]),
        }
        if "horizon" in parameters:
            result["horizon"] = parameters["horizon"]
        return result

    def create_session(
        self,
        *,
        strategy_id: str,
        start_date: str | None,
        end_date: str | None,
        mode: str,
        seed: int,
        total_samples: int,
    ) -> dict[str, Any]:
        session_id = uuid.uuid4().hex
        now = self._now()
        status = "completed" if total_samples == 0 else "active"
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO training_sessions(
                    id,strategy_id,created_at,updated_at,start_date,end_date,
                    mode,seed,current_index,total_samples,status
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    session_id,
                    strategy_id,
                    now,
                    now,
                    start_date,
                    end_date,
                    mode,
                    seed,
                    0,
                    total_samples,
                    status,
                ),
            )
        return self.get_session(session_id)  # type: ignore[return-value]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM training_sessions WHERE id=?", (session_id,)
            ).fetchone()
        if row is None:
            return None
        return {
            "sessionId": row["id"],
            "strategyId": row["strategy_id"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "startDate": row["start_date"],
            "endDate": row["end_date"],
            "mode": row["mode"],
            "seed": int(row["seed"]),
            "currentIndex": int(row["current_index"]),
            "total": int(row["total_samples"]),
            "status": row["status"],
        }

    def list_sessions(
        self, strategy_id: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        parameters: list[object] = []
        if strategy_id:
            clauses.append("strategy_id=?")
            parameters.append(strategy_id)
        if status:
            clauses.append("status=?")
            parameters.append(status)
        query = "SELECT id FROM training_sessions"
        if clauses:
            query += f" WHERE {' AND '.join(clauses)}"
        query += " ORDER BY updated_at DESC, created_at DESC"
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self.get_session(row["id"]) for row in rows]  # type: ignore[misc]

    def latest_session(self, strategy_id: str) -> dict[str, Any] | None:
        sessions = self.list_sessions(strategy_id=strategy_id)
        return sessions[0] if sessions else None

    def save_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        decision_id = uuid.uuid4().hex
        created_at = self._now()
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO training_decisions(
                        id,session_id,sample_id,strategy_id,symbol,signal_date,
                        decision,confidence,reasons_json,risk_note,note,position_pct,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        decision_id,
                        decision["sessionId"],
                        decision["sampleId"],
                        decision["strategyId"],
                        decision["symbol"],
                        decision["signalDate"],
                        decision["decision"],
                        decision["confidence"],
                        json.dumps(decision.get("reasons", []), ensure_ascii=False),
                        decision.get("riskNote", ""),
                        decision.get("note", ""),
                        decision.get("positionPct"),
                        created_at,
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise ValueError("当前训练样本已经锁定过判断") from error
        result = dict(decision)
        result.update({"decisionId": decision_id, "createdAt": created_at, "locked": True})
        result.pop("symbol", None)
        result.pop("strategyId", None)
        result.pop("signalDate", None)
        return result

    def get_decision(self, session_id: str, sample_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM training_decisions WHERE session_id=? AND sample_id=?",
                (session_id, sample_id),
            ).fetchone()
        return self._decision_row(row) if row else None

    def list_decisions(self, session_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM training_decisions WHERE session_id=? ORDER BY created_at,id",
                (session_id,),
            ).fetchall()
        return [self._decision_row(row) for row in rows]

    @staticmethod
    def _decision_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "decisionId": row["id"],
            "sessionId": row["session_id"],
            "sampleId": row["sample_id"],
            "decision": row["decision"],
            "confidence": int(row["confidence"]),
            "reasons": json.loads(row["reasons_json"]),
            "riskNote": row["risk_note"],
            "note": row["note"],
            "positionPct": row["position_pct"],
            "createdAt": row["created_at"],
            "locked": True,
        }

    def advance_session(self, session_id: str) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise KeyError("训练会话不存在")
        next_index = min(session["currentIndex"] + 1, session["total"])
        status = "completed" if next_index >= session["total"] else "active"
        with self._connect() as connection:
            connection.execute(
                "UPDATE training_sessions SET current_index=?,status=?,updated_at=? WHERE id=?",
                (next_index, status, self._now(), session_id),
            )
        return self.get_session(session_id)  # type: ignore[return-value]

    def create_data_job(self, dataset: str) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        created_at = self._now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO data_jobs(id,dataset,status,created_at) VALUES(?,?,?,?)",
                (job_id, dataset, "queued", created_at),
            )
        return self.get_data_job(job_id)  # type: ignore[return-value]

    def update_data_job(
        self,
        job_id: str,
        *,
        status: str,
        message: str = "",
        result: dict[str, Any] | None = None,
    ) -> None:
        now = self._now()
        started_at = now if status == "running" else None
        finished_at = now if status in {"completed", "failed"} else None
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE data_jobs
                SET status=?,message=?,result_json=?,
                    started_at=COALESCE(started_at,?),finished_at=COALESCE(?,finished_at)
                WHERE id=?
                """,
                (
                    status,
                    message,
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    started_at,
                    finished_at,
                    job_id,
                ),
            )

    def get_data_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM data_jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            return None
        return {
            "jobId": row["id"],
            "dataset": row["dataset"],
            "status": row["status"],
            "createdAt": row["created_at"],
            "startedAt": row["started_at"],
            "finishedAt": row["finished_at"],
            "message": row["message"],
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
        }
