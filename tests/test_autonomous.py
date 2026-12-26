import json
import os
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from searchforge.dashboard import create_app
from searchforge.executor import docker_args, execute_plan
from searchforge.judges import NativeJudge
from searchforge.review import judges
from searchforge.sources import follow_up, item
from searchforge.specs import plan
from searchforge.verify import fixture, verify


class SpecTest(unittest.TestCase):
    def test_semantics(self):
        s = plan("Python JSON 1,200 条，25 位订单号，P95 不超过 8 ms")
        self.assertEqual(
            (
                s["size"],
                s["digits"],
                s["rounds"],
                s["metric"],
                s["limit_ms"],
                s["strict"],
            ),
            (1200, 25, 25, "p95", 8, False),
        )
        self.assertTrue(plan("JSON 0.5万条 P50 < 0.002 秒")["strict"])
        self.assertEqual(plan("JSON 0.5万条 P50 < 0.002 秒")["limit_ms"], 2)
        self.assertEqual(plan("Markdown 6 组表格")["size"], 6)
        self.assertEqual(plan("PDF 提取 35 页")["size"], 35)
        self.assertIn("并发与吞吐", plan("并发处理 JSON")["warnings"])
        self.assertIsNone(plan("只搜索 JSON", "none"))
        self.assertTrue(
            all(len(str(x["id"])) == 2 for x in fixture("bigint", 111, 2)[0])
        )

    def test_refuse_ambiguous_or_expensive(self):
        for q in (
            "json 2 万条",
            "json 0 条",
            "json 3 条或 6 条",
            "json 64 位整数",
            "JSON 99 位订单号",
            "JSON P99 < 9ms",
            "PDF 提取 123 页",
            "markdown 201 组",
            "JSON P95 ≤ 0ms",
            "JSON 100 条，P95 < 8 ms 或 < 12 ms",
        ):
            with self.subTest(q=q), self.assertRaises(ValueError):
                plan(q)

    def test_process_and_control(self):
        r = execute_plan(
            plan("Python JSON 25 位订单号，120条，P95 不超过 600 ms"), "local"
        )
        self.assertNotIn("blocked", r)
        self.assertNotEqual(r["fixture_sha256"], r["control"]["fixture_sha256"])
        for data in (r, r["control"]):
            std = next(x for x in data["rows"] if x["package"] == "json")
            self.assertEqual(std["status"], "passed")
            self.assertEqual(len(std["samples_ms"]), 25)
            self.assertEqual(std["value_ms"], sorted(std["samples_ms"])[23])
            self.assertEqual(data["size"], 120)

    @patch(
        "searchforge.verify.time.perf_counter_ns",
        side_effect=lambda: next(SpecTest.ticks),
    )
    def test_deadline(self, clock):
        for strict, expected in ((True, "failed"), (False, "passed")):
            SpecTest.ticks = iter(range(0, 500000000, 1000000))
            result = verify("json", size=10, strict=strict, limit_ms=1)
            row = next(x for x in result["rows"] if x["package"] == "json")
            self.assertEqual(row["status"], expected)
            self.assertEqual(row["median_ms"], 1)

    @patch("searchforge.executor.shutil.which", return_value="/bin/docker")
    @patch("searchforge.executor.subprocess.run")
    def test_docker_failure_is_closed(self, run, which):
        run.return_value = subprocess.CompletedProcess([], 125)
        r = execute_plan(plan("JSON"), "docker")
        self.assertEqual(r["rows"], [])
        self.assertIn("blocked", r)
        self.assertEqual(run.call_count, 1)
        for option in (
            "--network=none",
            "--read-only",
            "--pull=never",
            "--cap-drop=ALL",
            "--pids-limit=32",
            "--memory=512m",
            "--user=65534:65534",
        ):
            self.assertIn(option, docker_args("test"))
        run.reset_mock()
        run.side_effect = [
            subprocess.TimeoutExpired("docker", 45),
            subprocess.CompletedProcess([], 0),
        ]
        self.assertIn("blocked", execute_plan(plan("JSON"), "docker"))
        create, remove = [c.args[0] for c in run.call_args_list]
        self.assertEqual(remove[1:], ["rm", "-f", create[create.index("--name") + 1]])

    @patch("searchforge.sources.collect")
    def test_followup_is_bounded(self, collect):
        collect.return_value = []
        v = {
            "suite": "bigint",
            "rows": [{"status": "failed", "package": "orjson", "repo": "ijl/orjson"}],
        }
        reason, _, _ = follow_up(
            "JSON",
            90,
            date.today(),
            [],
            v,
            {"status": "divided", "opinions": [{"choice": "a/b"}, {"choice": "b/c"}]},
        )
        jobs = collect.call_args.args[0]
        self.assertIn("orjson", reason)
        self.assertLessEqual(len(jobs), 6)
        self.assertIn("orjson integer", [j[1] for j in jobs])

    @patch("searchforge.judges.urlopen")
    def test_native_protocols(self, send):
        for protocol, route, response in [
            ("anthropic", "messages", {"content": [{"type": "text", "text": "{}"}]}),
            (
                "responses",
                "responses",
                {
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": "{}"}],
                        }
                    ]
                },
            ),
        ]:
            send.return_value.__enter__.return_value.read.return_value = json.dumps(
                response
            ).encode()
            c = NativeJudge("https://api.invalid/v1", "test-key", "model", protocol)
            result = c._request(
                {
                    "messages": [
                        {"role": "system", "content": "S"},
                        {"role": "user", "content": "U"},
                    ]
                }
            )
            self.assertEqual(result["choices"][0]["message"]["content"], "{}")
            self.assertTrue(send.call_args.args[0].full_url.endswith("/" + route))
            self.assertNotIn(b"test-key", send.call_args.args[0].data)

    @patch.dict(os.environ, {}, clear=True)
    def test_judge_config(self):
        for prefix in ("SEARCHFORGE_JUDGE_", "SEARCHFORGE_JUDGE_B_"):
            os.environ.update(
                {
                    prefix + "BASE_URL": "https://api.invalid/v1",
                    prefix + "API_KEY": "fake",
                    prefix + "MODEL": prefix,
                }
            )
        os.environ["SEARCHFORGE_JUDGE_B_PROTOCOL"] = "anthropic"
        self.assertIsInstance(judges()[1], NativeJudge)
        os.environ["SEARCHFORGE_JUDGE_B_PROTOCOL"] = "unknown"
        self.assertEqual(judges(), [])


class AutonomousTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.client = TestClient(create_app(Path(tmp.name) / "test.db"))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    @patch("searchforge.discovery.search")
    @patch("searchforge.discovery.execute_plan")
    def test_preview_is_pure(self, execute, search):
        res = self.client.post(
            "/api/explore/preview",
            json={"query": "JSON 200 条，P95 < 1 秒", "online": True},
        )
        self.assertEqual(res.json()["spec"]["limit_ms"], 1000)
        self.assertEqual(self.client.get("/api/explore").json()["runs"], [])
        for params in (
            {"query": "JSON 5万条"},
            {"query": "json", "engine": "auto"},
            {"query": "json", "adaptive": True},
        ):
            self.assertEqual(
                self.client.post("/api/explore", json=params).status_code, 422
            )
        search.assert_not_called()
        execute.assert_not_called()

    @patch("searchforge.discovery.judges")
    @patch("searchforge.discovery.follow_up")
    @patch("searchforge.discovery.search")
    def test_second_review(self, search, follow, clients):
        row = item(
            "项目仓库",
            "demo/alpha",
            "alpha",
            "https://github.com/demo/alpha",
            "",
            "demo/alpha",
        )
        reply = item(
            "Hacker News",
            "alpha",
            "I tested alpha and found a bug",
            "https://news.ycombinator.com/item?id=1",
            "",
        )
        search.return_value = ([], [row])
        follow.return_value = ("缺少社区反馈", [{"error": None}], [row, reply])

        def response(citation):
            obj = {
                "choice": "demo/alpha",
                "reason": "ready",
                "citations": [citation],
                "gaps": [],
                "conflicts": [],
            }
            return {"choices": [{"message": {"content": json.dumps(obj)}}]}

        clients.return_value = [MagicMock(model="A"), MagicMock(model="B")]
        for c in clients.return_value:
            c._request.side_effect = [response("E1"), response("E2")]
        r = self.client.post(
            "/api/explore",
            json={
                "query": "demo alpha",
                "online": True,
                "adaptive": True,
                "dual": True,
            },
        )
        data = self.client.get("/api/explore/" + str(r.json()["id"])).json()
        self.assertEqual(data["follow_up"]["ids"], ["E2"])
        self.assertEqual(data["first_review"]["opinions"][0]["citations"], ["E1"])
        self.assertEqual(data["review"]["opinions"][0]["citations"], ["E2"])
        self.assertEqual(data["decision"]["unverified"], ["demo/alpha"])
