from __future__ import annotations

import argparse
import json
from pathlib import Path

from .adapters import build_default_registry, build_live_registry
from .benchmark import ROOT, validate_tasks
from .evidence import build_evidence_extractor
from .fetcher import PageFetcher
from .judges import build_judge
from .models import recipe_from_dict, task_from_dict
from .optimizer import optimize
from .report import render_trace_html
from .runner import run_adaptive, run_recipe, save_trace
from .storage import TraceStore


def _load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _run(
    task_path: str,
    recipe_path: str,
    live: bool = False,
    evidence: str = "heuristic",
    fetch_pages: bool = False,
):
    task = task_from_dict(_load(task_path))
    recipe = recipe_from_dict(_load(recipe_path))
    return run_recipe(
        task,
        recipe,
        build_live_registry() if live else build_default_registry(),
        extractor=build_evidence_extractor(evidence),
        fetcher=PageFetcher() if fetch_pages else None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="searchforge")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list-tasks")
    sub.add_parser("list-recipes")
    run = sub.add_parser("run")
    run.add_argument("--task", required=True)
    run.add_argument("--recipe", required=True)
    run.add_argument("--out", default=None)
    run.add_argument("--live", action="store_true", help="Use configured live adapters")
    run.add_argument("--fetch-pages", action="store_true")
    run.add_argument("--evidence", choices=["heuristic", "llm"], default="heuristic")
    compare = sub.add_parser("compare")
    compare.add_argument("--task", required=True)
    compare.add_argument("--recipes", nargs="+", required=True)
    compare.add_argument("--out-dir", default="runs")
    compare.add_argument(
        "--live", action="store_true", help="Use configured live adapters"
    )
    compare.add_argument("--judge", choices=["heuristic", "llm"], default="heuristic")
    compare.add_argument("--fetch-pages", action="store_true")
    compare.add_argument(
        "--evidence", choices=["heuristic", "llm"], default="heuristic"
    )
    adaptive = sub.add_parser("adaptive")
    adaptive.add_argument("--task", required=True)
    adaptive.add_argument("--recipe", required=True)
    adaptive.add_argument(
        "--live", action="store_true", help="Use configured live adapters"
    )
    adaptive.add_argument("--max-rounds", type=int, default=5)
    adaptive.add_argument("--max-queries", type=int, default=20)
    adaptive.add_argument("--out", default=None)
    adaptive.add_argument("--fetch-pages", action="store_true")
    adaptive.add_argument(
        "--evidence", choices=["heuristic", "llm"], default="heuristic"
    )
    feedback = sub.add_parser("feedback")
    feedback.add_argument("--db", default="searchforge.db")
    feedback.add_argument("--task", required=True)
    feedback.add_argument("--left", required=True)
    feedback.add_argument("--right", required=True)
    feedback.add_argument(
        "--preference", choices=["left", "right", "tie"], required=True
    )
    feedback.add_argument("--note", default="")
    summary = sub.add_parser("feedback-summary")
    summary.add_argument("--db", default="searchforge.db")
    report = sub.add_parser("report")
    report.add_argument("--trace", required=True)
    report.add_argument("--out", required=True)
    validate = sub.add_parser("validate-benchmark")
    validate.add_argument("--tasks-dir", default=str(ROOT / "tasks"))
    optimize_cmd = sub.add_parser("optimize")
    optimize_cmd.add_argument("--task", required=True)
    optimize_cmd.add_argument("--recipe", required=True)
    optimize_cmd.add_argument("--live", action="store_true")
    optimize_cmd.add_argument("--max-rounds", type=int, default=5)
    optimize_cmd.add_argument("--max-queries", type=int, default=20)
    optimize_cmd.add_argument("--out-dir", default="runs/optimization")
    args = parser.parse_args(argv)
    root = ROOT
    if args.command == "list-tasks":
        for path in sorted((root / "tasks").glob("*.json")):
            print(path.name)
        return 0
    if args.command == "list-recipes":
        for path in sorted((root / "recipes").glob("*.json")):
            print(path.name)
        return 0
    if args.command == "run":
        trace = _run(args.task, args.recipe, args.live, args.evidence, args.fetch_pages)
        if args.out:
            save_trace(trace, args.out)
        print(
            json.dumps(
                {"recipe": trace.recipe_id, "score": trace.score},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.command == "compare":
        traces = [
            _run(args.task, recipe_path, args.live, args.evidence, args.fetch_pages)
            for recipe_path in args.recipes
        ]
        pairwise_judge = None
        if len(traces) >= 2:
            task = task_from_dict(_load(args.task))
            judge = build_judge(args.judge)
            pairwise_judge = judge.compare(task, traces[0], traces[1])
            traces[0].judge = pairwise_judge
        traces.sort(key=lambda t: t.score["total"], reverse=True)
        out_dir = Path(args.out_dir)
        for trace in traces:
            save_trace(trace, out_dir / f"{trace.recipe_id}.json")
        print(f"Task: {traces[0].task_id}")
        print("Rank  Recipe                    Total  Rich  Div  Fresh  Cover")
        for i, trace in enumerate(traces, 1):
            score = trace.score
            print(
                f"{i:<5}{trace.recipe_id:<26}{score['total']:>5.1f}  {score['richness']:>4.0f}  {score['diversity']:>3.0f}  {score['freshness']:>5.0f}  {score['coverage']:>5.0f}"
            )
        print(f"Traces written to {out_dir}")
        if pairwise_judge is not None:
            print("Pairwise judge:", json.dumps(pairwise_judge, ensure_ascii=False))
        return 0
    if args.command == "adaptive":
        task = task_from_dict(_load(args.task))
        recipe = recipe_from_dict(_load(args.recipe))
        trace = run_adaptive(
            task,
            recipe,
            build_live_registry() if args.live else build_default_registry(),
            args.max_rounds,
            args.max_queries,
            extractor=build_evidence_extractor(args.evidence),
            fetcher=PageFetcher() if args.fetch_pages else None,
        )
        if args.out:
            save_trace(trace, args.out)
        print(
            json.dumps(
                {
                    "recipe": trace.recipe_id,
                    "score": trace.score,
                    "iterations": trace.iterations,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.command == "feedback":
        store = TraceStore(args.db)
        feedback_id = store.add_feedback(
            args.task, args.left, args.right, args.preference, args.note
        )
        store.close()
        print(json.dumps({"feedback_id": feedback_id}, ensure_ascii=False))
        return 0
    if args.command == "feedback-summary":
        store = TraceStore(args.db)
        print(json.dumps(store.feedback_summary(), ensure_ascii=False, indent=2))
        store.close()
        return 0
    if args.command == "report":
        render_trace_html(args.trace, args.out)
        print(args.out)
        return 0
    if args.command == "validate-benchmark":
        errors = validate_tasks(args.tasks_dir)
        print(
            json.dumps(
                {"valid": not errors, "errors": errors}, ensure_ascii=False, indent=2
            )
        )
        return 0 if not errors else 2
    if args.command == "optimize":
        task = task_from_dict(_load(args.task))
        recipe = recipe_from_dict(_load(args.recipe))
        registry = build_live_registry() if args.live else build_default_registry()
        traces = optimize(task, recipe, registry, args.max_rounds, args.max_queries)
        out_dir = Path(args.out_dir)
        for trace in traces:
            save_trace(trace, out_dir / f"{trace.recipe_id}.json")
        print(
            json.dumps(
                [
                    {
                        "recipe": trace.recipe_id,
                        "score": trace.score["total"],
                        "coverage": trace.score["coverage"],
                    }
                    for trace in traces
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
