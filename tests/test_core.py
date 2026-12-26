import json
import unittest
from pathlib import Path

from searchforge.adapters import build_default_registry
from searchforge.benchmark import validate_tasks
from searchforge.fetcher import html_to_text
from searchforge.models import recipe_from_dict, task_from_dict
from searchforge.optimizer import candidate_recipes
from searchforge.runner import run_adaptive, run_recipe
from searchforge.storage import TraceStore

ROOT = Path(__file__).resolve().parents[1]


class CoreTest(unittest.TestCase):
    def load(self, path):
        return json.loads((ROOT / path).read_text(encoding="utf-8"))

    def test_voice_replay_strategies_have_different_strengths(self):
        task = task_from_dict(self.load("tasks/voice_translation_001.json"))
        broad = recipe_from_dict(self.load("recipes/broad_first.json"))
        community = recipe_from_dict(self.load("recipes/community_first.json"))
        registry = build_default_registry()
        broad_trace = run_recipe(task, broad, registry)
        community_trace = run_recipe(task, community, registry)
        self.assertGreater(community_trace.score["total"], broad_trace.score["total"])
        self.assertNotIn("gpu_requirement", broad_trace.score["covered_facets"])
        self.assertGreater(
            community_trace.score["coverage"], broad_trace.score["coverage"]
        )

    def test_trace_contains_results(self):
        task = task_from_dict(self.load("tasks/voice_translation_001.json"))
        recipe = recipe_from_dict(self.load("recipes/community_first.json"))
        trace = run_recipe(task, recipe, build_default_registry())
        self.assertEqual(trace.task_id, "voice_translation_001")
        self.assertTrue(trace.results)
        self.assertIn("total", trace.score)

    def test_adaptive_search_fills_missing_facets(self):
        task = task_from_dict(self.load("tasks/voice_translation_001.json"))
        recipe = recipe_from_dict(self.load("recipes/broad_first.json"))
        trace = run_adaptive(task, recipe, build_default_registry())
        self.assertIn("+adaptive", trace.recipe_id)
        self.assertGreater(trace.score["coverage"], 50)
        self.assertTrue(trace.iterations)

    def test_html_to_text_removes_script_and_style(self):
        title, text = html_to_text(
            "<html><title>Demo</title><style>x</style><script>bad()</script><p>fresh evidence</p></html>"
        )
        self.assertEqual(title, "Demo")
        self.assertEqual(text, "Demo fresh evidence")

    def test_feedback_store_roundtrip(self):
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
            store = TraceStore(tmp.name)
            store.add_feedback(
                "task", "recipe-a", "recipe-b", "left", "more useful evidence"
            )
            summary = store.feedback_summary()
            store.close()
        self.assertEqual(summary[0]["preference"], "left")

    def test_private_url_is_blocked(self):
        from searchforge.fetcher import PageFetcher

        page = PageFetcher().fetch("http://127.0.0.1:8080/")
        self.assertEqual(page.error, "blocked_private_or_local_url")

    def test_benchmark_and_recipe_mutations(self):
        self.assertEqual(validate_tasks(ROOT / "tasks"), {})
        recipe = recipe_from_dict(self.load("recipes/broad_first.json"))
        self.assertGreaterEqual(len(candidate_recipes(recipe)), 2)


if __name__ == "__main__":
    unittest.main()
