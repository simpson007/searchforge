from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from urllib.request import Request, urlopen

from .models import RunTrace, Task


class PairwiseJudge(ABC):
    @abstractmethod
    def compare(self, task: Task, left: RunTrace, right: RunTrace) -> dict:
        raise NotImplementedError


class HeuristicPairwiseJudge(PairwiseJudge):
    def compare(self, task: Task, left: RunTrace, right: RunTrace) -> dict:
        left_score = left.score["total"]
        right_score = right.score["total"]
        winner = "A" if left_score >= right_score else "B"
        return {
            "mode": "heuristic_pairwise",
            "winner": winner,
            "reason": f"A={left_score:.2f}, B={right_score:.2f}; higher weighted score wins.",
        }


class OpenAICompatibleJudge(PairwiseJudge):
    def __init__(self, base_url: str, api_key: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    def _request(self, payload: dict) -> dict:
        request = Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urlopen(request, timeout=120) as response:
            return json.loads(response.read().decode("utf-8"))

    def compare(self, task: Task, left: RunTrace, right: RunTrace) -> dict:
        prompt = {
            "task": task.query,
            "rubric": "Prefer independent facts, source diversity, freshness, requirement coverage, and useful contradiction handling. Do not reward duplicate citations.",
            "A": {"score": left.score, "results": left.results},
            "B": {"score": right.score, "results": right.results},
            "output_schema": {
                "winner": "A or B or tie",
                "reason": "short reason",
                "missing": ["missing dimensions"],
            },
        }
        data = self._request(
            {
                "model": self.model,
                "temperature": 0,
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a blind pairwise judge for complex web-search recipes. Return JSON only.",
                    },
                    {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
                ],
            }
        )
        content = data["choices"][0]["message"]["content"]
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            parsed = {"winner": "tie", "reason": content, "missing": []}
        parsed["mode"] = "openai_compatible"
        parsed["model"] = self.model
        return parsed


def build_judge(mode: str = "heuristic") -> PairwiseJudge:
    if mode != "llm":
        return HeuristicPairwiseJudge()
    base_url = os.getenv("SEARCHFORGE_JUDGE_BASE_URL")
    api_key = os.getenv("SEARCHFORGE_JUDGE_API_KEY")
    model = os.getenv("SEARCHFORGE_JUDGE_MODEL")
    if not (base_url and api_key and model):
        raise RuntimeError(
            "llm judge requires SEARCHFORGE_JUDGE_BASE_URL, SEARCHFORGE_JUDGE_API_KEY and SEARCHFORGE_JUDGE_MODEL"
        )
    return OpenAICompatibleJudge(base_url, api_key, model)


class NativeJudge(OpenAICompatibleJudge):
    """Translate the same blinded review to Messages or Responses payloads."""

    def __init__(self, base_url, api_key, model, protocol):
        super().__init__(base_url, api_key, model)
        self.protocol = protocol

    def _request(self, payload):
        system, user = payload["messages"]
        headers = {"Content-Type": "application/json"}
        if self.protocol == "anthropic":
            route = "messages"
            headers.update(
                {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
            )
            body = {
                "model": self.model,
                "system": system["content"],
                "messages": [user],
                "max_tokens": 2500,
            }
        elif self.protocol == "responses":
            route = "responses"
            headers["Authorization"] = f"Bearer {self.api_key}"
            body = {
                "model": self.model,
                "instructions": system["content"],
                "input": user["content"],
                "store": False,
            }
        else:
            raise ValueError("Unsupported judge protocol")
        req = Request(
            f"{self.base_url}/{route}",
            data=json.dumps(body).encode(),
            headers=headers,
            method="POST",
        )
        with urlopen(req, timeout=120) as response:
            data = json.loads(response.read(2_000_000))
        if self.protocol == "anthropic":
            content = "".join(c["text"] for c in data["content"] if c["type"] == "text")
        else:
            content = "".join(
                c["text"]
                for m in data["output"]
                if m["type"] == "message"
                for c in m["content"]
                if c["type"] == "output_text"
            )
        return {"choices": [{"message": {"content": content}}]}
