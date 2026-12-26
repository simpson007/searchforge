import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from searchforge.adapters import build_default_registry
from searchforge.dashboard import catalog, create_app
from searchforge.evidence import OpenAICompatibleEvidenceExtractor
from searchforge.models import SearchResult
from searchforge.scoring import score_results
from searchforge.storage import TraceStore


class DashboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        self.app = create_app(self.path)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_bank(self):
        tasks = self.client.get("/api/tasks").json()["tasks"]
        self.assertEqual([t["sequence"] for t in tasks], list(range(1, 31)))
        self.assertEqual(
            sorted(Counter(t["category"] for t in tasks).values()), [5] * 6
        )
        self.assertEqual(len({t["query"] for t in tasks}), 30)
        for t in tasks:
            self.assertIn(str(t["window_days"]), t["query"])
            self.assertGreaterEqual(len(t["conflict_checks"]), 2)
            self.assertGreaterEqual(len(t["source_hints"]), 2)

    def test_all_pairs_have_distinct_grounded_evidence(self):
        pairs = self.client.get("/api/batches/1/export").json()
        self.assertEqual(len(pairs), 30)
        seen = set()
        for pair in pairs:
            a, b = pair["traces"]
            self.assertEqual((a["query_count"], b["query_count"]), (3, 3))
            for tr in [a, b]:
                self.assertEqual(tr["task_id"], pair["task"]["task_id"])
                self.assertTrue(0 < tr["score"]["total"] <= 100)
                self.assertEqual(len(tr["iterations"][0]["queries"]), 3)
                for res in tr["results"]:
                    self.assertIn(pair["task"]["task_id"], res["url"])
                    seen.add(res["url"])
                    for item in res["evidence"]:
                        self.assertIn(item["quote"], res["snippet"])
                        self.assertEqual(item["source_url"], res["url"])
                        self.assertIn(item["facet"], pair["task"]["hidden_facets"])
        self.assertEqual(len(seen), 150)

    def test_no_revealing_fields_before_vote(self):
        resp = self.client.get("/api/pairs/1/blind")
        for token in [
            "recipe_id",
            "broad-first",
            "community-first",
            "flipped",
            "score",
            "provider",
            "domain",
            "url",
        ]:
            self.assertNotIn(token, resp.text)
        self.assertEqual(len(resp.json()["sides"]), 2)
        self.assertIsNone(resp.json()["winner"])
        self.assertEqual(resp.json(), self.client.get("/api/pairs/1/blind").json())

    def test_reverse_mapping_and_update(self):
        pair = self.client.get("/api/batches/1/export").json()[0]
        route = "/api/pairs/1/feedback"
        for pref, idx in [("left", 0), ("right", 1), ("tie", None)]:
            self.assertEqual(
                self.client.post(
                    route, json={"preference": pref, "note": "测试"}
                ).status_code,
                200,
            )
            blind = self.client.get("/api/pairs/1/blind").json()
            expected = (
                "tie"
                if idx is None
                else pair["traces"][idx ^ pair["flipped"]]["recipe_id"]
            )
            self.assertEqual(blind["winner"], expected)
            self.assertEqual(blind["note"], "测试")
            self.assertEqual(self.client.get("/api/batches").json()[0]["reviewed"], 1)
        store = TraceStore(self.path)
        self.assertEqual(store.feedback_summary()[0]["count"], 1)
        store.close()

    def test_replay_creates_a_new_snapshot(self):
        r = self.client.post("/api/batches", json={"task_ids": ["agent_mcp_001"]})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(len(self.client.get("/api/batches/2").json()), 1)
        with TestClient(create_app(self.path)) as c:
            self.assertEqual(len(c.get("/api/batches").json()), 2)
            self.assertEqual(len(c.get("/api/batches/1").json()), 30)
            self.assertIn("SearchForge", c.get("/").text)

    def test_invalid_requests(self):
        for payload in [
            {"task_ids": []},
            {"task_ids": ["missing"]},
            {"task_ids": ["agent_mcp_001"] * 2},
        ]:
            self.assertEqual(
                self.client.post("/api/batches", json=payload).status_code, 422
            )
        for data in [{"preference": "other"}, {"preference": "tie", "note": "X" * 501}]:
            self.assertEqual(
                self.client.post("/api/pairs/1/feedback", json=data).status_code, 422
            )
        self.assertEqual(
            self.client.post(
                "/api/pairs/999/feedback", json={"preference": "tie"}
            ).status_code,
            404,
        )
        self.assertEqual(self.client.get("/api/batches/999/export").status_code, 404)
        self.assertEqual(
            self.client.post(
                "/api/pairs/1/feedback",
                json={"preference": "tie"},
                headers={"origin": "https://example.org"},
            ).status_code,
            403,
        )

    @patch.dict("os.environ", {"SEARCHFORGE_ENABLE_LIVE": "0"})
    def test_live_requires_opt_in(self):
        r = self.client.post(
            "/api/batches", json={"task_ids": ["agent_mcp_001"], "mode": "live"}
        )
        self.assertEqual(r.status_code, 409)

    def test_http_failure_does_not_leave_partial_history(self):
        with (
            patch.dict(
                "os.environ",
                {
                    "SEARCHFORGE_ENABLE_LIVE": "1",
                    "SEARCHFORGE_EXA_API_KEY": "example",
                    "SEARCHFORGE_TAVILY_API_KEY": "example",
                },
            ),
            patch(
                "searchforge.dashboard.build_live_registry",
                return_value=build_default_registry(),
            ) as fake,
        ):
            fake.return_value.search = unittest.mock.Mock(
                side_effect=OSError("private provider error")
            )
            r = self.client.post(
                "/api/batches",
                json={"task_ids": ["voice_translation_001"], "mode": "live"},
            )
            self.assertEqual(r.status_code, 502)
            self.assertNotIn("private provider error", r.text)
            self.assertEqual(len(self.client.get("/api/batches").json()), 1)

    def test_reject_unquoted_or_future_material(self):
        task = catalog()["voice_translation_001"]
        res = SearchResult(
            "exa",
            "https://example.org",
            "doc",
            "原文 RVC",
            "first_party",
            "example.org",
            "2026-12-27",
        )
        extractor = OpenAICompatibleEvidenceExtractor("none", "", "local")
        data = {
            "evidence": [
                {"claim": "实录", "quote": "原文 RVC", "facet": "support_rvc"},
                {"claim": "虚构", "quote": "不存在", "facet": "low_latency"},
            ]
        }
        with patch.object(
            extractor,
            "_request",
            return_value={"choices": [{"message": {"content": json.dumps(data)}}]},
        ):
            item = extractor.enrich(task, res)
        self.assertEqual(item.facets, ["support_rvc"])
        self.assertEqual(score_results(task, [item], 1)["total"], 0)
        item.published_at = "2026-12-26"
        self.assertEqual(
            score_results(task, [item, item], 1), score_results(task, [item], 1)
        )
