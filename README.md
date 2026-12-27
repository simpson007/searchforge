# SearchForge · 开源方案探索与实测

**搜索负责找候选，测试负责淘汰不符合条件的实现。** 例如：每批处理 1200 条 JSON 记录，订单号是 25 位整数，P95 必须低于 8 ms，哪些库可以无损往返？

- **开放域多源发现**：查主流仓库，也查近期有推送的 1–500 星项目。结合 Issue、开发者讨论、PyPI 发布文件，分别展示失败线索、平台兼容性和实测版本。
- **双模型反位置偏置盲评（可选）**：两位评审分别接收顺序相反的候选和证据。彼此看不到对方答案、自动分数或实测排名。项目名和材料来源仍可见，反向排序只能降低位置偏置，不能消除偏置。
- **零信任执行边界**：把网页和模型输出当数据，不接受任意远程代码、命令或安装指令。只执行白名单中的本地验证器，可选择 macOS 沙箱或 Docker。这样减少运行陌生仓库的供应链风险，不替代已安装依赖的审计。

**开放域发现 ≠ 任意软件都能跑。** 当前仅支持下列五类 Python 微基准。未经测试的候选保留为「未验证」，不会因模型提名而进入实测排行。

![方案探索](docs/explore.png)

## 快速开始

Python 3.10+，单机单进程。安装完整验证依赖后，无搜索密钥、无模型也可复现实测。只安装 web extra 也可启动，但缺失的库不参与排名。

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -e '.[web,verify,test]'
    python -m uvicorn searchforge.dashboard:app --host 127.0.0.1 --port 8765

打开 [方案探索](http://127.0.0.1:8765/) → 选场景 → 核对提取的验收条件 → 开始探索。默认不联网；勾选「搜索公开来源」才会向第三方发送检索词。独立入口：[30 题检索策略基准](http://127.0.0.1:8765/#home) · [真人盲评](http://127.0.0.1:8765/#blind) · [API 文档](http://127.0.0.1:8765/docs)。

## 两份可复现的实测报告

以下是一次 CPython 3.12.0、macOS arm64 本机记录，单位为每批毫秒，耗时随机器和负载变化。每个实现预热 2 次，随后计时 25 次；P50 取中位数，P95 取升序第 24 个样本。输出校验不计入耗时。任一轮输出错误或目标分位数超标即淘汰。原始 JSON 包含各轮样本、运行环境、依赖版本、复现命令和输入 SHA-256。

| 场景 | 实现 | P50 | P95 | 结果 |
|---|---|---:|---:|---|
| 1200 条 JSON，25 位订单号 | msgspec 0.19.0 | 0.671 | 0.884 | 通过 |
| 同上 | json 3.12.0 | 1.592 | 3.126 | 通过 |
| 同上 | ujson 5.11.0 | 1.530 | 3.281 | 通过 |
| 同上 | orjson 3.11.5 | — | — | 整数超过支持范围；普通整数对照通过 |
| 1000 条 Agent 工具调用 | Python 手写校验 | 0.143 | 0.171 | 通过 |
| 同上 | msgspec 0.19.0 | 0.437 | 0.479 | 通过 |
| 同上 | Pydantic 2.10.6 | 1.383 | 1.596 | 通过 |

[大整数对照报告](docs/reports/integer.json) · [Agent 校验报告](docs/reports/agent.json) · [大整数截图](docs/exploration-report.png) · [联网核验截图](docs/discovery.png)

    python -m searchforge.verify bigint --size 1200 --digits 25 --metric p95 --limit-ms 8 --control
    python -m searchforge.verify schema --size 1000 --metric p95 --limit-ms 10

**如何读 Agent 结果**：同一批已解码对象，800 条合法、200 条无效。每五条混入一条错误，轮换缺字段、字符串冒充整数、布尔值冒充整数、额外参数和未知工具名；每条接收或拒绝均与预期核对。手写代码只做布尔判断，另两种实现还构建类型化对象。这里不测 JSON 解码，也不是通用 JSON Schema 规范一致性测试。不能据此推断手写校验在所有业务中更优。

![Agent 结构化校验](docs/agent-report.png)

## 实测范围与安全取舍

| suite | 可调输入 | 校验边界 |
|---|---|---|
| schema | 1–10000 条 | 固定 weather 工具调用结构，严格检查嵌套字段与类型 |
| json | 1–10000 条 | UTF-8、中文、浮点、空值和嵌套字段往返 |
| bigint | 1–10000 条，1–80 位十进制整数 | 额外运行同规模普通整数对照组 |
| markdown | 1–200 组 | 中文表格、围栏代码和转义，不测完整 CommonMark 一致性 |
| pdf | 1–100 页 | 合成英文文本 PDF 的逐页正文与顺序，不测 OCR 和复杂版式 |

规则解析支持 P50、P95、毫秒/秒上限；不会自动生成并运行任意脚本。多组冲突数字或超限输入需要调整。未识别的生产并发、冷启动、内存等要求要另行测试。CLI 直接调用验证器，不继承 Web 进程的沙箱限制。

- **本机**：独立 Python -I -B 进程，环境变量白名单，45 秒超时。macOS 额外通过 sandbox-exec 禁网、禁写、禁止派生进程，但仍可读本机文件；其他系统的本机模式不是系统沙箱。
- **Docker**：手动构建镜像，运行时不拉取，不挂载宿主机目录，禁网、只读根文件系统、非 root、1 CPU、512 MiB、32 PID、16 MiB 临时目录。超时尝试清理容器；服务或镜像缺失时不回退到宿主机。构建阶段需要联网，基础镜像标签并非内容摘要锁定。

      docker build -f Dockerfile.verifier -t searchforge-verifier:0.6.0 .

## 证据来源和评审

1. **发现**：GitHub 两路各最多 5 个仓库；社区查 Hacker News、Stack Overflow 问答以及至多 3 个项目的 Issue。按候选名或生态和领域词过滤孤立评论。按 URL 或去空白摘要去重，清理 Markdown 与链接，原始来源可点击核查。社区时间窗按 UTC 日历日计，仓库推送日不等于发布日期。
2. **发行核验**：预置 Python 场景自动查对应的第三方发行包；开放 Python 需求最多尝试两个同名项目，要求 PyPI 项目链接指向相同 GitHub 仓库。按 PyPI 最新版本未撤回文件的最早上传日、requires_python 和 packaging 的本机兼容标签，区分平台 Wheel、通用 Wheel 和无匹配 Wheel。仅核对工作台所在平台，不代表 Docker 或传递依赖可安装。不会自动升级或安装任何包。
3. **材料排序**：摘录数 + 2 × 来源类别数 + 2 × 使用经历线索数 + 窗口内摘录数。使用经历和失败线索只按文本规则识别，未核实作者身份。PyPI 元数据不是用户评价，未命中材料的本地基线不计入联网实测覆盖率。
4. **补搜**：开启后，根据失败类型、模型分歧或缺口，最多追加 5 个检索任务，含 V2EX 最新一页主题的本地筛选。网络截断等临时错误最多重试一次，HTTP 拒绝不重试。源失败、空命中和过滤数量分开记录，不用模拟材料补齐。
5. **交叉评审**：启动前为两方分别设置下列环境变量。PROTOCOL 选 chat（默认，追加 /chat/completions）、responses（追加 /responses）或 anthropic（追加 /messages）。BASE_URL 需含版本前缀。两组地址与型号组合必须不同。显式勾选后才向两方发送需求、候选名和摘录，可能产生费用。补搜有新增材料时最多再评一次，合计最多 4 次模型调用。校验返回的候选和引用编号，不保证观点正确。支持分歧、弃权和单侧失败。

       SEARCHFORGE_JUDGE_BASE_URL      SEARCHFORGE_JUDGE_B_BASE_URL
       SEARCHFORGE_JUDGE_API_KEY       SEARCHFORGE_JUDGE_B_API_KEY
       SEARCHFORGE_JUDGE_MODEL         SEARCHFORGE_JUDGE_B_MODEL
       SEARCHFORGE_JUDGE_PROTOCOL      SEARCHFORGE_JUDGE_B_PROTOCOL

## API、数据与检索策略基准

POST /api/explore/preview 只预览、不联网、不落库；POST /api/explore 以相同参数启动，返回 202 与 id。示例：

    {"query":"Python Agent 结构化输出校验 1000 条，P95 ≤ 10 ms","online":false,"suite":"auto","engine":"local"}

GET /api/explore/{id} 查看状态，追加 /export 导出 JSON。GET /api/explore 返回最近 50 条记录。单进程同时只运行一个探索，重启后未完成任务标记为中断。SQLite 默认保存在启动目录的 searchforge.db，可用 SEARCHFORGE_DB 改路径。仅供本地单人使用，无账号隔离。不要在检索词中写凭据，分享数据库和导出文件前检查原文与备注。

[基准页](http://127.0.0.1:8765/#home)与方案探索分表存储。首次启动自动生成 30 道离线题的 60 份 Trace，150 条模拟摘录不代表真实搜索质量。两套策略预算相同（每题 3 次查询，最多 9 条结果）；综合分 = 35% 信息丰富度 + 25% 来源多样性 + 25% 维度覆盖率 + 15% 新鲜度。真人盲评隐藏策略名与自动分，左右随机固定，每题每批一票、可覆盖。人工票不改自动分。

固定基准联网对比需另设 SEARCHFORGE_ENABLE_LIVE=1、SEARCHFORGE_EXA_API_KEY、SEARCHFORGE_TAVILY_API_KEY，一次只跑一题；与探索页的公开搜索不同。CLI 的自适应实验也不混入基准批次。

[任务示例](tasks/voice_translation_001.json) · [策略定义](recipes/) · [基准截图](docs/dashboard.png) · [盲评截图](docs/blind.png)

## 测试

    python -m unittest discover -s tests -v
    searchforge validate-benchmark

[GitHub Actions](.github/workflows/tests.yml) 在 Python 3.10 / 3.12 运行离线测试、题库校验和安装包资源检查。真实联网和付费模型不属于 CI 测试。
