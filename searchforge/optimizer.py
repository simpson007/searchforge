from __future__ import annotations

from itertools import permutations

from .adapters import SearchRegistry
from .models import Recipe, RunTrace, SearchStage, Task
from .runner import run_adaptive


def candidate_recipes(recipe: Recipe, limit: int = 8) -> list[Recipe]:
    candidates = [recipe]
    stages = recipe.stages
    for index, order in enumerate(permutations(stages, min(len(stages), 3))):
        if index >= limit - 1:
            break
        candidates.append(Recipe(
            recipe_id=f"{recipe.recipe_id}-mutation-{index + 1}",
            description=f"Mutation of {recipe.recipe_id}: reordered initial stages",
            stages=list(order), max_queries=recipe.max_queries, max_results=recipe.max_results,
        ))
    return candidates[:limit]


def optimize(task: Task, recipe: Recipe, registry: SearchRegistry,
             max_rounds: int = 5, max_queries: int = 20) -> list[RunTrace]:
    traces = [run_adaptive(task, candidate, registry, max_rounds, max_queries) for candidate in candidate_recipes(recipe)]
    return sorted(traces, key=lambda trace: trace.score["total"], reverse=True)
