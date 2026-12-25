# Navora 对标 Jarvis 主动式个人 AI 助理：差距分析与补足规划

> **文档说明**：本文档基于参考演示视频 `Video_1798105439283_140.mp4`（Jarvis，Slogan：“未开口，已着手 / In motion before you ask”）与 Navora（灵舟）当前代码库现状，系统评估我们距离该产品形态还缺少哪些核心部分、如何复用现有资产、应做哪些关键取舍，以及建议的分阶段演进路线。
>
> **范围**：规划分析文档（不涉及代码改动）。
> **日期**：2026-12-25

---

## 一、概述与核心判断（Executive Summary）

**一句话定性差距**：Navora 已经具备非常扎实的 **“对话式 Agent Harness + 三层记忆 + 多 Agent + Electron 桌面壳”** 底座；距离视频中 Jarvis 的核心代差，在于从 **“被动问答与显式配置工具”** 升级为 **“多源被动感知 → 定时消化成图谱 → 自动推待办与提醒 → 一键派发多 Agent 协同交付 → 自动复盘”** 的**全链路主动闭环**。

具体而言，差异集中在以下 6 个核心维度：

| 维度 | Navora 现状成熟度 | 缺失的核心能力 | 优先级 | 工程复杂度 |
| :--- | :--- | :--- | :---: | :---: |
| **1. 多源被动采集层（Passive Ingestion）** | ⭐⭐（已有 IM 对话渠道，被动等 `@` 或私聊） | 后台静默同步的 Connectors 框架、统一原始事件流 `RawEvent` 与增量游标 | **P0** | 中-高 |
| **2. 全源定时 Dreaming 与实体记忆图谱** | ⭐⭐⭐（已有闲置 Deep Dream → 扁平 `MEMORY.md`） | 每 2 小时全源消化、实体/关系 Schema（人物/项目/话题/日程/知识/生活）、原文溯源 URI、关系图谱视图 | **P0** | 高 |
| **3. 主动待办引擎（Todo）与系统级 DDL 提醒** | ⭐⭐（已有 Cron 定时任务与收件箱，需手动创建） | 独立 `Todo` 数据模型、Dreaming 自动挖掘隐含任务与 DDL、优先级排序、Electron 原生系统弹窗通知 | **P0** | 中 |
| **4. 「Work」编排、外部 Coding Agent 桥接与双路核对** | ⭐⭐⭐（已有内部 Team / Subagent / HTML 产物预览） | 待办一键派发 Work、Codex / Claude Code CLI 适配器、Maker + Checker 独立核对机制、实时执行进度看板 | **P1** | 高 |
| **5. 原生音频多模态理解与灵感捕捉** | ⭐⭐（已有传统多厂商 ASR/TTS 管线） | 录音目录自动监听、Native Audio 多模态接口（保留说话人/语气/停顿）、灵感自动关联项目计划与波形定位 | **P2** | 中-高 |
| **6. 自动复盘闭环与产品交互收拢** | ⭐⭐（可手配定时任务；Windows 桌面端成熟） | 开箱即用的每晚 22:00 日报 / 周日周报聚合器、面向个人助理的轻量主视图分层、macOS 打包与权限适配（按需） | **P1** | 低-中 |

---

## 二、对标样本拆解：Jarvis 视频核心能力清单

按参考视频时间轴（`00:00`–`01:44`）拆解出 7 个关键产品场景：

| 时间戳 | 场景 / 能力 | 关键交互与细节 | 背后依赖的技术能力 |
| :--- | :--- | :--- | :--- |
| `00:04` | **多源数据汇聚** | 自动打通飞书、Gmail、Notion、GitHub、微信、Just Press Record（录音），将分散的聊天、邮件、文档、代码、语音统一接入本地 | 后台静默同步器（Connector）、OAuth/Token 管理、增量游标、附件本地索引 |
| `00:12` | **Dreaming（后台定时消化）** | 每 **2 小时**自动整理零散信息，展示“本轮整理摘要”（如“移动端改版进入评审，预算待确认”）、统计维度：`18 条记录 · 3 个来源 · 2 个节点` | 定时任务调度、增量事件读取、LLM 信息抽取与实体合并、整理日志可视化 |
| `00:16`–`00:20` | **分类记忆与零手建主动提醒** | 记忆视图按 **项目 / 人物 / 话题 / 日程 / 知识 / 生活** 分类；用户从未手工创建提醒，系统主动弹窗提示 **「签署场地合同 · 今天 17:00 截止」**，并可直接点开附件 `场地预订协议.pdf` | 隐含 DDL 与承诺提取、提醒触发器、原生桌面通知弹窗、附件 URI 溯源与直达 |
| `00:24`–`00:36` | **人物关系网络与项目卡点问答** | 构建以「我」为中心的人物关系图谱（如 **唐悦 · Nina / 移动端改版 / 原型设计**），记录“谁答应了什么、卡在哪一步”（如“确认交互稿”“周四评审”）；问答“上次评审，谁负责打样？”可精确给出“唐悦负责打样 · 第一版” | 实体-关系图存储（Person ↔ Project ↔ Task/Blocker）、时间线与来源溯源、图谱增强检索 |
| `00:40`–`01:00` | **原生音频理解与灵感归档** | 通过多模态音频模型（视频中称 Astra 6.3）直接听原始录音，分辨说话人（同事 vs 我）以及语气里的**迟疑与兴奋**；随口提到的“下雨天热汤卖空 → 备货单能不能跟着天气走”，自动匹配历史记忆并归入 **「门店备货 / 项目 / 新想法」**，保留音频波形与 `08:46` 时间戳 | 录音文件监听、Native Audio 多模态模型输入、说话人分离与情绪识别、历史项目语义匹配与自动追加 |
| `01:04`–`01:24` | **待办一键派发 Work + 双路核对 + 预览** | 「今天的待办」按优先级排列；点击派发按钮直接交给 **Work** 执行：**Codex** 负责搭建本周订单看板，同时 **Claude Code** 独立核对 `orders.csv` 的 **1,248 笔订单**，进度实时同步、互相把关；完成后直接弹出可交互 **HTML 预览** | Todo → Work 任务派发、外部 CLI Agent 适配、Maker/Checker 双路协作、进度事件流（SSE/WS）、产物预览 |
| `01:28`–`01:32` | **自动复盘与本机隐私** | 每晚 **22:00** 自动生成「今日复盘（进展 + 下一步）」，每周日生成「本周复盘」；强调全部记忆仅留在本地设备 | 跨模块数据聚合（Todo/Dreaming/Work）、日报/周报模板、本地优先 SQLite + 文件存储 |

---

## 三、Navora 现状盘点（可直接复用的核心资产）

以下模块已在 Navora 仓库中落地，补足方案应**优先复用与扩展，避免重复造轮子**：

| 领域 | 现有仓库路径 | 已有能力摘要 | 对标 Jarvis 的可复用价值 |
| :--- | :--- | :--- | :--- |
| **记忆存储与检索** | [`agent/memory/storage.py`](../../agent/memory/storage.py) | 基于 SQLite + FTS5 + 向量后端的混合检索存储，已处理 CJK 分词、trigram 回填、写锁并发安全 | 可直接扩展承载 `RawEvent`、`Entity`、`Relation`、`Todo` 等结构化表（或同库分表/伴生 SQLite 库），保持纯本地单机部署特性 |
| **摘要与 Deep Dream** | [`agent/memory/summarizer.py`](../../agent/memory/summarizer.py) | 已实现上下文裁剪摘要（写入每日记忆）和 Deep Dream（从每日记忆蒸馏出精炼 `MEMORY.md` + 梦境日记） | 已具备“整理 → 提炼 → 写日记”的 Prompt 与异步执行骨架，可直接演进为全源定时 Dreaming 管线 |
| **自主进化与回滚** | [`agent/evolution/trigger.py`](../../agent/evolution/trigger.py) | 后台守护线程定期扫描会话空闲状态或上下文压力（80% 阈值），触发进化并支持快照回滚 | 守护线程扫描与状态防重入机制可直接复用于定时 Dreaming 与 Connector 增量调度 |
| **记忆管理 UI** | [`channel/web/templates/views/memory.html`](../../channel/web/templates/views/memory.html) | 已有记忆文件列表、搜索、向量索引重建、梦境/自主进化标签页及快照回滚 UI | 可作为新「分类记忆 + 本轮整理摘要 + 关系图谱」面板的直接载体 |
| **知识库与图谱** | [`agent/knowledge/service.py`](../../agent/knowledge/service.py) | Markdown Wiki 知识库（`index.md`、`log.md`、分类文档），配合 Web 端 D3 图谱基础 | 现成的文件原子写入、异步重建索引队列和 D3 图谱渲染能力可直接复用到人物/项目关系图谱 |
| **定时调度与收件箱** | [`agent/tools/scheduler/scheduler_service.py`](../../agent/tools/scheduler/scheduler_service.py)、[`channel/web/templates/views/tasks.html`](../../channel/web/templates/views/tasks.html)、[`channel/web/templates/views/inbox.html`](../../channel/web/templates/views/inbox.html) | 完整 Cron 调度器、任务执行记录、定时结果收件箱（支持打开原任务/原对话） | 可直接承载“每 2 小时 Dreaming”、“每晚 22:00 日报”、“每周日周报”以及“Connector 定时轮询”任务 |
| **多 Agent 与委派** | [`agent/team.py`](../../agent/team.py)、[`agent/multiagent/`](../../agent/multiagent)、[`agent/tools/subagent/subagent.py`](../../agent/tools/subagent/subagent.py)、[`agent/tools/agent_delegate/agent_delegate.py`](../../agent/tools/agent_delegate/agent_delegate.py) | 支持多角色 Agent 团队、独立子 Agent 执行、跨 Agent 委派与消息传输 | 可作为「Work」编排引擎的内部 Worker 底座，后续再横向扩展外部 CLI Agent 适配器 |
| **产物汇集与预览** | [`channel/web/templates/views/artifacts.html`](../../channel/web/templates/views/artifacts.html) | 自动汇集对话中生成的网页（HTML）、文档、图片、音视频，提供侧边预览、跳转原对话、外部打开和下载 | 与视频 `01:24` 的「HTML 预览」高度契合，Work 完成后直接写入 Artifact 元数据即可复用预览面板 |
| **桌面客户端壳** | [`desktop/src/main/index.ts`](../../desktop/src/main/index.ts) | Electron 壳封装 PyInstaller Python 后端，本地 `~/.cow` 数据目录，已引入 Electron `Notification`、托盘、桌宠与自动更新 | 无需另建桌面端，可直接接入原生系统通知、点击弹窗跳转附件/待办、后台常驻运行 |
| **语音抽象层** | [`voice/`](../../voice) | 多厂商 ASR（语音转文字）与 TTS（文字转语音）工厂与格式转换（`audio_convert.py`） | 可在其旁路新增 Native Audio 多模态 Provider，复用格式转换和配置管理 |
| **控制台导航框架** | [`channel/web/templates/layout/sidebar.html`](../../channel/web/templates/layout/sidebar.html) | 模块化侧边栏（对话、收件箱、智能体、配置、能力、记忆、知识、通道、定时等） | 具备视图路由框架，便于新增「待办」「Work」「复盘」入口或提供视图分层模式 |

---

## 四、六大核心缺口（Gap）详细分析与补足方案

### Gap 1：多源被动采集层（Passive Ingestion Connectors）

- **现状判定**：Navora 当前的飞书、微信、Telegram 等属于 **IM 对话渠道（Channel）**——只有用户主动发送消息或 `@机器人` 时，内容才会进入对话链路。对于未主动发给 AI 的邮件、群聊讨论、文档更新、GitHub Issue/PR、本地录音等**环境信息**，系统完全“看不见”。
- **缺什么（具体子项）**：
  1. 统一的 Connector 抽象接口（鉴权、增量拉取、游标持久化、速率限制、健康状态检测）；
  2. 首批高价值数据源连接器：Gmail/IMAP 邮件、飞书消息与云文档、Notion 页面、GitHub Issues/PR/Notifications、本地文件夹监听（含 PDF/文档/CSV/录音文件）；
  3. 统一的原始事件流存储（Raw Event Store）与内容去重/附件本地索引机制。
- **建议补足方案**：
  - **数据模型**：在本地 SQLite 中新增两张表：
    - `raw_events`：`id`, `source`（`feishu`/`gmail`/`notion`/`github`/`local_audio`/`local_file`）, `source_id`（用于去重）, `event_type`, `author`, `title`, `content`, `attachments_json`（本地路径或远程 URI）, `occurred_at`, `ingested_at`, `dream_status`（`pending`/`processed`/`ignored`）；
    - `sync_cursors`：`source`, `account_id`, `cursor_json`, `last_sync_at`, `last_error`, `enabled`。
  - **后端模块**：新建 `agent/connectors/`（`base.py`, `registry.py`, `store.py`, `runner.py`），按各数据源拆分子模块；利用 [`agent/tools/scheduler/scheduler_service.py`](../../agent/tools/scheduler/scheduler_service.py) 定时增量拉取，本地目录优先支持轮询 + `watchdog`（可选依赖）。
  - **前端 UI**：在设置/通道视图下新增「数据源（Data Sources）」标签页，管理各 Connector 授权、同步范围（如只拉取哪些目录/群/仓库）、同步频率与最近同步日志。
  - **复用点**：复用 `config.json` 凭据管理思路与本地 `~/.cow` 数据目录；附件解析复用现有文件读取/文本抽取能力。
- **关键难点与避坑点**：
  - **噪声控制**：全量消息往往 90% 是无意义寒暄或通知，必须设置“同步范围白名单 + 本地规则初筛（长度/发件人/关键词）”，避免下游 LLM 成本爆炸；
  - **幂等与断点续传**：所有数据源必须以 `(source, source_id)` 建唯一索引，确保重启或重试不重复入库；
  - **OAuth Token 安全与刷新**：桌面端无公网回调时需支持本地 loopback 回调或 API Token / 应用密钥模式。

---

### Gap 2：全源定时 Dreaming 与实体级记忆图谱

- **现状判定**：[`agent/memory/summarizer.py`](../../agent/memory/summarizer.py) 已有 Deep Dream 能力，但存在三个明显局限：① 只在**会话裁剪或空闲**时触发，不感知外部数据源；② 产出是扁平的 `MEMORY.md`（目标 50 条以内，无日期前缀，适合放进 System Prompt，不适合承载大量实体关系与原文溯源）；③ [`agent/knowledge/service.py`](../../agent/knowledge/service.py) 偏用户显式维护的 Wiki，没有自动抽取人物/项目/承诺/卡点的流水线。
- **缺什么（具体子项）**：
  1. **定时全源 Dreaming 管线**（默认每 2 小时执行一次，消费 `raw_events` 中 `dream_status='pending'` 的增量数据 + 近期对话记录）；
  2. **结构化实体与关系 Schema**：覆盖 **项目 / 人物 / 话题 / 日程 / 知识 / 生活** 六大分类，明确表达 `人物 ↔ 项目 ↔ 承诺/卡点/DDL` 的关系；
  3. **原文与附件溯源链**：每个记忆节点和结论必须挂接来源 `raw_event_id`、原文件/PDF 路径、发生时间与原句摘录；
  4. **本轮整理摘要与人物关系图谱 UI**：可视化展示“18 条记录 · 3 个来源 · 2 个节点”以及交互式人物/项目网络。
- **建议补足方案**：
  - **数据模型**（扩展 [`agent/memory/storage.py`](../../agent/memory/storage.py) 同库或新建伴生 `knowledge_graph.db`）：
    - `mem_entities`：`id`, `category`（`project`/`person`/`topic`/`schedule`/`knowledge`/`life`）, `name`, `aliases_json`, `summary`, `status`, `updated_at`；
    - `mem_relations`：`id`, `src_entity_id`, `dst_entity_id`, `relation_type`（如 `owns`/`blocked_by`/`promised`/`mentioned_in`/`related_to`）, `evidence_event_id`, `evidence_excerpt`, `confidence`, `occurred_at`；
    - `dream_runs`：`id`, `started_at`, `finished_at`, `events_count`, `sources_json`, `nodes_updated`, `todos_created`, `digest_text`。
  - **后端模块**：在 `agent/memory/` 下扩展 `dream_pipeline.py`（保留现有 `MEMORY.md` 精炼输出，新增结构化 JSON 抽取与实体消歧合并逻辑），并同步更新 FTS5 / 向量检索索引，让问答时可先检索实体邻居再召回原文证据。
  - **前端 UI**：扩展 [`channel/web/templates/views/memory.html`](../../channel/web/templates/views/memory.html)，新增顶部「Dreaming 状态卡（本轮整理摘要 + 统计 + 立即整理按钮）」、六大分类筛选栏，以及复用 D3 的「人物 / 项目关系图谱」视图（点击节点侧滑展开关联任务、承诺与原文链接）。
  - **复用点**：复用 [`agent/memory/summarizer.py`](../../agent/memory/summarizer.py) 的 LLM 调用与异步保护、[`agent/evolution/trigger.py`](../../agent/evolution/trigger.py) 的防重入锁、[`agent/knowledge/service.py`](../../agent/knowledge/service.py) 的 D3 图谱基础。
- **关键难点与避坑点**：
  - **实体消歧（Entity Resolution）**：同一人可能有中文名、英文名、邮箱前缀、飞书昵称（如视频中的“唐悦”和“Nina”），必须维护 `aliases_json` 并先做规则/向量候选召回再让 LLM 确认合并；
  - **防止幻觉污染长期记忆**：所有抽取条目必须强制附带 `evidence_event_id` 与原文引用，低置信度内容进入“待确认”而非直接覆写历史事实；
  - **System Prompt 膨胀**：结构化图谱走按需工具检索，**不要**全量塞进 System Prompt；`MEMORY.md` 继续保持 ≤ 50 条高密度用户画像/核心偏好。

---

### Gap 3：主动待办引擎（Todo）与系统级 DDL 提醒

- **现状判定**：[`channel/web/templates/views/tasks.html`](../../channel/web/templates/views/tasks.html) 是 **Cron 定时任务管理器**（用来跑周期性 Prompt/脚本），[`channel/web/templates/views/inbox.html`](../../channel/web/templates/views/inbox.html) 是**定时结果收件箱**。两者都假设用户已显式创建任务，缺少面向日常工作的「待办事项（Todo）」与“无需手动创建即可在 DDL 前主动提醒”的机制。
- **缺什么（具体子项）**：
  1. 独立的 `Todo` 数据模型（支持自动抽取与手动新建双来源）；
  2. 基于 DDL、阻塞关系与项目重要度的自动优先级排序；
  3. **去重与完成态感知**（若邮件/聊天里已确认“合同已签”，自动标记待办完成或提示核销，避免反复打扰）；
  4. **Electron 原生系统通知弹窗**，且点击通知可直接打开关联附件（如 `场地预订协议.pdf`）或定位到原消息。
- **建议补足方案**：
  - **数据模型**：新增 `todos` 表：
    - `id`, `title`, `description`, `status`（`inbox`/`today`/`in_progress`/`done`/`snoozed`/`dismissed`）, `priority`（`p0`-`p3` 或评分）, `due_at`, `remind_at`, `project_entity_id`, `assignee_entity_id`, `source_type`（`dreaming`/`manual`/`audio`）, `source_event_id`, `attachments_json`, `work_run_id`, `created_at`, `updated_at`。
  - **后端模块**：新建 `agent/todo/service.py`（CRUD、优先级排序、与 Dreaming 抽取结果的合并去重），并在 `channel/web/api/` 增加 `todos.py` 接口；在 [`agent/tools/scheduler/scheduler_service.py`](../../agent/tools/scheduler/scheduler_service.py) 中挂接轻量的“到期提醒扫描器”（每分钟检查 `remind_at <= now` 且未提醒的条目）。
  - **桌面通知通道**：在 [`desktop/src/main/index.ts`](../../desktop/src/main/index.ts) 中利用已引入的 Electron `Notification` 注册 IPC/轮询（或 WebSocket/SSE 事件）弹出系统原生提醒，支持点击后调用 `shell.openPath` 打开本地附件或唤起主窗口跳转到对应 Todo 详情。
  - **前端 UI**：新增独立「待办（Today / Todo）」视图，分为“今天的待办（按优先级排列）”“待确认（AI 自动提取）”“全部/已完成”，每条待办卡片包含：DDL 标签、来源图标、关联附件快捷打开、以及 **「派发给 Work」按钮**。
  - **复用点**：Web 端无法弹出系统通知时可降级回落到 [`channel/web/templates/views/inbox.html`](../../channel/web/templates/views/inbox.html) 提醒列表；定时扫描机制复用 `scheduler_service.py`。
- **关键难点与避坑点**：
  - **过度打扰（Alert Fatigue）**：AI 自动提取的提醒如果误报率高会很快被用户关闭，建议区分 **高确定性 DDL（直接弹窗）** 与 **低确定性建议（进入“待确认”角标，不弹窗）**，并提供免打扰时段；
  - **相对时间解析**：文本中的“这周五前”“明天下午”“下周二”必须严格基于原事件 `occurred_at`（而非 Dreaming 执行时间）换算为绝对时间戳。

---

### Gap 4：「Work」执行编排、外部 Coding Agent 桥接与双路交叉核对

- **现状判定**：Navora 已有 [`agent/team.py`](../../agent/team.py)、[`agent/multiagent/`](../../agent/multiagent)、[`agent/tools/subagent/subagent.py`](../../agent/tools/subagent/subagent.py) 和 [`agent/tools/agent_delegate/agent_delegate.py`](../../agent/tools/agent_delegate/agent_delegate.py)，具备多 Agent 协作底层能力；[`channel/web/templates/views/artifacts.html`](../../channel/web/templates/views/artifacts.html) 也支持 HTML 网页预览。但当前偏**聊天窗口内的文本协作**，缺少结构化任务看板、外部专业 Coding Agent 接入，以及视频中极具信任感的“执行者 + 独立核对者”双路把关体验。
- **缺什么（具体子项）**：
  1. **Todo → Work 一键派发**链路（自动打包任务描述、关联项目记忆、相关附件路径如 `orders.csv` 作为执行上下文）；
  2. **外部 Coding Agent Worker 适配器**：支持调用本机已安装的 **Codex CLI**、**Claude Code CLI**（以及后续 MCP Worker），而非仅限内置 Python Agent；
  3. **Maker（执行者）+ Checker（独立核对者）双路协作模式**：Maker 负责产出（如生成 HTML 订单看板），Checker 用独立上下文/工具核对数据准确性（如独立解析 `orders.csv` 核对 1,248 笔订单总和），核对不通过则自动回传修正；
  4. **实时进度看板与产物直达**：可视化显示各 Worker 实时步骤、进度条/校验计数、日志摘要，完成后自动登记到 Artifacts 并提供一键 HTML 预览。
- **建议补足方案**：
  - **数据模型**：新增 `work_runs` 与 `work_workers` 表：
    - `work_runs`：`id`, `todo_id`, `title`, `mode`（`single`/`maker_checker`/`team`）, `workspace_dir`, `status`（`queued`/`running`/`verifying`/`completed`/`failed`/`cancelled`）, `artifact_ids_json`, `summary`, `started_at`, `finished_at`；
    - `work_workers`：`id`, `run_id`, `role`（`maker`/`checker`/`assistant`）, `engine`（`internal`/`codex_cli`/`claude_code_cli`）, `task_prompt`, `status`, `progress_pct`, `progress_label`（如 `已核对 332 / 1,248`）, `output_summary`, `log_path`。
  - **后端模块**：新建 `agent/work/`（`orchestrator.py`, `events.py`, `workers/base.py`, `workers/internal_worker.py`, `workers/codex_worker.py`, `workers/claude_code_worker.py`）；通过 SSE 向前端推送结构化进度事件（如进度百分比、当前核对条数、产出的文件路径）。
  - **前端 UI**：新增「Work」执行视图（支持双栏并行卡片，直观展示 Maker 与 Checker 的实时同步状态与核对进度条），并在完成后内嵌或一键拉起 [`channel/web/templates/views/artifacts.html`](../../channel/web/templates/views/artifacts.html) 的预览抽屉。
  - **复用点**：内部 Worker 直接复用 `subagent.py` / `team.py`；执行结果文件自动注册到 `artifacts` 体系；命令执行安全性复用现有 `agent/tools/bash/` 与权限机制。
- **关键难点与避坑点**：
  - **外部 CLI 输出解析不稳定**：Codex / Claude Code CLI 的输出格式和参数会随版本变化，适配器必须做版本探测、结构化 JSON/stream-json 模式优先、异常退出与超时兜底，并在界面清晰显示“未检测到本机 CLI”及降级为内置 Agent 的选项；
  - **执行目录与权限隔离**：Work 任务默认在独立工作目录或副本中运行，涉及覆盖原数据或外部写操作时必须走人工确认闸门；
  - **进度可观测性**：避免假进度条——仅当 Worker 实际回报结构化进度（如行号/测试项/子任务数）时显示精确百分比，否则显示当前活跃步骤与耗时。

---

### Gap 5：原生音频多模态理解与语音灵感捕捉

- **现状判定**：[`voice/`](../../voice) 目录目前封装了多厂商的传统 **ASR（语音转文字）+ TTS（文字转语音）**，主要用于对话消息的语音收发。传统 ASR 只输出纯文本，会丢失**谁在说话、语气迟疑还是兴奋、停顿与背景语境**，且缺少自动监听本地录音目录并将其关联到历史项目计划的能力。
- **缺什么（具体子项）**：
  1. **录音目录监听与导入**：自动监测指定文件夹（如 Just Press Record / iCloud / 同步盘 / 本地录音目录），识别新增 `.m4a`/`.mp3`/`.wav` 文件并入库 `raw_events`；
  2. **原生音频多模态理解通道（Native Audio Provider）**：直接将原始音频文件送入支持音频理解的多模态模型，输出带时间戳的转写、说话人区分、语气/情绪标签、核心灵感与潜在行动项；
  3. **灵感 → 历史项目自动匹配归档**：拿提取的灵感在实体记忆图谱（Gap 2）中检索最相关项目（如“门店备货”），自动挂接到该项目“新想法”区块；
  4. **音频波形与时间戳卡片 UI**：在记忆/项目详情中可直观看到波形条，并从对应时间戳（如 `08:46`）直接回听关键片段。
- **建议补足方案**：
  - **后端模块**：
    - 在 `voice/` 下新增 `multimodal_audio.py`（统一接口 `analyze_audio(file_path, context_hint) -> AudioAnalysisResult`），定义可插拔 Provider（优先适配 Gemini 原生音频 / OpenAI 原生音频 API；不支持原生音频时自动降级为“现有 ASR + 文本情感/要点 LLM 摘要”）；
    - 在 `agent/connectors/` 中新增 `local_audio.py` 连接器，复用 `voice/audio_convert.py` 做长音频切片/格式归一化（例如按静音或固定时长分片，避免超出模型单次音频长度限制）。
  - **数据模型**：在 `raw_events` 之外补充 `audio_segments` 表：`event_id`, `speaker_label`, `start_ms`, `end_ms`, `transcript`, `tone_tag`（如 `hesitant`/`excited`/`neutral`）, `idea_summary`, `linked_entity_id`。
  - **前端 UI**：在项目记忆详情页展示「新想法 / 语音灵感」卡片，集成轻量波形渲染与点击时间戳跳转播放（`<audio>` `currentTime` 定位）。
  - **复用点**：复用 `voice/audio_convert.py`（ffmpeg/转码能力）与 `artifacts` 的音视频本地安全读取通道。
- **关键难点与避坑点**：
  - **长音频成本与隐私**：1 小时会议录音直接上传多模态模型耗时且费用高，建议先用本地 VAD（语音活动检测）剔除静音段并按时长切片，且在 UI 明确标识哪些音频会被发送到云端模型（或支持纯本地 Whisper 降级）；
  - **无依据强行归类**：不是每段录音都属于某个现有项目，必须设置相似度阈值，未命中时归入“未分类灵感收件箱”。

---

### Gap 6：自动日报/周报复盘闭环与产品交互收拢

- **现状判定**：Navora 理论上可通过用户自己写 Prompt 配 Cron 任务来生成日报，但这不是**开箱即用的个人复盘系统**。此外，当前侧边栏 [`channel/web/templates/layout/sidebar.html`](../../channel/web/templates/layout/sidebar.html) 面向的是**极客/管理员控制台**（并排陈列对话、收件箱、智能体、配置、能力、记忆、知识、通道、定时等），信息密度较高，缺少日常高频聚焦的主视角；桌面端目前打包重心也在 Windows。
- **缺什么（具体子项）**：
  1. **内置「今日复盘 / 本周复盘」聚合引擎**（默认每晚 22:00 与每周日自动触发，一键可开关和调整时间）；
  2. **结构化复盘视图**：按「进展（Completed / Delivered）」与「下一步（Next Steps）」呈现，并能点击回溯对应的 Todo、Dreaming 变化和 Work 产物；
  3. **交互视角收拢**：在保留全部开发者/控制台功能的前提下，提供面向日常个人助理的轻量模式/主入口（对话 / 记忆 / 待办 / Work）；
  4. **跨平台桌面端补齐（按需）**：如果核心目标用户或演示环境是 Mac，需补齐 macOS 构建签名、托盘、通知权限及本地目录授权引导。
- **建议补足方案**：
  - **后端模块**：新建 `agent/review/service.py`，直接从 SQLite 聚合时间窗内的 `todos`（已完成/延期）、`dream_runs`（新增节点与重要事件）、`work_runs`（交付产物与核对结论），生成结构化复盘记录写入 `reviews` 表（同时可推送一份摘要到桌面通知或 IM）。
  - **调度挂载**：在 [`agent/tools/scheduler/scheduler_service.py`](../../agent/tools/scheduler/scheduler_service.py) 中预置系统级（默认可配置）日报/周报任务模板。
  - **前端 UI**：在侧边栏顶部的核心高频区收敛为「对话 / 待办 / Work / 记忆（含复盘入口）」，其余“智能体 / 能力 / 知识 / 通道 / 配置 / 定时”折叠进「管理与配置」分组，降低日常使用心智负担；复盘卡片提供「日报 / 周报」切换 Tab。
- **关键难点与避坑点**：
  - **空数据日体验**：若某天几乎没有新事件或完成项，复盘不应强行编造进展，应如实呈现“今日无新增交付”并温和列出未完成的遗留事项；
  - **保持向后兼容**：调整侧边栏分层时不要破坏现有路由（`check-router.mjs`）及高级用户直达配置页的习惯。

---

## 五、关键判断与取舍（什么该做、什么不该硬抄）

1. **微信数据采集：守住合规与稳定边界，不做高风险逆向 Hook**
   - 视频里将微信直接纳入多源采集，但在真实桌面产品中，逆向 Hook 微信本地数据库或客户端存在极高的封号风险、版本升级即失效和维护成本。
   - **建议取舍**：首批优先接入开放协议与稳定数据源——**飞书开放平台、Gmail/IMAP、Notion API、GitHub API、本地文件夹（含导出记录与录音目录）**；微信继续通过现有合规的官方/插件渠道接入，或仅提供“手动导入聊天导出文件”的可选入口。

2. **模型无关设计：把 “Astra 6.3” 抽象成能力接口，而非绑定单一厂商**
   - 视频中提到的 Astra 6.3 代表的是“高智商 + 原生音频理解 + 多模态”这一层能力。
   - **建议取舍**：在 Navora 中坚持模型无关架构——为 `Dreaming 抽取`、`Native Audio 音频理解`、`日常对话`、`Work 复杂执行` 分别允许配置不同模型角色（例如用便宜快速的模型做增量初筛，用强模型做最终图谱合并与复杂分析），兼容 Gemini / OpenAI / Claude / 国产模型及本地模型。

3. **成本、延迟与隐私的三重平衡**
   - 每 2 小时跑一次全源 Dreaming 如果设计粗糙，Token 消耗会迅速失控。
   - **建议取舍**：采用 **“三级漏斗”**：
     1. **本地规则预过滤**（零成本）：过滤系统垃圾邮件、机器人播报、重复通知、过短闲聊；
     2. **轻量模型初筛**（低成本）：判断事件是否包含新事实/承诺/DDL/灵感，无价值直接标 `ignored`；
     3. **强模型精炼合并**（按需）：仅对高价值批次做实体消歧、图谱更新与待办抽取。
   - **增量游标 + 单次预算上限**：每次 Dreaming 限制最大处理事件数和 Token 预算，超限留待下一周期；全部索引、图谱、待办和日志默认只存储在本地 `~/.cow` 目录，并在 UI 清晰提示外部 LLM API 的数据出境边界。

---

## 六、目标架构图与分阶段演进路线图

### 6.1 Navora 主动闭环目标架构图

```mermaid
flowchart TD
    subgraph Sources["多源数据输入"]
        S1["飞书 / 邮件 / Notion / GitHub"]
        S2["本地文档与 PDF / CSV"]
        S3["本地或同步录音目录"]
        S4["Navora 现有对话渠道"]
    end

    subgraph Ingestion["被动采集层 (Gap 1 & Gap 5)"]
        C1["Connectors 增量同步器"]
        C2["音频监听 + Native Audio 解析"]
    end

    subgraph LocalStore["本地优先存储 (~/.cow SQLite + 文件)"]
        DB1["raw_events & sync_cursors"]
        DB2["mem_entities & mem_relations (图谱)"]
        DB3["MEMORY.md / FTS5 / 向量索引"]
        DB4["todos & reviews & work_runs"]
    end

    subgraph Intelligence["主动认知与调度层 (Gap 2, 3, 6)"]
        D1["定时全源 Dreaming (每 2h)"]
        D2["DDL 提醒扫描器"]
        D3["自动复盘引擎 (22:00 日报 / 周日周报)"]
    end

    subgraph Execution["Work 执行与交付层 (Gap 4)"]
        W1["Work 编排器 (Maker + Checker)"]
        W2["内部 Subagent / Team"]
        W3["外部 Coding Agent (Codex / Claude Code CLI)"]
    end

    subgraph UI["桌面与 Web 交互层"]
        U1["分类记忆 & 人物关系图谱"]
        U2["今天的待办 & Electron 原生提醒"]
        U3["Work 实时进度看板"]
        U4["Artifacts HTML 预览 & 复盘卡片"]
    end

    S1 --> C1
    S2 --> C1
    S3 --> C2
    C1 --> DB1
    C2 --> DB1
    S4 --> DB1

    DB1 --> D1
    D1 --> DB2
    D1 --> DB3
    D1 --> DB4

    DB4 --> D2
    D2 --> U2
    DB2 --> U1
    DB4 --> D3
    DB2 --> D3
    D3 --> U4

    U2 -->|"一键派发"| W1
    W1 --> W2
    W1 --> W3
    W2 --> U3
    W3 --> U3
    W1 -->|"写入产物"| U4
    W1 -->|"回写完成态"| DB4
```

### 6.2 分阶段演进路线图

| 阶段 | 核心目标 | 关键交付物 | 验收标准（DoD） |
| :--- | :--- | :--- | :--- |
| **Phase 1：主动闭环 MVP**<br>（低风险、高复用） | 在不接大量外部 SaaS 前，先跑通“记忆 → 待办 → 复盘 → 派发内部 Agent → 预览”的日常闭环 | 1. 独立 `todos` 表、API 与「今天的待办」视图<br>2. 从现有对话与 Deep Dream 自动提取带 DDL/来源的待办<br>3. Electron 原生系统通知提醒（支持点击直达）<br>4. 内置每晚 22:00 日报 / 周日周报复盘引擎<br>5. 待办一键派发内部 Subagent 执行并跳转 Artifacts 预览<br>6. 侧边栏高频入口轻量分层 | • 连续对话中提到“周五 17:00 前提交合同”，无需手动建提醒，待办页自动出现且到点弹窗<br>• 点击待办派发任务后，可自动生成 HTML 并在 Artifacts 中预览<br>• 每晚自动生成包含今日进展与下一步的复盘记录 |
| **Phase 2：全源被动感知与图谱化**<br>（实现“未开口，已着手”质变） | 打通外部环境数据，升级为每 2 小时全源 Dreaming 和结构化人物/项目图谱 | 1. `agent/connectors/` 框架 + `raw_events` / `sync_cursors` 存储<br>2. 首批 3 个高价值连接器（推荐：飞书 / Gmail(IMAP) / GitHub 或本地文件夹）<br>3. `mem_entities` / `mem_relations` 表与每 2 小时全源 Dreaming 管线（含三级漏斗过滤）<br>4. 分类记忆视图（6 大分类）+ 整理摘要卡 + D3 人物关系图谱<br>5. 附件（PDF/文档）本地索引与提醒弹窗直达 | • 不在 Navora 对话框输入任何内容，外部邮件/飞书/文档里的新 DDL 也能在下一轮 Dreaming 后出现在待办并附原文件链接<br>• 在对话中询问“某项目上次评审谁负责某事”，能基于图谱与原文证据准确回答并溯源 |
| **Phase 3：Work 外部编排与原生音频灵感**<br>（补齐视频两大差异化亮点） | 升级为可信的协同工作台，并打通语音灵感到项目记忆的自动归档 | 1. `agent/work/` 编排器 + `Codex CLI` / `Claude Code CLI` 适配器<br>2. Maker + Checker 双路核对协议与 SSE 实时进度看板<br>3. 本地录音目录监听连接器<br>4. `voice/multimodal_audio.py` 原生音频多模态接口（含 ASR 降级策略）<br>5. 语音灵感自动匹配项目卡片 + 波形时间戳回听<br>6. （按需）macOS 桌面端打包、签名与系统权限引导 | • 给定 CSV 与看板任务，可一键启动“执行 + 独立核对”双 Worker，实时看到核对计数与状态同步，最终输出已核对的 HTML 预览<br>• 向监听目录放入一段录音后，系统能区分说话人与语气，将灵感自动归入对应项目计划并支持按时间戳回听 |

---

## 七、GitHub 开源参考与可借鉴架构

针对上述 6 个核心缺口，筛选出与 Navora（Python 后端 + Electron 桌面端 + 本地 SQLite）技术栈或本地优先理念高度契合的代表性 GitHub 开源项目，提炼可直接借鉴的设计思路：

### 7.1 按模块对标参考

| 对应缺口 | GitHub 项目 | 定位与技术栈 | 可直接借鉴的技术点与设计思路 |
| :--- | :--- | :--- | :--- |
| **Gap 1：多源被动采集** | `MODSetter/SurfSense` | 本地/自托管 AI 知识库（Python FastAPI） | • **Read-into-KB 连接器模式**：将 Slack、Notion、Jira、Google Drive、本地 PDF/文档统一抽象为只读同步 Connector；<br>• **原文引用（Citation）溯源**：入库时保留来源类型、原始链接与片段偏移，便于点击直达原文档。 |
| **Gap 1 / 6：被动采集与调度** | `khoj-ai/khoj` | 开源“第二大脑”个人 AI 助理（Python） | • **增量哈希去重**：同步 Notion、GitHub、本地 Markdown 时按内容哈希增量更新，避免重复索引；<br>• **轻量自动化（Automations）**：把定时触发与个人上下文检索结合，可对接 Navora 现有 [`scheduler_service.py`](../../agent/tools/scheduler/scheduler_service.py)。 |
| **Gap 1 / 5：本地持续感知** | `screenpipe/screenpipe`（原 `mediar-ai/screenpipe`） | 24/7 本地屏幕 OCR + 音频录制引擎（Rust + SQLite） | • **本地 SQLite 事件流 + MCP 暴露**：后台静默落盘本地 SQLite，再通过 REST API / MCP 给外部 Agent 消费的解耦架构；<br>• 音频采集与说话人分离（Speaker Diarization）管线设计。 |
| **Gap 2：实体级记忆图谱** | `getzep/graphiti` | 实时**双时态（Bi-temporal）**知识图谱框架（Python） | • **最贴合 Jarvis 人物/项目记忆的参考**：引入 `Episode`（原始事件）→ `Entity`（人物/项目）→ `Edge`（关系/承诺）三层模型；<br>• **双时态失效机制**：每条边带 `valid_at` / `invalid_at`，事实变更时标记旧边失效而非粗暴覆盖，支持回溯历史状态；<br>• *落地建议*：不引入 Neo4j，直接将其抽取 Prompt、实体消歧与双时态字段移植到 Navora 现有 SQLite（[`storage.py`](../../agent/memory/storage.py)）。 |
| **Gap 2：记忆更新去重** | `mem0ai/mem0` | 通用 Agent 记忆层（Python） | • **ADD / UPDATE / DELETE / NOOP 四态更新决策**：整理新事件前先召回相似旧记忆，再由 LLM 决定新增、合并、删冲突或忽略，避免 Dreaming 越整理越臃肿。 |
| **Gap 2：图谱流水线分层** | `topoteretes/cognee` | 本地文档/对话转知识图谱 SDK（Python） | • **`add → cognify → search` 分层**：将“快速零成本原始入库”与“后台定时批处理图谱化”解耦，天然契合“随时采集 + 每 2 小时 Dreaming”。 |
| **Gap 2：上下文预算隔离** | `letta-ai/letta`（原 MemGPT） | OS 式分层记忆 Agent（Python） | • **Core Memory 与 Archival Memory 严格隔离**：保留精炼的 `MEMORY.md` 进 System Prompt，把庞大的实体图谱和原始事件放在按需检索层。 |
| **Gap 3 / 5：主动待办与音频流** | `BasedHardware/omi` | 开源全天候语音穿戴与个人记忆系统（Python FastAPI） | • **VAD 静音切分 + 说话人分离 + 行动项提取**：重点借鉴其从连续对话/录音流中过滤闲聊、提取 Action Items（待办）去重，以及 **Proactive Notification（主动提醒降噪过滤）**逻辑；<br>• 在此之上叠加 Native Audio 多模态 API，可进一步补齐语气/迟疑/兴奋识别。 |
| **Gap 4：Work 看板与隔离执行** | `BloopAI/vibe-kanban` | 面向 Coding Agent 的看板编排工具 | • **最贴合视频里“待办 → 一键派发 Work”的产品参考**：每个任务卡片绑定独立 `git worktree` + 分支 + Agent 会话，彻底避免并行修改文件冲突；统一驱动 Claude Code、Codex、Gemini CLI 并支持 Diff 审阅。 |
| **Gap 4：外部 Agent 通信协议** | `agentclientprotocol`（ACP） | AI Coding Agent 通信标准（类似 LSP） | • 通过 `stdio` 上的 JSON-RPC 统一调度器与外部 Coding Agent（Claude Code / Codex / Gemini CLI）的会话、进度与工具权限；<br>• 兼容 ACP 可避免为各家 CLI 编写脆弱的终端正则解析器。 |
| **Gap 4：Maker + Checker 协作** | `awslabs/cli-agent-orchestrator` | AWS Labs 开源多 CLI Agent 编排底座 | • **Supervisor + 多 Worker + 独立 Reviewer** 编排范式，直接对应视频中“Codex 搭看板 + Claude Code 独立核对”的双路校验模式。 |
| **Gap 5：本地无侵入录音笔记** | `fastrepl/anarlog`（Hyprnote） | 本地优先 AI 会议记事本 | • 无机器人侵入的本地系统音频 + 麦克风采集、BYOL（自带模型），以及原始笔记与音频上下文融合为结构化 Markdown 的交互流。 |

### 7.2 关键全局架构启发：反向暴露 Navora Local MCP Server

综合 `screenpipe/screenpipe` 及本地优先个人助理生态的实践，有一个值得在 Phase 2–3 引入的**高杠杆架构设计**：
- Navora 目前主要作为 **MCP Client** 调用外部工具（[`agent/tools/mcp/`](../../agent/tools/mcp)）；
- 当本地 SQLite 沉淀好 **实体图谱（`mem_entities`/`mem_relations`）、原始事件流（`raw_events`）与待办清单（`todos`）** 后，额外提供一个轻量的 **Navora Local MCP Server**，将个人记忆与项目上下文以标准 MCP 工具的形式暴露给本机运行的外部 **Claude Code / Codex**；
- 这样在 **Work** 派发复杂任务时，外部 Coding Agent 可以按需拉取项目历史背景、人物关系与相关文件路径，而不必一次性塞入超长 Prompt，真正打通 **「记忆 ↔ Work」** 双向闭环。

---

## 八、详细工期排期与交付里程碑

以 **1 名熟悉项目的全栈/AI 工程师（配合 AI 编程提效）** 为基准，按“投入产出比 + 依赖关系”拆分为 5 个 Sprint（总计约 **6.5–8.5 周**）：

| 优先级 | Sprint | 核心内容 | 预计工期 | 里程碑 | 状态 |
| :---: | :--- | :--- | :---: | :--- | :---: |
| **P0** | **Sprint 1：主动闭环 MVP** | 独立 Todo 待办引擎、对话/Deep Dream 自动提 DDL、Electron 原生系统弹窗提醒、每晚 22:00 日报 / 周日周报自动复盘、待办一键派发内部 Agent 并跳转产物预览 | **5–7 人日**<br>（1–1.5 周） | **M1**：无需外部 SaaS，单靠 Navora 现有对话即可跑通主动闭环 | ✅ 已完成 |
| **P0** | **Sprint 2：多源被动采集** | `agent/connectors/` 框架、`raw_events` / `sync_cursors`、首批 3 个高频数据源（本地文档目录 / GitHub Issues & PR / 通用 IMAP 邮箱）、本地规则噪声预过滤与前端「数据源」面板 | **6–8 人日**<br>（约 1.5 周） | **M2**：后台静默增量采集日常数字足迹 | ✅ 已完成 |
| **P0** | **Sprint 3：全源 Dreaming 与图谱** | 每 2 小时全源 Dreaming、SQLite 双时态实体关系表（`mem_entities` / `mem_relations` / `dream_runs`）、6 大分类记忆视图 + 整理摘要卡 + 交互式关系图谱与原文溯源 | **7–9 人日**<br>（1.5–2 周） | **M3**：真正实现“未开口，已着手”记忆与提醒体验 | ✅ 已完成 |
| **P1** | **Sprint 4：「Work」外部编排** | `agent/work/` 编排器、独立工作目录隔离、外部 Coding Agent（Codex / Claude Code CLI 探测与适配 + 内置降级引擎）、Maker + Checker 双路核对进度看板、Navora Local MCP Server | **7–10 人日**<br>（1.5–2 周） | **M4**：一键派发双路协同交付与交叉核对 | ✅ 已完成 |
| **P2** | **Sprint 5：原生音频与交互打磨** | 录音目录监听（`local_audio`）、[`voice/multimodal_audio.py`](../../voice/multimodal_audio.py) 原生音频多模态接口与降级管线、语音灵感自动匹配项目归档与波形时间戳回听 | **6–9 人日**<br>（1.5–2 周） | **M5**：完整对标视频全部核心体验 | ✅ 已完成 |

### 8.1 P0（Sprint 1）细分任务清单（已完成，2026-12-25 验收通过）

- [x] **S1-1 后端数据模型与服务**：新建 `agent/todo/`（[`store.py`](../../agent/todo/store.py)、[`extractor.py`](../../agent/todo/extractor.py)、[`service.py`](../../agent/todo/service.py)）与 `agent/review/`（[`service.py`](../../agent/review/service.py)），独立本地 `assistant.db` SQLite WAL 存储
- [x] **S1-2 记忆抽取联动**：在 [`agent/memory/summarizer.py`](../../agent/memory/summarizer.py) 的 `write_daily_summary` 与 `deep_dream` 链路中自动提取隐含待办、DDL 与附件并去重落库
- [x] **S1-3 定时提醒与自动复盘**：实现 `claim_due_reminders` 原子到期提醒扫描与 `start_review_background_loop`（每晚 22:00 自动生成日报、周日生成周报，幂等防重复）
- [x] **S1-4 Web API 与一键派发执行**：新增 [`channel/web/api/todos.py`](../../channel/web/api/todos.py) 与 [`channel/web/api/reviews.py`](../../channel/web/api/reviews.py)，支持待办 CRUD、到期提醒轮询、日报/周报生成与待办一键派发给内部 Agent 执行
- [x] **S1-5 Electron 原生桌面通知**：扩展 [`desktop/src/main/index.ts`](../../desktop/src/main/index.ts)、[`desktop/src/main/preload.ts`](../../desktop/src/main/preload.ts)、[`desktop.js`](../../channel/web/static/js/core/desktop.js) 与 [`notify.js`](../../channel/web/static/js/core/notify.js)，支持原生弹窗点击直达 `todos` 视图及本地附件
- [x] **S1-6 前端「待办与复盘」视图**：新增 [`todos.html`](../../channel/web/templates/views/todos.html) 与 [`todos.js`](../../channel/web/static/js/views/todos.js)（今天的待办 / 待确认 / 日报与周报切换 / 一键派发与产物跳转），接入侧边栏、`/todos` 路由与中/繁/英 i18n
- [x] **S1-7 自动化测试与验收**：
  - Python 单元测试（[`tests/test_todos_and_reviews.py`](../../tests/test_todos_and_reviews.py)）：`5/5 OK`
  - 路由契约检查（`tests/test_web_console_routing.py` + `check-router.mjs`）：`12/12 + all scenarios pass`
  - Web 前端 Node 测试（`node --test tests/web_*.test.cjs`）：`86/86 pass`

### 8.2 P0（Sprint 2）细分任务清单（已完成，2026-12-25 验收通过）

- [x] **S2-1 Connectors 存储与基础框架**：新建 `agent/connectors/`（[`base.py`](../../agent/connectors/base.py)、[`store.py`](../../agent/connectors/store.py)、[`noise_filter.py`](../../agent/connectors/noise_filter.py)、[`runner.py`](../../agent/connectors/runner.py)），在 `assistant.db` 落地 `connector_configs` 与 `raw_events`（`(source, source_id)` 唯一去重索引 + 密钥脱敏）
- [x] **S2-2 首批 3 个零风控高频数据源**：
  - [`local_folder.py`](../../agent/connectors/local_folder.py)：本地文档/笔记目录按 `mtime:size` 游标增量扫描（`.md`/`.txt`/`.csv`/`.pdf`/`.docx`）
  - [`github_connector.py`](../../agent/connectors/github_connector.py)：GitHub REST API v3 按 `since` 游标增量拉取 Issue/PR
  - [`imap_connector.py`](../../agent/connectors/imap_connector.py)：通用 SSL IMAP 按 UID 游标增量拉取邮件正文与附件名（原生兼容 Gmail / QQ / 163 / Outlook）
- [x] **S2-3 本地规则噪声预过滤与待办联动**：零 LLM 成本自动过滤过短消息、机器人播报（`dependabot[bot]` 等）与验证码/退订邮件；高价值新增事件自动触发待办/DDL 提取
- [x] **S2-4 Web API 与前端「数据源」工作台**：新增 [`channel/web/api/connectors.py`](../../channel/web/api/connectors.py)（`/api/connectors/*`），在 `/todos/sources` 新增数据源配置、一键同步与最近采集事件流面板
- [x] **S2-5 自动化测试与验收**：
  - Python 单元测试（[`tests/test_connectors.py`](../../tests/test_connectors.py) + [`tests/test_todos_and_reviews.py`](../../tests/test_todos_and_reviews.py)）：`9/9 OK`
  - 路由契约检查（`tests/test_web_console_routing.py` + `check-router.mjs`）：`12/12 + all scenarios pass`
  - Web 前端 Node 测试（`node --test tests/web_*.test.cjs`）：`86/86 pass`

### 8.3 P0（Sprint 3）细分任务清单（已完成，2026-12-25 验收通过）

- [x] **S3-1 双时态实体关系图谱存储**：新建 [`agent/memory/graph_store.py`](../../agent/memory/graph_store.py)，在 `assistant.db` 落地 `mem_entities`（6 大分类 + 别名消歧）、`mem_relations`（`valid_at`/`invalid_at` 双时态边失效 + 原文/URL 溯源）与 `dream_runs`
- [x] **S3-2 全源定时 Dreaming 管线**：新建 [`agent/memory/dream_pipeline.py`](../../agent/memory/dream_pipeline.py)，每 2 小时自动消费 `raw_events`（pending）与每日记忆文件，自动抽取人物/项目/话题/日程/生活节点与关系、补漏提取待办并产出整理摘要卡
- [x] **S3-3 GitHub Commits 增量同步增强**：在 [`agent/connectors/github_connector.py`](../../agent/connectors/github_connector.py) 补齐最近 Commits 同步，个人仓库无 Open Issue 时同样可沉淀开发动态
- [x] **S3-4 Memory Graph Web API 与前端「记忆图谱」视图**：新增 [`channel/web/api/memory_graph.py`](../../channel/web/api/memory_graph.py)（`/api/memory/graph`、`/api/memory/dream/run`、`/api/memory/entity`、`/api/memory/graph/query`），并在 [`memory.html`](../../channel/web/templates/views/memory.html) / [`memory.js`](../../channel/web/static/js/views/memory.js) 新增 `/memory/graph` 视图（Dreaming 摘要卡 + 6 分类筛选 + 交互式关系图谱 + 双时态关系溯源）
- [x] **S3-5 自动化测试与验收**：
  - Python 单元测试（[`tests/test_memory_graph.py`](../../tests/test_memory_graph.py) + Sprint 1/2 回归）：`12/12 OK`
  - 路由契约检查（`tests/test_web_console_routing.py` + `check-router.mjs`）：`12/12 + all scenarios pass`
  - Web 前端 Node 测试（`node --test tests/web_*.test.cjs`）：`86/86 pass`

### 8.4 P1（Sprint 4）细分任务清单（已完成，2026-12-25 验收通过）

- [x] **S4-1 Work 存储、引擎探测与编排器**：新建 `agent/work/`（[`store.py`](../../agent/work/store.py)、[`workers.py`](../../agent/work/workers.py)、[`orchestrator.py`](../../agent/work/orchestrator.py)），支持独立工作目录隔离、本机 `codex` / `claude` CLI 自动探测与非交互适配，以及内置 Maker（HTML 报告/CSV 概览生成）+ Checker（独立数据与产物完整性核对）平滑降级引擎
- [x] **S4-2 Navora Local MCP Server**：新建 [`agent/mcp_server/local_memory_server.py`](../../agent/mcp_server/local_memory_server.py)（JSON-RPC 2.0 over stdio），对外暴露 `query_memory_graph`、`list_todos`、`search_raw_events`、`get_latest_review` 4 个只读工具，供外部 Coding Agent 按需读取本地个人记忆
- [x] **S4-3 Work Web API 与双栏实时进度看板**：新增 [`channel/web/api/work.py`](../../channel/web/api/work.py)（`/api/work/engines`、`/api/work/runs`、`/api/work/start`），并在 `/todos/work` 新增 Work 看板（引擎状态条、MCP 命令提示、Maker + Checker 双栏进度条、待办一键派发 Work、HTML 产物直达预览）
- [x] **S4-4 自动化测试与验收**：
  - Python 单元测试（[`tests/test_work_and_mcp.py`](../../tests/test_work_and_mcp.py) + Sprint 1–3 回归）：`15/15 OK`
  - 路由契约检查（`tests/test_web_console_routing.py` + `check-router.mjs`）：`12/12 + all scenarios pass`
  - Web 前端 Node 测试（`node --test tests/web_*.test.cjs`）：`86/86 pass`

### 8.5 P2（Sprint 5）细分任务清单（已完成，2026-12-25 验收通过）

- [x] **S5-1 原生音频多模态分析与波形提取**：新建 [`voice/multimodal_audio.py`](../../voice/multimodal_audio.py)，支持 Gemini Native Audio API（说话人分离、语气迟疑/兴奋识别、灵感摘要）与本地 WAV 真实波形峰值提取 + 离线降级管线
- [x] **S5-2 本地录音目录监听与项目归档**：新建 [`agent/connectors/local_audio.py`](../../agent/connectors/local_audio.py)（注册为 `local_audio` 数据源），增量扫描录音文件并自动在 `MemoryGraphStore` 中匹配关联历史项目，持久化至 `audio_ideas` 表
- [x] **S5-3 Audio Ideas Web API 与波形时间戳回听 UI**：新增 [`channel/web/api/audio_ideas.py`](../../channel/web/api/audio_ideas.py)（`/api/audio/ideas`、`/api/audio/analyze`），在 `/todos/sources` 支持配置本地录音目录，并在 `/memory/graph` 新增「语音灵感归档」卡片区（可视化波形条 + 点击时间戳定位 `<audio>` 播放）
- [x] **S5-4 自动化测试与全量回归验收**：
  - Python 单元测试（[`tests/test_audio_ideas.py`](../../tests/test_audio_ideas.py) + Sprint 1–4 全量回归）：`19/19 OK`
  - 路由契约检查（`tests/test_web_console_routing.py` + `check-router.mjs`）：`12/12 + all scenarios pass`
  - Web 前端 Node 测试（`node --test tests/web_*.test.cjs`）：`86/86 pass`

### 8.6 体验深化与实战增强（已完成，2026-12-25 验收通过）

- [x] **多模型执行与常驻用量看板**：精简外部执行引擎为 Antigravity (`agy`) + Gemini CLI + Navora 内置引擎（DeepSeek），并在待办右侧边栏落地可折叠“品”字三模型用量看板（剩余额度环形图、余额、输入/输出 Token 与按模型独立统计的缓存命中率）
- [x] **全站 UI 边框规范与主题升级**：新增 [`console-shell.css`](../../channel/web/static/css/console-shell.css) 统一全站 12 个视图的 `6px` 贴边边框与待办式工作台布局；合并冗余配色并上线 8 套高对比度明暗双态主题（含星霜、宣纸、晴空、抹茶、玫瑰、钛银、紫藤）
- [x] **GitHub 连接器凭据自动发现与 ETag 缓存**：支持自动复用本机 `GITHUB_TOKEN` / `gh auth token` / `git credential` 凭据并启用 `If-None-Match` 条件请求，解决匿名 403 限流问题
- [x] **记忆图谱精准度升级与主对话 GraphRAG**：修复中文提交动词误抽为人物实体的问题，补充实体重命名/合并/删除 API 与前端交互，并将双时态图谱与语音灵感接入 [`memory_search.py`](../../agent/tools/memory/memory_search.py) 主对话检索工具
- [x] **Notion 与飞书开放平台被动连接器**：新增 [`notion_connector.py`](../../agent/connectors/notion_connector.py) 与 [`feishu_connector.py`](../../agent/connectors/feishu_connector.py)，补齐 6 大零风控开放数据源（本地文档 / 本地录音 / GitHub / IMAP 邮箱 / Notion / 飞书）
- [x] **Work 多模型选择器与对话交付完结回写**：支持为执行者（Maker）与核对者（Checker）独立选择 Gemini 4（Antigravity `agy`）及 DeepSeek 系列（`deepseek-flash` / `deepseek-v4-pro` / `deepseek-chat` / `deepseek-reasoner`），自动复制附件进独立沙箱并支持中断回收、单条删除；主对话 `todo_` 会话交付完成后自动将对应待办标为已完成
- [x] **DeepSeek Flash 语义图谱抽取与 Markdown 美化预览**：在 [`dream_pipeline.py`](../../agent/memory/dream_pipeline.py) 接入 `deepseek-flash` 语义抽取（识别 `promised` / `blocked_by` / `owns` 关系，离线自动降级规则）；在 [`files.py`](../../channel/web/api/files.py) 为 `.md` / `.csv` / `.txt` 补齐 UTF-8 字符集并为浏览器直开 `.md` 产物提供美观的 HTML 排版预览视图；全量回归 `24/24` Python 单测 + `86/86` 前端测试全部通过

---

## 九、下一阶段演进原则：分级自动化与系统调度收拢

针对“后台流程是否应全自动运转”以及“自动化任务应归属哪个功能模块”，确定以下架构与产品原则：

### 9.1 三层分级自动化模型（不做“一刀切全自动”）

| 层级 | 覆盖流程 | 自动化策略 | 设计依据 |
| :--- | :--- | :--- | :--- |
| **L1：只读感知与沉淀** | 多源被动采集 → 全源 Dreaming 整理图谱 → 隐含待办/DDL 提取 → 每晚日报 / 周日周报 | **100% 全自动（开机/启动即运转）** | 纯本地、只读、可逆、无外部副作用；若需手动点按钮，用户难以长期坚持 |
| **L2：触达与低风险预备** | 高确定性 DDL 弹窗提醒、低确定性待办静默进「待确认」、只读调研类待办预生成初稿（可选） | **条件触发自动（防打扰）** | 兼顾“未开口已着手”与防提醒疲劳，避免误报骚扰与无效 Token 消耗 |
| **L3：复杂执行与外部写操作** | 「执行（Work）」双路模型交付、修改本地业务代码/文档、对外发消息或邮件 | **默认人机确认（一键派发）** | 控制 Antigravity / DeepSeek 额度消耗，守住不可逆写操作的安全边界；后续可按单条规则显式授权自动执行 |

### 9.2 功能归口：收拢至「定时（`/scheduler`）→ 系统自动化」（已完成，2026-12-25 验收通过）

- [x] **应用启动即自启（消除懒启动）**：新建 [`agent/automation/service.py`](../../agent/automation/service.py) 统一管理 4 个内置系统自动化任务并在 [`WebChannel.startup`](../../channel/web/core/channel.py) 中自动拉起单一后台调度循环（旧页面入口懒启动全部幂等转发，消除重复守护线程）；
- [x] **「定时 → 系统自动化」可视化面板**：新增 `/api/scheduler/system`、`/api/scheduler/system/update`、`/api/scheduler/system/run` 接口，在 `/scheduler`（[`tasks.html`](../../channel/web/templates/views/tasks.html) / [`tasks.js`](../../channel/web/static/js/views/tasks.js)）顶部展示 4 项内置任务（多源同步 / 全源 Dreaming / 自动复盘 / DDL 提醒巡检）的层级徽章、运行状态、上次/下次执行时间、启停开关、自定义间隔或每日触发时间与立即执行按钮；
- [x] **L2 防打扰触达与 `/inbox` 汇流**：自动运行产生的高价值多源同步摘要、Dreaming 整理摘要与每日/每周复盘自动投递至 `/inbox`（[`inbox.js`](../../channel/web/static/js/views/inbox.js) 支持专属图标、Markdown 全文阅读与跳转 `/scheduler`）；[`TodoStore.claim_due_reminders`](../../agent/todo/store.py) 升级为 L2 防打扰过滤（仅高确定性 `today`/`in_progress` 或 `p0` 触发弹窗，低确定性建议静默留待确认，且受 DDL 巡检开关控制）；
- [x] **自动化测试与回归**：新增 [`tests/test_system_automations.py`](../../tests/test_system_automations.py)（`4/4 OK`），全量 Python 单测 + 路由契约 + `86/86` 前端 Node 测试全部通过。

### 9.3 本地语音模型演进路线（已完成基础混合管线，2026-12-25 验收通过）

- [x] **三档隐私/质量模式与本机引擎探测**：在 [`voice/multimodal_audio.py`](../../voice/multimodal_audio.py) 落地 `local`（默认隐私/零费用）、`cloud_gemini`（Gemini Native Audio 精细语气增强）、`waveform_only`（零依赖仅波形归档）三档模式，并提供零导入开销的 `detect_audio_engines()` 与 `/api/audio/engines` 接口；
- [x] **本地混合管线**：支持可选 `Silero VAD` 语音窗口切分 + `FunASR (SenseVoiceSmall)`（含 `<|HAPPY|>` 等原生情绪/事件标签解析）优先、自动回退 `faster-whisper`（INT8 CPU），本地转写文本再交由 `deepseek-flash` 提炼核心灵感并自动关联记忆图谱；
- [x] **前端配置与状态展示**：在 `/todos/sources` 添加「本地录音目录」时支持选择三档分析模式并实时显示本机引擎就绪状态；在 `/memory/graph` 语音灵感卡片展示引擎来源标识（`SenseVoice` / `Whisper` / `Gemini` / `仅波形`）；
- [x] **自动化测试与回归**：扩展 [`tests/test_audio_ideas.py`](../../tests/test_audio_ideas.py)（`4/4 OK`），覆盖 SenseVoice 标签解析、三档模式、FunASR + DeepSeek Flash 混合链路与 `/api/audio/engines` 探测接口。
