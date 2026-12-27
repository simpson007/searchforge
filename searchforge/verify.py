"""Parameterized, versioned workloads. No user code, downloaded modules or remote input."""

import argparse
import gc
import hashlib
import importlib.metadata
import io
import json
import math
import platform
import re
import statistics
import time

# Repository identity, not a fuzzy match against a result title, binds measurements.
SUITES = {
    "schema": (
        "Agent 结构化校验",
        "1000 条工具调用，混入缺字段、类型错误和多余参数；核对每条接受或拒绝的结果。",
        ["pydantic/pydantic", "msgspec/msgspec", "python/cpython"],
    ),
    "json": (
        "JSON 往返",
        "500 条嵌套记录，含中文、空值和浮点数；编码为 UTF-8 字节再解码。",
        ["python/cpython", "ijl/orjson", "msgspec/msgspec", "ultrajson/ultrajson"],
    ),
    "bigint": (
        "JSON 大整数",
        "同一批 500 条记录，另含 25 位整数；数值和类型必须无损往返。",
        ["python/cpython", "ijl/orjson", "msgspec/msgspec", "ultrajson/ultrajson"],
    ),
    "markdown": (
        "Markdown 渲染",
        "40 组中文表格和围栏代码；核对表格、单元格、代码块数量与转义。",
        [
            "Python-Markdown/markdown",
            "executablebooks/markdown-it-py",
            "lepture/mistune",
        ],
    ),
    "pdf": (
        "PDF 文本提取",
        "12 页合成英文文本 PDF；逐页核对页码、顺序和正文，不含扫描件、复杂版式或 OCR。",
        ["py-pdf/pypdf", "pymupdf/PyMuPDF"],
    ),
}
PACKAGES = {
    "pydantic/pydantic": "pydantic",
    "python/cpython": "json",
    "ijl/orjson": "orjson",
    "msgspec/msgspec": "msgspec",
    "ultrajson/ultrajson": "ujson",
    "Python-Markdown/markdown": "Markdown",
    "executablebooks/markdown-it-py": "markdown-it-py",
    "lepture/mistune": "mistune",
    "py-pdf/pypdf": "pypdf",
    "pymupdf/PyMuPDF": "PyMuPDF",
}


def detect(query):
    s = query.lower()
    if (
        re.search(r"\b(?:javascript|rust|java|golang|nodejs|go|node\.js)\b", s)
        and "python" not in s
    ):
        return "none"
    if re.search(
        r"json[ -]?schema|结构化(?:输出|校验)|schema.*(?:校验|validation)|pydantic|工具调用.*校验|structured output",
        s,
    ):
        return "schema"
    if re.search(
        r"(?<![a-z])(?:orjson|ujson|json|msgspec)(?![a-z])", s
    ) and not re.search("schema|jsonl|jsonpath|校验器", s):
        return (
            "bigint"
            if re.search("大整数|超长整数|bigint|big int|25 位|25位|精度", s)
            else "json"
        )
    if "markdown" in s and not re.search("pdf|转为?markdown", s):
        return "markdown"
    if (
        "pdf" in s
        and re.search("提取|抽取|extract|pypdf|pymupdf", s)
        and not re.search("ocr|扫描|表格|转为?markdown", s)
    ):
        return "pdf"
    return "none"


def pdf_bytes(lines):
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pages = []
    for line in lines:
        n = len(objects) + 1
        pages.append(f"{n} 0 R")
        stream = f"BT /F1 12 Tf 36 680 Td ({line}) Tj ET\n"
        objects += [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {n + 1} 0 R >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}endstream",
        ]
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(pages)}] /Count {len(pages)} >>"
    doc = "%PDF-1.4\n"
    offsets = "0000000000 65535 f \n"
    for i, obj in enumerate(objects, 1):
        offsets += f"{len(doc):010} 00000 n \n"
        doc += f"{i} 0 obj\n{obj}\nendobj\n"
    count = len(objects) + 1
    return (
        doc
        + f"xref\n0 {count}\n{offsets}trailer\n<< /Root 1 0 R /Size {count} >>\nstartxref\n{len(doc)}\n%%EOF\n"
    ).encode()


SIZES = {
    "schema": (1000, 10000, "条"),
    "json": (500, 10000, "条"),
    "bigint": (500, 10000, "条"),
    "markdown": (40, 200, "组"),
    "pdf": (12, 100, "页"),
}


def fixture(suite, size=None, digits=None):
    size = size or SIZES[suite][0]
    digits = digits or 25
    if suite == "schema":
        records = []
        accepted = []
        for i in range(size):
            args = {"city": "南京", "days": 1 + i % 7}
            record = {"tool": "weather", "arguments": args}
            if i % 5 == 4:
                defect = (i // 5) % 5
                if defect == 0:
                    del args["city"]
                elif defect == 1:
                    args["days"] = "2"
                elif defect == 2:
                    args["days"] = True
                elif defect == 3:
                    args["extra"] = "unexpected"
                else:
                    record["tool"] = "unknown"
            records.append(record)
            accepted.append(i % 5 != 4)
        return records, accepted
    if suite == "pdf":
        lines = [
            f"SearchForge | Report {i:02d} | Revenue USD {i * 103}"
            for i in range(1, size + 1)
        ]
        return pdf_bytes(lines), lines
    if suite == "markdown":
        return (
            "| 城市 | 温度 |\n| --- | --- |\n| 南京 | 22 |\n\n"
            + chr(96) * 3
            + "python\na < b\n"
            + chr(96) * 3
            + "\n\n"
        ) * size, size
    data = [
        {
            "id": (10 ** (digits - 1) + i % (9 * 10 ** (digits - 1)))
            if suite == "bigint"
            else i,
            "name": "南京🚲",
            "meta": [None, True, i / 8],
        }
        for i in range(size)
    ]
    return data, data


def schema_workload(package, data):
    """Compare strict validation of the same decoded Python objects, not JSON parsing."""
    from typing import Literal

    if package == "json":

        def valid(obj):
            if type(obj) is not dict or len(obj) != 2 or obj.get("tool") != "weather":
                return False
            args = obj.get("arguments")
            return (
                type(args) is dict
                and len(args) == 2
                and type(args.get("city")) is str
                and type(args.get("days")) is int
            )
    elif package == "pydantic":
        from pydantic import BaseModel, ConfigDict, ValidationError

        class Args(BaseModel):
            model_config = ConfigDict(strict=True, extra="forbid")
            city: str
            days: int

        class Call(BaseModel):
            model_config = ConfigDict(strict=True, extra="forbid")
            tool: Literal["weather"]
            arguments: Args

        def valid(obj):
            try:
                Call.model_validate(obj)
            except ValidationError:
                return False
            return True
    elif package == "msgspec":
        import msgspec

        class Args(msgspec.Struct, forbid_unknown_fields=True):
            city: str
            days: int

        class Call(msgspec.Struct, forbid_unknown_fields=True):
            tool: Literal["weather"]
            arguments: Args

        def valid(obj):
            try:
                msgspec.convert(obj, type=Call, strict=True)
            except msgspec.ValidationError:
                return False
            return True
    else:
        raise ValueError(package)
    return lambda: [valid(obj) for obj in data]


def workload(package, data):
    if package == "pypdf":
        from pypdf import PdfReader

        return lambda: [
            page.extract_text().strip() for page in PdfReader(io.BytesIO(data)).pages
        ]
    if package == "PyMuPDF":
        import pymupdf

        def extract():
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                return [page.get_text().strip() for page in doc]

        return extract
    if package == "Markdown":
        import markdown

        md = markdown.Markdown(extensions=["tables", "fenced_code"])
        return lambda: md.reset().convert(data)
    if package == "markdown-it-py":
        from markdown_it import MarkdownIt

        render = MarkdownIt().enable("table").render
        return lambda: render(data)
    if package == "mistune":
        import mistune

        render = mistune.create_markdown(plugins=["table"])
        return lambda: render(data)
    if package == "json":
        return lambda: json.loads(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        )
    if package == "orjson":
        import orjson

        return lambda: orjson.loads(orjson.dumps(data))
    if package == "msgspec":
        from msgspec.json import decode, encode

        return lambda: decode(encode(data))
    if package == "ujson":
        import ujson

        return lambda: ujson.loads(ujson.dumps(data, ensure_ascii=False).encode())
    raise ValueError(package)


def correct(suite, result, expected):
    if suite == "markdown":
        return all(
            result.count(token) == count
            for token, count in [
                ("<table>", expected),
                ("<td>", 2 * expected),
                ("<pre>", expected),
                ("a &lt; b", expected),
                ("南京", expected),
            ]
        )
    if suite in ("pdf", "schema"):
        return result == expected
    return result == expected and all(
        type(item["id"]) is int
        and type(item["meta"][1]) is bool
        and type(item["meta"][2]) is float
        for item in result
    )


def verify(suite, size=None, digits=None, metric="median", limit_ms=None, strict=False):
    if suite == "none":
        return None
    name, _, repos = SUITES[suite]
    _, maximum, unit = SIZES[suite]
    if size is None:
        size = SIZES[suite][0]
    if digits is None and suite == "bigint":
        digits = 25
    if not 1 <= size <= maximum or (
        digits is not None and (suite != "bigint" or not 1 <= digits <= 80)
    ):
        raise ValueError("invalid workload")
    if metric not in ("median", "p95") or (
        limit_ms is not None and not 0 < limit_ms <= 60000
    ):
        raise ValueError("invalid target")
    rounds = 25
    data, expected = fixture(suite, size, digits)
    raw = (
        data
        if isinstance(data, bytes)
        else (
            data if isinstance(data, str) else json.dumps(data, sort_keys=True)
        ).encode()
    )
    rows = []
    for repo in repos:
        package = PACKAGES[repo]
        row = {"repo": repo, "package": package, "status": "missing", "samples_ms": []}
        if suite == "schema" and package == "json":
            row["package"] = "Python 标准库"
        rows.append(row)
        try:
            row["version"] = (
                platform.python_version()
                if package == "json"
                else importlib.metadata.version(package)
            )
            run = (
                schema_workload(package, data)
                if suite == "schema"
                else workload(package, data)
            )
            gc.collect()
            gc_enabled = gc.isenabled()
            gc.disable()
            try:
                for index in range(rounds + 2):
                    if index == 2:
                        gc.collect()
                    start = time.perf_counter_ns()
                    result = run()
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    if not correct(suite, result, expected):
                        row.update(
                            status="failed", error="输出与预期不符", failure="correctness"
                        )
                        break
                    if index >= 2:
                        row["samples_ms"].append(round(elapsed, 6))
                else:
                    samples = row["samples_ms"]
                    median = statistics.median(samples)
                    p95 = sorted(samples)[math.ceil(0.95 * rounds) - 1]
                    value = p95 if metric == "p95" else median
                    row.update(
                        status="passed",
                        median_ms=median,
                        p50_ms=median,
                        p95_ms=p95,
                        value_ms=value,
                    )
                    if limit_ms is not None and (
                        value > limit_ms or (strict and value == limit_ms)
                    ):
                        row.update(
                            status="failed",
                            failure="latency",
                            error=f"{value:.4f} ms · 超出预算",
                        )
            finally:
                if gc_enabled:
                    gc.enable()
                gc.collect()
        except importlib.metadata.PackageNotFoundError:
            pass
        except Exception as exc:  # noqa: BLE001 - isolate library failures
            row.update(
                status="failed",
                failure="execution",
                error=type(exc).__name__ + ": " + str(exc)[:120],
            )
    rows.sort(
        key=lambda r: (
            {"passed": 0, "failed": 1, "missing": 2}[r["status"]],
            r.get("value_ms", float("inf")),
        )
    )
    command = f"python -m searchforge.verify {suite} --size {size} --metric {metric}"
    if digits:
        command += f" --digits {digits}"
    if limit_ms is not None:
        command += f" --limit-ms {limit_ms}"
    if strict:
        command += " --strict"
    desc = (
        f"{size} {unit} · "
        + {
            "schema": f"工具调用 · {size - size // 5} 条应接收 / {size // 5} 条应拒绝 · 不含 JSON 解码",
            "json": "嵌套记录，核对内容与类型",
            "bigint": f"{digits} 位十进制整数无损往返",
            "markdown": "中文表格与围栏代码",
            "pdf": "合成英文文本 PDF，核对正文与顺序",
        }[suite]
    )
    return {
        "suite": suite,
        "name": name,
        "description": desc,
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "runtime": f"{platform.python_implementation()} {platform.python_version()} · {platform.system()} {platform.release()} · {platform.machine()}",
        "revision": 3,
        "warmups": 2,
        "rounds": rounds,
        "rows": rows,
        "command": command,
        "metric": metric,
        "limit_ms": limit_ms,
        "strict": strict,
        "size": size,
        "digits": digits,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=list(SUITES))
    parser.add_argument("--size", type=int)
    parser.add_argument("--digits", type=int)
    parser.add_argument("--metric", choices=["median", "p95"], default="median")
    parser.add_argument("--limit-ms", type=float)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--control", action="store_true")
    args = vars(parser.parse_args())
    control = args.pop("control")
    output = verify(**args)
    if control and args["suite"] == "bigint":
        output["control"] = verify(**{**args, "suite": "json", "digits": None})
        output["command"] += " --control"
    print(json.dumps(output, ensure_ascii=False, indent=2))
