from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class Task:
    task_id: str
    title: str
    query: str
    requirements: list[str]
    required_source_types: list[str]
    hidden_facets: list[str]
    as_of: str
    weights: dict[str, float]
    category: str = "其他"
    sequence: int = 0
    window_days: int = 90
    source_hints: list[str] = field(default_factory=list)
    conflict_checks: list[str] = field(default_factory=list)
    terms: dict[str, list[str]] = field(default_factory=dict)
    version: str = "custom"
    issue_query: str = ""


@dataclass
class SearchStage:
    provider: str
    query_suffix: str = ""
    max_results: int = 10


@dataclass
class Recipe:
    recipe_id: str
    description: str
    stages: list[SearchStage]
    max_queries: int = 20
    max_results: int = 40


@dataclass
class SearchResult:
    provider: str
    url: str
    title: str
    snippet: str
    source_type: str
    domain: str
    published_at: str
    claims: list[str] = field(default_factory=list)
    facets: list[str] = field(default_factory=list)
    stance: str = "neutral"
    evidence: list[EvidenceItem] = field(default_factory=list)
    retrieved_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    content_hash: str = ""
    parser_version: str = "searchforge-evidence-v1"


@dataclass
class EvidenceItem:
    claim: str
    quote: str
    facet: str = ""
    stance: str = "neutral"
    confidence: float = 0.0
    source_url: str = ""
    source_type: str = ""
    extracted_by: str = "heuristic"
    evidence_id: str = ""

    def __post_init__(self):
        if not self.evidence_id:
            raw = f"{self.source_url}|{self.facet}|{self.claim}|{self.quote}".encode()
            self.evidence_id = hashlib.sha256(raw).hexdigest()[:16]


@dataclass
class RunTrace:
    task_id: str
    recipe_id: str
    query_count: int
    result_count: int
    unique_result_count: int
    results: list[dict[str, Any]]
    score: dict[str, Any]
    judge: dict[str, Any]
    iterations: list[dict[str, Any]] = field(default_factory=list)


def task_from_dict(data: dict[str, Any]) -> Task:
    return Task(**data)


def recipe_from_dict(data: dict[str, Any]) -> Recipe:
    stages = [SearchStage(**stage) for stage in data["stages"]]
    return Recipe(
        recipe_id=data["recipe_id"],
        description=data["description"],
        stages=stages,
        max_queries=data.get("max_queries", 20),
        max_results=data.get("max_results", 40),
    )


def to_dict(value: Any) -> dict[str, Any]:
    return asdict(value)
