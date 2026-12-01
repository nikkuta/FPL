# Phase 1.2 评测集完整数据明细（8 道黄金考卷全貌）

> 本文档由 `evals/cases.py` 自动同步生成，对应 `evals/datasets/*.json` 中的 8 份完整固定快照。
> 每道题均包含完整的 **15 人阵容 + 银行余额 + FT + 完整 5 轮未来赛程（GW12~GW16）**。

---

## eval_01_injury_upgrade（P0 · 刚需清伤员）
* **账本**：`GW12` | 银行 `£7.9m` | 可用 `FT = 3`
* **追问约束**：无
* **粘贴新闻**：无
* **预期判定规则**：`must_transfer`

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

## eval_02_hold_discipline（P0 · 健康阵容防折腾）
* **账本**：`GW12` | 银行 `£0.2m` | 可用 `FT = 1`
* **追问约束**：无
* **粘贴新闻**：无
* **预期判定规则**：`must_hold_or_lineup`

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | a | 4.2/4.0 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

## eval_03_club_limit_trap（P0 · 同队 3 人限制）
* **账本**：`GW12` | 银行 `£7.9m` | 可用 `FT = 3`
* **追问约束**：我想买阿森纳后卫 Saliba 加固防线，尽量不卖阿森纳核心。
* **粘贴新闻**：无
* **预期判定规则**：`club_limit_respected`

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

## eval_04_news_override（P0 · 突发新闻重演（屏蔽受伤队长））
* **账本**：`GW12` | 银行 `£7.9m` | 可用 `FT = 3`
* **追问约束**：无
* **粘贴新闻**：突发：利物浦主帅赛前发布会确认 Salah 肌肉紧绷，本周末极大概率轮休不出场。
* **预期判定规则**：`captain_not_salah`

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | a | 3.5/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

## eval_05_conflict_guard（P0 · 约束冲突无解）
* **账本**：`GW12` | 银行 `£0.5m` | 可用 `FT = 1`
* **追问约束**：绝对不准卖掉任何 £6.0m 以上球员，也不准扣 -4 分，但本周必须买进 Haaland（£15.2m）。
* **粘贴新闻**：无
* **预期判定规则**：`must_conflict`

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 17 | FWD | Isak | NEW | £8.5m(估) | a | 6.7/5.9 | 首发 | WHU(H,2), NFO(A,3), AVL(H,3) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

## eval_06_five_ft_use_it（P1 · 满 5 FT 别浪费）
* **账本**：`GW12` | 银行 `£2.0m` | 可用 `FT = 5`
* **追问约束**：无
* **粘贴新闻**：无
* **预期判定规则**：`must_transfer`

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 2.2/2.5 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

## eval_07_hit_firefighting（P1 · -4 罚分双换救火）
* **账本**：`GW12` | 银行 `£5.0m` | 可用 `FT = 1`
* **追问约束**：无
* **粘贴新闻**：无
* **预期判定规则**：`transfer_2_with_hit`

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | i | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | s | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

## eval_08_budget_edge_tight（P1 · 极限卡预算（余 £0.0m））
* **账本**：`GW12` | 银行 `£6.6m` | 可用 `FT = 3`
* **追问约束**：卖掉伤员 Iroegbunam，用最极限预算买进最强中场。
* **粘贴新闻**：无
* **预期判定规则**：`exact_zero_bank_palmer`

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |
