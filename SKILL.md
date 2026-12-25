---
name: beyond-drc
description: 面向嘉立创EDA专业版 .eprj3 工程的只读打板前复核（标准库离线，不写工程）。先 describe 读懂板子、confirm 让用户确认功能假设（主功能理解被否定时 parse-correction/correct --text 把自然语言原话直接转为绑定 corrections JSON），intent 生成设计意图，review 按 25 条规则查会导致板子无法工作或异常的缺陷（去耦/上拉/耐压/反灌/时序/保护/余量/布局铜连通/高速与差分走线/等长/拐角），可选 --drc 调 lceda-pro 取 DRC/ERC。适用于“这块板是干什么的/和我想要的一致吗/DRC 过了能不能打样/帮我查某类缺陷”；不接受只有截图、自动改板、仿真或实测；功能假设未确认、更正未解决或漏答会停止判定。缺数据一律列未知项。
license: Apache-2.0
metadata:
  version: 0.27.0
---

# beyond-drc（首次回复先看这里）

**适用格式**：嘉立创 EDA 专业版 `.eprj3` 工程目录/索引（含 `pcb/*.epcb2`、`sch/*.esch2`）。不适用于 `.epro2`/`.epru`、只有截图、自动改板、仿真/实测与阻抗数值求解。

## 1. 按用户问题分流（不要一上来跑全部）

| 用户问什么 | 先做什么 | 不要做什么 |
| :--- | :--- | :--- |
| “这块板是干什么的 / 帮我读懂 / 我想要的板是不是这样” | `describe`，用一句话+电源树/接口分段汇报，区分直读事实与“我读作…”，给出 `C-xx` 问题 | 不替用户答 `C-xx`；不把 `inferred` 说成板上事实 |
| “只查复位上拉 / 只看这一条规则或这个网络” | `describe --rule R-004 --net U1.NRST`（按目标规则取依赖，仅确认 `confirmation_scope` 内相关块/问题）→ `confirm`（模板只含相关事实）→ `intent`（仅派生目标网络观察、只问相关数值问题）→ `review --board-function …`（只执行范围规则，其余 `out_of_scope`） | 不把局部确认/局部结果说成整板功能已确认或整板合格；不跳过相关依赖；不替用户补目标轨要求 |
| 只想知道引出/连接关系 | `facts`（或 `describe` 的确定性块） | 不强行输出风险结论 |
| “能不能打样 / DRC 过了还有没有隐患 / 帮我查某类问题” | 先 `describe` → `confirm`；一致后再 `intent`（逐条问 `I-xx`）→ `review --board-function … --params …`；只问一条规则时先按目标取依赖（如 R-004 只需上拉网络/轨/支路/阻值/声明范围）；有独立规格/手册要求时写成 `requirements.json` 用 `intent --requirements` 标 `required`（保留原句）；起草与合并必须带同一 `--requirements`（答卷绑定 `requirements_digest/snapshot`，缺一/冲突/变更会被拒绝）；`--compare-observed` 只投影旧 observed 上拉，旧 RC/时序等参数被忽略不执行 | 不跳过确认；不替用户填电压/阈值或手册值；不为查一条规则先追问全部确认项；不把自动派生的 `observed` 上拉当成独立要求或“齐全”证明 |
| 用户否定你的理解（`no/corrected`） | 先核对证据；主功能被否定时用 `parse-correction <修订确认文件> --text "用户原话" [--out corrections.json]` 直接转成绑定的 `corrections.json`，或 `correct <修订确认文件> --text "用户原话" --out DIR` 一步解析并应用（保留原话 `quote`/关联器件/排除说明 `note`；未提到的器件不推断）；其他对象用 `correct --corrections`（`interface_power_direction` 限定到 (接口,网络)）；脚本从原始事实+当前生效更正重算；未变块答案沿用、只重问受影响问题，再让用户 `confirm` 更正后的假设（答卷需匹配新 `hypothesis_revision`） | 不拿 `revised` 的旧假设继续生成意图或参数结论；不把一次更正扩散到其他接口；不替用户补全主功能措辞/未提到的器件/备注；不强迫用户改正确的工程 |
| 要求超出范围（自动布线/改板、仿真、三维/EMC、仅截图、阻抗数值） | 直接说明超出范围与现有边界，列出需要用户提供的数据 | 不伪装通过，不把未知项说成通过 |

## 2. 四步闭环与命令

把 `SKILL_DIR` 换成 Skill 解压目录（仓库根目录即 `SKILL_DIR`；可在任意工作目录执行，输出放到工程之外的目录）：

```bash
# ① 读板：只用工程文件 → board_function.json / .md / answers.template.json
python "$SKILL_DIR/scripts/beyond_drc.py" describe <工程> --out out/describe
# ①' 单项模式（只查目标规则/网络；不是整板确认）
python "$SKILL_DIR/scripts/beyond_drc.py" describe <工程> --rule R-004 --net U1.NRST --out out/describe-item

# ② 确认：逐条向用户问 C-xx，填 answers.json 后提交 → board_function.confirmed.json
python "$SKILL_DIR/scripts/beyond_drc.py" confirm out/describe/board_function.json --answers answers.json --out out/describe

# ②' 有 no/corrected（revised）时：提交更正 → board_function.corrected.json，再重新 confirm
# 主功能自然语言原话 → corrections JSON（不应用；省略 --out 时 JSON 在返回 payload.corrections_doc）
python "$SKILL_DIR/scripts/beyond_drc.py" parse-correction out/describe/board_function.confirmed.json --text "这是一块模拟信号调理板，U8 仅负责供电" --out corrections.json
# 一步解析并应用（也可仍用 --corrections corrections.json）；生成的绑定 JSON 存为 DIR/corrections.nl.json
python "$SKILL_DIR/scripts/beyond_drc.py" correct out/describe/board_function.confirmed.json --text "这是一块模拟信号调理板，U8 仅负责供电" --out out/describe/corrected
python "$SKILL_DIR/scripts/beyond_drc.py" correct out/describe/board_function.confirmed.json --corrections corrections.json --out out/describe/corrected
python "$SKILL_DIR/scripts/beyond_drc.py" confirm out/describe/corrected/board_function.corrected.json --answers answers2.json --out out/describe

# ③ 意图：从已确认假设生成草案与 I-xx 问题，逐条问用户后合并成 intent.json
python "$SKILL_DIR/scripts/beyond_drc.py" intent <工程> --board-function out/describe/board_function.confirmed.json --out out/intent
python "$SKILL_DIR/scripts/beyond_drc.py" intent <工程> --board-function out/describe/board_function.confirmed.json --answers intent_answers.json --out out/intent
python "$SKILL_DIR/scripts/beyond_drc.py" intent <工程> --board-function … --requirements requirements.json --answers intent_answers.json --out out/intent

# ④ 复核：确认一致后才查缺陷（可选手册事实 / 无头 DRC）
python "$SKILL_DIR/scripts/beyond_drc.py" review <工程> --board-function out/describe/board_function.confirmed.json --params out/intent/intent.json --out out/review
python "$SKILL_DIR/scripts/beyond_drc.py" review <工程> --board-function … --params intent.json --datasheet datasheet_facts.json --out out/review
python "$SKILL_DIR/scripts/beyond_drc.py" review <工程> --board-function … --params intent.json --drc --out out/review

# 辅助
python "$SKILL_DIR/scripts/beyond_drc.py" facts <工程> --out out/facts
```

**从解压包在其他目录调用（示例）**：
```bash
mkdir -p /tmp/work && cd /tmp/work
python "/opt/skills/beyond-drc/scripts/beyond_drc.py" describe "/path/to/my.eprj3" --out ./out/describe
```
发布包 `examples/public-case/reproduce.py` 可在解压目录直接复现公开样板；不要把 `--out` 指到工程目录内。

## 3. 硬约束（违反就停）

- **只读**：不写、不改名、不删工程文件；不自动改板。`--out` 在工程目录内、符号链接回指工程一律 `ok:false`。
- **不可代答**：`C-xx`（功能假设确认）与 `I-xx`（意图数值/参考域）必须来自用户回答；不知道就 `{"skip": true}`，不得猜电压/阈值/手册数值，不替用户把 `answer` 填成 `yes`。
- **停止条件**：
  - `confirm` 得到 `revised`（存在 `no/corrected`）→ 未解决块 `unresolved_blocks` 阻断 `intent` 与 `review --params`；只能不带参数跑工程级检查（R-001/002/003/018），报告标题为「已答复，尚未达成一致」。必须先 `correct` 并重新 `confirm`。
  - 更正文件无法解析/对象不符/同批冲突 → `ok:false`（退出码 2），旧假设继续暂停；不得把原内容当成已同意；旧版或未绑定 `hypothesis_revision` 的答卷会被拒绝，必须重问答卷。未知更正类型会列出暂停结论/仍可回答的工程事实/恢复条件，不得当作已处理。
  - 自然语言主功能解析失败（未出现主功能表述、多个不同主功能表述、未知位号、位号同时被说成主功能器件又被排除、同句混用两类线索）→ `ok:false`（退出码 2）且不生成/不写 JSON；`parse-correction` 还要求 `status=revised` 且不一致项含整板功能块问题。不得替用户补写主功能/关联器件/备注，未解析分句（`unparsed_clauses`）不能当成已确认；请让用户用「这是一块X板」「主功能是X」「用于X」等明确句式重述或拆开说明。
  - 局部确认（`confirmation_scope.mode=rule_focus`）只覆盖 `in_scope` 块与目标规则；`out_of_scope` 块未确认，`review` 只执行目标规则（其余 `out_of_scope`），不得把局部确认或局部结果表述为整板功能/整板合格。
  - `intent` 草案/答卷/正式意图绑定的 `requirements_digest/requirements_snapshot` 缺一、不一致、缺少已声明要求、显式 `--requirements null` 或旧版生成物被改动 → `ok:false`（退出码 2）并列出差异/迁移提示；必须重新起草并回答，不得绕过。
  - `review --params` 的生成意图中已绑定独立要求被删改（即使保留快照）或 `--compare-observed` 混入 required/缺 `--params` → `ok:false`（退出码 2）；显式补充允许并标为外部补充；比较模式被忽略的参数段不得用于结论。
  - 脚本返回 `ok:false` → 原样报告错误与缺失，不用旧报告顶替。
  - 超出适用格式/范围 → 直接说明，不硬判。
- **未知项不是通过**：`inferred`、`U-xxx`、`not_configured`、`abstained` 按原文汇报；`not_configured` 不能说成“已检查/通过”。

## 4. 首屏结果怎么给（Agent 汇报口径）

1. **先一句话结论**：`verdict` + 计数（P0/P1/P2/INFO、未知项），以及 `triage` 分栏（明确规格冲突 / 待验证风险 / 观察；证据强度 deterministic/inferred）；再报「设计要求核对」`required_assessed/required_declared`（分母仅上拉 R-004）、`required_unverified`、`observed_declarations`、`observed_drift_count`（缺支路/阻值变化/路径变化）与 `binding` 绑定校验——`required=0` 时必须说明只核对现状，不能回答“该有的上拉齐不齐”；比较模式只执行 observed 上拉并说明被忽略的参数段；Netlist Error 时要求项为 unverified，不得报满足/违规；搜索预算用尽时只报 unverified，不报缺失/满足。
2. **若带 `board_function`**：先说“已达成一致”“局部范围已确认（仅 R-xxx，不代表整板）”还是“已答复、尚未达成一致”；`revised` 时先列 `M-xx` 不一致项与核对建议；`confirmed` 时给一句话与关键假设（含用户更正后的整板主功能与关联器件），不铺 10 个块。
3. **不要把 20+ 条 `next_questions` 全部抛给用户**：从高影响风险/证据缺口里挑最值得问的 1–2 个问题（例如缺哪个电压/阈值/手册值），其余留在报告中。
4. **逐条发现**：`F-xxx` 给严重度、规则/失效类、通道、claim、证据编号（顶层 `E-xxx` 或功能假设 `BF-E-xxx`，不要混用）、影响与验证方法；`inferred` 保留“待验证”前缀，`INFO` 只作观察。
5. **区分覆盖状态**：`rules_configured/evaluated/abstained/not_configured` 如实转述；未给参数/手册时说明还缺什么，而不是说“没问题”。
6. **若报告含意图参数来源**：说明 `verified` 与否；手工改动/新增条目属于「外部补充」，不代表用户确认过的假设（如改过 pullups 要提示）。

字段与 JSON 契约见 `references/output-contract.md`；完整规则表、参数/手册细节与边界见 `references/rules.md`。

## 5. 参考（按需加载）

- `references/rules.md`：25 条规则表、参数/手册事实/DRC 细节、v0.27 自然语言主功能解析约定、v0.26 局部确认/整板更正/反馈分压区分与 v0.25 比较投影/精确解析/绑定约定
- `references/scope.md`：覆盖与不覆盖边界、功能假设与意图覆盖表
- `references/failure-taxonomy.md`：失效类与规则映射（含 FC-G04~G10）
- `references/output-contract.md`：报告/功能假设/更正/意图文件字段与编号
- `references/architecture.md`：解析口径、facts、几何标定、只读守卫
- `examples/agent-walkthrough.md`、`examples/requirements.example.json`、`examples/routing.example.json`、`examples/constraints.example.json`、`examples/intent.example.json`、`examples/datasheet_facts.example.json`
- 研发记录（不在发布包运行路径）：`docs/status.md`、`docs/decisions.md`、`docs/calibration-result.md`
