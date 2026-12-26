import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from searchforge.dashboard import catalog, create_app
from searchforge.discovery import Exploration, initialize, reconcile
from searchforge.review import review
from searchforge.sources import item, keywords, organize, search
from searchforge.verify import SUITES, detect, verify

TODAY = date(2026, 12, 26)


def samples():
    return [
        item(
            "项目仓库",
            "org/alpha",
            "an alpha tool",
            "https://github.com/org/alpha",
            "2026-11-15",
            "org/alpha",
        ),
        item(
            "小众仓库",
            "org/beta",
            "beta tool",
            "https://github.com/org/beta",
            "2026-12-14",
            "org/beta",
        ),
        item(
            "Hacker News",
            "Report",
            "I tested alpha in production: a crash",
            "https://news.ycombinator.com/item?id=1",
            "2026-12-26",
        ),
    ]


def client(name, choice, refs):
    payload = {
        "choice": choice,
        "citations": refs,
        "reason": "R",
        "conflicts": ["不同版本"],
        "gaps": ["内存"],
    }
    c = Mock(model=name)
    c._request.return_value = {
        "choices": [{"message": {"content": json.dumps(payload)}}]
    }
    return c


class DiscoveryTests(unittest.TestCase):
    def test_bank_inputs(self):
        for t in catalog().values():
            Exploration(
                query=t.query,
                keywords=t.issue_query,
                days=t.window_days,
                online=True,
                suite="none",
            )
        self.assertEqual(detect("JSON 25 位订单号"), "bigint")
        self.assertEqual(detect("Rust JSON"), "none")
        self.assertEqual(detect("PDF 扫描件 OCR 提取"), "none")
        self.assertEqual(
            keywords("哪些工具能做语音识别", "", "none"), "speech recognition"
        )

    def test_local(self):
        for suite in SUITES:
            data = verify(suite)
            self.assertEqual(len(data["fixture_sha256"]), 64)
            for row in data["rows"]:
                if row["status"] == "passed":
                    self.assertEqual(len(row["samples_ms"]), 25)
                    self.assertGreater(row["median_ms"], 0)
                else:
                    self.assertNotIn("median_ms", row)
            if suite in ("json", "bigint"):
                std = next(r for r in data["rows"] if r["package"] == "json")
                self.assertEqual(std["status"], "passed")

    def test_freshness_and_signals(self):
        raw = samples()
        raw.extend(
            [
                dict(raw[2], url="https://second.org/"),
                dict(
                    raw[2], text="future", date="2026-12-27", url="https://future.org/"
                ),
                dict(raw[2], text="old", date="2026-11-26", url="https://old.org/"),
            ]
        )
        projects, e = organize(raw, "none", TODAY, 30)
        self.assertEqual(len(e), 3)
        self.assertFalse(e[0]["recent"])
        self.assertEqual(projects[0]["refs"], ["E1", "E3"])
        self.assertEqual(projects[0]["risks"], 1)
        self.assertEqual(projects[0]["experiences"], 1)
        self.assertTrue(projects[1]["niche"])

    @patch("searchforge.sources.fetch")
    def test_fanout(self, fetch):
        def respond(url, **kwargs):
            if url.endswith("/repositories"):
                name = "org/beta" if "stars:" in kwargs["q"] else "org/alpha"
                return {
                    "items": [
                        {"full_name": name, "html_url": "https://github.com/" + name}
                    ]
                }
            if "algolia" in url:
                raise TimeoutError("non-public message")
            return {"items": []}

        fetch.side_effect = respond
        logs, raw = search("python JSON", 30, "json", TODAY)
        self.assertEqual(len(raw), 2)
        self.assertEqual(sum(r["source"] == "GitHub Issues" for r in logs), 3)
        self.assertIn("2026-11-27", logs[1]["query"])
        self.assertEqual(logs[2]["error"], "TimeoutError")
        self.assertNotIn("non-public", str(logs))

    def test_review_division_and_order(self):
        p, e = organize(samples(), "none", TODAY, 90)
        a, b = client("A", "org/alpha", ["E1"]), client("B", "org/beta", ["E2"])
        self.assertEqual(review("q", p, e, [a, b])["status"], "divided")
        inputs = [
            json.loads(x._request.call_args.args[0]["messages"][1]["content"])
            for x in (a, b)
        ]
        self.assertEqual(inputs[0]["sources"], inputs[1]["sources"][::-1])
        self.assertNotIn("priority", str(inputs))
        self.assertEqual(review("q", p, e, [a, a])["status"], "agree")
        for invalid in (["E0"], ["E2"], []):
            r = review("q", p, e, [a, client("B", "org/alpha", invalid)])
            self.assertEqual(r["status"], "incomplete")
            self.assertNotIn("choice", r["opinions"][1])

    def test_veto(self):
        p, _ = organize(samples(), "none", TODAY, 90)
        d = reconcile(
            p,
            {"opinions": [{"choice": "org/alpha"}, {"choice": "org/beta"}]},
            {"rows": [{"repo": "org/alpha", "status": "failed"}]},
        )
        self.assertIsNone(d["measured_best"])
        self.assertEqual(d["rejected"], ["org/alpha"])
        self.assertEqual(d["unverified"], ["org/beta"])
        self.assertEqual(d["tested"], 1)


class ExplorationApi(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "d.db"
        self.c = (
            self.enterContext(TestClient(create_app(self.db)))
            if hasattr(self, "enterContext")
            else None
        )
        if self.c is None:
            self.c = TestClient(create_app(self.db))
            self.c.__enter__()
            self.addCleanup(self.c.__exit__, None, None, None)

    def launch(self, **body):
        res = self.c.post("/api/explore", json=body)
        self.assertEqual(res.status_code, 202, res.text)
        return self.c.get("/api/explore/" + str(res.json()["id"])).json()

    @patch("searchforge.discovery.search")
    def test_local_persistence(self, search_fn):
        data = self.launch(query="JSON 大整数")
        self.assertEqual(data["state"], "done")
        self.assertEqual(data["suite"], "bigint")
        self.assertEqual(data["evidence"], [])
        self.assertEqual(data["decision"]["found"], 0)
        self.assertFalse(search_fn.called)
        self.assertEqual(self.c.get("/api/explore/1/export").json(), data)
        self.assertEqual(len(self.c.get("/api/batches").json()), 1)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE explorations SET state='testing'")
        initialize(self.db)
        self.assertEqual(self.c.get("/api/explore/1").json()["state"], "interrupted")

    @patch.dict(os.environ, {}, clear=True)
    def test_input(self):
        for body in (
            {"query": "    "},
            {"query": "unsupported"},
            {"query": "json", "suite": "shell"},
            {"query": "json", "cmd": "hello"},
        ):
            self.assertEqual(self.c.post("/api/explore", json=body).status_code, 422)
        self.assertEqual(
            self.c.post(
                "/api/explore", json={"query": "python", "online": True, "dual": True}
            ).status_code,
            409,
        )
        self.assertEqual(self.c.get("/api/explore/999").status_code, 404)
        self.assertEqual(
            self.c.post(
                "/api/explore",
                json={"query": "json"},
                headers={"origin": "https://example.com"},
            ).status_code,
            403,
        )

    @patch("searchforge.discovery.search")
    def test_partial_and_empty(self, search_fn):
        logs = [{"error": "HTTP 403"}]
        search_fn.return_value = logs, []
        r = self.launch(query="speech tools", online=True)
        self.assertEqual(r["state"], "empty")
        self.assertEqual(r["projects"], [])
        self.assertIsNone(r["verification"])
        search_fn.return_value = logs, [dict(samples()[0], date="")]
        r = self.launch(query="speech tools", online=True)
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["projects"][0]["test"], "untested")

    @patch("searchforge.discovery.search")
    @patch("searchforge.discovery.judges")
    def test_dual_via_api(self, clients, search_fn):
        clients.return_value = [
            client("A", "org/alpha", ["E1"]),
            client("B", "org/alpha", ["E1"]),
        ]
        search_fn.return_value = [], [dict(samples()[0], date="")]
        r = self.launch(query="Alpha 项目", online=True, dual=True)
        self.assertEqual(r["review"]["status"], "agree")
        self.assertEqual(r["decision"]["unverified"], ["org/alpha"])
