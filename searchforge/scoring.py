"""Score evidence coverage, not whether an advertised feature actually works."""

import re
from datetime import date

from .models import Task


def score_results(task: Task, results, query_count: int) -> dict:
    required = set(task.hidden_facets)
    sources = set(task.required_source_types)
    domains, types, claims, facets = set(), set(), set(), set()
    freshness = []
    as_of = date.fromisoformat(task.as_of)
    seen = set()
    for item in results:
        try:
            age = (as_of - date.fromisoformat(item.published_at)).days
        except (TypeError, ValueError):
            age = None
        if age is not None and age < 0:
            continue
        text = re.sub(r"\s+", "", item.snippet.casefold())
        if not text or text in seen:
            continue
        seen.add(text)
        valid = [
            e
            for e in item.evidence
            if e.facet in required and e.quote.strip() and e.quote in item.snippet
        ]
        if not valid:
            continue
        types.add(item.source_type)
        domains.add(item.domain)
        facets.update(e.facet for e in valid)
        # Only one unit per distinct excerpt, regardless of how often a model splits it.
        claims.update(re.sub(r"\s+", "", e.quote.casefold()) for e in valid)
        freshness.append(0 if age is None else max(0, 1 - age / (2 * task.window_days)))
    src = len(types & sources) / max(1, len(sources))
    metrics = {
        "richness": min(1, len(claims) / max(1, len(required))),
        "diversity": 0.6 * min(1, len(types) / max(1, len(sources)))
        + 0.4 * min(1, len(domains) / max(1, len(sources))),
        "coverage": len(facets) / max(1, len(required)),
        "freshness": sum(freshness) / max(1, len(freshness)),
    }
    denom = sum(task.weights.get(k, 0) for k in metrics) or 1
    total = sum(task.weights.get(k, 0) * v for k, v in metrics.items()) / denom
    return {
        **{k: round(v * 100, 2) for k, v in metrics.items()},
        "total": round(total * 100, 2),
        "source_type_coverage": round(src * 100, 2),
        "unique_claims": len(claims),
        "unique_domains": len(domains),
        "unique_source_types": len(types),
        "covered_facets": sorted(facets),
        "missing_facets": sorted(required - facets),
        "missing_source_types": sorted(sources - types),
    }
