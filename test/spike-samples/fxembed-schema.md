# FxEmbed Status Fetch API — 官方 Schema（spike 实测 + 官方文档核实）

来源：https://github.com/FxEmbed/FxEmbed/wiki/Status-Fetch-API
实测时间：2026-09-30

## 端点

- 单帖：`https://api.fxtwitter.com/:screen_name?/status/:id/:translate_to?`
  - `screen_name` 会被忽略（可用 `i` 或任意占位）。
  - `translate_to?` 可选，2 字母 ISO 语言码，请求翻译。
- 线程：`https://api.fxtwitter.com/:screen_name?/status/:id/thread`
  - ⚠️ **实测发现（2026-09-30 二次 spike）**：对单条推文，`/thread` 返回结构与 `/status/:id` **完全一致**（`{ code, message, tweet }`，`tweet` 内**无 `thread` 字段**）。对 BarackObama/896523232098078720 与 elonmusk/1585841080431321088 两条实测均无 `thread` 字段。
  - ❓ **仍未验证**：真正含作者 self-thread（连续自回复）的推文，`/thread` 是否会在 `tweet` 内返回一个 `thread` 数组或类似结构——未命中真实 self-thread 推文，**无法确认多推容器形状**。
  - 📌 **实现指引**：`Thread` 模型的组装逻辑不得假设固定的数组字段名；实现 thread 抓取任务前，必须先用一条真实 self-thread 推文做探针，确认容器结构，再写 `map` 逻辑。`raw_text.facets`、`is_note_tweet`、`community_note`、`reposted_by`、`provider` 等字段实测存在（文档未全列）。
- 用户 profile：`https://api.fxtwitter.com/:screen_name`（返回 `user` 对象，**不含 timeline 推文列表**）

## 限流与礼貌

- 无严格限流，但要求"be nice"；滥用会被封 IP / UA。
- **强烈建议在 User-Agent 里标识应用**（good netizen）。

## 返回码

- 200 OK / 401 PRIVATE_TWEET / 404 NOT_FOUND / 500 API_FAIL
- 已删帖：`code: 404`，`tweet` 可能为 `null`，或返回 `type: "tombstone"` 的占位对象（实测两种都见过）。

## 顶层结构

```
{ "code": 200, "message": "OK", "tweet": APITweet }
```

## APITweet 核心字段（实测确认）

- `id` string
- `url` string
- `text` string
- `raw_text` { text, display_text_range, facets[] }（实测有，文档未列，含 media facet → photo 页 URL）
- `created_at` string / `created_timestamp` number
- `lang` string | null
- `source` string
- `replying_to` / `replying_to_status` string | null
- `author` APIAuthor
- 计数：`likes` / `retweets` / `replies` / `views`(可 null) / `bookmarks` / `quotes`（后两者实测有）
- `possibly_sensitive` bool（实测有）
- `twitter_card` 'tweet' | 'summary' | 'summary_large_image' | 'player'
- `quote?` APITweet（引用推文，嵌套）
- `poll?` APIPoll
- `media?` { all?, external?, photos?, videos?, mosaic? }
- `color` — DEPRECATED，已失效

## APIAuthor

- 文档列：`name, screen_name, avatar_url?, avatar_color?, banner_url?`
- 实测 `/:screen_name` 用户端点返回更全：`followers, following, tweets, media_count, likes, description, location, joined, protected, verification{verified,type}, website{url,display_url}`

## APIPhoto

- `{ type: 'photo', url, width, height }`
- 实测 `url` 已自带 `?name=orig`（原图直链，无需自己拼 `:orig`）。

## APIVideo（⚠️ 与 Grok 转述不同）

- `{ type: 'video' | 'gif', url, thumbnail_url, width, height, format, duration }`
- `url` 是**单个直链** mp4（`video.twimg.com/...mp4`）；FxEmbed 已选好，**没有 formats 多码率数组**。
- GIF 在 Twitter 上也是 mp4（`type: 'gif'`）。
- `format` 通常 `video/mp4`。

## APIExternalMedia（外链视频，如 YouTube）

- `{ type: 'video', url, height, width, duration }`

## APIPoll / APIPollChoice

- poll: `{ choices[], total_votes, ends_at, time_left_en }`
- choice: `{ label, count, percentage }`

## APIMosaicPhoto（多图拼接）

- `{ type: 'mosaic_photo', width, height, formats: { webp, jpeg } }`

## 对数据模型的影响（修正 Grok 转述）

1. 顶层容器是 `APITweet`，不是 `APITwitterStatus`。
2. 视频是**单直链**（`APIVideo.url`），不是 `formats[{container,bitrate}]` 数组 → 视频 URL 列表直接取 `videos[].url`。
3. 图片 `url` 已含 `?name=orig`，媒体下载器无需再拼 `:orig`。
4. 需额外建模：`quote`（引用）、`poll`（投票）、`external`（外链媒体）、`mosaic`。MVP 可先只做 photos/videos，其余留字段占位。
