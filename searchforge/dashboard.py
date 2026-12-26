"""Local, single-reviewer benchmark workbench. No remote calls on startup."""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager, closing
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import discovery
from .adapters import build_default_registry, build_live_registry
from .benchmark import ROOT, validate_tasks
from .models import recipe_from_dict, task_from_dict, to_dict
from .runner import run_recipe
from .storage import TraceStore

WEB = Path(__file__).parent / "web"


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["offline", "live"] = "offline"
    task_ids: list[str] = Field(min_length=1, max_length=30)


class Vote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preference: Literal["left", "right", "tie"]
    note: str = Field(default="", max_length=500)


def catalog():
    errors = validate_tasks(ROOT / "tasks")
    if errors:
        raise ValueError(errors)
    tasks = [
        task_from_dict(json.loads(p.read_text(encoding="utf-8")))
        for p in (ROOT / "tasks").glob("*.json")
    ]
    return {t.task_id: t for t in sorted(tasks, key=lambda t: t.sequence)}


def winner(pair):
    pref = pair["preference"]
    if pref in (None, "tie"):
        return pref
    index = int(pref == "right") ^ int(pair["flipped"])
    return pair["traces"][index]["recipe_id"]


def create_app(db=None):
    db = db or os.getenv("SEARCHFORGE_DB", "searchforge.db")
    tasks = catalog()
    recipes = [
        recipe_from_dict(
            json.loads((ROOT / "recipes" / name).read_text(encoding="utf-8"))
        )
        for name in ("broad_first.json", "community_first.json")
    ]
    if len({(r.max_queries, r.max_results) for r in recipes}) != 1:
        raise ValueError("Comparison requires equal budgets")
    lock = Lock()

    def live_ready():
        return os.getenv("SEARCHFORGE_ENABLE_LIVE") == "1" and all(
            os.getenv(k)
            for k in ("SEARCHFORGE_EXA_API_KEY", "SEARCHFORGE_TAVILY_API_KEY")
        )

    def execute(ids, mode):
        reg = build_default_registry() if mode == "offline" else build_live_registry()
        pairs = []
        for key in ids:
            task = tasks[key]
            traces = [run_recipe(task, r, reg) for r in recipes]
            pairs.append((task, traces))
        with closing(TraceStore(db)) as store:
            return store.save_batch(mode, pairs)

    @asynccontextmanager
    async def lifespan(app):
        with closing(TraceStore(db)) as store:
            if not store.batches():
                execute(list(tasks), "offline")
        discovery.initialize(db)
        yield

    api = FastAPI(title="SearchForge", version="0.6.0", lifespan=lifespan)
    api.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @api.middleware("http")
    async def local_writes(request: Request, call_next):
        if request.method == "POST":
            origin = request.headers.get("origin")
            if origin and origin != str(request.base_url).rstrip("/"):
                return JSONResponse({"detail": "仅允许同源提交"}, status_code=403)
            if (
                request.headers.get("content-type", "").split(";")[0]
                != "application/json"
            ):
                return JSONResponse({"detail": "需要 JSON"}, status_code=415)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @api.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB / "index.html")

    @api.get("/api/tasks")
    def list_tasks():
        return {
            "tasks": [to_dict(t) for t in tasks.values()],
            "recipes": [to_dict(r) for r in recipes],
            "live": live_ready(),
        }

    @api.get("/api/batches")
    def batches():
        with closing(TraceStore(db)) as store:
            return store.batches()

    @api.post("/api/batches", status_code=201)
    def launch(body: BatchRequest):
        if (
            len(set(body.task_ids)) != len(body.task_ids)
            or not set(body.task_ids) <= tasks.keys()
        ):
            raise HTTPException(422, "题目不存在或重复")
        if body.mode == "live" and (not live_ready() or len(body.task_ids) != 1):
            raise HTTPException(409, "联网评测需要启用服务端凭据，且每次仅运行一题")
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "已有评测在运行")
        try:
            return {"id": execute(body.task_ids, body.mode)}
        except Exception as exc:
            if body.mode == "offline":
                raise
            raise HTTPException(
                502, "搜索源请求失败，本批次未保存，请检查网络、凭据和配额。"
            ) from exc
        finally:
            lock.release()

    @api.get("/api/batches/{batch_id}")
    def results(batch_id: int):
        with closing(TraceStore(db)) as store:
            rows = [
                {
                    "id": p["id"],
                    "task": p["task"],
                    "scores": [t["score"] for t in p["traces"]],
                    "winner": winner(p),
                    "sources": sum(t["unique_result_count"] for t in p["traces"]),
                }
                for p in store.pairs(batch_id=batch_id)
            ]
        if not rows:
            raise HTTPException(404, "未找到批次")
        return rows

    def get_pair(pair_id):
        with closing(TraceStore(db)) as store:
            p = next(store.pairs(pair_id=pair_id), None)
        if p is None:
            raise HTTPException(404, "未找到该对比")
        return p

    @api.get("/api/pairs/{pair_id}")
    def detail(pair_id: int):
        p = get_pair(pair_id)
        data = {k: p[k] for k in ("id", "task", "traces", "mode", "batch_id")}
        return dict(**data, winner=winner(p))

    @api.get("/api/pairs/{pair_id}/blind")
    def blind(pair_id: int):
        p = get_pair(pair_id)
        sides = p["traces"][::-1] if p["flipped"] else p["traces"]
        # Never transmit recipe metadata or automatic scores in the blind response.
        return {
            "id": p["id"],
            "batch_id": p["batch_id"],
            "title": p["task"]["title"],
            "query": p["task"]["query"],
            "mode": p["mode"],
            "sides": [
                sorted(
                    [
                        {"date": r["published_at"], "text": r["snippet"][:1500]}
                        for r in t["results"]
                    ],
                    key=lambda r: r["date"],
                    reverse=True,
                )
                for t in sides
            ],
            "preference": p["preference"],
            "note": p["note"],
            "winner": winner(p),
        }

    @api.post("/api/pairs/{pair_id}/feedback")
    def vote(pair_id: int, body: Vote):
        with closing(TraceStore(db)) as store:
            try:
                store.vote(pair_id, body.preference, body.note.strip())
            except LookupError:
                raise HTTPException(404, "未找到该对比")
        return {"saved": True}

    @api.get("/api/batches/{batch_id}/export")
    def export(batch_id: int):
        with closing(TraceStore(db)) as store:
            rows = list(store.pairs(batch_id=batch_id))
        if not rows:
            raise HTTPException(404, "未找到批次")
        for p in rows:
            p["winner"] = winner(p)
        return JSONResponse(
            rows,
            headers={
                "Content-Disposition": f'attachment; filename="searchforge-{batch_id}.json"'
            },
        )

    api.include_router(discovery.router(db))
    api.mount("/assets", StaticFiles(directory=WEB), name="assets")
    return api


app = create_app()
