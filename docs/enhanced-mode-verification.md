# 增强模式验证清单（twscrape timeline）

> 用途：当你手上有一个**一次性 X 帐号的 cookie** 时，照本清单即可对增强模式
> （cookie 登录 → 抓 user timeline）做真网络验证，并把 `design.md` 里那个
> 「STILL UNVERIFIED」的警告框正式改成已验证。
>
> 定位：增强模式在设计上是**实验性路径**。login-free（FxEmbed）才是已真网络
> 验证过的 MVP 核心。本清单解决的是增强模式唯一的阻塞点——没有可弃用帐号的 cookie。
>
> 当前阻塞：**尚无可用的一次性帐号 cookie**，故本验证挂起；代码侧已全部就绪。
> 一次尝试：新注册的一次性帐号在数日内被 X 永久封禁，期间未做任何操作。
> 推测与邮箱别名被归一化、关联到旧封禁帐号，或新帐号风控有关，原因无法确认。
> 新帐号风控很严，不建议为测试反复新建帐号，每次被封都会增加关联信号。

---

## 0. TL;DR

1. 弄一个全新一次性帐号，登录一次 x.com。
2. 从浏览器导出 `auth_token` + `ct0` 两个 cookie。
3. 在项目根目录建 `cookies.json`（已被 `.gitignore` 忽略，不会误提交）。
4. 跑那条默认被 skip 的真网络集成测试 + 用 CLI 实抓一小段 timeline。
5. 跑通后，把 `design.md` 的 twscrape 警告框从「未验证」更新为「已验证」。

---

## 1. 前提与安全边界（务必先读）

- **只用全新的一次性帐号。** 增强模式有被 X 限流 / 封号的真实风险（设计定位就是
  「被封也不心疼」）。绝不要用任何你在乎的帐号。
- **冻结 / suspended 帐号不可用。** 其会话 `auth_token` 已失效，第一次真实请求就会
  被拒（401/403 或跳 suspension 页），测不到 timeline，无参考价值。
- **工具只读。** 只用 `auth_token` + `ct0`，只调 `user_by_login` / `user_tweets`，
  **绝不** 点赞 / 关注 / 发帖（R6.6）。也 **不接受密码**，只吃 cookie（R5.4）。
- **cookies.json 是机密文件**（等同登录态）。已加入 `.gitignore`，**绝不能提交进 git**。
- **新帐号常被风控。** 全新帐号第一次跑真网络可能触发额外验证或立刻限流，属正常现象。

---

## 2. 弄电邮 / 帐号（当前卡点）

注册 X 需要一个邮箱。暂无可用信箱时的几种通用思路（自行判断是否合适，非保证可行）：

- **邮箱加号别名**：如 Gmail 的 `name+x1@gmail.com` 投递到同一收件箱，X 多半视为不同邮箱，无需新信箱。
- **自有域名 catch-all**：有域名则 `anything@yourdomain` 都能收。
- **临时邮箱服务**：X 常封这类域名，验证码可能收不到或注册被拒，成功率不稳定。
- **手机号注册**：X 有时允许手机号替代邮箱，但更不「一次性」。

拿到帐号并正常登录一次 x.com（让会话活起来，`ct0` 才会生成），再进入第 3 步。

---

## 3. 导出 cookie

登录 x.com 后，二选一：

**方式 A — 浏览器开发者工具（无需扩展）**
1. 在 x.com 页面按 F12 打开开发者工具。
2. Application（应用）/ 存储 → Cookies → 选 `https://x.com`。
3. 找到并复制这两个的 **Value**：
   - `auth_token`
   - `ct0`

**方式 B — Cookie 导出扩展**
用任意「Cookie 导出为 JSON」的浏览器扩展导出 x.com 的 cookie，保留含
`auth_token` 与 `ct0` 的条目即可。

---

## 4. 建立 cookies.json

在**项目根目录** `d:/vibe x/coding/開源/x archiver/` 下创建 `cookies.json`。
`_load_cookie_fields`（`twscrape_backend.py`）两种格式都认：

**扁平格式（最简单，手填推荐）**
```json
{ "auth_token": "<你的auth_token值>", "ct0": "<你的ct0值>" }
```

**浏览器导出格式（扩展常见）**
```json
[
  { "name": "auth_token", "value": "<...>" },
  { "name": "ct0", "value": "<...>" }
]
```

> 缺少 `auth_token` 或 `ct0` 会立刻抛 `MissingCookieError`（R5.3，fail-fast），不会静默失败。

---

## 5. 跑验证（真网络、只读、小量）

在项目根目录、已激活 venv 下执行。

**5.1 跑默认被 skip 的真网络集成测试**

该测试默认 skip，需同时设置「开关环境变量」+「cookie 路径环境变量」才会运行：

```powershell
$env:RUN_TWSCRAPE_IT = "1"
$env:X_ARCHIVER_TWSCRAPE_COOKIE = "$PWD\cookies.json"
# 可选：指定抓取目标（默认 jack）
$env:X_ARCHIVER_TWSCRAPE_TARGET = "jack"
.\.venv\Scripts\python.exe -m pytest test/integration/test_enhanced_mode.py -v
```

跑完清掉开关，避免影响后续普通测试：

```powershell
Remove-Item Env:RUN_TWSCRAPE_IT, Env:X_ARCHIVER_TWSCRAPE_COOKIE, Env:X_ARCHIVER_TWSCRAPE_TARGET -ErrorAction SilentlyContinue
```

**5.2 用 CLI 实抓一小段公开 timeline**

`--limit` 控制数量，backoff 会在每次请求前节流（随机 1–3s）：

```powershell
.\.venv\Scripts\python.exe -m x_archiver.cli jack --cookies cookies.json --limit 5 -o smoke-out
```

验证完清理临时产物：

```powershell
Remove-Item -Recurse -Force smoke-out
```

---

## 6. 预期结果

**成功时：**
- 集成测试 PASS（不再是 skipped）。
- CLI 日志显示解析到 uid → 返回若干真实推文。
- `smoke-out/<screen_name>/` 下产出聚合的四类产物：单个 `metadata.json`（覆盖所有抓到的推文）、
  `images/` 子目录（如有图）、单个视频 URL 列表、单个 ArchiveBot URL 列表。
- 批量中单条失败会被记录进 FailureSummary 并继续，末尾打印失败清单（R10.2/R10.3）。

**失败时的常见原因（我们的错误处理会给出清晰原因，而非崩溃）：**
- `MissingCookieError`：cookies.json 缺 `auth_token`/`ct0`，或文件路径不对。
- 401/403 / 会话失效：cookie 过期、帐号被冻结、或触发风控 → 换一个活着的一次性帐号。
- 429 / 限流：backoff 会退避 + 进入 cooldown；新帐号易触发，降低 `--limit` 或稍后再试。

---

## 7. 验证通过后要回写什么

增强模式一旦真网络跑通，更新 `.kiro/specs/x-archiver/design.md` 里
「STILL UNVERIFIED against the live network — HIGH RISK — twscrape object → Tweet mapping」
那个警告框：把「未对真网络验证」改为「已用一次性帐号于 <日期> 验证通过」，并记录
实测观察（真实字段是否与 Task 15.1 的 schema 参考一致、有无新的差异）。

同时可考虑把一份**真实**的 twscrape 响应（脱敏后）保存到
`test/spike-samples/`，取代当前的 schema 参考样本，并据此加固
`map_twscrape_tweet` 的测试。

---

## 相关文件

- 代码：`src/x_archiver/backends/twscrape_backend.py`、`twscrape_mapper.py`、`backoff.py`
- 测试：`test/unit/test_twscrape_backend.py`、`test/integration/test_enhanced_mode.py`（默认 skip）
- schema 参考：`test/spike-samples/twscrape-tweet.json`（**非**真实抓取，Task 15.1 从已安装 twscrape 包推导）
- 设计：`.kiro/specs/x-archiver/design.md`（twscrape 警告框 + 字段差异）
