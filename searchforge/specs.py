"""Bounded, deterministic extraction. A plan contains data only, never code."""

from __future__ import annotations

import re

from .verify import SIZES, SUITES, detect

COUNT = {
    "json": r"条|行|个(?:对象|记录)|records?|rows?",
    "pdf": r"页|pages?",
    "markdown": r"组|张表|个表格|tables?",
}
DIGITS = r"(?<![\d.])([0-9]+)\s*(?:位(?![于置])|[- ]?digits?)"
LATENCY = r"(?:(p50|p95|中位(?:数|耗时)?)\s*)?(?:耗时|延迟|时延|用时)?\s*(不超过|不高于|低于|小于|少于|<=|≤|<|under|below|within|最多)?\s*([0-9]+(?:\.[0-9]+)?)\s*(毫秒|ms|秒|seconds?|s\b)"


def unique(values, field):
    if len(set(values)) > 1:
        raise ValueError(f"{field}有多个不同取值，请一次只指定一个。")
    return next(iter(values), None)


def plan(query, suite="auto"):
    text = " ".join(query.lower().split()).replace("，", ",").replace("＜", "<")
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    auto = detect(text)
    key = auto if suite == "auto" else suite
    if key == "none":
        return None
    warnings = []
    if key in ("json", "bigint"):
        if re.search(
            r"(?:32|64|128)\s*位(?!十进制|订单|数字|单号)|\d+[- ]?bits?|(?:u?int)(?:32|64|128)",
            text,
        ):
            raise ValueError(
                "当前按十进制位数造数，不模拟二进制字长。请写明十进制位数或选择仅搜索。"
            )
        digits = unique([int(x) for x in re.findall(DIGITS, text)], "整数位数")
        if digits is not None and not 1 <= digits <= 80:
            raise ValueError("整数位数须为 1–80。")
        if digits is not None:
            key = "bigint"
        elif key == "bigint":
            digits = 25
    else:
        digits = None
    default, maximum, unit = SIZES[key]
    pattern = COUNT["json" if key in ("bigint", "schema") else key]
    if re.search(r"-\s*\d+\s*(?:条|行|页|组|位|ms|毫秒|秒)", text):
        raise ValueError("请给出单个正数，不要输入范围或负数。")
    sizes = []
    for m in re.finditer(
        r"(?<![0-9.])([0-9]+(?:\.[0-9]+)?)\s*(万|k)?\s*(?:" + pattern + r")", text
    ):
        size = float(m[1]) * {"万": 10000, "k": 1000, None: 1}[m[2]]
        if not size.is_integer() or not 1 <= size <= maximum:
            raise ValueError(f"单次工作量限制为 1–{maximum} {unit}，请调整需求。")
        sizes.append(int(size))
    count = unique(sizes, "工作量") or default
    budgets = []
    for m in re.finditer(LATENCY, text):
        if (
            not m[2]
            and not re.match("以内|之内|以下|内", text[m.end() :].strip())
            and not m[1]
        ):
            continue
        ms = float(m[3]) * (1 if m[4] in ("ms", "毫秒") else 1000)
        if not 0 < ms <= 60000:
            raise ValueError("耗时上限须大于 0 且不超过 60000 ms。")
        budgets.append((ms, m[2] in ("低于", "小于", "少于", "<", "under", "below")))
    limit, strict = unique(budgets, "耗时上限") or (None, False)
    if not budgets and re.search(r"[0-9]\s*(?:ms|毫秒)", text):
        warnings.append("未识别耗时上限，请写成 P95 ≤ 8 ms")
    metric = "p95" if "p95" in text else "median"
    if re.search("p99|p90|p50.*p95|p95.*p50|平均耗时|平均延迟", text):
        raise ValueError("当前支持单个 P50 或 P95 指标，请拆分需求或选择仅搜索。")
    for pattern, label in [
        (r"并发|线程|qps|吞吐", "并发与吞吐"),
        (r"内存|显存|ram\b|memory", "内存占用"),
        (r"生产环境|多机|网络延迟", "生产环境"),
        (r"ocr|扫描件|双栏|复杂版式", "OCR 或复杂版式"),
        (r"冷启动", "冷启动"),
        (r"嵌套深度|\d+\s*层", "自定义嵌套深度"),
        (r"\d+\s*(?:mb|gb|kb)", "指定字节量"),
    ]:
        if re.search(pattern, text):
            warnings.append(label)
    if auto == "none" or (auto != key and {auto, key} != {"json", "bigint"}):
        warnings.append("手动选定的场景与自动识别不一致")
    if key == "schema" and count < 5:
        warnings.append("样本不足 5 条，未包含错误样本")
    check = {
        "schema": "严格核对工具名、嵌套必填字段和类型，拒绝额外参数；不计 JSON 解码",
        "json": "UTF-8 编解码后内容、字段类型一致",
        "bigint": f"{digits} 位十进制整数无损往返，字段类型一致",
        "markdown": "校验中文、表格结构、代码块与转义",
        "pdf": "合成英文文本 PDF，逐页核对正文和顺序",
    }[key]
    return {
        "suite": key,
        "name": SUITES[key][0],
        "size": count,
        "unit": unit,
        "digits": digits,
        "metric": metric,
        "limit_ms": limit,
        "strict": strict,
        "rounds": 25,
        "check": check,
        "warnings": warnings,
        "default_size": not sizes,
    }
