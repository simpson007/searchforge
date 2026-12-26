"""Public discovery: two repository lanes, community discussions and targeted issues."""

from __future__ import annotations

import gzip
import html
import io
import json
import platform
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.tags import sys_tags
from packaging.utils import (
    InvalidWheelFilename,
    canonicalize_name,
    parse_wheel_filename,
)

from .verify import PACKAGES, SUITES

TOPICS = {
    "schema": "python structured validation",
    "json": "python JSON serialization",
    "bigint": "python JSON serialization",
    "markdown": "python markdown parser",
    "pdf": "python pdf extraction",
}
ALIASES = {
    "语音识别": "speech recognition",
    "语音合成": "text to speech",
    "实时翻译": "realtime translation",
    "语音翻译": "speech translation",
    "音色转换": "voice conversion",
    "向量数据库": "vector database",
    "向量检索": "vector search",
    "知识库": "RAG",
    "重排模型": "reranker",
    "文档解析": "document parsing",
    "表格提取": "table extraction",
    "浏览器自动化": "browser automation",
    "工作流": "workflow",
    "分布式任务": "task queue",
    "时序数据库": "time series database",
    "日志采集": "log collector",
    "内存泄漏": "memory leak",
    "语音活动检测": "voice activity detection",
    "全文检索": "full text search",
    "离线地图": "offline maps",
    "视频编码": "video encoder",
    "物体检测": "object detection",
    "网页抓取": "web scraping",
}
REPO = re.compile(r"^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$")
FAILURE = re.compile(
    r"\b(?:fail\w*|error|broken|regression|crash\w*|slower|bug|leak|incorrect|timeout|unsupported)\b|报错|失败|退化|崩溃|不支持",
    re.IGNORECASE,
)
EXPERIENCE = re.compile(
    r"\b(?:i|we)\s+(?:have |am |was |recently )?(?:us\w+|tried|tested|benchmarked|ran|saw|found|run|hit|deployed|encountered)|steps to reproduce|in production|实测|复现步骤|上线后|我用",
    re.IGNORECASE,
)


def keywords(query, override, suite):
    if override:
        return override
    if suite in TOPICS:
        return TOPICS[suite]
    words = [
        w
        for w in re.findall(r"[A-Za-z][A-Za-z0-9.+#_-]*", query)
        if w.lower()
        not in {
            "the",
            "for",
            "and",
            "in",
            "a",
            "an",
            "how",
            "to",
            "on",
            "best",
            "of",
            "is",
            "with",
            "i",
            "need",
            "using",
            "which",
        }
    ]
    terms = [v for k, v in ALIASES.items() if k in query]
    return " ".join(dict.fromkeys(terms + words[:3]))[:90] or query[:64]


def fetch(url, **params):
    req = Request(
        url + ("?" + urlencode(params) if params else ""),
        headers={
            "User-Agent": "SearchForge/0.6",
            "Accept": "application/json",
            "Accept-Encoding": "gzip"
            if url.startswith("https://pypi.org/")
            else "identity",
        },
    )
    limit = 12_000_000 if url.startswith("https://pypi.org/") else 3_000_000
    with urlopen(req, timeout=12) as response:
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("response too large")
        length = response.headers.get("Content-Length")
        if length and len(raw) < int(length):
            raise EOFError("incomplete response")
        if raw[:2] == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("response too large")
    return json.loads(raw)


def clean(value, limit=800):
    """Plain text excerpt only. Keep link labels, not Markdown or unfinished URLs."""
    text = html.unescape(
        re.sub(r"<(?:/?[a-zA-Z][^>]{0,300})>", " ", (value or "")[:12000])
    )
    text = re.sub(r"(?m)^\s*(?:#{1,6}\s*|>\s*|[-+*]\s+|[~\x60]{3,}[^\n]*)", "", text)
    text = re.sub(r"!?\[([^\]\n]{1,250})\]\(https?://[^\s)]*\)?", r"\1", text)
    text = re.sub(r"https?://[^\s，。；！？]+", " ", text)
    text = " ".join(re.sub(r"\*\*|__|\x60+|~~", "", text).split())
    if len(text) <= limit:
        return text
    prefix = text[: limit - 1]
    for pattern in (r"[。！？；]|[.!?;](?=\s)", r"[\s，、,]"):
        ends = [m.end() for m in re.finditer(pattern, prefix)]
        if ends and ends[-1] >= limit * 0.55:
            prefix = prefix[: ends[-1]]
            break
    return prefix.rstrip() + "…"


def pypi(repo, package):
    """Check latest release files against the running interpreter, without installation."""
    if not re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,99}", package):
        return []
    data = fetch(f"https://pypi.org/pypi/{package}/json")
    info = data["info"]
    if canonicalize_name(info["name"]) != canonicalize_name(package):
        return []
    if repo not in PACKAGES:
        links = [urlsplit(u) for u in (info.get("project_urls") or {}).values() if u]
        if not any(
            u.hostname == "github.com"
            and u.path.strip("/").removesuffix(".git").lower() == repo.lower()
            for u in links
        ):
            return []
    files = [f for f in data["urls"] if not f.get("yanked")]
    stamp = min(
        (
            f["upload_time_iso_8601"][:10]
            for f in files
            if f.get("upload_time_iso_8601")
        ),
        default="",
    )
    required = info.get("requires_python") or ""
    host = platform.python_version()
    tags = set(sys_tags())
    wheels = set()

    def supports(expr):
        if not expr:
            return None
        try:
            return SpecifierSet(expr).contains(host, prereleases=True)
        except InvalidSpecifier:
            return None

    for f in files:
        if (
            f["packagetype"] != "bdist_wheel"
            or supports(f.get("requires_python") or required) is False
        ):
            continue
        try:
            matched = parse_wheel_filename(f["filename"])[3] & tags
        except InvalidWheelFilename:
            continue
        for tag in matched:
            wheels.add("universal" if tag.platform == "any" else "binary")
    kind = "binary" if "binary" in wheels else "universal" if wheels else "none"
    label = {
        "binary": "匹配平台 Wheel",
        "universal": "匹配通用 Wheel",
        "none": "未找到匹配 Wheel",
    }[kind]
    meta = {
        "package": info["name"],
        "version": info["version"],
        "released": stamp,
        "requires_python": required or None,
        "python_compatible": supports(required),
        "wheel": kind,
        "host": f"{platform.python_implementation()} {host} · {platform.system()} {platform.machine()}",
    }
    row = item(
        "PyPI",
        f"{package} {info['version']}",
        f"{package} · Python {required or '未声明'} · {label} · {meta['host']}",
        f"https://pypi.org/project/{package}/",
        stamp,
        repo,
    )
    row["metadata"] = meta
    return [row]


def relevant(row, q, suite, slugs):
    if row.get("repo"):
        return True
    body = re.sub(r"--json\b", " ", (row["title"] + " " + row["text"]).lower())
    names = {slug.split("/")[1].lower() for slug in slugs}
    names.update(PACKAGES[r].lower() for r in SUITES.get(suite, (None, None, []))[2])
    names -= {
        "json",
        "python",
        "markdown",
        "parser",
        "client",
        "server",
        "search",
        "validation",
        "schema",
        "extractor",
    }
    words = set(re.findall(r"[a-z0-9_][\w.-]*", body, re.ASCII))
    words = {w.strip(".,-") for w in words}
    if any(len(n) >= 4 and n in words for n in names):
        return True
    if suite in ("json", "bigint"):
        return "python" in words and bool(
            words
            & {
                "json",
                "serialization",
                "serializer",
                "deserialization",
                "dumps",
                "loads",
                "bigint",
            }
        )
    if suite in TOPICS:
        domains = {
            "schema": {"schema", "validation", "validators", "structured", "pydantic"},
            "markdown": {"markdown", "commonmark", "gfm"},
            "pdf": {"pdf", "pypdf", "pymupdf"},
        }
        return "python" in words and bool(words & domains[suite])
    terms = [
        x.lower()
        for x in q.split()
        if len(x) > 1 and x.lower() not in {"python", "library", "tool"}
    ]
    return any((t in words if t.isascii() else t in body) for t in terms)


def item(kind, title, text, url, stamp, repo=None):
    return {
        "kind": kind,
        "title": clean(title, 180),
        "text": clean(text),
        "url": url,
        "date": (stamp or "")[:10],
        "repo": repo,
    }


def repositories(q, small, cutoff):
    extra = f" stars:1..500 pushed:>={cutoff}" if small else ""
    data = fetch(
        "https://api.github.com/search/repositories",
        q=q + " archived:false fork:false" + extra,
        per_page=5,
        **({"sort": "updated"} if small else {}),
    )
    return [
        item(
            "小众仓库" if small else "项目仓库",
            r["full_name"],
            r.get("description"),
            r["html_url"],
            r.get("pushed_at"),
            r["full_name"],
        )
        for r in data["items"]
        if REPO.fullmatch(r["full_name"])
    ]


def issues(repo, cutoff):
    data = fetch(
        "https://api.github.com/search/issues",
        q=f"repo:{repo} is:issue created:>={cutoff} sort:comments-desc",
        per_page=4,
    )
    return [
        item(
            "GitHub Issue",
            r["title"],
            r.get("body"),
            r["html_url"],
            r.get("created_at"),
            repo,
        )
        for r in data["items"]
        if (r.get("user") or {}).get("type") != "Bot"
    ]


def hackernews(q, epoch):
    data = fetch(
        "https://hn.algolia.com/api/v1/search_by_date",
        query=q,
        tags="comment",
        numericFilters=f"created_at_i>={epoch}",
        hitsPerPage=8,
    )
    return [
        item(
            "Hacker News",
            r.get("story_title"),
            r.get("comment_text"),
            "https://news.ycombinator.com/item?id=" + str(r["objectID"]),
            r.get("created_at"),
        )
        for r in data["hits"]
    ]


def stack(q, epoch):
    data = fetch(
        "https://api.stackexchange.com/2.3/search/advanced",
        site="stackoverflow",
        q=q,
        fromdate=epoch,
        pagesize=6,
        sort="relevance",
        filter="withbody",
    )
    return [
        item(
            "Stack Overflow",
            r["title"],
            r.get("body"),
            r["link"],
            datetime.fromtimestamp(r["creation_date"], timezone.utc).isoformat(),
        )
        for r in data["items"]
    ]


def answers(ids, epoch):
    data = fetch(
        "https://api.stackexchange.com/2.3/questions/" + ";".join(ids) + "/answers",
        site="stackoverflow",
        fromdate=epoch,
        pagesize=6,
        sort="votes",
        filter="withbody",
    )
    return [
        item(
            "Stack Overflow 回答",
            f"Answer #{r['answer_id']}",
            r.get("body"),
            f"https://stackoverflow.com/a/{r['answer_id']}",
            datetime.fromtimestamp(r["creation_date"], timezone.utc).isoformat(),
        )
        for r in data["items"]
    ]


def collect(jobs):
    def run(job):
        source, term, func, args = job
        start = time.monotonic()
        error = None
        rows = []
        for attempt in (1, 2):
            try:
                rows = func(*args)
                break
            except HTTPError as exc:
                error = f"HTTP {exc.code}"
                break
            except (
                IncompleteRead,
                EOFError,
                json.JSONDecodeError,
                URLError,
                TimeoutError,
            ) as exc:
                if attempt == 2:
                    error = type(exc).__name__
            except Exception as exc:  # noqa: BLE001 - isolate public sources
                error = type(exc).__name__
                break
        return {
            "source": source,
            "attempts": attempt,
            "query": term,
            "count": len(rows),
            "error": error,
            "ms": round((time.monotonic() - start) * 1000),
        }, rows

    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(run, jobs))


def search(q, days, suite, today):
    cutoff = today - timedelta(days=days - 1)
    epoch = int(datetime.combine(cutoff, datetime.min.time(), timezone.utc).timestamp())
    repo_query = (
        re.sub(r"(?i)\bpython\b", "", q).strip() + " language:python"
        if re.search(r"(?i)\bpython\b", q)
        else q
    )
    community_query = {
        "json": "python JSON serialization",
        "bigint": "python JSON integer",
        "schema": "python pydantic",
    }.get(suite, " ".join(q.split()[:3]))
    results = collect(
        [
            ("GitHub · 相关", repo_query, repositories, (repo_query, False, cutoff)),
            (
                "GitHub · 近期小众",
                repo_query + f" stars:1..500 pushed:>={cutoff}",
                repositories,
                (repo_query, True, cutoff),
            ),
            ("Hacker News", community_query, hackernews, (community_query, epoch)),
            ("Stack Overflow", q, stack, (q, epoch)),
        ]
    )
    # Reserve one issue search for the niche lane and one for a relevant local implementation.
    choices = [rows[0]["repo"] for _, rows in results[:2] if rows]
    if suite in SUITES:
        local_repo = next(r for r in SUITES[suite][2] if r != "python/cpython")
        choices.append(local_repo)
    choices.extend(r["repo"] for _, rows in results[:2] for r in rows)
    targets = list({r.lower(): r for r in choices}.values())[:3]
    jobs = [
        ("GitHub Issues", f"{r} · {cutoff} 起", issues, (r, cutoff)) for r in targets
    ]
    ids = [
        m[1]
        for r in results[3][1]
        if (m := re.match(r"https://stackoverflow.com/questions/([0-9]+)", r["url"]))
    ]
    if ids:
        jobs.append(("Stack Overflow 回答", ", ".join(ids), answers, (ids, epoch)))
    if targets:
        focus = (
            "python " + PACKAGES[local_repo]
            if suite in SUITES
            else targets[0].split("/")[1]
        )
        if focus.lower() != community_query.lower():
            jobs.append(("Hacker News · 定向", focus, hackernews, (focus, epoch)))
    baseline = [
        (r, PACKAGES[r])
        for r in SUITES.get(suite, (None, None, []))[2]
        if r != "python/cpython"
    ]
    if not baseline and "python" in q.lower():
        baseline = [(r, r.split("/")[1]) for r in targets[:2] if r not in PACKAGES]
    jobs.extend(("PyPI · 发行核验", pkg, pypi, (repo, pkg)) for repo, pkg in baseline)
    results += collect(jobs)
    names = [r["repo"] for _, rows in results for r in rows if r.get("repo")]
    return filter_results(results, q, suite, names)


def filter_results(results, q, suite, names):
    kept = []
    for log, rows in results:
        valid = [row for row in rows if relevant(row, q, suite, names)]
        log["filtered"] = len(rows) - len(valid)
        kept.extend(valid)
    return [log for log, _ in results], kept


def organize(raw, suite, today, days):
    """Prioritize evidence for review, never infer quality from review count."""
    projects = {}
    for repo in SUITES[suite][2] if suite in SUITES else []:
        projects[repo.lower()] = {
            "repo": repo,
            "package": PACKAGES[repo],
            "origin": "本地基线",
            "refs": [],
        }
    for row in raw:
        repo = row.get("repo")
        if repo and REPO.fullmatch(repo):
            project = projects.setdefault(
                repo.lower(), {"repo": repo, "origin": row["kind"], "refs": []}
            )
            if row.get("metadata"):
                project["metadata"] = row["metadata"]
            if row["kind"] == "小众仓库":
                project["niche"] = True
    evidence = []
    seen = set()
    for row in raw:
        url = row["url"]
        key = re.sub(r"\s+", "", row["text"] or row["title"]).casefold()
        if not key or key in seen or url in seen or not url.startswith("https://"):
            continue
        try:
            age = (today - date.fromisoformat(row["date"])).days
        except ValueError:
            age = None
        discussion = row["kind"] not in ("项目仓库", "小众仓库", "PyPI")
        if age is not None and (age < 0 or (discussion and age >= days)):
            continue
        seen.update((url, key))
        body = row["title"] + " " + row["text"]
        refs = []
        for slug, p in projects.items():
            alias = str(p.get("package") or slug.split("/")[1]).lower()
            if row["repo"]:
                match = slug == row["repo"].lower()
            else:
                match = slug in body.lower() or (
                    len(alias) >= 4
                    and alias
                    not in (
                        "json",
                        "python",
                        "markdown",
                        "parser",
                        "extractor",
                        "search",
                        "server",
                        "client",
                    )
                    and re.search(
                        r"(?<![\w-])" + re.escape(alias) + r"(?![\w-])", body.lower()
                    )
                )
            if match:
                refs.append(p["repo"])
        eid = "E" + str(len(evidence) + 1)
        evidence.append(
            dict(
                row,
                id=eid,
                projects=refs,
                experience=bool(discussion and EXPERIENCE.search(row["text"])),
                risk=bool(discussion and FAILURE.search(body)),
                recent=age is not None and age < days,
            )
        )
        for repo in refs:
            projects[repo.lower()]["refs"].append(eid)
    idx = {e["id"]: e for e in evidence}
    for p in projects.values():
        entries = [idx[k] for k in p["refs"]]
        p.update(
            kinds=len(
                {e["kind"] if "仓库" not in e["kind"] else "仓库" for e in entries}
            ),
            experiences=sum(e["experience"] for e in entries),
            risks=sum(e["risk"] for e in entries),
        )
        p["priority"] = (
            len(entries)
            + 2 * p["kinds"]
            + 2 * p["experiences"]
            + sum(e["recent"] for e in entries)
        )
    return sorted(projects.values(), key=lambda x: -x["priority"]), evidence


def community_feed(site, terms, cutoff):
    """Filter only the latest public topics locally. No cookies, login or crawling."""
    topics = fetch("https://www.v2ex.com/api/topics/latest.json")
    matches = []
    for topic in topics:
        stamp = datetime.fromtimestamp(topic["created"], timezone.utc).date()
        url = f"https://www.v2ex.com/t/{int(topic['id'])}"
        text = topic.get("content") or topic.get("excerpt") or ""
        if stamp >= cutoff and any(
            t.lower() in (topic["title"] + " " + text).lower() for t in terms
        ):
            matches.append(item(site, topic["title"], text, url, stamp.isoformat()))
    return matches[:5]


def focused_issues(repo, term, cutoff):
    data = fetch(
        "https://api.github.com/search/issues",
        q=f"repo:{repo} is:issue {term} created:>={cutoff} sort:updated-desc",
        per_page=5,
    )
    return [
        item(
            "GitHub Issue",
            r["title"],
            r.get("body"),
            r["html_url"],
            r.get("created_at"),
            repo,
        )
        for r in data["items"]
        if (r.get("user") or {}).get("type") != "Bot"
    ]


def follow_up(q, days, today, projects, verification, assessment):
    """A second bounded round, using repository identity, not raw model prose."""
    cutoff = today - timedelta(days=days - 1)
    epoch = int(datetime.combine(cutoff, datetime.min.time(), timezone.utc).timestamp())
    failed = next(
        (r for r in (verification or {}).get("rows", []) if r["status"] == "failed"),
        None,
    )
    choices = [o["choice"] for o in assessment["opinions"] if o.get("choice")]
    primary = next((p["repo"] for p in projects if p["refs"]), None)
    target = failed["repo"] if failed else next(iter(choices), primary)
    if failed:
        reason = failed["package"] + " 未通过实测"
        term = (
            "performance"
            if failed.get("failure") == "latency"
            else {"bigint": "integer", "pdf": "extract", "markdown": "table"}.get(
                verification["suite"], "roundtrip"
            )
        )
    elif assessment["status"] == "divided":
        reason, term = "两位评审选择不同", "regression"
    elif any(o.get("conflicts") for o in assessment["opinions"]):
        reason, term = "评审发现版本或环境冲突", "regression"
    elif any(o.get("gaps") for o in assessment["opinions"]):
        reason, term = "评审指出证据缺口", "benchmark"
    elif not any(p["experiences"] for p in projects):
        reason, term = "缺少关联的使用经历", "production"
    else:
        reason, term = "补查失败案例与中文社区", "bug"
    focus = target.split("/")[1] if target else " ".join(q.split()[:2])
    tokens = [
        t
        for t in dict.fromkeys([focus, *q.split()])
        if len(t) > 2 and t.lower() not in ("python", "java", "javascript", "library")
    ][:4] or [focus]
    jobs = [
        (
            "补搜 · Hacker News",
            focus + " " + term,
            hackernews,
            (focus + " " + term, epoch),
        ),
        (
            "补搜 · Stack Overflow",
            focus + " " + term,
            stack,
            (focus + " " + term, epoch),
        ),
    ]
    for repo in list(dict.fromkeys([target, *choices]))[:2]:
        if repo and REPO.fullmatch(repo):
            jobs.append(
                (
                    "补搜 · GitHub Issue",
                    repo + " " + term,
                    focused_issues,
                    (repo, term, cutoff),
                )
            )
    jobs.append(
        (
            "补搜 · V2EX",
            "最新主题筛选：" + " / ".join(tokens),
            community_feed,
            ("V2EX", tokens, cutoff),
        )
    )
    logs, rows = filter_results(
        collect(jobs),
        q,
        (verification or {}).get("suite", "none"),
        [p["repo"] for p in projects],
    )
    return reason, logs, rows
