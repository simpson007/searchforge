"use strict";
const $ = (s) => document.querySelector(s),
  main = $("#main"),
  modal = $("#modal");
const paths = {
  explore:
    "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M16 8l-2.5 5.5L8 16l2.5-5.5z",
  home: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  library: "M4 3v18M9 3v18M14 4l6 16",
  blind:
    "M4 5h16M12 3v17M7 21h10M5 5 1 15h8L5 5M19 5l-4 10h8L19 5M1 15q4 6 8 0m6 0q4 6 8 0",
  history: "M3 11a9 9 0 1 1 2 7M3 4v7h7m2-4v6l3 2",
  help: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M9.5 9a2.5 2.5 0 1 1 4 2c-1.5 1-1.5 1.4-1.5 2.2M12 17h.01",
  play: "M6 4l13 8-13 8z",
  down: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6",
  right: "M9 5l7 7-7 7",
  left: "M15 5l-7 7 7 7",
  arrow: "M4 12h16m-7-7 7 7-7 7",
  db: "M3 6c0-5 18-5 18 0s-18 5-18 0v12c0 5 18 5 18 0V6M3 12c0 5 18 5 18 0",
  0: "M4 10v4m4-9v14m4-16v18m4-14v10m4-7v4",
  1: "M12 7Q8 3 2 5v14q6-2 10 2 4-4 10-2V5q-6-2-10 2v14",
  2: "M3 7h18v13H3zM12 3v4M8 12v3m8-3v3",
  3: "M3 4h18v12H3zM8 21h8M12 16v5",
  4: "M5 5h14v14H5zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m14 0h3M2 15h3m14 0h3M9 9h6v6H9z",
  5: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M9 8l3 4 3-4m-6 5h6m-3 0v4",
};
const icon = (k) =>
  '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="' +
  paths[k] +
  '"/></svg>';
const esc = (v) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const fmt = (x) => Number(x).toFixed(1),
  pad = (n) => String(n).padStart(2, "0"),
  names = ["通用优先", "社区优先"],
  nav = {
    explore: "方案探索",
    home: "检索策略基准",
    library: "任务库",
    blind: "真人盲评",
    history: "运行历史",
  },
  metrics = {
    total: "综合得分",
    richness: "信息丰富度",
    diversity: "来源多样性",
    freshness: "新鲜度",
    coverage: "覆盖率",
  };
const tstr = (s) =>
  new Date(s).toLocaleString("zh-CN", {
    hour12: false,
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
const mode = (m) => (m === "live" ? "联网搜索" : "离线样例"),
  dot = (i) => '<i class="dot c' + i + '"></i>',
  link = (txt, hash) => '<a class="link" href="#' + hash + '">' + txt + "</a>";
let catalog,
  groups,
  batches,
  batch,
  rows,
  tab,
  page = 1,
  term = "",
  cat = "",
  metric = "total",
  vote = "",
  reviewId,
  renderId = 0,
  toastTimer,
  chartObserver;
async function api(path, body) {
  const r = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  const data = await r.json();
  if (!r.ok)
    throw Error(
      typeof data.detail === "string" ? data.detail : "请求未完成，请检查输入",
    );
  return data;
}
function toast(msg) {
  clearTimeout(toastTimer);
  $("#toast").textContent = msg;
  toastTimer = setTimeout(() => ($("#toast").textContent = ""), 3200);
}
function badge() {
  return '<span class="badge">' + icon("db") + mode(batch.mode) + "</span>";
}
function tag(t) {
  const i = groups.indexOf(t.category);
  return (
    '<span class="tag tag' + i + '">' + icon(i) + esc(t.category) + "</span>"
  );
}
function heading(title, subtitle, actions = "", withMode = true) {
  return (
    '<div class="title"><div><div class="hstack"><h1>' +
    esc(title) +
    "</h1>" +
    (withMode ? badge() : "") +
    '</div><p class="sub">' +
    subtitle +
    '</p></div><div class="actions">' +
    actions +
    "</div></div>"
  );
}
function launchButton(key = "") {
  return (
    '<button class="btn primary" data-do="launch" data-key="' +
    esc(key) +
    '">' +
    icon("play") +
    "运行评测</button>"
  );
}
const download = (id) =>
  '<a class="btn" download href="/api/batches/' +
  id +
  '/export">' +
  icon("down") +
  "导出结果</a>";
const details = (id) => "pair/" + id,
  review = (id) => "blind/" + id;
const seq = (t) => '<span class="num">' + pad(t.sequence) + "</span>";
const scoreMeter = (i, n) =>
  '<td class="c' +
  i +
  '"><div class="hstack"><span class="score">' +
  fmt(n) +
  '</span><div class="meter"><i style="width:' +
  Math.min(n, 100) +
  '%"></i></div></div></td>';
function tableHead(lib) {
  return (
    '<section class="card"><div class="spread tbar"><div class="hstack"><h2>' +
    (lib ? "全部任务" : "任务明细") +
    '</h2><span class="count" id="count"></span></div><div class="filters"><label class="search">' +
    icon("search") +
    '<input type="search" id="search" aria-label="搜索任务" placeholder="搜索任务…"></label><select id="filter" aria-label="任务分类"><option value="">全部分类</option>' +
    groups.map((g) => "<option>" + esc(g) + "</option>").join("") +
    '</select></div></div><div id="grid"></div></section>'
  );
}
function setupTable() {
  page = 1;
  cat = term = "";
  $("#search").oninput = (e) => {
    term = e.target.value.trim().toLowerCase();
    page = 1;
    table();
  };
  $("#filter").onchange = (e) => {
    cat = e.target.value;
    page = 1;
    table();
  };
  table();
}
function table() {
  const lib = tab === "library";
  const data = (lib ? catalog.tasks.map((task) => ({ task })) : rows).filter(
    ({ task: t }) =>
      (!cat || t.category === cat) &&
      [t.title, t.query, t.task_id, ...t.requirements, ...t.source_hints]
        .join(" ")
        .toLowerCase()
        .includes(term),
  );
  $("#count").textContent = data.length;
  const N = 10,
    pages = Math.ceil(data.length / N);
  const body = data
    .slice((page - 1) * N, page * N)
    .map((r) => {
      const t = r.task,
        target = lib ? "task/" + t.task_id : details(r.id);
      const base =
        '<tr class="row" data-go="' +
        target +
        '"><td>' +
        seq(t) +
        '</td><td class="name"><a href="#' +
        target +
        '">' +
        esc(t.title) +
        "</a></td><td>" +
        tag(t) +
        "</td>";
      if (lib)
        return (
          base +
          "<td>" +
          t.window_days +
          " 天</td><td>" +
          t.requirements.length +
          " 项</td><td>" +
          esc(t.source_hints[0]) +
          '</td><td><div class="actions right"><button class="link" data-do="launch" data-key="' +
          esc(t.task_id) +
          '">运行评测</button>' +
          link("查看" + icon("right"), target) +
          "</div></td></tr>"
        );
      const [a, b] = r.scores.map((s) => s[metric]),
        win = a > b ? 0 : 1;
      return (
        base +
        scoreMeter(0, a) +
        scoreMeter(1, b) +
        "<td>" +
        (a === b
          ? "持平"
          : '<span class="best c' + win + '">' + names[win] + "</span>") +
        '</td><td><div class="actions right">' +
        link(r.winner ? "已评" : "盲评", review(r.id)) +
        link("详情" + icon("right"), target) +
        "</div></td></tr>"
      );
    })
    .join("");
  $("#grid").innerHTML = !data.length
    ? '<p class="empty">没有匹配的任务，请尝试其他关键词或分类。</p>'
    : '<div class="table"><table class="' +
      (lib ? "" : "overview") +
      '"><thead><tr><th>编号</th><th>任务名称</th><th>分类</th>' +
      (lib
        ? "<th>时效窗口</th><th>维度</th><th>冷门来源线索</th>"
        : names
            .map(
              (n, i) => '<th><div class="hstack">' + dot(i) + n + "</div></th>",
            )
            .join("") + "<th>领先方案</th>") +
      "<th>操作</th></tr></thead><tbody>" +
      body +
      '</tbody></table></div><div class="pag spread">共 ' +
      data.length +
      ' 条任务<div class="hstack">' +
      [page - 1, ...Array.from({ length: pages }, (_, k) => k + 1), page + 1]
        .map(
          (v, i) =>
            '<button data-do="page" aria-label="第 ' +
            v +
            ' 页" data-key="' +
            v +
            '" class="' +
            (i === page ? "on" : "") +
            '" ' +
            (v < 1 || v > pages ? "disabled" : "") +
            ">" +
            (i === 0 ? icon("left") : i === pages + 1 ? icon("right") : v) +
            "</button>",
        )
        .join("") +
      "</div></div>";
}
function summary() {
  const n = rows.length,
    winning = [0, 0, 0],
    avg = [0, 0];
  for (const r of rows) {
    const [a, b] = r.scores.map((s) => s[metric]);
    avg[0] += a / n;
    avg[1] += b / n;
    winning[a > b ? 0 : a < b ? 1 : 2]++;
  }
  return (
    '<div class="spread"><h2>方案表现</h2><small>平均' +
    metrics[metric] +
    '</small></div><div class="stat">' +
    avg
      .map(
        (v, i) =>
          '<div class="c' +
          i +
          '"><div class="hstack">' +
          dot(i) +
          names[i] +
          '</div><div class="big">' +
          fmt(v) +
          "<small>/ 100</small></div></div>",
      )
      .join("") +
    '</div><div class="spread"><small>领先题数</small><small>共 ' +
    n +
    ' 题</small></div><div class="stack">' +
    winning
      .map((x, i) =>
        x
          ? '<div class="c' +
            i +
            '" style="flex:' +
            x +
            ";" +
            (i === 2 ? "background:#cbd4e3" : "") +
            '"></div>'
          : "",
      )
      .join("") +
    '</div><div class="spread">' +
    winning
      .map((x, i) =>
        x || i != 2
          ? '<span class="best c' +
            i +
            '">' +
            (names[i] || "持平") +
            " " +
            x +
            "</span>"
          : "",
      )
      .join("") +
    '</div><div class="scorefoot spread"><span class="hstack">' +
    icon("blind") +
    '真人盲评 <span class="muted">' +
    batch.reviewed +
    " / " +
    n +
    "</span></span>" +
    link(
      (batch.reviewed === n ? "查看反馈" : "开始盲评") + icon("arrow"),
      "blind",
    ) +
    "</div>"
  );
}
function feedbackSummary() {
  const done = rows.filter((r) => r.winner);
  if (!done.length) return "";
  const humanName = (key) =>
    key === "tie"
      ? "持平"
      : names[catalog.recipes.findIndex((r) => r.recipe_id === key)] || "其他";
  const conflicts = done.filter((r) => {
    const [a, b] = r.scores.map((s) => s.total);
    return (
      r.winner !== (a === b ? "tie" : catalog.recipes[a > b ? 0 : 1].recipe_id)
    );
  });
  const prefs = [...catalog.recipes.map((r) => r.recipe_id), "tie"]
    .map(
      (key) =>
        humanName(key) +
        " " +
        done.filter((r) => r.winner === key).length +
        " 票",
    )
    .join("　");
  return (
    '<section class="card panel block"><div class="spread"><h2>人工偏好</h2><small>与综合得分一致 ' +
    (done.length - conflicts.length) +
    " / " +
    done.length +
    '</small></div><p class="desc">' +
    prefs +
    "</p>" +
    (conflicts.length
      ? '<details class="review-discrepancy"><summary>查看 ' +
        conflicts.length +
        " 道判断不一致的任务</summary>" +
        conflicts
          .map(
            (r) =>
              '<div class="spread">' +
              link(esc(r.task.title), details(r.id)) +
              "<small>人工：" +
              humanName(r.winner) +
              " · 自动：" +
              (r.scores[0].total === r.scores[1].total
                ? "持平"
                : names[r.scores[0].total > r.scores[1].total ? 0 : 1]) +
              "</small></div>",
          )
          .join("") +
        "</details>"
      : "") +
    "</section>"
  );
}
function overview() {
  main.innerHTML =
    heading(
      "检索策略基准",
      "批次 #" +
        pad(batch.id) +
        "　·　" +
        tstr(batch.created_at) +
        "　·　" +
        rows.length +
        " 道任务 · 2 套方案" +
        (batch.mode === "offline" ? " · 模拟语料" : " · 在线摘要"),
      download(batch.id) + launchButton(),
    ) +
    '<div class="plots"><section class="card panel"><div class="spread charthead"><h2>逐题得分对比</h2><div class="legend">' +
    names.map((x, i) => "<span>" + dot(i) + x + "</span>").join("") +
    '</div><select id="metric" aria-label="评分指标">' +
    Object.entries(metrics)
      .map(([k, n]) => '<option value="' + k + '">' + n + "</option>")
      .join("") +
    '</select></div><div class="chart"></div></section><section class="card panel" id="summary">' +
    summary() +
    "</section></div>" +
    feedbackSummary() +
    tableHead(false);
  setupTable();
  $("#metric").value = metric;
  $("#metric").onchange = (e) => {
    metric = e.target.value;
    $("#summary").innerHTML = summary();
    plot();
    table();
  };
  chartObserver = new ResizeObserver(plot);
  chartObserver.observe($(".chart"));
  plot();
}
function plot() {
  const root = $(".chart");
  if (!root) return;
  const w = root.clientWidth,
    h = w < 500 ? 184 : 209,
    n = rows.length,
    left = 33,
    top = 10,
    bottom = h - 25,
    dx = (w - left - 10) / Math.max(n - 1, 1),
    x = (i) => left + i * dx,
    y = (v) => bottom - (v * (bottom - top)) / 100;
  if (n === 1) {
    root.innerHTML =
      '<div class="smallplot">' +
      rows[0].scores
        .map(
          (s, i) =>
            '<div class="c' +
            i +
            '" style="height:' +
            Math.max(18, s[metric] * 2) +
            'px">' +
            fmt(s[metric]) +
            "</div>",
        )
        .join("") +
      "</div>";
    return;
  }
  let svg =
    '<svg class="graph" viewBox="0 0 ' +
    w +
    " " +
    h +
    '" preserveAspectRatio="none" aria-label="逐题得分折线图">';
  for (let i = 0; i <= 100; i += 20)
    svg +=
      '<text x="0" y="' +
      (y(i) + 4) +
      '">' +
      i +
      '</text><path d="M' +
      left +
      " " +
      y(i) +
      "H" +
      (w - 9) +
      '" stroke="#e4e8f1" stroke-dasharray="' +
      (i ? "3 4" : "none") +
      '"/>';
  rows.forEach((r, i) => {
    if (!i || i === n - 1 || ((i + 1) % (w < 520 ? 6 : 3) === 0 && i < n - 2))
      svg +=
        '<text text-anchor="middle" x="' +
        x(i) +
        '" y="' +
        (h - 3) +
        '">' +
        pad(r.task.sequence) +
        "</text>";
  });
  for (const [j, c] of ["#3a54e7", "#00a48b"].entries()) {
    const vals = rows.map((r) => y(r.scores[j][metric]));
    let path = "M" + x(0) + " " + vals[0];
    for (let i = 1; i < n; i++) {
      path +=
        "C" +
        (x(i - 1) + 0.37 * dx) +
        " " +
        vals[i - 1] +
        " " +
        (x(i) - 0.37 * dx) +
        " " +
        vals[i] +
        " " +
        x(i) +
        " " +
        vals[i];
    }
    svg +=
      '<defs><linearGradient id="g' +
      j +
      '" x2="0" y2="1"><stop stop-color="' +
      c +
      '" stop-opacity=".15"/><stop offset="1" stop-color="' +
      c +
      '" stop-opacity=".005"/></linearGradient></defs><path d="' +
      path +
      " V" +
      bottom +
      "H" +
      left +
      'Z" fill="url(#g' +
      j +
      ')"/><path d="' +
      path +
      '" fill="none" stroke="' +
      c +
      '" stroke-width="2.15"/>' +
      vals
        .map(
          (v, i) =>
            '<circle cx="' +
            x(i) +
            '" cy="' +
            v +
            '" r="' +
            (w < 480 ? 1.6 : 2.8) +
            '" fill="' +
            c +
            '" stroke="white" stroke-width="1.1"/>',
        )
        .join("");
  }
  root.innerHTML =
    svg +
    rows
      .map(
        (r, i) =>
          '<rect class="point" data-go="pair/' +
          r.id +
          '" data-n="' +
          i +
          '" x="' +
          (x(i) - dx / 2) +
          '" width="' +
          dx +
          '" height="' +
          bottom +
          '" fill="transparent"/>',
      )
      .join("") +
    '</svg><div class="tip" hidden></div>';
  const tip = $(".tip");
  root.onpointermove = (e) => {
    if (!e.target.dataset.n) {
      tip.hidden = true;
      return;
    }
    const i = +e.target.dataset.n,
      r = rows[i];
    tip.innerHTML =
      esc(r.task.title) +
      r.scores
        .map(
          (s, j) =>
            '<div class="hstack">' +
            dot(j) +
            names[j] +
            "　" +
            fmt(s[metric]) +
            "</div>",
        )
        .join("");
    tip.hidden = false;
    tip.style.left =
      Math.max(
        0,
        Math.min(
          w - tip.offsetWidth,
          x(i) + (i > n / 2 ? -tip.offsetWidth - 8 : 8),
        ),
      ) + "px";
  };
  root.onpointerleave = () => (tip.hidden = true);
}
function taskCard(t) {
  return (
    '<section class="card panel block"><div class="hstack">' +
    tag(t) +
    "<small>" +
    t.window_days +
    " 天时效窗口　·　截至 " +
    esc(t.as_of) +
    '</small></div><p class="desc">' +
    esc(t.query) +
    '</p><div class="pills">' +
    t.requirements.map((k) => "<span>" + esc(k) + "</span>").join("") +
    '</div><p class="desc">优先查找：' +
    esc(t.source_hints.join("、")) +
    "<br>交叉核对：" +
    esc(t.conflict_checks.join("；")) +
    "</p></section>"
  );
}
function source(r, mode) {
  const by = {
    first_party: "官方资料",
    technical_blog: "技术复测",
    community_feedback: "社区反馈",
    github_issue: "问题工单",
    roundup: "方案综述",
    web: "网页",
  };
  let url = "";
  if (mode === "live" && /^https?:[/][/]/i.test(r.url))
    url =
      '<a rel="noreferrer noopener" target="_blank" href="' +
      esc(r.url) +
      '">' +
      esc(r.domain) +
      " ↗</a>";
  return (
    '<div class="source"><div class="spread"><b>' +
    esc(r.title) +
    "</b><small>" +
    esc(r.published_at === "1970-01-01" ? "日期不详" : r.published_at) +
    "</small></div><small>" +
    esc(by[r.source_type] || r.source_type) +
    "　" +
    (url || "模拟摘录") +
    "</small><p>" +
    esc(r.snippet.slice(0, 1500)) +
    "</p>" +
    (r.evidence.length
      ? "<details><summary>原文命中 · " +
        r.evidence.length +
        " 项</summary>" +
        r.evidence
          .map(
            (e) => "<p><b>" + esc(e.facet) + "</b>　" + esc(e.quote) + "</p>",
          )
          .join("") +
        "<small>SHA-256　" +
        esc(r.content_hash) +
        "</small></details>"
      : "<small>未找到匹配维度，不计入得分</small>") +
    "</div>"
  );
}
function pairPage(p) {
  const t = p.task;
  main.innerHTML =
    link("← 返回检索策略基准", "home") +
    "<br>" +
    heading(
      t.title,
      "任务 " +
        pad(t.sequence) +
        "　·　批次 #" +
        pad(p.batch_id) +
        "　·　命中指原文提及该维度，不代表功能已证实",
      launchButton(t.task_id) +
        '<a class="btn" href="#blind/' +
        p.id +
        '">' +
        icon("blind") +
        (p.winner ? "查看反馈" : "进入盲评") +
        "</a>",
    ) +
    taskCard(t) +
    '<div class="cols">' +
    p.traces
      .map(
        (tr, i) =>
          '<section class="card c' +
          i +
          '"><div class="spread col-head"><h2>' +
          names[i] +
          "</h2><b>" +
          fmt(tr.score.total) +
          ' 分</b></div><div class="panel"><div class="metrics">' +
          Object.entries(metrics)
            .slice(1)
            .map(
              ([k, v]) =>
                "<div><small>" +
                v +
                "</small><b>" +
                fmt(tr.score[k]) +
                "</b></div>",
            )
            .join("") +
          '</div><div class="pills">' +
          t.hidden_facets
            .map(
              (k) =>
                '<span class="' +
                (tr.score.covered_facets.includes(k) ? "ok" : "miss") +
                '">' +
                (tr.score.covered_facets.includes(k) ? "✓ " : "缺 ") +
                esc(t.terms[k][0]) +
                "</span>",
            )
            .join("") +
          '</div><p class="desc">' +
          tr.query_count +
          " 次查询 · " +
          tr.results.length +
          " 个来源 · " +
          tr.score.unique_claims +
          " 条独立摘录</p><small>" +
          tr.iterations
            .flatMap((it) => it.queried_stages)
            .map(esc)
            .join(" → ") +
          "</small></div>" +
          tr.results.map((r) => source(r, p.mode)).join("") +
          "</section>",
      )
      .join("") +
    "</div>";
}
function taskPage(t) {
  if (!t) throw Error("任务不存在");
  const r = rows.find((r) => r.task.task_id === t.task_id);
  main.innerHTML =
    link("← 返回任务库", "library") +
    "<br>" +
    heading(
      t.title,
      "任务 " + pad(t.sequence) + "　·　" + esc(t.task_id),
      '<a class="btn" href="#explore/task-' +
        esc(t.task_id) +
        '">带入方案探索</a>' +
        launchButton(t.task_id),
      false,
    ) +
    taskCard(t) +
    '<div class="card panel"><h2>验收方法</h2><p class="desc">对照两种实现，保留原文链接、版本、测试环境和失败案例。分别检查以下两组差异，区分用户体验与官方说法。</p>' +
    t.conflict_checks
      .map((s, i) => '<p class="desc">' + (i + 1) + "　" + esc(s) + "</p>")
      .join("") +
    '<div class="pills">' +
    t.required_source_types.map((x) => "<span>" + esc(x) + "</span>").join("") +
    "</div>" +
    (r ? "<br>" + link("查看当前批次的结果 →", details(r.id)) : "") +
    "</div>";
}
function historyPage() {
  main.innerHTML =
    heading(
      "运行历史",
      "每次运行都保留独立的证据快照与盲评记录。",
      launchButton(),
      false,
    ) +
    '<section class="card table"><table><thead><tr><th>批次</th><th>运行时间（上海）</th><th>数据来源</th><th>任务数</th><th>盲评进度</th><th>操作</th></tr></thead><tbody>' +
    batches
      .map(
        (b) =>
          "<tr><td>#" +
          pad(b.id) +
          (batch.id === b.id ? " · 当前" : "") +
          "</td><td>" +
          tstr(b.created_at) +
          "</td><td>" +
          mode(b.mode) +
          "</td><td>" +
          b.size +
          "</td><td>" +
          b.reviewed +
          " / " +
          b.size +
          '</td><td><div class="actions right"><button class="link" data-do="batch" data-key="' +
          b.id +
          '">打开批次</button>' +
          download(b.id) +
          "</div></td></tr>",
      )
      .join("") +
    "</tbody></table></section>";
}
function blindPage(p) {
  reviewId = p.id;
  vote = p.preference || "";
  const pos = rows.findIndex((r) => r.id === p.id),
    stats = catalog.recipes.map(
      (r, i) =>
        names[i] +
        " " +
        rows.filter((t) => t.winner === r.recipe_id).length +
        " 票",
    );
  stats.push("持平 " + rows.filter((r) => r.winner === "tie").length + " 票");
  main.innerHTML =
    heading(
      "真人盲评",
      "批次 #" +
        pad(batch.id) +
        "　·　已评 " +
        batch.reviewed +
        " / " +
        rows.length +
        " 题　·　左右顺序随机，评分与方案名已隐藏。",
      link("检索策略基准 →", "home"),
    ) +
    '<div class="spread review-bar"><select aria-label="选择题目" id="reviewSelect">' +
    rows
      .map(
        (r) =>
          '<option value="' +
          r.id +
          '" ' +
          (r.id === p.id ? "selected" : "") +
          ">" +
          pad(r.task.sequence) +
          "　" +
          esc(r.task.title) +
          (r.winner ? "　✓" : "") +
          "</option>",
      )
      .join("") +
    '</select><div class="hstack"><button class="btn sm" data-do="prev" ' +
    (!pos ? "disabled" : "") +
    '>上一题</button><button class="btn sm" data-do="next" ' +
    (pos === rows.length - 1 ? "disabled" : "") +
    '>下一题</button></div></div><div class="panel card block"><h2>' +
    esc(p.title) +
    '</h2><p class="desc">' +
    esc(p.query) +
    '</p></div><div class="cols">' +
    p.sides
      .map(
        (side, i) =>
          '<section class="card"><div class="spread col-head"><h2>方案 ' +
          (i ? "B" : "A") +
          "</h2><small>" +
          side.length +
          " 条摘录</small></div>" +
          side
            .map(
              (r, j) =>
                '<div class="source"><small>摘录 ' +
                (j + 1) +
                "　·　" +
                esc(r.date === "1970-01-01" ? "日期不详" : r.date) +
                "</small><p>" +
                esc(r.text) +
                "</p></div>",
            )
            .join("") +
          (!side.length ? '<div class="empty">没有返回结果</div>' : "") +
          "</section>",
      )
      .join("") +
    '</div><section class="panel card feedback"><h2>哪组材料更有助于你做决定？</h2><div class="choose">' +
    ["left", "tie", "right"]
      .map(
        (v, i) =>
          '<button class="pick ' +
          (vote === v ? "selected" : "") +
          '" aria-pressed="' +
          (vote === v) +
          '" data-do="choose" data-key="' +
          v +
          '">' +
          ["A 更有用", "两者相当", "B 更有用"][i] +
          "</button>",
      )
      .join("") +
    '</div><textarea rows="2" maxlength="500" id="note" placeholder="选填：哪些证据改变了你的判断？还缺什么？" aria-label="评价备注">' +
    esc(p.note) +
    '</textarea><div class="spread"><small>' +
    (p.preference
      ? "本题：" +
        (p.winner === "tie"
          ? "持平"
          : names[catalog.recipes.findIndex((r) => r.recipe_id === p.winner)] ||
            p.winner) +
        " · 本批次 " +
        stats.join("　")
      : "评价只保存到本机，不影响自动得分。") +
    '</small><div class="actions">' +
    (p.preference ? link("查看得分", details(p.id)) : "") +
    '<button class="btn primary" data-do="save" ' +
    (!vote ? "disabled" : "") +
    ">" +
    (p.preference ? "更新反馈" : "提交反馈") +
    "</button></div></div></section>";
  $("#reviewSelect").onchange = (e) => (location.hash = review(e.target.value));
}
function dialog(title, body) {
  modal.innerHTML =
    '<div class="inside"><div class="spread"><h2>' +
    title +
    '</h2><button aria-label="关闭" data-do="close" class="close">×</button></div>' +
    body +
    "</div>";
  modal.showModal();
}
function launch(key) {
  dialog(
    "运行评测",
    '<label for="scope">评测范围</label><select id="scope"><option value="">全部 ' +
      catalog.tasks.length +
      " 道任务</option>" +
      groups
        .map(
          (g) =>
            '<option value="group:' +
            esc(g) +
            '">' +
            esc(g) +
            " · 分类评测</option>",
        )
        .join("") +
      catalog.tasks
        .map(
          (t) =>
            '<option value="' +
            esc(t.task_id) +
            '">' +
            pad(t.sequence) +
            "　" +
            esc(t.title) +
            "</option>",
        )
        .join("") +
      '</select><label for="mode">数据来源</label><select id="mode"><option value="offline">离线样例 · 不消耗 API 额度</option><option value="live" ' +
      (catalog.live ? "" : "disabled") +
      ">联网搜索 · 单题" +
      (catalog.live ? "" : "（未配置）") +
      '</option></select><p class="desc" id="hint"></p><h3>对比方案</h3>' +
      catalog.recipes
        .map(
          (r, i) =>
            '<p class="desc"><b>' +
            names[i] +
            "</b>　" +
            esc(r.stages.map((s) => s.provider).join(" → ")) +
            "</p>",
        )
        .join("") +
      '<p class="desc">每套方案 3 次查询，最多 9 条结果。新批次将保留在运行历史中。</p><p class="error"></p><div class="actions"><button class="btn" data-do="close">取消</button><button class="btn primary" data-do="start">' +
      icon("play") +
      "开始运行</button></div>",
  );
  $("#scope").value = key;
  function update() {
    const live = $("#mode").value === "live";
    for (const o of $("#scope").options)
      o.disabled = live && (!o.value || o.value.startsWith("group:"));
    if (live && $("#scope").selectedOptions[0].disabled)
      $("#scope").value = catalog.tasks[0].task_id;
    $("#hint").textContent = live
      ? "将请求 Exa、Tavily 和 GitHub，可能产生 API 费用。"
      : "使用各题独立的模拟资料验证流程，不代表真实搜索效果。";
  }
  $("#mode").onchange = update;
  update();
}
function help() {
  dialog(
    "评测方法",
    '<h3>方案探索</h3><p class="desc">默认只测预置白名单中的已安装实现。勾选公开搜索后会对外发送检索词，不会执行搜索结果。PyPI 最新版与实测版本分开记录。双模型评审另需明确开启。</p><h3>检索策略基准</h3><p class="desc">30 题默认回放模拟摘录。此处比较检索材料覆盖，不验证软件性能。</p><h3>综合得分</h3><p class="desc">35% 独立原文片段丰富度 + 25% 来源类型与域名多样性 + 25% 维度覆盖率 + 15% 新鲜度。按题目截止日计算，缺日期不加时效分，晚于截止日的资料不计分。</p><h3>真人盲评</h3><p class="desc">每个批次的每题有一份可更新的本地评价。两侧顺序固定随机，自动分数与人工偏好分开保存。导出的 JSON 包含原文摘录及备注，请在分享前检查。</p><br><a class="link" target="_blank" href="/docs">查看 API 文档 →</a>',
  );
}
async function load(id) {
  batches = await api("batches");
  batch = batches.find((b) => b.id === +id) || batches[0];
  rows = await api("batches/" + batch.id);
  sessionStorage.setItem("sfBatch", batch.id);
}
async function render() {
  const current = ++renderId;
  chartObserver?.disconnect();
  modal.close();
  let [view, id] = location.hash.slice(1).split("/");
  tab = view || "explore";
  if (!view) window.history.replaceState(null, "", "#explore");
  $("nav").innerHTML = Object.entries(nav)
    .map(
      ([k, v]) =>
        '<a class="' +
        (k === tab ||
        (tab === "task" && k === "library") ||
        (tab === "pair" && k === "home")
          ? "on"
          : "") +
        '" href="#' +
        k +
        '">' +
        icon(k) +
        v +
        "</a>",
    )
    .join("");
  window.scrollTo(0, 0);
  try {
    if (tab === "explore") return await explorePage(id, current);
    if (tab === "library") {
      main.innerHTML =
        heading(
          "任务库",
          groups.length +
            " 个方向 · " +
            catalog.tasks.length +
            " 道复杂检索题 · 版本 " +
            esc(catalog.tasks[0].version),
          launchButton(),
          false,
        ) + tableHead(true);
      setupTable();
    } else if (tab === "history") historyPage();
    else if (tab === "task")
      taskPage(catalog.tasks.find((t) => t.task_id === id));
    else if (tab === "pair" || tab === "blind") {
      const blind = tab === "blind";
      const pid = id || (rows.find((r) => !r.winner) || rows[0]).id;
      const pair = await api(
        "pairs/" + encodeURIComponent(pid) + (blind ? "/blind" : ""),
      );
      if (current !== renderId) return;
      if (!rows.some((r) => r.id === pair.id)) {
        await load(pair.batch_id);
        if (current !== renderId) return;
      }
      if (blind) {
        window.history.replaceState(null, "", "#blind/" + pair.id);
        blindPage(pair);
      } else pairPage(pair);
    } else overview();
  } catch (e) {
    main.innerHTML =
      '<div class="card empty">' +
      esc(e.message) +
      ' <a href="#explore">返回首页</a></div>';
  }
}
function go(hash) {
  if (location.hash === "#" + hash) render();
  else location.hash = hash;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-do]");
  if (!b) {
    const tr = e.target.closest("[data-go]");
    if (tr && !e.target.closest("a,button")) go(tr.dataset.go);
    return;
  }
  const k = b.dataset.key || "";
  try {
    switch (b.dataset.do) {
      case "page":
        page = +k;
        table();
        $(".tbar").scrollIntoView({ block: "nearest" });
        break;
      case "batch":
        await load(k);
        go("home");
        break;
      case "help":
        help();
        break;
      case "launch":
        launch(k);
        break;
      case "close":
        modal.close();
        break;
      case "start": {
        const v = $("#scope").value;
        const ids = catalog.tasks
          .filter((t) => !v || v === t.task_id || v === "group:" + t.category)
          .map((t) => t.task_id);
        b.disabled = true;
        b.textContent = "评测中…";
        const r = await api("batches", {
          mode: $("#mode").value,
          task_ids: ids,
        });
        await load(r.id);
        modal.close();
        metric = "total";
        go("home");
        toast("评测完成 · 已保存 " + ids.length + " 组对比");
        break;
      }
      case "prev":
      case "next":
        go(
          review(
            rows[
              rows.findIndex((r) => r.id === reviewId) +
                (b.dataset.do === "prev" ? -1 : 1)
            ].id,
          ),
        );
        break;
      case "choose":
        vote = k;
        document.querySelectorAll(".pick").forEach((x) => {
          x.classList.toggle("selected", x === b);
          x.setAttribute("aria-pressed", x === b);
        });
        $('[data-do="save"]').disabled = false;
        break;
      case "save": {
        b.disabled = true;
        const pid = reviewId;
        await api("pairs/" + pid + "/feedback", {
          preference: vote,
          note: $("#note").value,
        });
        await load(batch.id);
        if (tab === "blind" && reviewId === pid) {
          const p = await api("pairs/" + pid + "/blind");
          blindPage(p);
          const next =
            rows.find((r) => r.id > pid && !r.winner) ||
            rows.find((r) => !r.winner);
          if (next)
            $(".feedback .actions").insertAdjacentHTML(
              "beforeend",
              '<a class="btn primary" href="#blind/' +
                next.id +
                '">下一道未评 →</a>',
            );
        }
        toast("反馈已保存到本机");
        break;
      }
    }
  } catch (err) {
    b.disabled = false;
    if (modal.open && $(".error")) {
      $(".error").textContent = err.message;
      b.textContent = "重新运行";
    } else toast(err.message);
  }
});
$("#help").innerHTML = icon("help");
modal.addEventListener("click", (e) => {
  if (e.target === modal) modal.close();
});
async function init() {
  try {
    catalog = await api("tasks");
    groups = [...new Set(catalog.tasks.map((t) => t.category))];
    await load(sessionStorage.getItem("sfBatch"));
    window.addEventListener("hashchange", render);
    await render();
  } catch (e) {
    main.textContent = "加载失败：" + e.message;
  }
}
init();
