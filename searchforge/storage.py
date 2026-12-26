from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import RunTrace, to_dict


class TraceStore:
    def __init__(self, path: str | Path = "searchforge.db"):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS runs (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id TEXT NOT NULL,
            recipe_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            trace_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS feedback (
            feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id TEXT NOT NULL,
            left_recipe TEXT NOT NULL,
            right_recipe TEXT NOT NULL,
            preference TEXT NOT NULL,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS batches (
            batch_id INTEGER PRIMARY KEY, mode TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pairs (
            pair_id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches,
            task_json TEXT NOT NULL, first_run INTEGER NOT NULL REFERENCES runs,
            second_run INTEGER NOT NULL REFERENCES runs, flipped INTEGER NOT NULL,
            vote_id INTEGER UNIQUE REFERENCES feedback
        );
        CREATE INDEX IF NOT EXISTS idx_pairs_batch ON pairs(batch_id);
        CREATE INDEX IF NOT EXISTS idx_runs_task ON runs(task_id);
        CREATE INDEX IF NOT EXISTS idx_feedback_task ON feedback(task_id);
        """)
        self.conn.commit()

    def save_trace(self, trace: RunTrace) -> int:
        payload = json.dumps(to_dict(trace), ensure_ascii=False)
        cur = self.conn.execute(
            "INSERT INTO runs(task_id, recipe_id, created_at, trace_json) VALUES (?, ?, ?, ?)",
            (
                trace.task_id,
                trace.recipe_id,
                datetime.now(timezone.utc).isoformat(),
                payload,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def add_feedback(
        self,
        task_id: str,
        left_recipe: str,
        right_recipe: str,
        preference: str,
        note: str = "",
    ) -> int:
        if preference not in {"left", "right", "tie"}:
            raise ValueError("preference must be left, right or tie")
        cur = self.conn.execute(
            "INSERT INTO feedback(task_id, left_recipe, right_recipe, preference, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                task_id,
                left_recipe,
                right_recipe,
                preference,
                note,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def feedback_summary(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT left_recipe, right_recipe, preference, COUNT(*) FROM feedback GROUP BY left_recipe, right_recipe, preference"
        ).fetchall()
        return [
            {
                "left_recipe": r[0],
                "right_recipe": r[1],
                "preference": r[2],
                "count": r[3],
            }
            for r in rows
        ]

    def close(self):
        self.conn.close()

    def save_batch(self, mode, pairs):
        """Atomically store both sides, including the task as it was at run time."""
        from secrets import randbelow

        now = datetime.now(timezone.utc).isoformat()
        with self.conn:
            batch = self.conn.execute(
                "INSERT INTO batches(mode,created_at) VALUES (?,?)", (mode, now)
            ).lastrowid
            for task, traces in pairs:
                ids = []
                for trace in traces:
                    cur = self.conn.execute(
                        "INSERT INTO runs(task_id,recipe_id,created_at,trace_json) VALUES (?,?,?,?)",
                        (
                            task.task_id,
                            trace.recipe_id,
                            now,
                            json.dumps(to_dict(trace), ensure_ascii=False),
                        ),
                    )
                    ids.append(cur.lastrowid)
                self.conn.execute(
                    "INSERT INTO pairs(batch_id,task_json,first_run,second_run,flipped) VALUES (?,?,?,?,?)",
                    (
                        batch,
                        json.dumps(to_dict(task), ensure_ascii=False),
                        *ids,
                        randbelow(2),
                    ),
                )
        return batch

    def batches(self):
        rows = self.conn.execute("""SELECT b.batch_id,b.created_at,b.mode,count(*),count(p.vote_id)
          FROM batches b JOIN pairs p ON p.batch_id=b.batch_id GROUP BY b.batch_id ORDER BY b.batch_id DESC""")
        return [
            {"id": i, "created_at": t, "mode": m, "size": n, "reviewed": v}
            for i, t, m, n, v in rows
        ]

    def pairs(self, *, batch_id=None, pair_id=None):
        col, key = (
            ("p.pair_id", pair_id) if pair_id is not None else ("p.batch_id", batch_id)
        )
        rows = self.conn.execute(
            """SELECT p.pair_id,p.task_json,a.trace_json,b.trace_json,p.flipped,
                           f.preference,f.note,p.batch_id,c.mode,f.created_at
                  FROM pairs p JOIN runs a ON a.run_id=p.first_run JOIN runs b ON b.run_id=p.second_run
                  JOIN batches c ON p.batch_id=c.batch_id LEFT JOIN feedback f ON p.vote_id=f.feedback_id
                  WHERE """
            + col
            + "=? ORDER BY p.pair_id",
            (key,),
        )
        for i, task, a, b, flip, pref, note, batch, mode, ts in rows:
            yield {
                "id": i,
                "task": json.loads(task),
                "traces": [json.loads(a), json.loads(b)],
                "flipped": bool(flip),
                "preference": pref,
                "note": note,
                "batch_id": batch,
                "mode": mode,
                "voted_at": ts,
            }

    def vote(self, pair_id, preference, note):
        if preference not in ("left", "right", "tie"):
            raise ValueError("invalid vote")
        now = datetime.now(timezone.utc).isoformat()
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            pair = next(self.pairs(pair_id=pair_id), None)
            if not pair:
                raise LookupError("unknown pair")
            if pair["preference"]:
                self.conn.execute(
                    """UPDATE feedback SET preference=?,note=?,created_at=?
                        WHERE feedback_id=(SELECT vote_id FROM pairs WHERE pair_id=?)""",
                    (preference, note, now, pair_id),
                )
            else:
                a, b = pair["traces"][::-1] if pair["flipped"] else pair["traces"]
                cur = self.conn.execute(
                    """INSERT INTO feedback(task_id,left_recipe,right_recipe,preference,note,created_at)
                         VALUES(?,?,?,?,?,?)""",
                    (
                        a["task_id"],
                        a["recipe_id"],
                        b["recipe_id"],
                        preference,
                        note,
                        now,
                    ),
                )
                self.conn.execute(
                    "UPDATE pairs SET vote_id=? WHERE pair_id=?",
                    (cur.lastrowid, pair_id),
                )
