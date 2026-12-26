"""Single-worker discovery runs, stored separately from fixed-budget comparisons."""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from threading import Lock
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .executor import engine_name, execute_plan
from .review import judges, review
from .sources import follow_up, keywords, organize, search
from .specs import plan
from .verify import SUITES


class Exploration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=3, max_length=1200)
    keywords: str = Field(default="", max_length=90, pattern=r"^[\p{L}\p{N} .+#_/-]*$")
    days: Literal[30, 60, 90, 180, 365] = 90
    suite: Literal["auto", "none", "json", "bigint", "pdf", "markdown", "schema"] = (
        "auto"
    )
    online: bool = False
    dual: bool = False
    adaptive: bool = False
    engine: Literal["local", "docker"] = "local"

    @model_validator(mode="after")
    def validate_mode(self):
        if (self.dual or self.adaptive) and not self.online:
            raise ValueError("Review and follow-up require live evidence")
        return self


def build_plan(body):
    try:
        spec = plan(body.query, body.suite)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return spec


def conclusion(v, spec):
    if not v:
        return "只整理了检索材料，尚无性能结论。"
    if v.get("blocked"):
        return "验证环境未就绪，本次没有实测结论。"
    passed = [r for r in v["rows"] if r["status"] == "passed"]
    if not passed:
        if all(r["status"] == "missing" for r in v["rows"]):
            return "未安装匹配的实现，暂无可比较结果。"
        return "本轮没有实现通过全部已测条件。"
    first = passed[0]
    if len(passed) == 1:
        result = first["package"] + " 是唯一通过已测条件的实现。"
    elif passed[0]["value_ms"] == passed[1]["value_ms"]:
        result = "有多个实现并列通过，耗时最低值相同。"
    else:
        result = f"在 {len(passed)} 个通过项中，{first['package']} 的 {('P95' if spec['metric'] == 'p95' else 'P50')} 最低（{first['value_ms']:.3f} ms）。"
    if spec["warnings"]:
        result += "仍有未覆盖条件，暂不做整体推荐。"
    return result


def reconcile(projects, review, verification):
    """Local correctness gates model choices. Never promote a search hit to a test."""
    rows = {r["repo"]: r for r in verification["rows"]} if verification else {}
    picked = {o["choice"] for o in review["opinions"] if o.get("choice")}
    for p in projects:
        r = rows.get(p["repo"])
        p["test"] = r["status"] if r else "untested"
        p["nominated"] = p["repo"] in picked
    passed = [r for r in rows.values() if r["status"] == "passed"]
    return {
        "measured_best": passed[0]["repo"]
        if len(passed) > 1
        and passed[0].get("value_ms", passed[0]["median_ms"])
        < passed[1].get("value_ms", passed[1]["median_ms"])
        else None,
        "rejected": sorted(
            p for p in picked if rows.get(p, {}).get("status") == "failed"
        ),
        "unverified": sorted(
            p for p in picked if rows.get(p, {}).get("status") in (None, "missing")
        ),
        "found": sum(bool(p["refs"]) for p in projects),
        "tested": sum(
            bool(p["refs"]) and p["test"] in ("passed", "failed") for p in projects
        ),
    }


def initialize(db):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS explorations(
            id INTEGER PRIMARY KEY, created TEXT NOT NULL, state TEXT NOT NULL,
            request TEXT NOT NULL, result TEXT NOT NULL DEFAULT '{}')""")
        conn.execute(
            "UPDATE explorations SET state='interrupted' WHERE state IN ('queued','searching','judging','testing','following','rejudging')"
        )


def router(db):
    api = APIRouter(prefix="/api/explore")
    lock = Lock()

    @api.get("")
    def history():
        with closing(sqlite3.connect(db)) as conn:
            runs = conn.execute(
                "SELECT id,created,state,request FROM explorations ORDER BY id DESC LIMIT 50"
            ).fetchall()
        return {
            "suites": {
                k: {"name": v[0], "description": v[1]} for k, v in SUITES.items()
            },
            "models": [c.model for c in judges()],
            "runs": [
                {"id": i, "created": t, "state": s, "request": json.loads(q)}
                for i, t, s, q in runs
            ],
        }

    @api.post("/preview")
    def preview(body: Exploration):
        spec = build_plan(body)
        return {
            "spec": spec,
            "engine": engine_name(body.engine) if spec else None,
            "keywords": keywords(
                body.query, body.keywords, spec["suite"] if spec else "none"
            )
            if body.online
            else None,
        }

    @api.get("/{run_id}")
    def lookup(run_id: int):
        with closing(sqlite3.connect(db)) as conn:
            row = conn.execute(
                "SELECT created,state,request,result FROM explorations WHERE id=?",
                (run_id,),
            ).fetchone()
        if not row:
            raise HTTPException(404, "探索记录不存在")
        return dict(
            id=run_id,
            created=row[0],
            state=row[1],
            request=json.loads(row[2]),
            **json.loads(row[3]),
        )

    @api.get("/{run_id}/export")
    def export(run_id: int):
        return JSONResponse(
            lookup(run_id),
            headers={
                "Content-Disposition": f'attachment; filename="exploration-{run_id}.json"'
            },
        )

    def execute(run_id, body, now, clients, spec):
        result = {}

        def save(state):
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute(
                    "UPDATE explorations SET state=?,result=? WHERE id=?",
                    (state, json.dumps(result, ensure_ascii=False), run_id),
                )

        try:
            suite = spec["suite"] if spec else "none"
            result["spec"] = spec
            q = keywords(body.query, body.keywords, suite)
            result.update(
                suite=suite,
                keywords=q,
                logs=[],
                review={"status": "off", "opinions": []},
            )
            raw = []
            if body.online:
                save("searching")
                result["logs"], raw = search(q, body.days, suite, now.date())
            projects, evidence = organize(raw, suite, now.date(), body.days)
            result.update(projects=projects, evidence=evidence)
            if body.dual:
                save("judging")
                result["review"] = review(body.query, projects, evidence, clients)
            if suite != "none":
                save("testing")
            v = result["verification"] = execute_plan(spec, body.engine)
            if body.adaptive:
                save("following")
                reason, logs, extra = follow_up(
                    q, body.days, now.date(), projects, v, result["review"]
                )
                first = len(evidence)
                projects, evidence = organize(raw + extra, suite, now.date(), body.days)
                result["logs"].extend(logs)
                result.update(
                    projects=projects,
                    evidence=evidence,
                    follow_up={
                        "reason": reason,
                        "before": first,
                        "added": len(evidence) - first,
                        "calls": len(logs),
                        "ids": [e["id"] for e in evidence[first:]],
                    },
                )
                if body.dual and len(evidence) > first:
                    result["first_review"] = result["review"]
                    save("rejudging")
                    result["review"] = review(body.query, projects, evidence, clients)
            result["conclusion"] = conclusion(v, spec)
            result["decision"] = reconcile(
                projects, result["review"], result["verification"]
            )
            errors = [row["error"] for row in result["logs"] if row["error"]]
            state = "done"
            if (
                errors
                or result["review"]["status"] == "incomplete"
                or (
                    v
                    and (
                        v.get("blocked")
                        or all(r["status"] == "missing" for r in v["rows"])
                    )
                )
            ):
                state = "partial"
            if body.online and not evidence:
                state = "partial" if result["verification"] else "empty"
            result["finished"] = datetime.now(timezone.utc).isoformat()
            save(state)
        except Exception:
            logging.getLogger(__name__).exception("Exploration %s failed", run_id)
            save("failed")
        finally:
            lock.release()

    @api.post("", status_code=202)
    def start(body: Exploration, tasks: BackgroundTasks):
        clients = judges() if body.dual else []
        if body.dual and not clients:
            raise HTTPException(409, "需要配置两组独立的模型服务")
        spec = build_plan(body)
        if not body.online and not spec:
            raise HTTPException(422, "没有匹配的本地用例。请选择测试或开启公开搜索。")
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "已有探索在运行，请在最近探索中查看进度")
        try:
            now = datetime.now(timezone.utc)
            with closing(sqlite3.connect(db)) as conn, conn:
                run_id = conn.execute(
                    "INSERT INTO explorations(created,state,request) VALUES (?,'queued',?)",
                    (now.isoformat(), body.model_dump_json()),
                ).lastrowid
            tasks.add_task(execute, run_id, body, now, clients, spec)
            return {"id": run_id}
        except Exception:
            lock.release()
            raise

    return api
