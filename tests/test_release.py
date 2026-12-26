import unittest
from datetime import date
from unittest.mock import patch

from packaging.tags import Tag

from searchforge.sources import clean, item, organize, pypi, relevant, search
from searchforge.specs import plan
from searchforge.verify import fixture, schema_workload, verify


class ReleaseTests(unittest.TestCase):
    def test_strict_schema(self):
        records, expected = fixture("schema", 25)
        self.assertEqual(sum(expected), 20)
        self.assertEqual(plan("Agent 结构化输出校验 1,200 条")["size"], 1200)
        self.assertEqual(plan("Python JSON Schema validation")["suite"], "schema")
        for impl in ["json", "msgspec", "pydantic"]:
            self.assertEqual(schema_workload(impl, records)(), expected)
        data = verify("schema", size=50)
        self.assertEqual(len(data["rows"]), 3)
        for row in data["rows"]:
            self.assertEqual(row["status"], "passed")
            samples = sorted(row["samples_ms"])
            self.assertEqual(len(samples), 25)
            self.assertEqual(row["p50_ms"], samples[12])
            self.assertEqual(row["p95_ms"], samples[23])

    def test_clean(self):
        fence = chr(96) * 3
        self.assertEqual(
            clean(
                "### **Title**\n"
                + fence
                + "python\ncall()\n"
                + fence
                + "\n[details](https://example.org/p"
            ),
            "Title call() details",
        )
        self.assertEqual(
            clean("<b>first</b> &amp; second https://url.test"), "first & second"
        )
        self.assertEqual(clean("word " * 25, 24), "word word word word…")

    def test_noise(self):
        def match(text):
            return relevant(
                item("Hacker News", "Tools", text, "https://news.ycombinator.com", ""),
                "python JSON",
                "json",
                [],
            )

        self.assertFalse(match("My CLI has --json and --yaml"))
        self.assertFalse(match("Python CLI accepts --json"))
        self.assertFalse(match("Some unrelated topic"))
        self.assertTrue(match("I benchmarked orjson in production"))
        self.assertTrue(match("Python JSON serialization benchmark"))

    @patch(
        "searchforge.sources.sys_tags",
        return_value=[
            Tag("cp312", "cp312", "macosx_11_0_arm64"),
            Tag("py3", "none", "any"),
        ],
    )
    @patch("searchforge.sources.fetch")
    def test_wheels(self, fetch, tags):
        f = {
            "packagetype": "bdist_wheel",
            "filename": "orjson-3.0-cp312-cp312-macosx_11_0_arm64.whl",
            "upload_time_iso_8601": "2025-01-10T00:00:00Z",
        }
        data = {
            "info": {"name": "orjson", "version": "3.0", "requires_python": ">=3.9"},
            "urls": [f],
        }
        fetch.return_value = data
        r = pypi("ijl/orjson", "orjson")[0]
        self.assertEqual(r["metadata"]["wheel"], "binary")
        self.assertEqual(r["date"], "2025-01-10")
        self.assertTrue(r["metadata"]["python_compatible"])
        p, e = organize([r], "json", date(2026, 12, 26), 30)
        self.assertEqual(p[0]["refs"], ["E1"])
        self.assertFalse(e[0]["recent"])
        f["yanked"] = True
        self.assertEqual(pypi("ijl/orjson", "orjson")[0]["metadata"]["wheel"], "none")
        f.update(yanked=False, filename="orjson-3.0-py3-none-any.whl")
        self.assertEqual(
            pypi("ijl/orjson", "orjson")[0]["metadata"]["wheel"], "universal"
        )
        data["info"]["requires_python"] = ">=99"
        self.assertEqual(pypi("ijl/orjson", "orjson")[0]["metadata"]["wheel"], "none")
        self.assertFalse(pypi("other/orjson", "orjson"))

    @patch("searchforge.sources.fetch")
    def test_context_and_metadata(self, fetch):
        def reply(url, **params):
            if "pypi.org" in url:
                return {
                    "info": {"name": url.split("/")[-2], "version": "1.0"},
                    "urls": [],
                }
            if "algolia" in url:
                self.assertIn("python", params["query"])
                return {
                    "hits": [
                        {"objectID": 1, "story_title": "CLI", "comment_text": "--json"}
                    ]
                }
            return {"items": []}

        fetch.side_effect = reply
        logs, items = search("python JSON serialization", 90, "json", date.today())
        self.assertEqual([r["kind"] for r in items], ["PyPI"] * 3)
        self.assertEqual(sum(x["filtered"] for x in logs), 2)
        self.assertFalse(any(x["error"] for x in logs))
