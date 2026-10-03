# PRD — X (Twitter) Archiver 雏形

> 版本：v0.2（雏形 / MVP，经 grill + Grok 外部讨论后定稿）
> 状态：已定稿，可进入 spec / spike 阶段
> 目标读者：本项目开发者、Archive Team 评审与产品化团队

---

## 1. 背景与问题陈述（Background & Problem Statement）

X（原 Twitter）自 2023 年起持续收紧反爬与访问限制，导致既有归档工具大面积失效：

- 2023-04：搜索功能被锁在登录墙后。
- 2023-06：未登录无法查看任何推文；登录后有每日发帖/浏览速率限制（普通账号约 1000 帖/天，新号 500，Blue 10000）。
- 2023-02：免费 API 取消，官方 API 转为按量付费（pay-per-use / credit-based），读取他人数据成本高昂。
- 2026-08：Nitter 因 X 发出的停止令（cease and desist）被下架。
- `snscrape` 的 Twitter 抓取已失效（Archive Team wiki 标注 "no longer works"）。

Archive Team wiki 明确指出，对 X/Twitter 目前"通常没有可靠的自动化抓取方式"（"Usually there is no way to do that"）。

**核心问题**：在 2026 年当前的反爬环境下，是否还存在一条可行的技术路线来抓取 X 的公开内容？需要一个**雏形（MVP）**来验证可行性，并交给 Archive Team 评估是否值得立项与产品化。

**外部讨论修正（Grok，2026-09-30）**：
- FxEmbed/fxtwitter 无登录**可用**，支持单帖 + 作者 self-thread + 有限 conversation + 媒体直链；但**拿不到可翻页的 user timeline**。
- twikit 上游**不可靠**；登录增强改用 **twscrape**（cookie-only）。
- 无登录抓 timeline **不可行**——timeline 属于登录增强路径，不是默认路径。
- 登录增强**必须带退避保护**（随机间隔 + 429 退避 + 单并发），否则封号风险高。

---

## 2. 目标与非目标（Goals & Non-Goals）

### 2.1 目标（Goals）

- 交付一个**可运行、可演示**的 X 抓取 MVP，证明"2026 年仍能无登录抓公开帖 + self-thread + 图片"。
- 覆盖抓取场景：
  - **无登录（默认）**：单条推文 + 作者 self-thread（+ 有限 conversation）+ 图片原图。
  - **登录增强（可选 flag）**：单用户 timeline。
- 产出四件套产物：**结构化 JSON 元数据** + **原始分辨率图片**（FxEmbed 返回的 `url` 已自带 `?name=orig`）+ **视频 URL 列表（不下载）** + **可喂 ArchiveBot 的 URL 列表**。
- 代码模块化、接口先行、可扩展，便于 Archive Team 后续产品化。

### 2.2 非目标（Non-Goals，雏形阶段明确不做）

- 不做规模化 / 分布式抓取 / 去重 / 增量。
- 不做 Archive Team 的 Seesaw grab script / Warrior / tracker 生态集成（留给产品化阶段）。
- 不做 WARC 打包与直接入 Wayback Machine（留给产品化阶段）。
- 不使用官方付费 API。
- 不做搜索 / hashtag 抓取。
- 不做发帖 / 互动等写操作，仅只读归档。
- **不下载视频**（仅记录视频 URL，下载留给产品化：yt-dlp / ffmpeg）。
- **不支持账号密码登录**（仅支持导入已有 cookies.json，更安全）。

---

## 3. 术语表（Ubiquitous Language）

| 术语 | 定义 |
|---|---|
| **Tweet** | 单条推文，含 id、正文、时间、作者、媒体等 |
| **User** | X 账号 / 用户 |
| **Thread** | 由一条推文展开的作者 self-thread（连续自回复串） |
| **Conversation** | 推文的有限对话上下文（FxEmbed 可提供，范围有限） |
| **Media** | 推文附带的媒体（图片 / 视频）；图片取 `:orig` 原始分辨率，视频仅记录 URL |
| **Backend** | 可切换的抓取后端（无登录 FxEmbed / 登录增强 twscrape） |
| **无登录模式** | 默认模式，不使用账号，基于 FxEmbed/fxtwitter 公开 API |
| **登录增强模式** | 提供 cookies.json 时启用，基于 twscrape（cookie-only），带退避保护 |

> 全项目统一使用以上英文术语，避免 Member/Account 等同义混用。

---

## 4. 用户与使用场景（Users & Use Cases）

### 4.1 用户角色

- **数字归档者 / Archive Team 贡献者**：需要抢救濒危的 X 公开内容。
- **Archive Team 评审 / 产品化团队**：基于雏形判断技术可行性与立项价值。

### 4.2 使用场景

- **US-1**：给定一条推文 URL 或 ID，无登录抓取该推文及其作者 self-thread，产出四件套产物。
- **US-2**：给定一个用户名 + `--cookies cookies.json`，登录增强抓取该用户 timeline，产出四件套产物。
- **US-3**：不提供任何凭据即可运行（无登录模式），用于快速演示与低风险场景。
- **US-4**：提供 cookies.json 时启用登录增强模式，且抓取过程带退避保护。
- **US-5**：无 cookie 时给定用户名请求 timeline，明确提示"timeline 需登录增强模式"，不崩溃、不静默失败。

---

## 5. 功能需求（Functional Requirements — EARS）

- **FR-1（Ubiquitous）**：The archiver shall extract tweet metadata, image media, a video URL list, and an ArchiveBot URL list from a given target.
- **FR-2（Event-Driven）**：When given a single tweet URL/ID, the archiver shall fetch the tweet and its author self-thread via FxEmbed, then output the four artifacts.
- **FR-3（State-Driven）**：While no cookie is provided, the archiver shall operate in login-free mode using the FxEmbed/fxtwitter API, and shall NOT attempt user-timeline fetching.
- **FR-4（Optional Feature）**：Where a cookies.json file is provided, the archiver shall enable the twscrape-based enhanced mode to fetch a user's timeline.
- **FR-5（State-Driven）**：While in enhanced mode, the archiver shall apply backoff protection — randomized inter-request delay, HTTP 429 backoff, and single concurrency.
- **FR-6（Event-Driven）**：When downloading media, the archiver shall download images using the returned `url` as-is (already carrying `?name=orig`) and shall record video URLs without downloading them.
- **FR-7（Unwanted Behavior）**：If a single-target fetch fails, then the archiver shall fail fast with a clear logged reason. If a fetch within a batch (timeline) fails, then the archiver shall record the failed item, continue, and emit a failure summary at the end.
- **FR-8（Ubiquitous）**：The archiver shall normalize varied inputs (x.com / twitter.com URLs, raw tweet ID, @username or username) into a structured target before fetching.
- **FR-9（Ubiquitous）**：The archiver shall organize output artifacts into per-target subdirectories (by tweet id / username).

---

## 6. 非功能需求（Non-Functional Requirements）

- **NFR-1 模块化**：单文件 ≤ 500 行，单函数 ≤ 50 行，遵循 SOLID / DRY / 单一职责。
- **NFR-2 接口先行**：数据模型与后端抽象接口先于具体实现定义。
- **NFR-3 快速失败**：不添加掩盖错误的 fallback；错误第一时间清晰暴露（批量场景例外，按 FR-7 记录并汇总）。
- **NFR-4 可扩展**：后端采用抽象基类 + 可插拔实现，便于未来接入 Seesaw / WARC / 视频下载。
- **NFR-5 可维护**：清晰命名，注释解释"为什么"而非"是什么"。
- **NFR-6 语言/生态**：Python 3.11+（实测机器为 3.13，twscrape/httpx 均兼容；见第 12 节），glue-coding 优先成熟库。
- **NFR-7 目录规范**：目录 kebab-case；组件 PascalCase；辅助函数/hook camelCase；测试放 `tests/`，文档放 `docs/`。

---

## 7. 技术方案概览（Technical Approach）

分层、可切换后端的 Python CLI：

- **models**：`Tweet` / `User` / `Thread` / `Media` 数据模型（dataclass，接口先行）。
- **backends**：`ArchiveBackend` 抽象接口 + `FxEmbedBackend`（无登录，默认）+ `TwscrapeBackend`（登录增强，可选，带退避）。
- **target-resolver**：归一化输入为结构化 target。
- **output**：`json_writer` + `media_downloader`（图片 `:orig`，视频仅记 URL）+ `urllist_writer`。
- **archiver**：编排；依据是否提供 cookies.json 选择后端。
- **cli**：入口，参数含目标、输出目录、`--cookies`、`--limit`。

### 依赖选型（glue-coding，Grok 建议）

| 用途 | 依赖 | 说明 |
|---|---|---|
| 运行时 | Python 3.11+（实测 3.13） | 3.13 已确认兼容 twscrape/httpx |
| HTTP | httpx（或 aiohttp） | 调 `api.fxtwitter.com`（无需 key，约 1000 req/min/IP） |
| 登录增强 | twscrape（或 twifork） | cookie-only（guest 已不可用），支持多号轮换/cookie 池，不做密码登录 |
| 测试 | pytest | 单元 + 集成 |
| 视频下载（未来） | yt-dlp / ffmpeg | MVP 不实现，仅记 URL |

> 具体依赖版本、pyproject vs requirements、CLI 框架（argparse / typer）在 design 阶段据 spike 结果最终确定。

### FxEmbed 响应结构（`APITweet`，spike 实测 + 官方文档核实）

> 已实测核实并修正 Grok 转述的偏差；完整 schema 见 `test/spike-samples/fxembed-schema.md`。

- 顶层：`{ code, message, tweet: APITweet }`；返回码 200 / 401 PRIVATE_TWEET / 404 NOT_FOUND / 500 API_FAIL。
- `APITweet` 核心：`id`、`url`、`text`、`raw_text`、`created_at` / `created_timestamp`、`lang`、`source`、`author`、计数（`likes` / `retweets` / `replies` / `views` / `bookmarks` / `quotes`）、`possibly_sensitive`、`twitter_card`、`quote?`、`poll?`、`media?`。
- `media` = `{ all?, external?, photos?, videos?, mosaic? }`：
  - `APIPhoto`：`{ type, url, width, height }`；**`url` 已自带 `?name=orig` 原图直链**，媒体下载器无需再拼 `:orig`。
  - `APIVideo`：`{ type: 'video'|'gif', url, thumbnail_url, width, height, format, duration }`；**`url` 是单个直链 mp4，无多码率 formats 数组**（修正 Grok 转述）；MVP 直接把 `videos[].url` + 帖子 URL 写入 JSON + 视频 URL 列表，不下载。
- 端点：`/status/:id`（单帖）、`/status/:id/thread`（含上级推文的线程展开）、`/:screen_name`（用户 profile，**不含 timeline 推文列表**）。
- 礼貌要求：**User-Agent 需标识应用**（官方明确要求，非可选）。
- MVP 建模优先 photos/videos；`quote` / `poll` / `external` / `mosaic` 先留字段占位。

### 登录增强的退避策略（twscrape 后端具体参数）

- 请求间隔：每页 1–3s 随机抖动。
- 账号级软上限：单账号 15 分钟窗口内请求数设软上限。
- 429 / 挑战：指数退避 + 该账号冷却；多账号则切换。
- 并发 = 1（单账号）。
- 提前停：连续空页 / 错误率超阈值即停，不死循环翻到底。
- 只读 cookie（`auth_token + ct0` 或 cookies.json），不做点赞/关注/发帖。

---

## 8. 产物（Deliverables）

对每个抓取目标，输出到**按目标 ID / username 命名的子目录**，包含：

1. **JSON 元数据**：结构化的 Tweet / User / Thread / Conversation 数据。
2. **图片文件**：原始分辨率（FxEmbed 返回的 `url` 已带 `?name=orig`，直接下载，无需再拼接）。
3. **视频 URL 列表**：纯文本，记录视频直链，不下载。
4. **ArchiveBot URL 列表**：纯文本，可直接用于 ArchiveBot 的 `!ao < file`。

---

## 9. 验收标准（Acceptance Criteria）

- **AC-1**：无 cookie 下，`python -m x_archiver <推文URL> -o out/` 成功产出 JSON + 图片 + 视频 URL 列表 + ArchiveBot URL 列表，含作者 self-thread。
- **AC-2**：无 cookie 下给定用户名时，明确提示"timeline 需登录增强模式"，不崩溃、不静默失败。
- **AC-3**：提供 `--cookies cookies.json` 时切换到登录增强模式，抓取 timeline，且请求间带退避保护。
- **AC-4**：单目标失败 fail-fast 并清晰报错；批量单条失败记录并继续，末尾输出失败汇总。
- **AC-5**：全部单元/集成测试通过（`pytest`），lint 无错误。
- **AC-6**：`docs/` 含用法说明、两种模式说明、合规与风险提示、交付 Archive Team 的集成建议。

---

## 10. 风险与合规（Risks & Compliance）

| 风险 | 说明 | 缓解 |
|---|---|---|
| ToS / 封号风险 | 登录增强模式违反 X 条款，账号可能被限或封 | 默认关闭；只读 cookie；强制退避（随机间隔+429退避+单并发）；README 警示；建议一次性账号 / 多号轮换 |
| 速率限制 | 普通账号约 1000 帖/天 | 登录增强单并发 + 退避；宁可慢不可死；MVP 不追求规模 |
| 端点失效 | FxEmbed / twscrape 依赖非官方途径，随时可能失效；X 内部 GraphQL 的 queryId / feature flags 每 2–4 周轮换 | 后端可插拔；失效时清晰报错，便于替换 |
| FxEmbed 单点依赖 | FxEmbed 背后仍靠账号池/代理拉 X（类似当年 Nitter），长期有被 C&D 针对的可能 | MVP 可依赖，但不做成唯一生产依赖；架构保留可替换后端的空间 |
| 无登录能力受限 | 无登录拿不到 timeline，只有单帖/self-thread/图 | PRD 已下调预期；timeline 明确归登录增强路径 |
| 法律 / 版权 | 抓取内容涉及版权与隐私 | 仅归档公开内容；交由 Archive Team 按其准则处理 |

---

## 11. 交付与后续（Handover & Next Steps）

雏形交给 Archive Team 后，产品化阶段的可能方向（本雏形不实现）：

- 封装为 **Seesaw grab script**，接入 Warrior + tracker。
- 产出 **WARC**，直接入 Wayback Machine。
- **视频下载**（yt-dlp / ffmpeg 处理 m3u8 / mp4）。
- 增加搜索 / hashtag、增量抓取、分布式调度与去重、cookie 池管理。
- 端点健康监控与自动切换后端。

### 11.1 架构边界：不重造分布式调度轮子

参考 Archive Team [Distributed recursive crawls](https://wiki.archiveteam.org/index.php/Distributed_recursive_crawls)（`recursive-grab`，DPoS）。

- **该项目解决的是"通用 HTTP 抓取的分布式调度"**：站点太大 / 太慢 / 被限流 / 无清晰结构，无法切成 work item。其前提是内容**能通过 HTTP 直接抓到**，输出 WARC。
- **X 不在其候选列表内**，因为 X 的障碍不是"慢或大"，而是"未登录压根看不到内容"——需要 FxEmbed / twscrape 这类 **X 特定的内容获取层**才能拿到数据。通用 crawler 对 X 无效。
- **结论**：X-Archiver 与 recursive-grab **不重复**——我们只做"X 特定的内容获取层"。当未来需要规模化 / 分布式调度时，应**复用 Archive Team 现成的 recursive-grab / Warrior / tracker 基础设施**，而不是自建一套调度层。这正是本 MVP 只做内容获取、把调度 / 分布式 / WARC 明确留给下游的理由。

### 11.2 未来议题：受限访问用户（protected accounts）

- **技术现实**：受保护账号（`protected: true`）的推文只有其 approved followers 可见。FxEmbed 无登录拿不到（返回 401 PRIVATE_TWEET）；即便 twscrape 登录增强，也只有当登录账号本身是该用户的 approved follower 时才能抓到。这是 X 的访问控制，绕过它等同于突破授权，涉及伦理与法律红线。
- **归档伦理**：受保护账号是用户主动选择的私密内容，是否归档本身是有争议的政策问题，应由 Archive Team 的社区准则决定，而非在 MVP 中技术性地默认处理。
- **MVP 态度**：**不实现**。明确记录为已知限制 + 未来议题，交给 Archive Team 时作为显式标注的盲点，而非被忽略。急迫性低，容后再议。

---

## 12. 待 spike 验证项（进入开发前）

> 响应结构已由 Grok 提供（见第 7 节），spike 目标是实测确认字段与可用性，不是从零摸索。

- ✅ **已完成**：实测 FxEmbed（`api.fxtwitter.com`）`/status/:id` 与 `/status/:id/thread`、`/:screen_name` 响应，核实并修正 `APITweet` schema（见第 7 节与 `test/spike-samples/`）。FxEmbed 端点存活、无 key、返回真实数据。
- ⏳ **待做**：实测 twscrape 在 2026 年当前用 cookie（`auth_token + ct0`）抓 timeline 的可用性与限流表现（需要一个可弃用的测试账号 cookie）。
- ✅ **环境已确认**：实测机器 Python **3.13.1**（`C:\Python313`）。twscrape 0.20.1 声明 `requires_python >=3.10`，classifiers 明确支持 3.13/3.14；httpx 亦支持 3.13。**决策：直接使用 Python 3.13 + 项目专属虚拟环境（venv）**，无需回退 3.11/3.12。NFR-6 中"3.11/3.12"放宽为"3.11+（含 3.13）"。

---

## 附录：外部讨论来源

> 下列两条是**同一个 Grok session 的不同时段**分享链接，均为第一轮（开发前）讨论记录，两个都保留。

- Grok 讨论记录（早时段）：https://x.com/i/grok/share/5ecca6a8d2bc42aaabd094b4c0c93eae
- Grok 讨论记录（晚时段）：https://x.com/i/grok/share/2bb4070083db49d3a04117f331094848
- 时间：2026-09-30
