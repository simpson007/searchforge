from __future__ import annotations

import json
import os
import re
from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import date, timedelta
from functools import lru_cache
from urllib.parse import quote_plus, urlsplit
from urllib.request import Request, urlopen

from .benchmark import ROOT
from .models import SearchResult, SearchStage, Task


class SearchAdapter(ABC):
    name: str

    @abstractmethod
    def search(self, task: Task, stage: SearchStage) -> Iterable[SearchResult]:
        raise NotImplementedError


@lru_cache(maxsize=128)
def fixture_rows(task_id: str):
    if not re.fullmatch(r"[a-z0-9_-]+", task_id):
        raise ValueError("Invalid task ID")
    path = ROOT / "fixtures" / (task_id + ".json")
    if not path.is_file():
        raise ValueError(f"Missing offline fixture for {task_id}")
    return json.loads(path.read_text(encoding="utf-8"))


class ReplayAdapter(SearchAdapter):
    """One synthetic source per stage. Never access the network."""

    def search(self, task, stage):
        index = {"exa": 0, "tavily": 1, "github": 3, "community": 4}[stage.provider]
        if stage.provider == "tavily" and "hands-on" in stage.query_suffix:
            index = 2
        row = fixture_rows(task.task_id)[index]
        domain = ["manual", "roundup", "lab", "issues", "forum"][index] + ".invalid"
        yield SearchResult(
            stage.provider,
            f"https://{domain}/{task.task_id}",
            ["产品手册", "方案综述", "技术复测", "版本工单", "用户实录"][index],
            row["text"],
            row["source_type"],
            domain,
            (
                date.fromisoformat(task.as_of) - timedelta(days=row["age_days"])
            ).isoformat(),
        )


class SearchRegistry:
    def __init__(self, adapters: dict[str, SearchAdapter]):
        self.adapters = adapters

    def search(
        self, provider: str, task: Task, stage: SearchStage
    ) -> list[SearchResult]:
        adapter = self.adapters.get(provider)
        if adapter is None:
            raise KeyError(f"Unknown search provider: {provider}")
        return list(adapter.search(task, stage))


class HttpJsonAdapter(SearchAdapter):
    def _request(
        self,
        url: str,
        *,
        method: str = "POST",
        payload: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(url, data=body, method=method, headers=headers or {})
        with urlopen(request, timeout=45) as response:
            return json.loads(response.read().decode("utf-8"))


class ExaAdapter(HttpJsonAdapter):
    name = "exa"

    def __init__(self, api_key: str):
        self.api_key = api_key

    def search(self, task: Task, stage: SearchStage) -> Iterable[SearchResult]:
        data = self._request(
            "https://api.exa.ai/search",
            payload={
                "query": f"{task.query} {stage.query_suffix}".strip(),
                "type": "auto",
                "numResults": stage.max_results,
                "contents": {"text": {"maxCharacters": 2400}},
            },
            headers={"x-api-key": self.api_key, "Content-Type": "application/json"},
        )
        for item in data.get("results", []):
            url = item.get("url") or ""
            yield SearchResult(
                provider="exa",
                url=url,
                title=item.get("title") or "",
                snippet=item.get("text", "") or " ".join(item.get("highlights") or []),
                source_type="first_party"
                if any(x in url for x in ("docs.", "api."))
                else "web",
                domain=urlsplit(url).hostname or "",
                published_at=(item.get("publishedDate") or "1970-01-01")[:10],
                claims=[],
                facets=[],
            )


class TavilyAdapter(HttpJsonAdapter):
    name = "tavily"

    def __init__(self, api_key: str, include_domains: list[str] | None = None):
        self.api_key = api_key
        self.include_domains = include_domains or []

    def search(self, task: Task, stage: SearchStage) -> Iterable[SearchResult]:
        payload = {
            "query": f"{task.query} {stage.query_suffix}".strip(),
            "search_depth": "advanced",
            "max_results": stage.max_results,
            "include_raw_content": True,
        }
        if self.include_domains:
            payload["include_domains"] = self.include_domains
        data = self._request(
            "https://api.tavily.com/search",
            payload=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        for item in data.get("results", []):
            url = item.get("url") or ""
            yield SearchResult(
                provider=stage.provider,
                url=url,
                title=item.get("title") or "",
                snippet=item.get("raw_content") or item.get("content") or "",
                source_type="community_feedback" if self.include_domains else "web",
                domain=urlsplit(url).hostname or "",
                published_at=(item.get("published_date") or "1970-01-01")[:10],
                claims=[],
                facets=[],
            )


class GitHubIssuesAdapter(HttpJsonAdapter):
    name = "github"

    def __init__(self, token: str | None = None):
        self.token = token

    def search(self, task: Task, stage: SearchStage) -> Iterable[SearchResult]:
        keywords = task.issue_query or task.title
        query = quote_plus(keywords + " is:issue is:public sort:updated-desc")
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "searchforge",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = self._request(
            f"https://api.github.com/search/issues?q={query}&per_page={stage.max_results}",
            method="GET",
            headers=headers,
        )
        for item in data.get("items", []):
            url = item.get("html_url", "")
            yield SearchResult(
                provider="github",
                url=url,
                title=item.get("title") or "",
                snippet=item.get("body", "") or "",
                source_type="github_issue",
                domain="github.com",
                published_at=(item.get("created_at") or "1970-01-01")[:10],
                claims=[],
                facets=[],
            )


def build_default_registry() -> SearchRegistry:
    return SearchRegistry(
        {name: ReplayAdapter() for name in ("exa", "tavily", "github", "community")}
    )


def build_live_registry() -> SearchRegistry:
    """Build adapters from environment variables; missing providers are omitted."""
    adapters: dict[str, SearchAdapter] = {}
    if key := os.getenv("SEARCHFORGE_EXA_API_KEY"):
        adapters["exa"] = ExaAdapter(key)
    if key := os.getenv("SEARCHFORGE_TAVILY_API_KEY"):
        adapters["tavily"] = TavilyAdapter(key)
        domains = [
            x.strip()
            for x in os.getenv(
                "SEARCHFORGE_COMMUNITY_DOMAINS",
                "reddit.com,news.ycombinator.com,stackoverflow.com",
            ).split(",")
            if x.strip()
        ]
        adapters["community"] = TavilyAdapter(key, include_domains=domains)
    adapters["github"] = GitHubIssuesAdapter(os.getenv("GITHUB_TOKEN"))
    return SearchRegistry(adapters)
