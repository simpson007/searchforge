from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from .adapters import SearchRegistry
from .evidence import EvidenceExtractor, enrich_results
from .fetcher import PageFetcher
from .models import Recipe, RunTrace, SearchResult, SearchStage, Task, to_dict
from .planner import AdaptivePlanner
from .scoring import score_results


def _dedupe(results: list[SearchResult]) -> list[SearchResult]:
    by_url = {}
    for result in results:
        if result.url and result.url not in by_url:
            by_url[result.url] = result
    return list(by_url.values())


def run_recipe(
    task: Task,
    recipe: Recipe,
    registry: SearchRegistry,
    extractor: EvidenceExtractor | None = None,
    fetcher: PageFetcher | None = None,
) -> RunTrace:
    raw: list[SearchResult] = []
    query_count = 0
    queries = []
    for stage in recipe.stages:
        if query_count >= recipe.max_queries or len(raw) >= recipe.max_results:
            break
        query_count += 1
        bounded = replace(
            stage, max_results=min(stage.max_results, recipe.max_results - len(raw))
        )
        results = registry.search(stage.provider, task, bounded)[: bounded.max_results]
        raw.extend(replace(r, snippet=r.snippet[:12000]) for r in results)
        queries.append(
            {
                "provider": stage.provider,
                "suffix": stage.query_suffix,
                "limit": bounded.max_results,
                "returned": len(results),
            }
        )
    unique = enrich_results(
        task, _dedupe(raw)[: recipe.max_results], extractor, fetcher
    )
    score = score_results(task, unique, query_count)
    return RunTrace(
        task_id=task.task_id,
        recipe_id=recipe.recipe_id,
        query_count=query_count,
        result_count=len(raw),
        unique_result_count=len(unique),
        results=[to_dict(result) for result in unique],
        score=score,
        judge={"mode": "not_run"},
        iterations=[
            {
                "round": 1,
                "queried_stages": [q["provider"] for q in queries],
                "queries": queries,
            }
        ],
    )


def run_adaptive(
    task: Task,
    recipe: Recipe,
    registry: SearchRegistry,
    max_rounds: int = 5,
    max_queries: int = 20,
    extractor: EvidenceExtractor | None = None,
    fetcher: PageFetcher | None = None,
) -> RunTrace:
    """Run a recipe, inspect uncovered facets, then add targeted searches."""
    planner = AdaptivePlanner()
    raw: list[SearchResult] = []
    attempted: set[str] = set()
    iterations: list[dict] = []
    query_count = 0
    stages: list[SearchStage] = list(recipe.stages)
    previous_missing = list(task.hidden_facets)

    for round_no in range(1, max_rounds + 1):
        before = len(raw)
        for stage in stages:
            if query_count >= max_queries or len(raw) >= recipe.max_results:
                break
            query_count += 1
            try:
                raw.extend(registry.search(stage.provider, task, stage))
            except KeyError as exc:
                iterations.append({"round": round_no, "provider_error": str(exc)})
        enriched = enrich_results(
            task, _dedupe(raw)[: recipe.max_results], extractor, fetcher
        )
        missing = planner.missing_facets(task, enriched)
        iterations.append(
            {
                "round": round_no,
                "queried_stages": [
                    stage.provider + ":" + stage.query_suffix for stage in stages
                ],
                "new_results": len(raw) - before,
                "missing_facets": missing,
            }
        )
        if planner.should_stop(previous_missing, missing, len(raw) - before, round_no):
            raw = enriched
            break
        previous_missing = missing
        stages = planner.next_stages(task, enriched, attempted)
        if not stages:
            raw = enriched
            break
        raw = enriched

    unique = _dedupe(raw)[: recipe.max_results]
    score = score_results(task, unique, query_count)
    return RunTrace(
        task_id=task.task_id,
        recipe_id=recipe.recipe_id + "+adaptive",
        query_count=query_count,
        result_count=len(raw),
        unique_result_count=len(unique),
        results=[to_dict(result) for result in unique],
        score=score,
        judge={
            "mode": "heuristic",
            "note": "Adaptive planner selected follow-up searches from uncovered facets.",
        },
        iterations=iterations,
    )


def save_trace(trace: RunTrace, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(to_dict(trace), ensure_ascii=False, indent=2), encoding="utf-8"
    )
