from __future__ import annotations

from .models import SearchStage, SearchResult, Task


FACET_SEARCH = {
    "low_latency": ("community", "latency benchmark real user feedback"),
    "audio_quality": ("community", "audio quality timbre user review"),
    "support_rvc": ("github", "RVC compatibility implementation experiment"),
    "self_hostable": ("exa", "self hosted deployment installation requirements"),
    "gpu_requirement": ("github", "GPU VRAM memory requirement issue"),
    "streaming_stability": ("github", "stream jitter stability issue"),
}


class AdaptivePlanner:
    def missing_facets(self, task: Task, results: list[SearchResult]) -> list[str]:
        covered = {facet for result in results for facet in result.facets}
        return [facet for facet in task.hidden_facets if facet not in covered]

    def next_stages(self, task: Task, results: list[SearchResult], attempted: set[str]) -> list[SearchStage]:
        stages: list[SearchStage] = []
        for facet in self.missing_facets(task, results):
            provider, suffix = FACET_SEARCH.get(facet, ("community", task.terms.get(facet, [facet])[0]))
            key = f"{provider}:{facet}"
            if key in attempted:
                continue
            attempted.add(key)
            stages.append(SearchStage(provider=provider, query_suffix=suffix, max_results=10))
        return stages

    def should_stop(self, previous_missing: list[str], current_missing: list[str], new_results: int, round_no: int) -> bool:
        if not current_missing:
            return True
        if round_no >= 5:
            return True
        return new_results == 0 or len(current_missing) >= len(previous_missing) and round_no >= 2
