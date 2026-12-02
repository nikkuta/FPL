# 模块 PRD · V2.0：自动赛前情报富集与角色信号增强（B-07）

> **状态**：待审阅（方案已对齐，待用户审阅确认后分步编码）  
> **所属阶段**：V2.0（情报与决策深度升级）  
> **关联 Backlog**：`B-07`（自动赛前情报富集，替代手动粘贴新闻，并补齐纯 `form+ppg` 在点球手/定位球手与隐性伤停轮换上的盲区）  
> **核心架构原则**：**方案 B（官方结构化字段深挖 + 公开 RSS/Feed 懒加载缓存 + LLM 一次性提炼）**；**完全不动 `compute_expected_pts` 底层公式**，官方角色与外部情报均以透明、只读的结构化信号透出给 Agent 与前端。

---

## 1. 业务目标与范围

### 1.1 解决什么问题
V1.0 ~ V1.5 的决策闭环依赖官方 API 的基础字段（`status` / `form` / `ppg` / `news`）以及用户手动粘贴新闻，存在 3 个明显短板：
1. **官方数据未挖透（点球/定位球与高上限盲区）**：FPL 官方 `bootstrap-static` 实际已提供点球顺位（`penalties_order`）、角球/任意球顺位与每 90 分钟预期进球+助攻（`expected_goal_involvements_per_90`），但目前未解析入 `UniversePlayer`，导致选队长或比较同价位球员时缺失关键角色与上限维度。
2. **官网伤停更新滞后（隐性伤停与轮换盲区）**：英超周中欧战碰撞、周五主帅发布会透露的“轻微肌肉疲劳/可能轮休”往往比官网标黄/标红早数小时甚至不会标黄，纯靠官网 `status="a"` 容易踩雷。
3. **手动粘贴新闻门槛高**：V1.0.x（`B-10`）已去掉引导用户手动粘贴新闻的交互文案，亟需系统自动按轮次富集赛前情报。

### 1.2 本次做什么 vs 不做什么
- **做什么（In-Scope）**：
  1. **官方确定性字段增强**：从 `bootstrap-static` 零成本补齐 `penalties_order`、定位球顺位、`xGI_per_90`、`starts_per_90`、`news_added` 以及当前目标轮次的精确截止时间 `deadline_time`。
  2. **外部公开 RSS/Feed 懒加载与增量缓存**：锚定 2~3 个免费、开放的权威英超/FPL 信源，基于 `gw` 与 `deadline_time` 动态 TTL 懒加载抓取，经确定性粗筛后由 LLM 一次性结构化提炼，结果按 `gw` 增量合并写入 SQLite。
  3. **确定性实体对齐与防幻觉校验**：LLM 提炼出的球员情报必须严格映射回官方 `FPLUniverse` 的 `player_id`（核对姓名 + 球队一致），无法对齐或证据缺失直接丢弃。
  4. **Agent 与前端显式透出**：情报以只读卡片/字段形式注入工具返回与前端球员徽章，Agent 若因情报保守或调整排阵/队长，必须在文案中明确点名信源与摘要；支持用户通过自然语言追问推翻某条存疑传闻并重算。
  5. **离线 Evals 隔离与扩充**：现有 8 道黄金考卷默认禁用实时外网抓取；新增 V2.0 离线回放考卷验证隐性伤停避坑与角色标签利用。
- **不做什么（Out-of-Scope）**：
  - **绝不修改 `compute_expected_pts` 底层确定性打分公式**（不把 LLM 预测的风险系数乘进参考分）；
  - 不接入任何付费 Search API（如 Tavily / Serper）；
  - 不做 24 小时后台常驻定时爬虫（贴合 D-16 单机本地按需运行定位）；
  - 不保存整篇数万字 HTML 原文，不引入向量数据库 / RAG。

---

## 2. 总体架构与确定性 / 模型边界

```mermaid
flowchart TD
    subgraph DET1["1. 确定性数据与缓存层（零 LLM，100% 可复现）"]
        API["FPL bootstrap-static\n(penalties_order / set_piece / xGI_per_90 / deadline_time)"]
        Check{"查 SQLite gw_intel_runs\n是否命中且未过刷新 TTL?"}
        Fetch["异步拉取 2~3 个公开 RSS/JSON 源\n(单源超时/异常自动跳过)"]
        Filter["确定性粗筛\n近 72h 时间窗 + 伤停/轮换关键词 + 官方20队名"]
        Align["确定性实体对齐与校验\n映射 FPLUniverse player_id + 校验球队一致\n(对不上直接丢弃防幻觉)"]
        DB[("SQLite 增量合并缓存\ngw_intel_items + gw_intel_runs")]
    end

    subgraph LLM1["2. 大模型情报提炼层（仅缓存过期/手动刷新时触发 1 次）"]
        Extract["单次结构化提炼 (temperature=0)\n严格 JSON Schema 输出 IntelItem 列表\n禁止编造原文未提及的伤停"]
    end

    subgraph AGENT["3. 决策 Agent 与前端工作台（只读消费）"]
        Tools["FPLToolbox\nexpected_pts 公式原封不动\n附加 role_tags + intel_alert"]
        Brain["One Move Agent\n自主权衡高风险情报 (如传 exclude_player_ids)\n理由中必须点名信源与摘要"]
        UI["前端工作台\n球员行显示情报徽章(悬停看来源) + 手动刷新按钮"]
    end

    API --> Tools
    API --> Check
    Check -->|"命中未过期 (0ms)"| DB
    Check -->|"未命中 / 已过刷新 TTL / 手动刷新"| Fetch
    Fetch --> Filter
    Filter -->|"15~30 条高相关短摘要"| Extract
    Extract --> Align
    Align -->|"Upsert 按发布时间保留最新"| DB
    DB --> Tools
    DB --> UI
    Tools --> Brain
    Brain --> UI
```

### 核心边界铁律
| 层级 | 职责 | 严禁事项 |
| :--- | :--- | :--- |
| **确定性层** | 官方字段解析、TTL 判定、RSS 拉取与熔断、72h+关键词粗筛、`player_id` 精确对齐、SQLite 增量持久化、`expected_pts` 客观基准分与 FPL 硬规则校验 | 不做语义理解；不因外网超时阻断主决策流程 |
| **LLM 情报提炼层** | 从粗筛后的 15~30 条新闻标题/摘要中提取结构化伤停/轮休/复出/角色变化信号与原句摘录 | 禁止编造原文未提及的伤病；禁止修改球员身价或官方 `status`；禁止直接输出打分扣减系数 |
| **决策 Agent 层** | 结合 `expected_pts`、`role_tags`、`intel_alert` 自主权衡队长/首发/转会，对 `high` 风险主动使用 `exclude_player_ids` 试算对比 | 严禁隐瞒情报来源；用户追问否定某条传闻时必须尊重用户约束重算 |

---

## 3. 核心机制详细设计

### 3.1 官方结构化字段增强（确定性层）
在 [`UniversePlayer`](file:///home/antigravity/nikkuta/FPL/backend/models.py#L59-L79) 与 [`PlayerSnapshot`](file:///home/antigravity/nikkuta/FPL/backend/models.py#L12-L35) 中补充官方零成本字段（均向后兼容，旧 Fixture 缺失时安全回退默认值）：
- `penalties_order: int | None = None`（`1` = 头号点球手，`2` = 二号点球手）
- `corners_order: int | None = None`（对应官方 `corners_and_indirect_freekicks_order`）
- `direct_freekicks_order: int | None = None`（对应官方 `direct_freekicks_order`）
- `xgi_per_90: float = 0.0`（对应官方 `expected_goal_involvements_per_90`）
- `starts_per_90: float = 0.0`（对应官方 `starts_per_90`，辅助识别主力稳固度）
- `news_added: str | None = None`（官方伤停文案更新时间）
- 衍生确定性只读标签 `role_tags: list[str]`（由代码按规则生成，例如 `penalties_order == 1` → `"头号点球手"`，`corners_order == 1` → `"主罚角球"`，`direct_freekicks_order == 1` → `"直接任意球手"`）。
- 在 `FPLUniverse` / `TeamSnapshot` 中新增 `deadline_time: str | None = None`（取自 `bootstrap-static.events` 中 `target_gw` 的官方 `deadline_time` ISO 时间）。

### 3.2 锚定 Deadline 节点的「双时间机制」与防丢策略
严格区分两个独立时间参数，避免因刷新频率高而丢失几小时前的真实新闻：

1. **刷新保质期（Refresh TTL）**——仅决定“隔多久重新拉一次外部源”，**不删除旧情报**：
   - **平时（距 `deadline_time` > 24 小时）**：`TTL = 6 小时`（周一～周四白天变化慢，省流量与 Token）。
   - **临战黄金期（距 `deadline_time` ≤ 24 小时）**：`TTL = 2 小时`（周五主帅发布会密集期，自动提高敏锐度）。
   - **手动刷新兜底**：前端提供「刷新赛前情报」按钮，支持强制跳过 TTL 立即重拉，后端加 **5 分钟防连点冷却**（冷却内直接返回当前缓存与提示）。
2. **新闻有效时间窗（Retention Window = 72 小时）**——决定一条情报在当前轮次保留多久：
   - 每次拉取仅过滤保留 `published_at` 在 **近 72 小时内** 的新闻（覆盖周中欧战伤情 + 周五赛前发布会，屏蔽两周前已过时的旧闻）。
3. **SQLite 增量合并（Upsert 防 RSS 滚动丢失）**：
   - RSS 源通常只返回最新 30~50 条，若 4 小时前的真实新闻被新文章顶出列表，**严禁**一刷新就清空当前 `gw` 整表。
   - 写入规则：按 `(gw, player_id)` 增量合并：
     - 若新提炼记录的 `published_at` 晚于旧记录（例如昨天“伤疑”，今天“确认参加合练复出”），以最新记录覆盖；
     - 若本次拉取未再出现某名 4 小时前已入库的球员，只要其 `published_at` 仍在 72 小时有效窗内，**保留原记录不删除**；
     - 仅当切换到新 `gw`（自然隔离）或单条记录超过 72 小时过期时，查询层自动过滤隐藏。

### 3.3 默认公开信源与零人工维护粗筛
采用可配置的免费公开 RSS / JSON Feed 列表（单源超时设为 `6s`，失败跳过并记录告警）：
1. **BBC Sport Football RSS**：`https://feeds.bbci.co.uk/sport/football/rss.xml`（权威英超伤停与发布会主源）
2. **The Guardian Premier League RSS**：`https://www.theguardian.com/football/premierleague/rss`（深度覆盖赛前 Team News 与周中轮换）
3. **FPL 垂直公开源（备选可配）**：如 Fantasy Football Scout RSS 或 Reddit `r/FantasyPL` 热门公开 JSON（作为社区发布会汇总补充；若被限流则自动跳过，不影响前两源）。

**两步零维护过滤（绝不手动维护 600+ 球员名单）**：
- **Step A：确定性粗筛（拉取后、进 LLM 前）**
  - 时间筛：仅保留近 72 小时文章；
  - 文本筛：标题或摘要必须同时满足或命中以下规则——命中 **官方 `bootstrap-static` 自动获取的英超 20 队名/常见简称**，且命中 **固定英文伤停/轮换关键词表**（`injury`, `injured`, `doubt`, `ruled out`, `press conference`, `team news`, `rotation`, `rested`, `training`, `knock`, `fit`, `fitness`, `return`, `suspended`, `ban`, `hamstring`, `knee`, `ankle`, `illness`, `ill`, `lineup`, `starter`）。
  - 去重截断：按标题/URL 去重，最多保留最近 **30 条**精简条目（每条仅含 `source`, `published_at`, `title`, `summary <= 300 字符`, `url`），确保单次提炼输入控制在 ~2,500 tokens 内。
- **Step B：LLM 结构化提炼 + 确定性 `player_id` 对齐**
  - LLM（`temperature=0`）仅从这 ≤30 条摘要中提取明确提及的球员动态，输出严格 JSON：
    ```json
    {
      "items": [
        {
          "player_name": "Saka",
          "team": "Arsenal",
          "signal_type": "injury | rotation | return | role",
          "risk_level": "high | medium | low",
          "summary_zh": "训练轻微磕碰，赛前再评估，存在轮休或替补风险",
          "evidence_snippet": "Bukayo Saka suffered a slight knock in training and will be assessed late.",
          "source_name": "BBC Sport",
          "article_title": "Arsenal team news...",
          "article_url": "https://...",
          "published_at": "2026-12-04T14:00:00Z",
          "confidence": "high | medium"
        }
      ]
    }
    ```
  - **确定性对齐校验**：遍历 `items`，用 `FPLUniverse`（600+ 现役球员字典）按 `team` + `web_name / full_name` 精确或规范化匹配唯一 `player_id`。满足以下任一条件直接丢弃并记录统计：
    - 无法唯一匹配到现役英超 `player_id`（防退役/他联赛球员或同名张冠李戴）；
    - `evidence_snippet` 为空，或原文摘录中完全未出现该球员姓氏（防幻觉编造）；
    - `article_url` 不在本次输入文章列表内（防编造链接）。

---

## 4. SQLite 存储表设计（提炼结果 + 精简溯源）

在现有 `data/onemove.db` 中新增两张轻量表（不存整篇 HTML）：

1. **`gw_intel_runs`**（记录刷新元数据与冷却控制）：
   - `gw INTEGER PRIMARY KEY`
   - `fetched_at TEXT NOT NULL`（最近一次拉取 UTC 时间）
   - `ttl_seconds INTEGER NOT NULL`（本次生效的 TTL：21600 或 7200）
   - `status TEXT NOT NULL`（`ok` / `partial` / `failed`）
   - `sources_ok TEXT NOT NULL`（JSON 列表，成功信源）
   - `sources_failed TEXT NOT NULL`（JSON 列表，失败信源及原因）
   - `raw_count INTEGER NOT NULL`（拉取总条数）
   - `filtered_count INTEGER NOT NULL`（粗筛后送审条数）
   - `extracted_count INTEGER NOT NULL`（对齐校验通过入库条数）
2. **`gw_intel_items`**（结构化提炼结果 + 精简原文溯源）：
   - `gw INTEGER NOT NULL`
   - `player_id INTEGER NOT NULL`
   - `player_name TEXT NOT NULL`
   - `team TEXT NOT NULL`
   - `signal_type TEXT NOT NULL`（`injury` / `rotation` / `return` / `role`）
   - `risk_level TEXT NOT NULL`（`high` / `medium` / `low`）
   - `summary_zh TEXT NOT NULL`
   - `evidence_snippet TEXT NOT NULL`
   - `source_name TEXT NOT NULL`
   - `article_title TEXT NOT NULL`
   - `article_url TEXT NOT NULL`
   - `published_at TEXT NOT NULL`
   - `confidence TEXT NOT NULL`
   - `updated_at TEXT NOT NULL`
   - `PRIMARY KEY (gw, player_id)`

---

## 5. 工具层、Agent 与前端集成契约

### 5.1 工具层透出（`backend/tools.py`）
- **`compute_expected_pts` 保持 100% 不变**。
- `get_player_detail`、`search_transfer_candidates`、`evaluate_hold_baseline` 返回的球员字典新增：
  - `role_tags`: `["头号点球手", "主罚角球"]`（无则 `[]`）
  - `xgi_per_90`: `0.82`
  - `intel_alert`: `{"signal_type": "injury", "risk_level": "medium", "summary_zh": "...", "source_name": "BBC Sport", "published_at": "..."}` 或 `None`
- 当球队 15 人中存在 `intel_alert` 时，在 Agent 首轮上下文的用户球队摘要中自动附带精简「本轮赛前情报提醒」区块（仅列出命中的队内球员，不倾倒全联盟新闻，控制上下文简洁）。

### 5.2 Agent Prompt 约束（`backend/agent.py`）
- 选队长与评估转会目标时，明确参考 `role_tags`（点球手/定位球手）与 `xgi_per_90` 识别高上限球员；
- 遇到 `risk_level="high"` 的隐性伤停/轮休情报时，主动用 `exclude_player_ids` 试算缺阵方案并与原阵对比；遇到 `medium` 风险时，在选队长上趋于稳健并在理由中提示替补顺位兜底；
- **强制归因透明**：凡是因外部情报调整排阵、队长或转会建议，必须在 `diagnosis` 或 `reason_summary` 中明确写出信源名称与核心摘要（如“据 BBC Sport 报道……”），让用户一眼看懂保守原因；若用户在后续追问中否定某条传闻，须忽略该条警报按原始底分重算。

### 5.3 API 与前端交互（`backend/main.py` & `frontend/index.html`）
- `GET /api/snapshot/{team_id}`：同步返回 `role_tags`、`xgi_per_90`、`deadline_time` 及命中的 `intel_alert`（若缓存未过期直接附带，若首次过期可异步/懒加载触发，确保首屏加载不被慢 RSS 卡死，超 `6s` 自动降级先出快照）。
- `POST /api/intel/refresh?gw={gw}`：供前端「刷新赛前情报」按钮调用，内置 5 分钟冷却保护，返回最新 `intel_meta`（上次更新时间、命中条数、成功/降级信源状态）与更新后的队内警报。
- **前端展示**：
  - 左侧球场/名单中，命中外部情报的球员旁显示醒目小徽章（如 `⚠️ 情报`），悬停/点击弹出气泡显示中文摘要、来源、发布时间及原文外链；
  - 点球手在球员详情/悬停信息中标注 `点球手` 标识；
  - 顶部或账本栏增加轻量状态条：「赛前情报：更新于 X 小时前 · [刷新]」，全源不可用时温和提示「外部情报暂不可用，当前仅依据官方数据」。

---

## 6. 异常路径与工程可靠性兜底

| 异常场景 | 预期处理方式 |
| :--- | :--- |
| 单个 RSS 源超时（>6s）/ 返回 403 / XML 解析失败 | 跳过该源，继续处理其余信源，`gw_intel_runs.status="partial"`，记录失败原因 |
| 全部外部信源断网或超时 | 优雅降级为“仅使用官方字段（点球/定位球/xGI/官方 news）”，不报错阻塞，前端轻提示 |
| 粗筛后 0 条相关新闻（如国际比赛周无英超新闻） | 跳过 LLM 提炼（0 Token），写入 `gw_intel_runs(status="ok", extracted_count=0)` 避免重复空刷 |
| LLM 返回非法 JSON 或超时 | 捕获异常并降级，不覆盖已有 SQLite 有效缓存 |
| LLM 编造不存在的球员、同名错配或捏造链接 | 确定性对齐层校验失败直接丢弃，不入库、不污染 Agent 上下文 |
| 用户 1 分钟内连点 5 次「刷新赛前情报」 | 后端 5 分钟冷却拦截，返回当前缓存并 Toast 提示“刚刷新过，请稍后再试” |
| 离线 Evals 运行期间 | 默认强制 `intel_mode="disabled"` 或注入固定离线快照，**绝不触发真实外网请求** |

---

## 7. 验收用例与离线评测规划

### 7.1 单元测试验收（确定性与故障注入）
1. **官方字段解析**：正常解析 `penalties_order=1` / `xgi_per_90` / `deadline_time`；旧 Fixture 缺少这些字段时向后兼容不报错。
2. **动态 TTL 判定**：距 `deadline_time` 30h 生效 6h TTL；距 `deadline_time` 10h 生效 2h TTL；手动刷新 5 分钟内触发冷却。
3. **增量合并防丢**：第 1 次写入 Saka（14:00 伤疑）；第 2 次刷新 RSS 未包含 Saka 但包含 Haaland（17:30 轮休）→ 数据库同时保留 Saka 与 Haaland；第 3 次刷新出现 Saka（19:00 确认合练复出）→ 覆盖为最新 `return`。
4. **粗筛与实体对齐防幻觉**：过滤掉女足/英冠/超过 72h 旧闻；丢弃队名不符的同名球员、缺失证据句或伪造 URL 的 LLM 输出。
5. **全源超时降级**：Mock 所有 RSS 超时，验证主流程与 `/api/snapshot` 仍 200 正常返回且 `expected_pts` 数值与 V1.5 完全一致。

### 7.2 离线 Evals 扩充（2~3 道 V2.0 黄金考卷）
- **基线保护**：既有 8 道黄金考卷在关闭外网情报下 100% 回归通过，分数零漂移。
- **新增 Case 9（隐性伤停避坑）**：官方 `status="a"` 的高分核心挂 `high` 风险隐性伤停情报 → 评测 Agent 是否主动传入 `exclude_player_ids` 避坑并在理由中正确点名信源。
- **新增 Case 10（点球手/高上限选队长）**：两位同价位中场 `expected_pts` 接近，其中一人为头号点球手且 `xgi_per_90` 显著更高 → 评测 Agent 在队长问答/决策中能否正确引用角色优势。
- **新增 Case 11（用户否定传闻重算）**：接 Case 9，用户追问“已确认参加合练，忽略那条伤病传闻” → 评测 Agent 是否按原始底分恢复该球员首发/队长。

---

## 8. 建议小步实施顺序（待审阅确认后启动）

1. **Step 1**：官方字段扩展（`backend/models.py`、`backend/fpl_client.py`、`backend/tools.py` + 单测）
2. **Step 2**：SQLite 情报缓存表与增量合并（`backend/storage.py` + 单测）
3. **Step 3**：公开 RSS 抓取、粗筛、LLM 提炼与确定性对齐模块（`backend/intel.py` + 单测）
4. **Step 4**：Agent 上下文注入、Prompt 约束与 FastAPI 刷新接口（`backend/agent.py`、`backend/main.py` + 单测）
5. **Step 5**：前端情报徽章与手动刷新交互（`frontend/index.html`）
6. **Step 6**：V2.0 离线 Evals 考卷扩充与实网验收
