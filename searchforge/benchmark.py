from __future__ import annotations

import json
import math
import re
from datetime import date
from pathlib import Path

from .models import task_from_dict

PKG = Path(__file__).resolve().parent
ROOT = PKG if (PKG / "tasks").is_dir() else PKG.parent


def validate_task(path: str | Path) -> list[str]:
    try:
        task = task_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
        date.fromisoformat(task.as_of)
        if (
            not re.fullmatch("[a-z0-9_-]+", task.task_id)
            or not task.title.strip()
            or not task.query.strip()
        ):
            return ["invalid task identification"]
        for values, minimum in [
            (task.requirements, 4),
            (task.hidden_facets, 4),
            (task.required_source_types, 3),
        ]:
            if (
                not isinstance(values, list)
                or len(set(values)) != len(values)
                or len(values) < minimum
                or not all(x.strip() for x in values)
            ):
                return ["invalid or duplicate requirements, facets or source types"]
        if not (0 < task.window_days <= 365):
            return ["invalid freshness window"]
        if task.version != "custom":
            if (
                len(task.source_hints) < 2
                or len(task.conflict_checks) < 2
                or not task.category
                or task.sequence < 1
            ):
                return ["missing source/contradiction metadata"]
            if set(task.terms) != set(task.hidden_facets) or any(
                not isinstance(v, list) or not v or not all(t.strip() for t in v)
                for v in task.terms.values()
            ):
                return ["incomplete facet vocabulary"]
        if (
            not task.weights
            or not all(math.isfinite(w) and w >= 0 for w in task.weights.values())
            or not math.isclose(sum(task.weights.values()), 1)
        ):
            return ["invalid weights"]
    except (TypeError, ValueError, AttributeError, OSError) as e:
        return [str(e)]
    return []


def validate_tasks(directory: str | Path) -> dict[str, list[str]]:
    paths = sorted(Path(directory).glob("*.json"))
    if not paths:
        return {str(directory): ["no tasks found"]}
    errors, ids = {}, set()
    for path in paths:
        issues = validate_task(path)
        if not issues:
            key = json.loads(path.read_text(encoding="utf-8"))["task_id"]
            if key in ids:
                issues.append("duplicate task id")
            ids.add(key)
        if issues:
            errors[path.name] = issues
    return errors
