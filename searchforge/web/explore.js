"use strict";
const runNames = {
  queued: "等待运行",
  searching: "检索公开来源",
  judging: "双模型独立评审",
  testing: "验证候选与对照组",
  following: "定向补搜社区证据",
  rejudging: "基于新增证据复评",
  done: "已完成",
  partial: "部分完成",
  empty: "未找到材料",
  failed: "运行失败",
  interrupted: "服务已中断",
};
const examples = {
  schema:
    "Python Agent 每批校验 1000 条工具调用的结构化输出，拒绝缺字段、错类型和额外参数，P95 不超过 10 ms。比较 Pydantic v2、msgspec 和手写校验。",
  json: "Python 服务需要频繁序列化和反序列化 500 条嵌套 JSON 记录。含中文、浮点数和空值，哪种实现往返耗时最低？",
  bigint:
    "Python 每批处理 1200 条 JSON 记录，25 位订单号必须无损往返，P95 不超过 8 ms。哪些库能通过？",
  markdown:
    "用 Python 渲染含中文表格和围栏代码的 Markdown，要求保留表格结构并正确转义代码，比较渲染耗时。",
  pdf: "Python 从多页英文 PDF 提取正文，按页保留文本和顺序。比较处理同一份文件的耗时。",
};
function targetLabel(s) {
  return (
    (s.metric === "p95" ? "P95" : "P50") +
    (s.limit_ms != null
      ? (s.strict ? " < " : " ≤ ") + s.limit_ms + " ms"
      : " 最低")
  );
}
function previewPlan(v) {
  const s = v.spec;
  return `<div class="spread"><strong>验收条件</strong><small>${s ? "从需求提取 · 规则匹配" : "仅搜索"}</small></div>${s ? `<div class="spec-pills"><b>${esc(s.name)}</b><b>${s.size} ${s.unit}${s.default_size ? "（默认）" : ""}</b><b>${esc(targetLabel(s))}</b><b>${s.rounds} 轮计时</b>${s.digits ? "<b>普通整数对照</b>" : ""}</div><p>${esc(s.check)} · ${esc(v.engine)}</p>${s.warnings.length ? '<p class="ex-warn">未验证：' + esc(s.warnings.join("、")) + "</p>" : ""}` : "<p>没有匹配的执行用例。选择已有场景，或勾选公开搜索整理证据。</p>"}${v.keywords ? "<p>对外检索词：" + esc(v.keywords) + "</p>" : ""}`;
}
function exploreForm({ suites, models, runs }, initial) {
  const tiles = Object.entries(suites)
    .map(
      ([k, x], i) =>
        `<button class="card ex-example" data-example="${k}"><span class="spread"><span class="ex-symbol">${icon([5, 0, 4, 1, 2][i])}</span>${icon("arrow")}</span><h3>${esc(x.name)}</h3><p>${esc(x.description)}</p></button>`,
    )
    .join("");
  main.innerHTML =
    heading(
      "方案探索",
      "真实联网检索可选，白名单实测独立运行。填写规模和耗时预算，先核对验收条件。",
      '<a class="btn" href="#home">' +
        icon("library") +
        "30 题离线策略基准" +
        icon("right") +
        "</a>",
      false,
    ) +
    `<div class="explorer">
 <div class="ex-grid"><form id="exploreForm" class="panel card">
 <div class="spread"><h2><label for="need">你想解决什么问题？</label></h2><small id="needCount"></small></div>
 <textarea id="need" required minlength="3" maxlength="1200" placeholder="描述技术栈、部署环境和必须通过的条件…">${esc(initial.query ?? examples.schema)}</textarea>
 <div class="ex-options"><label>测试场景<select id="suite"><option value="auto">自动匹配</option>${Object.entries(
   suites,
 )
   .map(([k, v]) => `<option value="${k}">${esc(v.name)}</option>`)
   .join("")}<option value="none">仅搜索，不测试</option></select></label>
 <label>执行环境<select id="engine"><option value="local">本机独立进程</option><option value="docker">Docker 隔离</option></select></label>
 <label>社区时间范围<select id="days">${[30, 60, 90, 180, 365].map((n) => `<option value="${n}">近 ${n} 天</option>`).join("")}</select></label></div>
 <div id="plan" class="ex-plan" aria-live="polite">正在解析验收条件…</div>
 <div class="ex-toggle"><label><input type="checkbox" id="online"> 搜索公开来源</label><small>GitHub、Hacker News、Stack Overflow 与 PyPI 发行核验</small></div>
 <label id="queryBox" hidden>对外检索词<input type="text" id="exKeywords" maxlength="90" placeholder="可选，建议 2–4 个英文关键词，如 streaming ASR"><small>留空时从需求中提取，可能使用部分原文。请勿输入敏感信息。</small></label>
 <div id="followOption" hidden><div class="ex-toggle"><label><input type="checkbox" id="adaptive"> 失败与分歧补搜</label><small>至多追加 5 次检索，含 V2EX；启用双评时最多再评一轮</small></div></div>
 <div class="ex-toggle"><label><input type="checkbox" id="dual"> 双模型交叉评审</label><small>${models.length ? esc(models.join(" / ")) + " · 将发送需求和摘录，可能计费" : "未配置模型 · 仅使用证据与本机结果"}</small></div>
 <div class="ex-bottom spread"><small id="exPrivacy"></small><button class="btn primary" type="submit">${icon("play")}开始探索</button></div><p class="error" role="alert" hidden></p></form>
 <section class="card panel"><div class="spread"><h2>最近探索</h2><button class="link" id="reloadRuns">刷新</button></div><div class="ex-history">${runs.length ? runs.map((r) => `<a href="#explore/${r.id}"><strong>${esc(r.request.query)}</strong><small class="spread">${esc(tstr(r.created))} · ${r.request.online ? "公开搜索" : "仅本机"}<span>${runNames[r.state]}</span></small></a>`).join("") : `<div class="ex-first">${icon("history")}<h3>还没有探索记录</h3><p>从下方选择一个场景，或直接输入需求。结果会保存在本机。</p></div>`}</div></section></div>
 <div class="ex-section spread"><h2>可复现的测试场景</h2><small>选择场景，填入示例需求</small></div><div class="ex-examples">${tiles}</div></div>`;
  const f = $("#exploreForm"),
    query = $("#need"),
    online = $("#online"),
    dual = $("#dual"),
    suite = $("#suite"),
    days = $("#days"),
    kw = $("#exKeywords"),
    engine = $("#engine"),
    adaptive = $("#adaptive");
  engine.value = initial.engine || "local";
  adaptive.checked = !!initial.adaptive;
  let timer,
    seq = 0;
  function payload() {
    return {
      query: query.value.trim(),
      online: online.checked,
      dual: dual.checked,
      suite: suite.value,
      engine: engine.value,
      days: +days.value,
      keywords: online.checked ? kw.value.trim() : "",
      adaptive: online.checked && adaptive.checked,
    };
  }
  function preview() {
    const current = ++seq,
      box = $("#plan");
    clearTimeout(timer);
    if (query.value.trim().length < 3) {
      box.textContent = "请输入至少 3 个字符";
      return;
    }
    timer = setTimeout(async () => {
      try {
        const v = await api("explore/preview", payload());
        if (current === seq && box.isConnected) box.innerHTML = previewPlan(v);
      } catch (e) {
        if (current === seq && box.isConnected) box.textContent = e.message;
      }
    }, 180);
  }
  suite.value = initial.suite || "auto";
  days.value = initial.days || 90;
  kw.value = initial.keywords || "";
  online.checked = !!initial.online;
  function update() {
    $("#needCount").textContent = query.value.length + " / 1200";
    $("#queryBox").hidden = !online.checked;
    days.disabled = !online.checked;
    $("#followOption").hidden = !online.checked;
    engine.disabled = suite.value === "none";
    dual.disabled = !online.checked || !models.length;
    if (dual.disabled) dual.checked = false;
    preview();
    $("#exPrivacy").textContent = online.checked
      ? "将向公开平台发送检索词"
      : engine.value === "docker"
        ? "只用本地镜像，不拉取、不回退"
        : "仅运行已安装的 Python 库，不联网";
  }
  update();
  f.oninput = update;
  $("#reloadRuns").onclick = async () => {
    try {
      let c = await api("explore");
      if (f.isConnected)
        exploreForm(c, {
          query: query.value,
          keywords: kw.value,
          online: online.checked,
          suite: suite.value,
          days: days.value,
          engine: engine.value,
          adaptive: adaptive.checked,
        });
    } catch (e) {
      toast(e.message);
    }
  };
  document.querySelectorAll("[data-example]").forEach(
    (b) =>
      (b.onclick = () => {
        suite.value = b.dataset.example;
        query.value = examples[suite.value];
        kw.value = "";
        update();
        query.focus();
        query.scrollIntoView({ block: "center", behavior: "smooth" });
      }),
  );
  f.onsubmit = async (e) => {
    e.preventDefault();
    const submit = f.querySelector("[type=submit]"),
      error = f.querySelector(".error");
    submit.disabled = true;
    error.hidden = true;
    try {
      const r = await api("explore", payload());
      if (f.isConnected) go("explore/" + r.id);
    } catch (e) {
      error.textContent = e.message;
      error.hidden = false;
      submit.disabled = false;
    }
  };
}
function showMetric(r) {
  return r.status === "passed"
    ? (r.value_ms ?? r.median_ms).toFixed(3) + " ms"
    : r.status === "missing"
      ? "未安装"
      : r.failure === "latency"
        ? r.value_ms.toFixed(3) + " ms · 超时"
        : "未通过";
}
function controlTable(v) {
  if (!v.control) return "";
  return `<div class="ex-control"><h3>同规模对照</h3><div class="ex-contrast"><small>实现</small><small>普通整数</small><small>${v.digits} 位整数</small></div>${v.control.rows
    .filter((t) => t.status !== "missing")
    .map((t) => {
      const r = v.rows.find((z) => z.repo === t.repo);
      return `<div class="ex-contrast"><b>${esc(t.package)}</b><span>${esc(showMetric(t))}</span><span class="${r.status === "failed" ? "ex-warn" : ""}">${esc(showMetric(r))}</span></div>`;
    })
    .join(
      "",
    )}<p>按 ${v.metric === "p95" ? "P95" : "P50"} 比较。除 ID 数值外，样本结构、计时轮次和耗时上限相同。</p></div>`;
}
function exTests(v, conclusion) {
  if (!v)
    return '<section class="panel card"><h2>未进行实测</h2><p>未选择或未匹配到测试用例。下方材料只用于筛选，候选性能尚未验证。</p></section>';
  if (v.blocked)
    return `<section class="panel card"><h2>验证未运行</h2><p class="ex-warn">${esc(v.blocked)}</p><p>${esc(v.engine)}</p></section>`;
  const good = v.rows.filter((r) => r.status === "passed"),
    value = (r) => r.value_ms ?? r.median_ms,
    max = Math.max(...good.map(value)),
    stat = v.metric === "p95" ? "P95" : "P50";
  const verdict =
    conclusion ||
    (good.length > 1 && good[0].median_ms === good[1].median_ms
      ? "最低中位耗时并列。"
      : good.length > 1
        ? good[0].package + " 的中位耗时最低。"
        : good.length
          ? "仅 " + good[0].package + " 通过。"
          : "没有通过的实现。");
  const samples = (data) =>
    data.rows
      .filter((r) => r.samples_ms.length)
      .map(
        (r) =>
          `<p>${esc(r.package)} / ms：${r.samples_ms.map((n) => n.toFixed(4)).join("，")}</p>`,
      )
      .join("");
  return `<section class="panel card"><div class="spread"><h2>实测 · ${esc(v.name)}</h2><span class="ex-flag">${good.length} 项通过</span></div><p>${esc(v.description)} · ${esc(targetLabel(v))}</p>
 <div class="ex-bars dual-metrics" role="table" aria-label="候选耗时（毫秒）"><div class="timing-head" role="row"><span role="columnheader">实现 / 版本</span><span role="columnheader" class="${stat === "P50" ? "active-stat" : ""}">P50 (ms)</span><span role="columnheader" class="${stat === "P95" ? "active-stat" : ""}">P95 (ms)</span><span role="columnheader">校验</span></div>
 ${v.rows
   .map((r) => {
     const timed = Number.isFinite(r.median_ms);
     const ok = r.status === "passed";
     return `<div class="ex-bar timing-row" role="row"><div role="cell"><b>${esc(r.package)}</b> <small>${esc(r.version)}</small></div><span role="cell" class="${stat === "P50" ? "active-stat" : ""}">${timed ? (r.p50_ms ?? r.median_ms).toFixed(3) : "—"}</span><span role="cell" class="${stat === "P95" ? "active-stat" : ""}">${Number.isFinite(r.p95_ms) ? r.p95_ms.toFixed(3) : "—"}</span><span role="cell" class="${ok ? "pass-text" : r.status === "failed" ? "ex-warn" : ""}">${ok ? "通过" : r.status === "missing" ? "未安装" : "未通过"}</span>${ok ? `<div class="ex-track"><i style="width:${(100 * value(r)) / (max || 1)}%"></i></div>` : r.error ? `<span class="ex-warn fail-reason">${esc(r.error)}</span>` : ""}</div>`;
   })
   .join("")}</div>
 <strong class="ex-verdict">${esc(verdict)}</strong>${controlTable(v)}<details><summary>复现命令与原始数据</summary><code>${esc(v.command)}</code><p>${esc(v.engine)} · ${esc(v.runtime)} · 预热 ${v.warmups} 次，计时 ${v.rounds} 次 · ${stat} · 用例 v${v.revision}</p><small>SHA-256　${esc(v.fixture_sha256)}</small>${samples(v)}${v.control ? `<p>普通整数对照</p><small>SHA-256　${esc(v.control.fixture_sha256)}</small>${samples(v.control)}` : ""}</details></section>`;
}
function exReview(r, d, online, v, projects, report) {
  if (!online && report.spec)
    return `<section class="panel card"><h2>验收说明</h2><div class="ex-coverage">${previewPlan({ spec: report.spec, engine: v?.engine })}</div><p>${report.spec.suite === "schema" ? "使用相同的已解码对象。标准库仅手写判断，另外两种实现会构建类型化对象；不等同于通用 JSON Schema 引擎。" : "先校验每轮输出，再按耗时预算淘汰。"}仅对已安装的实现比较，未测试的库不参与排名。</p><p>本轮未联网，也未调用评审模型。</p></section>`;
  const summary = d
    ? `<div class="ex-coverage"><h3>${online ? "实测覆盖" : "测试范围"}</h3>
 ${online ? `<div class="ex-total">${d.tested} <small>/ ${d.found} 个有来源的候选已运行</small></div><p>${projects.filter((p) => p.niche).length} 个小众仓库 · ${projects.filter((p) => p.experiences).length} 个候选关联使用经历</p>` : ""}
 ${d.rejected.length ? `<p class="ex-warn">评审提名但未通过：${esc(d.rejected.join("、"))}，已排除。</p>` : ""}
 ${d.unverified.length ? `<p>尚待实测的提名：${esc(d.unverified.join("、"))}</p>` : ""}
 <p>${v && !v.blocked ? "仅比较通过已测条件的库，结果不代表完整业务表现。" : "未运行候选代码。"}${online ? "本地基线单列，未命中来源的库不计入覆盖。" : ""}</p></div>`
    : "";
  const labels = {
    off: "未启用",
    empty: "缺少可引用的材料",
    agree: "选择一致",
    divided: "存在分歧",
    abstain: "双方弃权",
    incomplete: "评审不完整",
  };
  return `<section class="panel card"><div class="spread"><h2>交叉评审</h2><span class="badge">${labels[r.status]}</span></div>${summary}${r.opinions.length ? r.opinions.map((o) => `<div class="ex-opinion"><small>${esc(o.model)}</small>${o.error ? `<p>未采纳 · ${esc(o.error)}</p>` : `<h3>${esc(o.choice || "证据不足，弃权")}</h3><p>${esc(o.reason)}</p>${o.conflicts.length ? '<p class="ex-warn">冲突：' + esc(o.conflicts.join("；")) + "</p>" : ""}${o.gaps.length ? "<p>缺口：" + esc(o.gaps.join("；")) + "</p>" : ""}${exRefs(o.citations)}`}</div>`).join("") : "<p>本次没有模型结论。交叉评审需要公开材料和两组模型配置。</p>"}</section>`;
}
function exRefs(ids) {
  return ids
    .map(
      (id) =>
        `<button class="ex-ref" data-ref="${esc(id)}">${esc(id)}</button>`,
    )
    .join("");
}
function packageInfo(m) {
  if (!m) return "";
  const wheel = {
    binary: "匹配平台 Wheel",
    universal: "通用 Wheel",
    none: "无匹配 Wheel",
  }[m.wheel];
  return `<p class="pkg-info"><b>PyPI ${esc(m.version)}</b> · ${esc(m.released || "日期未知")} · Python ${esc(m.requires_python || "未声明")} · ${esc(wheel)}${m.python_compatible === false ? " · 当前 Python 不兼容" : ""}</p>`;
}
function packagePanel(r) {
  const entries =
    r.evidence?.filter((e) => e.kind === "PyPI" && e.metadata) || [];
  if (!entries.length) return "";
  return `<section class="card panel ex-releases"><div class="spread"><h2>PyPI 发行核验</h2><small>${esc(entries[0].metadata.host)}</small></div><p>最新发行版与本机实测版本分开记录。Wheel 匹配按工作台所在平台判断。</p>${entries
    .map((e) => {
      const m = e.metadata,
        t = r.verification?.rows?.find((x) => x.repo === e.repo);
      return `<div class="pkg-row"><strong>${esc(m.package)}</strong>${packageInfo(m)}<small>实测 ${esc(t?.version || "—")}</small>${exRefs([e.id])}</div>`;
    })
    .join("")}</section>`;
}
function exEvidence(r) {
  const evidence = r.evidence || [],
    projects = r.projects || [],
    rows = r.verification?.rows || [];
  const section = $("#exData");
  if (!section) return;
  const filters = [
    ["projects", "候选方案", projects],
    ["all", "全部材料", evidence],
    ["pypi", "PyPI 核验", evidence.filter((e) => e.kind === "PyPI")],
    ["experience", "使用经历", evidence.filter((e) => e.experience)],
    ["risk", "失败线索", evidence.filter((e) => e.risk)],
  ];
  function show(key) {
    const list = filters.find((x) => x[0] === key)[2];
    section.innerHTML =
      `<div class="ex-tabs">${filters.map(([k, title, set]) => `<button aria-pressed="${key === k}" data-show="${k}">${title} <small>${set.length}</small></button>`).join("")}</div>` +
      (key === "projects"
        ? `<p>按材料数量、来源种类、时效与使用经历线索排序，非性能排名。点击编号核对原文。</p>`
        : `<p>使用经历、失败线索来自文字匹配，不代表身份或结论已核实。仓库日期为最后推送日。</p>`) +
      (list.length
        ? list
            .map((x) => {
              if (key === "projects") {
                const tested = rows.find((t) => t.repo === x.repo);
                const state =
                  {
                    passed: "实测通过",
                    failed: "实测未通过",
                    missing: "未安装",
                  }[tested?.status] || "未验证";
                return `<article class="ex-project"><div><a target="_blank" rel="noopener noreferrer" href="https://github.com/${esc(x.repo)}">${esc(x.repo)} ↗</a><p>${x.nominated ? "评审提名 · " : ""}${esc(x.origin)}${x.niche && x.origin !== "小众仓库" ? " · 小众仓库" : ""}　${x.kinds} 类来源　${x.experiences} 条使用经历　${x.risks} 条失败线索</p></div><div>${exRefs(x.refs)}</div><span class="${tested?.status === "passed" ? "ex-flag" : "badge"}">${state}</span></article>`;
              }
              return `<article class="ex-entry" id="ref-${esc(x.id)}"><small>${esc(x.id)}　${esc(x.kind)} · ${esc(x.date || "未知日期")}${x.experience ? "　· 使用经历" : ""}${x.risk ? "　· 失败线索" : ""}</small><h3><a href="${/^https:\/\//i.test(x.url) ? esc(x.url) : "#"}" target="_blank" rel="noopener noreferrer">${esc(x.title || x.url)} ↗</a></h3><p>${esc(x.text)}</p></article>`;
            })
            .join("")
        : '<p class="ex-empty">当前没有匹配材料。可以调整关键词或扩大时间范围后重试。</p>');
  }
  show("projects");
  section.onclick = (e) => {
    const b = e.target.closest("[data-show]");
    if (b) show(b.dataset.show);
  };
  $(".explorer").addEventListener("click", (e) => {
    const b = e.target.closest("[data-ref]");
    if (!b) return;
    show("all");
    const target = document.getElementById("ref-" + b.dataset.ref);
    target?.scrollIntoView({ block: "center" });
    target?.classList.add("ex-highlight");
  });
}
function exResult(r) {
  const logs = r.logs || [],
    online = r.request.online,
    issues = logs.filter((x) => x.error).length;
  main.innerHTML =
    heading(
      "探索报告",
      `#${pad(r.id)}　·　${esc(tstr(r.created))}　·　${online ? "公开搜索" : "仅本机"}　·　${runNames[r.state]}`,
      `<a href="#explore" class="btn">新探索</a><a class="btn" download href="/api/explore/${r.id}/export">${icon("down")}导出 JSON</a><a class="btn primary" href="#explore/edit-${r.id}">调整后重跑</a>`,
      false,
    ) +
    `<div class="explorer">
 <section class="ex-brief card panel"><h2>${esc(r.request.query)}</h2>${online ? `<p>检索词：${esc(r.keywords)}　·　近 ${r.request.days} 天　·　${r.evidence?.length || 0} 条材料　·　${logs.length - issues} / ${logs.length} 个请求成功</p>` : ""}
 ${["failed", "interrupted"].includes(r.state) ? '<p class="ex-warn">运行未完成，请检查本地服务后重试。</p>' : ""}
 ${online && !r.evidence?.length ? '<p class="ex-warn">此次搜索没有可用证据。请检查请求记录，尝试更短的英文关键词或扩大时间范围。</p>' : ""}
 ${logs.length ? `<details ><summary>请求记录${issues ? " · " + issues + " 次失败" : ""}</summary>${logs.map((l) => `<p class="${l.error ? "ex-warn" : ""}">${esc(l.source)}　${esc(l.query)}　·　${l.ms} ms${l.attempts > 1 ? "（含重试）" : ""}　·　${esc(l.error || l.count + " 条")}${l.filtered ? " · 过滤 " + l.filtered + " 条" : ""}</p>`).join("")}</details>` : ""}</section>
 ${r.follow_up ? `<div class="ex-follow"><div class="spread"><h3>定向补搜 · ${esc(r.follow_up.reason)}</h3><span class="ex-flag">新增 ${r.follow_up.added} 条</span></div><p>首轮 ${r.follow_up.before} 条 · 追加 ${r.follow_up.calls} 次检索 · 合并去重后 ${r.evidence.length} 条${r.first_review ? " · 已触发第二轮评审" : ""}</p>${exRefs(r.follow_up.ids)}</div>` : ""}
 ${r.spec?.warnings.length && online ? '<p class="ex-warn">未验证：' + esc(r.spec.warnings.join("、")) + "</p>" : ""}
 <div class="ex-grid">${exTests(r.verification, r.conclusion)}${exReview(r.review || { status: "off", opinions: [] }, r.decision, online, r.verification, r.projects || [], r)}</div>
 ${packagePanel(r)} ${online ? '<section id="exData" class="panel card"></section>' : ""}</div>`;
  exEvidence(r);
}
async function explorePage(id, current) {
  if (!id || id.startsWith("edit-") || id.startsWith("task-")) {
    const config = await api("explore");
    let initial = {};
    if (id?.startsWith("edit-"))
      initial = (await api("explore/" + encodeURIComponent(id.slice(5))))
        .request;
    if (id?.startsWith("task-")) {
      const task = catalog.tasks.find((t) => t.task_id === id.slice(5));
      if (task)
        initial = {
          query: task.query,
          keywords: task.issue_query,
          days: task.window_days,
          online: true,
          suite: "none",
        };
    }
    if (current === renderId) exploreForm(config, initial);
    return;
  }
  if (!/^\d+$/.test(id)) throw Error("探索记录不存在");
  while (current === renderId) {
    const r = await api("explore/" + id);
    if (current !== renderId) return;
    if (
      ![
        "queued",
        "searching",
        "judging",
        "testing",
        "following",
        "rejudging",
      ].includes(r.state)
    ) {
      exResult(r);
      return;
    }
    main.innerHTML =
      heading(
        "探索进行中",
        "可以离开此页，稍后从最近探索中查看结果。",
        link("返回方案探索", "explore"),
        false,
      ) +
      `<div class="panel card explorer"><h2 class="hstack"><span class="ex-spin"></span>${runNames[r.state]}…</h2><p>${esc(r.request.query)}</p></div>`;
    await new Promise((done) => setTimeout(done, 850));
  }
}
