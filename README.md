# beyond-drc

面向原理图与 PCB 的通用 AI 设计复核（Agent Skill）。

beyond-drc 读取嘉立创 EDA 专业版 `.eprj3` 工程，在打板之前先**读懂板子**再**查它会不会坏**：`describe` 从网表/属性推断这块板在做什么（电源树、接口与信号路径、控制网络、时钟），逐条带证据并区分直读事实与命名推断；`confirm` 让用户确认功能假设、记录答复并把 `no/corrected` 列为不一致项；`correct` 对已答复的不一致项应用结构化更正（对象限定到接口/网络/整板主功能，保存原话/对象/来源与历史；整板主功能可用自然语言 `--text` 经 `parse-correction` 直接转为绑定的 `corrections.json`；每次从未改动的工程事实 + 当前生效更正重算，旧答卷因 `hypothesis_revision` 不匹配被拒绝），必须重新 `confirm` 后才回到一致；`intent` 再从已确认的功能假设自动生成 `--params` 意图（自动派生的上拉标为 `observed` 观测声明，独立规格用 `--requirements` 声明为 `required` 并要求原句，数值意图按可观测分组只问少量问题，支持组内例外/未知）；最后 `review` 按失效类别运行 25 条确定性规则，输出带证据编号（`BF-E-` 与 `E-` 分命名空间）与参数来源标注的 JSON / Markdown 报告与验证清单。默认只读。

`#嘉立创EDA AI生态热身赛`

## 能力

- **离线解析 `.eprj3`**：`.esch2` / `.epcb2` 为逐行 JSON 记录流，Python 标准库直读，不依赖编辑器窗口。
- **证据可追溯**：失效类 `FC-xx`、规则 `R-xxx`、发现 `F-xxx`、证据 `E-xxx`、未知项 `U-xxx`。
- **事实与风险分离**：`P0/P1/P2` 为待处理项，`INFO` 为观察项，`inferred` 条目的 claim 以“待验证”开头，`unknown` 只进未知项表。
- **设计意图参数**：`--params` 接收 `pullups` 等声明；未声明时对应规则记未知项而不猜测。
- **只读**：产物写到 `out/`，不改工程文件。

## v0.27.0 功能版：自然语言主功能解析，直接转成更正 JSON（2026-12-25）

- **`parse-correction`：自然语言 → 结构化更正 JSON**：`beyond_drc.py parse-correction board_function.confirmed.json --text "这是一块模拟信号调理板，U8 仅负责供电" [--out corrections.json]`。离线确定性解析用户原话：识别主功能标签（「这是一块X板」「主功能是X」「整板用于X」「其实是X」「而不是…」等）、显式主功能器件（「U5、U7、U9 负责主功能」）、仅供电/辅助的排除位号（「U8 仅负责供电」「U8 是电源芯片」）与「不是通用核心板」等否定说明；用户原话原样写入 `quote`，排除/否定分句写入 `value.note`。输出 `corrections_doc` 是已绑定本次修订确认记录的完整 `corrections.json`（`schema_version/project.digest/board_function.confirmation_digest/corrections[{question,block,kind,target,value,quote,source}]`），配 `--out` 可直接写成文件交给 `correct --corrections`。
- **不猜、不补、不静默丢**：无法解析出主功能、出现多个不同主功能表述、位号不在功能假设器件清单、位号同时被说成主功能器件和被排除、同一分句混用两类线索 → `ok:false`（退出码 2），不生成/不写出 JSON，错误指明原因；原话没提到的器件不推断（`devices: []` 并给警告），未解析分句列在 `parsed.unparsed_clauses/warnings`，不悄悄并入结论。只接受 `status=revised` 且不一致项包含整板功能块问题的确认记录；非修订状态或无该块不一致项时拒绝并说明下一步。
- **`correct --text` 一步完成**：`beyond_drc.py correct board_function.confirmed.json --text "原话" --out DIR` 直接解析并应用（与 `--corrections` 二选一），把生成的绑定 JSON 保存为 `DIR/corrections.nl.json`，经同一套 `_validate_correction_doc`/`apply_corrections` 校验与重算；解析或校验失败时不写任何输出。成功后可照常只回答受影响问题重新 `confirm`，再继续 `intent`/`review`。
- **评测**：新增 `tests/test_v027_nl_correction.py` 27 项（15 项解析：标签/器件/排除/否定/用途/英文/缺主功能/歧义/未知位号/冲突/未解析分句/去重/空原话；6 项构建：绑定 JSON 字段、直接可 `apply_corrections`、不推断器件、非 revised 或无整板不一致项拒绝、非法原话拒绝、原话空白保留；6 项 CLI：`parse-correction` 输出与写文件、坏原话不写文件、非 revised 拒绝、`correct --text` 全链路到重新确认与复核、失败无输出、互斥参数）；全量 **582 测试通过**；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.26.0 功能版：整板主功能更正、单项确认模式与反馈分压/上拉用途区分（2026-12-24）

落实复审“随后的功能版”三项交互验收目标（仍 25 条规则）：

- **反馈分压与普通上拉/下拉区分**：`describe` 识别 IC 反馈脚（`FB/VFB/ADJ` 系列），把接在反馈节点与输出轨/地之间的电阻记为 `passives.feedback_dividers[]`（含 `feedback_net/other_net/side/purpose/feedback_pins`），不再混入 `pullups/pulldowns`；无源块明确标注「反馈分压候选（不计作普通上拉/下拉；设定电压未计算，缺基准/手册事实）」。开关稳压器沿 `SW → 电感 → VOUT` 追踪输出轨（`power.devices[].output_trace`），反馈上臂/下臂与输出轨可解释。`intent` 自动派生 observed 上拉不再包含反馈分压电阻（合成 Buck 上仅 EN 上拉派生，FB 网络不出现）。
- **单项确认模式（按目标规则取依赖）**：新增 `describe <工程> --rule R-004 [--net U1.NRST]`（`--rule` 可重复/逗号分隔，`--net` 支持网络名、`位号.引脚` 或唯一位号引脚名解析，如 F103 的 `NRST`→`$1N16`）。`board_function.confirmation_scope` 记录 `mode=rule_focus`、目标规则/相关块区、`target_nets`、`target_facts`（目标网络的引脚、电阻连接与候选电源轨及证据）、`in_scope_blocks/out_of_scope_blocks`、`required_questions/skipped_questions`、`partial=true`、`whole_board_confirmed=false` 与局部确认标签；块标记 `confirmation_scope=in_scope/out_of_scope`，问题清单只保留相关事实（公开板 R-004+RESET# 从 8 问降到 3 问，F103 复位上拉为 2 问）。`confirm` 模板只含范围问题并携带范围摘要，确认记录写 `partial=true/scope`；`intent` 在范围内只派生目标网络 observed 上拉、只保留目标规则相关数值问题（R-004 为 0 个 I-xx）；`review` 仅执行目标规则，其余 24 条标 `out_of_scope`，覆盖率单列 `rules_out_of_scope`，报告标题写「功能假设（局部范围已确认：R-004；不代表整板）」并展示目标网络连接事实，不得抬升为整板确认/整板合格。
- **整板主功能结构化更正**：新增更正 `kind="board_main_function"`（`target={"field":"main_function"}`，`value` 为字符串或 `{main_function, devices?, note?}`，保留用户原话 `quote`/来源）。仅允许关联整板功能块问题；`correct` 从原始事实+生效更正重算标题、`main_function{label, inferred_label, source, correction_id, devices, quote, note, evidence}`、整板块语句与 `BF-E-` 证据，关联器件须在功能假设器件清单内；`summary.core_ics`、引脚/网络/电源树/接口/角色等事实不变。`corrections_applied` 记录 `field=summary.main_function`、前后标签与影响摘要；未知更正类型错误会列出暂停结论、仍可回答的工程事实与恢复条件。
- **未变块沿用、只重问受影响问题**：`apply_corrections` 为所有更正生成 `carried_over_answers[]` 与 `affected_questions[]`（同一问题块/断言未变则沿用上次确认答案）；`answers.corrected.template.json` 只列受影响/新增问题并单列 `carried_over`，`confirm` 只需回答受影响项即可完成（显式提供全部答案仍兼容）；确认记录保留携带标记。实测模拟前端：RT9013 标题被改为「模拟信号调理板（用户更正 K-01；关联器件 U5、U7、U9）」，下次确认只重问 C-01，其余 7 问沿用；报告展示「整板主功能（用户更正 K-01）」并继续 `intent/review`。
- **评测**：新增 `tests/test_v026_function.py` 17 项；全量 **555 测试通过**；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.25.0 深度评审修复：比较模式输入投影、完整支路搜索、精确解析与规格绑定闭环（2026-12-24）

针对 `beyond-drc_v0.24.0_深度评审与修改建议.md` 的下一补丁优先项与证据归属/局部状态项（仍 25 条规则）：

- **比较模式只执行旧观察上拉**：`compare_observed_projection` 把 `--compare-observed` 的输入投影为 `{schema_version, pullups(observed)}`，`rc_models/rails/signals/roles/timing/sequence_requirements` 等段全部剔除并在 `comparison.projection.ignored_sections`、报告 Markdown 与 CLI 摘要列出，无法驱动任何规则；含 required/混合条目（即使同工程摘要匹配）或未提供 `--params` 均退出码 2。正常 RC 意图比较时 R-011 不再执行（`not_configured`）；手写追加的时序段在普通复核可触发 R-009 P1，比较模式忽略后不再产生该发现。
- **观察漂移分类**：`observed` 上拉除缺支路外，新增 `value_changed`（如 R2 记录 10kΩ→当前 100kΩ）与 `path_changed`（R2→R3 换支路）；`observed_drift_kinds{missing_branch,value_changed,path_changed}`、逐条 `drift_kind`，Markdown 分列「工程观察差异 · 阻值变化 / 路径变化」，仍仅记现状、不推导必须改回/补件。
- **R-004 支路搜索完整性与预算**：改为迭代枚举源→目标全部简单路径，支持任意长度私有串联链（8/9 只电阻 8k/9k satisfied；9k 链与 1k 直连并联→900Ω P2）；32/33 条并联支路全部计入（1kΩ satisfied / 969.697Ω P2），组件记录换序/逆序结论不变。搜索预算（`PULLUP_MAX_PATHS/STEPS/EDGES`）用尽时记 `unverified` 并保留已找到路径与原因，半程结果不能证明缺支路或等效值满足；`PULLUP_MAX_EDGES` 超限同样不降级为 P1 缺支路。
- **精确数值解析**：电阻值改为十进制直接转 `Fraction`（`parse_resistance_exact`），`4020`、`4.02k`、`4k02` 均为精确 4020Ω，与 JSON 边界 `4020`/`4020.0` 比较无浮点误差；对照 4.019k 与 4021 仍判越界；1.00–10.00kΩ 步长 0.01kΩ 的 901 组合成输入全部满足（旧版 15 个边界误报）。
- **规格绑定闭环**：答卷的 `requirements_digest` 与 `requirements_snapshot` 必须成对且互一致；缺摘要（保留快照）、缺快照、二者冲突均拒绝并说明原因（仅无独立要求的旧版无绑定答卷走兼容路径）。`review` 正式意图校验 `_generated.requirements_snapshot` 与 `requirements_digest` 自洽，并把当前 required 子集与快照比较，区分移除/修改/新增：已绑定要求被删改直接退出码 2（提示重新运行 `intent --requirements` 明确确认变更），显式补充允许并记录。`meta.input.params.requirements_binding` 与 `provenance` 独立记录，`summary.requirements.binding` 与 Markdown「规格绑定校验」同步展示。
- **证据归属与运行态**：要求/观察内部关联键按 `(origin,id)` 隔离，显式 required ID 与自动观察 ID 同名时观察不会继承要求发现的 `F-xxx`/证据/未知项；`1000` 与 `1000.0` 规范化后不判冲突版本；R-004 逐条 outcome、来源与比较上下文附着于该轮 `rule_runs` 的 `evaluations`，两轮执行后逆序渲染仍各自使用本轮结果，不再依赖 `facts` 上的可变状态。全局属性冲突提示保留，但无关电阻（如 A–B 之间的 R99）的值冲突不再降低目标上拉判定可信度，只有相关路径/直接跨接的冲突使其 `unverified`。
- **评测**：新增 `tests/test_v025_review.py` 20 项；全量 **538 测试通过**；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.24.0 深度评审修复：规格版本绑定、来源迁移、网表门控与 R-004 边界/拓扑（2026-12-24）

针对 `beyond-drc_v0.23.0_深度评审与修改建议.md` 的五项首批修复（仍 25 条规则）：

- **规格版本绑定（草案 ↔ 答卷 ↔ 正式意图）**：`intent.draft.json._generated`、`intent.answers.template.json`、`intent.json._generated` 均保存规范化 `requirements_digest` 与 `requirements_snapshot`；模板与草案命令保留 `--requirements <文件>`；合并时缺少/删除/换轨/改范围/改来源会按快照列出「移除/新增/修改」并拒绝重答，无规格草案后补充要求记为 `requirements_change.kind="added"`；显式 `--requirements null`/非对象退出码 2。
- **旧版本生成物迁移**：执行规则前 `normalize_declared_origins` 统一来源：未改动的 v0.21/v0.22 自动生成物（无 `origin`、带 `_from`、section hash 一致）迁移为 `observed`（示例：0 条独立要求、3 条观察，`origin_notes.migrated_observed=3`）；被改动或含混的旧生成物拒绝并提示重新运行 `intent`；手写旧参数缺省 `required`（标 `legacy_handwritten_default_required`），v0.23+ 生成物中手写补充标 `manual_extension_required`。
- **跨工程与观察漂移**：只要 params 带 `_generated` 就校验当前 `project_digest`（不传 `--board-function` 也拦截）；`review --compare-observed` 仅允许纯 `observed` 旧意图做漂移对比（含 required 仍拒绝）；`observed` 缺支路不再产生 P1/规格冲突，单列为「上次看见、本次未见」；同目标只有 `required` 产生规格冲突。
- **网表门控与同轮状态**：要求最终状态按证据有效性统一派生——Netlist Error 时 R-004 全部转 `unverified`（保留 `raw_calculation`，满足+违规+缺证据=声明数），不再出现发现降级而要求表仍报「满足/违规」；`run_rules` 每轮清空评估状态，同一 facts 第二次无参数运行不再残留上轮 `1/1 满足`；R-009 保持不受门控。
- **R-004 边界与支路模型**：单支路直接取解析值、多支路用 `Fraction` 精确比较（6.8kΩ 对 1–6.8kΩ、56kΩ 对 56–100kΩ、100kΩ 对 100–200kΩ 均满足）；识别私有中间节点的串联电阻链（2k+3k=5kΩ 满足）；多端电阻缺内部配对、中间节点有分支、DNP/0Ω/TBD 分别记 `unverified` 并给出不同原因；并联观察 `_from` 合并列出全部电阻；同 ID 重复声明去重、冲突版本合并为一条 `unverified` 交用户裁定；逐条结果关联 `requirement_id/observation_id`、`finding_ids/evidence_ids/unknown_ids`。
- **报告与公开案例**：Markdown 单边边界显示 `≤ 10000 Ω` / `≥ 1000 Ω`；`summary.requirements` 增 `scope`（分母仅 R-004 上拉类别）、`origin_notes`、`comparison`、`observed_drift`；公开案例新增 `requirements.json` 与 `intent --requirements` 端到端复现（MISO 上拉仅为演示要求，自动确认/跳过答卷仅为测试控制）。
- **评测**：新增 `tests/test_v024_review.py` 24 项；全量 **518 测试通过**；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.23.0 observed / required 分离：独立要求不再被现状替代（2026-12-23）

针对复审「上拉检查仍需要独立要求」与「observed 和 required 分开管理」：

- **意图层**：自动派生的上拉标 `origin:"observed"`（附 `_from` 位号/阻值，仅记录现状）；新增 `intent --requirements requirements.json` 读取独立规格（`pullups[]`：`net/rail`、可选 `min_ohm/max_ohm`、**必填 `quote` 原句**与 `source`），以 `origin:"required"` 合并，二者分开存储与计数。schema 拒绝 `observed` 携带阻值范围，也拒绝未知 `origin`。
- **报告层**：`summary.requirements` 给出 `required_declared / required_assessed / required_satisfied / required_violated / required_unverified`、`observed_declarations`、`coverage{assessed,declared,ratio}` 与逐条 `summary.requirements.sections.pullups.items`（`origin/scope/status/detail/quote/source`）；Markdown 新增「## 设计要求核对（observed / required）」。分母只算独立要求；`required=0` 时明确写「只把 N 条工程观测上拉作为现状/拓扑一致性核对……不能据此回答『本来应该有的上拉是否齐全』」。R-004 每条的判定（满足/违规/缺证据/仅支路/支路+阻值）逐项进入报告，不再以观测条目冒充已核对要求。
- **三变体验证（同一份 requirements.json）**：R2=100 kΩ → R-004 P2 越界；删除 R2 → R-004 P1 支路缺失（独立要求不随器件消失）；R2=1 kΩ → 无发现。`required=1、assessed=1`，满足/违规分别为 0/1、0/1、1/0；仅自动意图（observed-only）时三例均 `required=0、assessed=0`，不计入已核对分母。
- **配套**：`intent.draft.json`/`intent.md` 分列独立要求（含原句）与工程观察；`_generated` 增 `requirement_origins`，`section_sources.pullups` 区分「独立要求（用户/规格提供）」与「工程观察（已确认功能假设派生）」，来源校验仍 `verified=true`。
- **评测**：新增 `tests/test_v023_requirements.py` 9 项；全量 **494 测试通过**；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.22.0 第二轮评审修复：更正可撤回重算、来源/几何/分组一致（2026-12-23）

针对 `beyond-drc_v0.21.0_复审与修改建议.md` 的四项优先修复（不扩规则数，仍 25 条）：

- **更正限定对象、可撤回、重算并绑定答卷**：`apply_corrections` 不再对已生成文本做全局替换，而是每次用原始工程事实 + 当前生效更正重新 `describe_facts`，由同一结构生成标题/块/问题/电源树。只改 `(interface, net)` 的最新值，其他接口的方向与文字逐字不变（F103 J2/+3.3V 改为输出后，J2 的 +5V 与其他接口仍为“方向待确认”）；同一批冲突值直接拒绝；`correction_history` 保留被覆盖记录（`superseded_by`）并与 `active_corrections/corrections_applied` 分开；输出→改回输入的最终状态与从头直接设为输入一致（除更正历史/K 编号）。`answers.template.json` 增 `hypothesis_revision`（工程摘要 + 生效更正 + 问题清单），旧版或未绑定的答卷被 `confirm` 拒绝并提示需重答的问题；`correct` 重算前核对当前工程摘要；无法解析的更正类型仍拒绝并保持暂停。
- **原样 intent 不再被误判手工改动**：`review --params` 先对业务参数做来源分析再附加 `_meta` 运行元数据；整体摘要与分段统一用 `_business_payload`（排除 `_*` 与 `schema_version`）。CLI 生成后原样复核、换目录/换缩进均 `verified=true`，仅追加 MISO 上拉时只把 `pullups` 标为外部修改；全跳过且无业务段时给出明确 `sections_declared=[]` 与合法状态。
- **R-025 反向遍历漏段修复**：`_merge_collinear` 逆向路径恢复正序时同步方向；新增 698 种等价表示回归（1~4 段全排列×端点正反、7 段正逆序×端点正反），两处 90° 拐角与 0.600mm 幅度告警在全部表示下一致。
- **多电压组 JSON/Markdown 一致**：`intent.md` 的派生 signals 按最终参数实际区间逐网分组并列出网名与未知网（例：6 网 3.0～3.6 V、5 网 1.7～1.9 V、1 网 3.2～3.4 V、1 网未知），回答记录保留 `exceptions/unknown` 明细。
- **工程语义补强**：`_norm_pin` 保留 `+/-` 极性，`+IN/-IN` 成对差分输入作为运放/比较器强证据并反对功率通路（OPA192 不再被选为负载开关/稳压器）；`REF*` 等型号识别为电压基准，仅 `IN/OUT` 且无使能/型号线索时保留候选并写明证据不足；功率脚映射按角色共用（`VI/VO`、`IN/OUT` 可提取 `vin_net/vout_net`）；无源分类复用统一轨道表（`+3.3V`/`3.3V`/`3V3`/匿名供电网均识别，F103 R2 恢复为上拉）；差分对 `USB_P/USB_N` 汇总为接口 `USB（候选，极性待核）`；主器件排序优先有角色证据的 IC（XL6019 标题回到开关稳压器）。
- **报告分栏独立**：`assessment` 增 `judged_object/known_result/system_impact/priority`；确定性阈值越界即使 P2（如 100 kΩ > 声明上限 10 kΩ）也归「明确规格冲突」，与严重度优先级解耦。
- **评测**：新增 `tests/test_v022_review.py` 15 项；全量 **485 测试通过**；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.21.0 评审修复：把「可信」落到坐标、更正、分组与来源（2026-12-23）

针对专业评审提出的六个问题做定向修复（不扩规则数）：

- **底面三脚非对称封装坐标标定**：用 lceda-pro 4.1.128 无头会话回读 Q1（SOT-23）顶/底面 × 0/90/180/270° 共 8 组焊盘坐标，确认底面变换为 `center + R(angle)·(local_x, −local_y)`（局部 Y 镜像后再旋转）。修正 `geometry.py` 后 D-001/D-002/N-002 上 `$1N12/$1N57` 两条 R-018 假开路消失（原走线端点恰好落在互换后的另一焊盘位置）。
- **更正写进记录并改变下一步**：`confirm` 的 `revised` 记录标 `unresolved_blocks/unresolved_questions`，`intent` 与 `review --params` 直接拒绝；新增 `correct` 子命令（`corrections.json` 保存用户原话 `quote`、结构化字段 `target/value/kind`、`source`、`applicable block/question`、`impact`），当前支持 `interface_power_direction`。公开板上把 J2 的 DVDD 由输入改为输出后：`DVDD/AVDD` 变为来源未识别轨、外部轨只剩 `IOVDD`、滤波链移除、意图问题随之减少；原始工程不变；无法解析的更正 `ok:false` 并保持暂停。报告标题区分「已达成一致」与「已答复，尚未达成一致」。
- **器件角色与接口口径**：`describe` 为每颗 IC 保存角色候选 `support/oppose/selected`（`mcu`、`voltage_supervisor`、`switching_regulator`、`power_switch_or_linear`）；`voltage_supervisor` 需监控专用脚（SENSE/CT/MR），`NRST+VDD` 不再足够；MCU 线索作为反对证据并能成为主器件（F103 不再读成监控器），主器件排序不排除功率器件；接口信号角色用经串阻追踪到的远端引脚名（含 `DIN/DOUT`）；接口语句改为“共 12 个焊盘，10 个有网络，未连焊盘 11、12 待查封装用途 / GND 接 J2.2（共 1 个接地焊盘）”，电源脚方向标待确认。
- **意图按可观测拓扑分组**：信号高电平问题拆为连接器侧 / 串阻后器件侧 / 板内控制时钟 / 其他 组，每组列出全部网络；回答支持 `{"value":[lo,hi],"exceptions":{...},"unknown":[...]}`，非法越组/重叠拒绝。
- **R-025 拆段不变性**：合并同层同宽无分叉共线连续段后再算拐角/幅度，保留原始图元 ID/段索引映射；同一 U 形 1/2/3/4/7 段结果一致；无可测支腿或仅 1 对支腿无法判极差时明确记未知项而不是静默通过；措辞明确为“U 形支腿中心距”。
- **证据作用域与来源**：报告内嵌功能假设证据统一为 `BF-E-xxx`（顶层 `E-xxx` 不变）；`intent.json` 的 `_generated` 增加 `section_sources/section_hashes/generated_params_sha256`，报告输出「意图参数来源」逐段标注「工程观察/用户确认/外部补充」与手工改动摘要；`summary.triage` 与 finding `assessment` 分开呈现明确规格冲突/待验证风险/观察、证据强度与下一步动作。
- **评测**：新增 `tests/test_v021_review.py` 24 项（8 组编辑器标定样本与底层 R-018、共线合并与拆段/旋转/重命名、角色候选与远端引脚、分组例外/未知、更正发布与拦截、报告命名空间/分栏/来源），全量 **470 测试通过**；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.20.0 拐角与绕线幅度几何质量（R-025，`scripts/bdrc/corner.py`）

- **`corner.max_turn_deg`（必填，<180°）**：在每个同层走线交汇点（端点按 0.001mm 量化；T 型节点把被穿过线段切分后计入），计算最陡转折角（0° 直线 / 45° 斜切 / 90° 直角 / >90° 锐角回折；角度容差 0.05° 吸收坐标舍入），超过上限即报 P1，指出最陡角度、超限处数、坐标、交汇段数与相邻两段坐标。圆弧按 0.01mm 弦高采样成折线逐段计入（小转角通过），未识别圆弧半径/倒角尺寸。
- **`amplitude{min_mm, max_mm, max_delta_mm}`**：对同网**发夹形（U 形）支腿对**——两条平行（≤5°、投影重叠、铜不接触）且在一端经 ≤2 段连接的同网线段——取支腿中心线距为幅度（= 边缘间距 + 两半宽）；`min_mm` 报「绕线幅度过小」（自耦合/阻抗下降），`max_mm` 报「绕线幅度过大」（环路面积/耦合/天线效应），`max_delta_mm` 报「幅度不一致」（同网各支腿对幅度极差超限，需 ≥2 对）。只统计发夹相连的支腿对，分离走线不被误当作绕线。
- **通道**：几何完备且该网无未知问题 → `deterministic`，否则 `inferred` 并写明限因；无走线 → 未知项；固定残留未知项说明口径（只测走线线段，未建模圆弧半径/过孔/焊盘/覆铜/三维场）。
- **公开 fixture 实测（`examples/routing.example.json`）**：`SCLK` 加 `corner{max_turn_deg:45}` 与 `amplitude{min_mm:0.2,max_mm:2.0}`（SCLK 两处拐角均 45°、无发夹支腿 → 通过）；`XTALO` 加 `corner{max_turn_deg:45}` → R-025 一条 P1 deterministic——`XTALO` 在 (18.988,-8.255)mm 有 1 处 90.0° 拐角（垂直→水平直角）。
- **配套**：`schema.py` 校验 `corner`/`amplitude`（max_turn_deg 必填 0<θ<180；amplitude 至少一项、min≤max、正数、未知键拒绝）；`report.py` 新增 action `fix_corner_or_amplitude` / reason_code `corner_amplitude_quality` / 缺输入说明；`intent` routing 说明补 corner/amplitude；公开案例预期升 25 条规则。
- **评测**：新增 `tests/test_v020_corner_amplitude.py` 25 项（schema 合法/非法、直角超限、45° 通过、limit=90 放行直角、135° 钝折、共线切分不算拐角、T 节点 3 段交汇、多处违规取最陡、折线近圆弧通过、几何不完备降级、缺走线未知、差分对成员拐角、幅度过小/过大/区间内/中心距口径/极差与通过、分离组件不产生伪支腿对、无支腿静默通过、CLI 夹具 XTALO 拐角与 action/残余未知、非法参数拒绝）；全量 446 测试通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.19.0 等长绕线质量：自耦合与间距（R-024，`scripts/bdrc/meander.py`）

- **`meander` 配置**（可写在 `routing.high_speed.nets[].meander` 或 `routing.diff_pairs[].meander`，差分对成员各自检查）：`min_self_gap_mm`（必填）——同网相邻平行段最小边缘间距；`coupling_range_mm` + `max_coupled_length_mm`（须成对给出）——边缘间距 ≤ coupling_range 的同网平行段重叠长度合计上限；`min_other_gap_mm`——与本层其它网络走线的最小边缘间距（差分对成员自动排除其配对网，因为那是设计耦合）。
- **测量方式**：同层走线中心线线段两两比较——平行判据 |sin θ| ≤ sin 5°，投影重叠长度 > 0.01mm，中心线距 − 两半宽之和 = 边缘间距，铜接触/共线的相邻段（边缘间距 ≤ 0.005mm）不计入自耦合。最严重一对与累计耦合长度进入 claim 与证据；其它网络间距取全层最小边缘间距并点名最近网络与两段坐标。
- **通道**：几何完备且该网无未知问题时 `deterministic`（其它网络间距还需工程无未解析图元），否则 `inferred` 并写明限因；无走线 → 未知项。固定残留未知项说明只测走线线段（不含拐角/圆弧、过孔/焊盘、覆铜、三维耦合）。
- **公开 fixture 实测（`examples/routing.example.json` 给 SCLK 加 `meander{min_self_gap_mm:0.3, min_other_gap_mm:0.25}`）**：R-024 一条 P1 deterministic——SCLK 与最近网络 `CS#` 走线边缘间距 0.220mm < 0.25mm（本网段 y=-10.47 长 10mm 直线与 CS# 端线段）；SCLK 自身无同网平行段，无自耦合告警。
- **配套**：`schema.py` 校验 `meander`（必填 min_self_gap_mm、耦合范围/长度成对、正数、未知键拒绝）；`report.py` 新增 action `review_meander_spacing` / reason_code `meander_quality` / 缺输入说明；`intent` 草案 routing 说明补 meander 字段；公开案例预期升为 24 条规则。
- **评测**：新增 `tests/test_v019_meander.py` 19 项（schema 合法/非法、自耦合间距违规/通过/非平行不计/跨层不计、耦合长度违规/通过/范围排除/近距计入、其它网间距违规/通过/差分伙伴排除/未解析图元降级、几何不完备降级、无走线未知、CLI 夹具实跑与非法参数拒绝）；全量 421 测试通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.18.0 高速网桩线/分支拓扑与等长组匹配（R-022 / R-023）

- **R-022 桩线/分支拓扑（FC-G07，`scripts/bdrc/topology.py`）**：对声明了 `max_stub_mm` 或 `topology` 的高速网/差分对成员网，按走线中心线端点（0.02mm 容差）、过孔、焊盘中心自动切分建图；要求单一连通树（环路/多连通部分/终端不足记未知）。`topology:"point_to_point"` 时须恰有 2 个焊盘终端且无分支；`max_stub_mm` 时任一偏离主路径（两最远焊盘终端间的直径）的分支长度或悬空桩线长度不得超限；悬空走线端（不接焊盘/过孔的末端）会被点名。
- **R-023 等长组内匹配（FC-G08）**：`routing.length_groups[]`（`name`、`nets ≥ 2` 且不重复、`max_delta_mm` 必填正数）比较组内各网走线总长（铜中心线，不含过孔垂直段），最长−最短超过 `max_delta_mm` → P1 deterministic（几何不完备降 inferred）；成员网无走线 → 未知项并放弃该组。
- **schema**：`routing.high_speed.nets[]` 与 `diff_pairs[]` 增加 `max_stub_mm`（非负）与 `topology`（当前仅 `point_to_point`）；`length_groups` 校验 ≥2 个不重复网络、`max_delta_mm` 正数、未知键拒绝。
- **公开 fixture 实测（`examples/routing.example.json` 增加 `SCLK` 的 `point_to_point`/`max_stub_mm` 与等长组 `SPI=[SCLK,MOSI,MISO,CS#] max_delta_mm=0.2`）**：R-022 通过（SCLK 2 终端无分支，0 发现）；R-023 一条 P1 deterministic——SPI 组最长 CS# 14.025mm、最短 MISO 13.173mm、差 0.852mm > 0.2mm；对 `XTALI` 声明 `point_to_point` 会正确点名 3 个焊盘终端（C20.1/U1.XTALI/Y1.OSC1，晶振负载电容腿）。
- **配套**：`intent` 草案 `_candidates.routing` 增加 `length_group_candidates`（按接口高速信号分连接器侧与经串阻侧两组）；`report.py` 新增 R-022/R-023 的 action/reason_code/缺输入说明；公开案例预期升为 23 条规则（R-022/R-023 `not_configured`）。
- **评测**：新增 `tests/test_v018_topology.py` 23 项（schema 合法/非法；R-022 点到点通过、悬空桩线、T 分支到第三焊盘、路径中焊盘、跨层过孔、环路、多连通、单终端、无走线、几何不完备降级、差分对成员；R-023 超差、容差内/边界、缺网、多组混合、降级；CLI 夹具、XTALI 三终端、非法参数、intent 等长组候选）；全量 402 测试通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开复现 OK。

## v0.17.0 高速与差分走线检查（B 类起点：R-019 ~ R-021）

- **新增 `params.routing` 段与 3 条布线规则（`scripts/bdrc/routing.py`）**：
  - **R-019 差分对走线**（FC-G04）：两条网必须都有走线且同层同一层（否则报「所在铜层不一致」/「跨层走线」）；`|len_p−len_n| ≤ max_skew_mm`（等长）；每网过孔数 ≤ `max_vias`；走线层 ∈ `layers`；线宽 ∈ `[min_width_mm, max_width_mm]`；声明 `coupled{max_gap_mm,min_ratio}` 时按同层边缘间距 ≤ `max_gap_mm` 统计成对耦合长度占比，低于 `min_ratio` 报 P1 inferred。
  - **R-020 高速单端网**（FC-G05）：`high_speed.nets` 每网的走线总长（铜中心线，不含过孔垂直段）≤ `max_length_mm`、过孔数 ≤ `max_vias`、走线层 ∈ `layers`、线宽区间。
  - **R-021 参考平面连续性**（FC-G06）：高速网与差分对成员网的走线中心线正下方，相邻层参考网络（`reference_nets`，默认全局也可按网/按对覆盖）铜（覆铜填充/描边/走线/过孔/焊盘）的连续无覆盖缺口长度 ≤ `max_plane_gap_mm`（0.05mm 采样），超过即 P1 inferred。
- **通道与诚实边界**：长度/过孔/层/线宽在 `geometry_complete=true` 且该网无未知问题（未解析图元/未标定层/非常规过孔等）时 `deterministic`，否则 `inferred` 并写明限因；耦合比例与参考平面覆盖为采样几何模型，始终 `inferred`（claim 以“待验证”开头）。**不计算欧姆级阻抗**（`.eprj3` 无叠层/介质参数），每条规则带固定 residual 未知项说明长度口径与模型边界。
- **公开 fixture 实测（`examples/routing.example.json`）**：`R-020` 一条 P1 deterministic——`SCLK` 总长 13.684mm > 声明 12mm；`R-021` 一条 P1 inferred——`SCLK` 下方层 2 GND 覆铜最长 0.70mm 缺口（被层 2 走线开槽）> 0.5mm；`XTALI/XTALO` 通过；`R-019` 未声明差分对 → `not_configured`。声明 `SCLK/MOSI` 为差分对时给出 deterministic 长度差（0.319mm > 0.1mm）与 inferred 耦合比例不足（75%/78% < 80%）。
- **配套**：`examples/routing.example.json`；`intent` 草案新增 `_candidates.routing`（高速候选=接口信号含串阻后侧 + 时钟网；差分对来自功能假设），阈值不自动填；`schema.py` 严格校验 `routing`（网络同名/层范围/线宽逆序/耦合缺字段/未知键均 `ok:false` 退出码 2）；`report.py` 新增 action/reason_code/缺输入说明；公开案例 `expected.json` 更新为 21 条规则（R-019~21 为 `not_configured`）。
- **评测**：新增 `tests/test_v017_routing.py` 37 项（schema 合法/非法、R-020 长度/过孔/层/线宽/缺网/几何不完整降级、R-019 等长/层/跨层/过孔/线宽/耦合好坏/缺网/降级、R-021 全覆盖/开槽/容差内/无参考铜/走线+焊盘覆盖/按网覆盖/差分成员/缺声明/缺走线、CLI 夹具实跑、非法 params 拒绝、intent 候选）；全量 379 测试通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13、公开案例复现 OK。

## v0.16.0 意图自动生成（Describe → Confirm → Intent → Review）

- **`intent` 子命令（`scripts/bdrc/intent.py`）**：输入已确认的 `board_function.confirmed.json`。可从工程直接推出的拓扑声明自动写入 `pullups`（net/rail/`_from`，不带 ohm 范围）；其余以问题 `I-xx` 呈现，只问真正属于设计意图的数值：外部轨电压范围（每轨）、数字/控制信号高电平（一次覆盖 13 个信号网）、RC 复位参数（`vstep_v/vth_v/min_release_ms/max_release_ms`，target/resistor/capacitor 取自工程）、多电源域 IC 的信号参考供电域（回答轨名 → `roles.<位号>.supply_by_pad`）。答案写 `intent.json`（`schema_version:2`，`_generated` 含 `project_digest`/`board_function_confirmation_digest`/`answers_digest`/`answered`/`skipped`/`sections`）。
- **不猜数**：不带 `--answers` 时只写 `intent.draft.json`（`_status="unconfirmed_template"`，`validate_params` 直接拒绝，不能用于 `review`）+ `intent.answers.template.json` + `intent.md`；每条答案要么 `{"value": …}` 要么 `{"skip": true}`，需全部作答；合并结果必须通过 `validate_params`（区间逆序、字段非法、未知字段即 `ok:false`，退出码 2）；`role_supply_domain` 选的轨必须在已声明 rails 中。`_candidates` 列出不自动声明的候选（去耦目标、散热焊盘、互锁 pg/en 与需确认电平、电源预算、保护器件、RC 复位）。
- **双向摘要交叉校验**：`review` 同时收到 `--params`（含 `_generated`）与 `--board-function` 时核对 `board_function_confirmation_digest` 与 `project_digest`，不一致即 `ok:false`（退出码 2）；手写 params 不受影响。
- **效果（公开 fixture）**：7 个意图问题（AVDD/DVDD/IOVDD 轨电压、信号高电平、RC 复位、U1/U3 参考供电域）；全部回答后 `review` 从 `rules_configured=4` 升到 `8`（新增 R-004 上拉支路、R-005 耐压、R-006 相对供电偏移、R-011 RC 复位），全部 skip 时只写入派生 `pullups`（`rules_configured=5`）。未给手册事实时 R-005/R-006 列出缺少的 `pin.abs_max_voltage`/`pin.max_offset_from_supply` 条目而不是判通过。
- **评测**：新增 `tests/test_v016_intent.py` 21 项（问题清单与确定性、派生上拉、信号网含串阻侧、RC 候选、候选不自动声明、草案被 schema 拒绝、模板/缺答/未知编号/双向摘要拒绝、非法区间与 RC 字段拒绝、域答案需已声明轨、全答与全 skip、`review` 交叉校验与只读守卫、CLI 全链路）；全量 342 测试通过；三项基准未回归。

## v0.15.0 功能理解与确认闭环（Describe → Confirm → Review）

- **先读懂板子（`describe`）**：只读工程即可运行，不需要 `intent.json`。`scripts/bdrc/describe.py` 推断：核心器件与功率器件（引脚名 `RESET/MR/SENSE/CT` → 电压监控；`SW+FB` → 开关稳压；`VIN+VOUT` → 功率通路）；电源轨（来源=连接器引入/稳压输出/磁珠+电阻滤波链，内部与基准轨单列，去耦电容与负载清单，网名中的电压线索）；连接器接口与信号路径（经串行电阻 ≤2 跳追到 IC 引脚，按命名推断 SPI/I2C/UART/USB/SWD/GPIO/复位/电极）；时钟（晶振、振荡脚、负载电容、频率）；使能/复位控制网络；上拉/下拉/串阻；保护器件候选；差分对候选；未知项。
- **断言分通道**：每块断言带 `B-xx` 编号、`E-xxx` 证据与通道——`deterministic`（直接读出：去耦清单、上拉/串阻、信号路径连接）或 `inferred`（功能推断：接口用途、电源树、控制关系）。**只有 `inferred` 块生成确认问题 `C-xx`**。
- **用户确认（`confirm`）**：逐条答复 `yes / no / corrected`；`revised` 时输出 `M-xx` 不一致项（我读作什么、你的答复/更正、相关证据、建议核对与修改步骤）；`confirmation.digest` 覆盖 headline+blocks+questions+answers，确认后改动断言会被拒绝；`project.digest`（工程文件哈希摘要）变化则确认失效。
- **门控（`review --board-function`）**：只接受已确认且与当前工程一致的文件，否则 `ok:false`（退出码 2）；报告 `schema_version` 仍为 `1.1`，新增 `board_function` 段与「## 功能假设（已达成一致）」章节（置于覆盖表之前）；`status=revised` 使 verdict 为 `review_required`。不带 `--board-function` 时与原行为完全一致。
- **评测**：新增 `tests/test_v015_describe.py` 21 个用例（公开 fixture 上的分类/轨道/接口路径/时钟/问题覆盖/确定性、确认与篡改/工程变化拒绝、合成事实边界、报告 verdict 翻转、CLI describe→confirm→review 全链路与只读守卫）；全量 321 测试通过；benchmark_v2 30/30、公开重放 16/16、工程基准 13/13 未回归。

## v0.14.0 Soundness & Reproducibility（GPT-6.3-Astra 第三轮评审）

- **封堵错误 P0（事实强度分级）**：`datasheet.py` 支持 schema_version 3，强制显式 `kind`；未声明按 `unspecified`，只有 `guaranteed` 且 condition 可离线核验的事实支撑 P0；`typical`→P2 inferred，`recommended/assumed/unspecified` 或带未核验环境条件→P1 inferred。`ADS1220` 钳位 0.3V 改标 `assumed`（R-007 只给 P1 inferred“模型假设”）；TPS7A20 300mA 改标 `recommended`（R-014 预算上界超额只给 P1 inferred 保证缺口）；Bourns MF-USMF005-2 改标 PPTC（`ptc.max_fault_current`/`ptc.rated_voltage`），R-013 不再把它当一次性保险丝给 P0，直接弃判。
- **数值与区间纠正**：R-014 同时累计最小/最大合计，最小合计超额定才 P0、仅上界超为 P1 inferred、推荐值不可给 P0，并要求负载确实经直流通路（含 ≤1Ω 电阻/电感/磁珠单跳域）接该轨；R-013 额定电压/分断能力区间按 `[min,max]` 判交叉；R-006 校验 `supply_by_pad` 指向轨实际连接；R-007 非保证钳位模型不称保证下限；R-010 桥接电阻也核对有效极性；R-011 未声明容差列未知项；R-012 回流端未接地即停止依赖端压的判定；R-008 措辞改为“方向可达≠实际导通”。
- **只读与输入完整性**：新增 `scripts/bdrc/io_guard.py`，CLI、模板生成与 benchmark/calibration 工具统一拒绝工程内输出、符号链接与回指工程；schema 校验嵌套未知字段、`min_ms/max_ms` 成对递增、拒绝 `_status=unconfirmed_template`；多页原理图缺页/Value 冲突进入 `about=project` 未知项，R-004/R-011 对冲突器件弃判；`_find_pin` 重名引脚弃判；MPN 存在时只用 MPN 查手册；DRC 期望 PCB/页数取自 `.eprj3` 索引并校验完整违规列表长度；Netlist 门控保留仅依赖参数的 R-009、INFO 仅改 channel。
- **几何/铜图**：缺失坐标/尺寸的 LINE/VIA/COMPONENT 不再补 0 造几何，记 `unparsed_primitives`/`incomplete_pads` 并阻断 R-018 `exact_simple`；POUR 层纳入 `layers_seen`；R-016 按旋转后真实轮廓计数过孔；R-017 旋转矩形焊盘用 SAT 精确判定，非矩形焊盘仅包围盒重叠降 P2 inferred。
- **Agent 闭环**：报告升级 `schema_version="1.1"`，新增 `next_questions[]`（未配置输入 + 未知项的结构化问题）、finding `target_key/reason_code`、unknown `target/field/reason_code`；`fingerprint` 只取规则与结构身份（位号/焊盘/网络/事实 ID/归一化参数定位，不含路径与数组下标）；规则状态：仅动态未知为 `abstained`，固定/残留未知为 `evaluated_with_unknowns`。
- **评测**：新增公开 `benchmark/replay_manifest_v1.json` + `tools/benchmark_replay.py`（16 个公开最小事实重放，使用公开官方手册事实 JSON，16/16）；`benchmark_v2.py` 严格化（反例必须无动态未知、违规不得有额外同类 finding，30 个合成样本）；`benchmark_project.py` 修复本地工程缺失时 `Path("")` 被当存在的 bug，汇总 `registered/executed/passed/failed/skipped`，案例错误带 `kind/reasons`；`calibration.py` 用完整违规列表多重集差分并给 CAL-D 固定真值（GND 33 焊盘/1 连通组/0 未知/54 fill），28 项标定；真实手册基准 18 例按新语义修订（5 违规/5 反例/8 弃判），详见 `docs/real-datasheet-benchmark.md`。

## 已实现规则（v0.26.0）

| 规则 | 失效类 | 检查内容 | 通道 | 严重度 |
| :--- | :--- | :--- | :--- | :--- |
| R-001 | FC-P05 | 供电命名网络（`*VDD`/`VDD*`/`*VCC`/`VCC*`/`VIN`/`VBAT`/`VBUS`/`V+` 引脚）上未见任一跨接至地的电容；不核对容值/数量是否符合手册 | deterministic | P2 |
| R-002 | FC-P03 | 控制/延时类命名候选引脚（EN/RESET/CT/BOOT 等）所在网络为空或仅含自身引脚；按引脚名匹配，不判定引脚方向 | inferred | P2 |
| R-003 | FC-I07 | 信号网络成员仅含连接器位号与 IC 位号、无其他位号；按连接器聚合，不判定器件类型或保护效果 | deterministic | INFO |
| R-004 | FC-I04 | 声明的上拉网络缺少通向声明电源轨的电阻支路，或并联等效阻值超出声明范围 | deterministic | P1 / P2 |

### v0.12.0 证据闭环与独立标定版（Evidence & Calibration，GPT-6.3-Astra 第二轮评审）

- **事实适用性与边界修复**：schema 拒绝未知角色、`thermal_via_min` 必须为整数、keepout `layers` 仅允许已标定的 1/2、`timing` 支持 `{valid_ms:[min,max]}` 对象、参数段为 `null` 直接拒绝；删除重复 `_ds_number`；R-005 对已有显式手册事实的无源器件仍检查；R-006 支持 `roles.supply_by_pad` 按信号焊盘绑定参考轨并校验声明轨实际连接/引脚矛盾；R-007 注入限值取正向界（`{min:-20,max:2}` 用 2mA）并拒绝空网络 victim；R-009 多别名键值冲突弃判；R-010 忽略 DNP 上拉；R-011 校验 `vstep_v` 与轨声明一致并支持 `2F`；R-012 脉冲 `µs/us` 归一、优先保证值事实、回流端必须接地、手册最大 Vc 超限定义为 **P1 选型保证缺口**（不宣称实际必然过压）；R-013 旁路仅计 ≤1Ω 电阻/电感/磁珠（D/Q 方向未建模记未知，`CN` 不再被当作电容跳过）；R-014 需 `source_pin` 或输出类引脚名，文案改为“假设同时工作的预算上界”。
- **几何与铜图**：修复 NPTH 检测字段、`layers_seen` 出现 3+ 层时整网弃判、R-015/016 重复焊盘号弃判；R-017 走线/描边改用精确的线段-矩形最短距离（消除圆角方形扩张假冲突）、通孔焊盘按 `layers` 判断、不可解析覆铜只跳过该条而继续检查其他覆铜/对象；R-012/013 铜层断连统一降级为 **P1 inferred**。
- **报告与 Agent 契约**：`schema_version="1.0"`；finding 增加稳定结构指纹 `fingerprint`（rule + 去路径后的证据定位）与只读建议 `suggestion{action,requires_confirmation=true,note}`；未配置规则**不再执行也不产生未知项**；`rule_runs.status` 区分 `evaluated_with_unknowns` 残留弃判与 `abstained`；固定规则级未知项纳入状态统计。
- **DRC 联合门控**：`cli_drc.py` 统计所有 `Netlist Error`；`review --drc` 先跑 DRC 再跑规则，发现 Netlist Error 时把所有 deterministic finding 降级为 `P2 inferred` 并追加 `about=project` 未知项，要求重新同步原理图与 PCB 网表。
- **模板与工程基准**：新增 `scripts/template_facts.py`（从工程 facts 生成**未确认**的 params/手册模板，数值与来源全部留空）；新增 `tools/benchmark_project.py` 与 `benchmark/project_manifest_v1.json`，通过完整 CLI 在公开 fixture 上执行 13 个预登记工程案例（5 违规 / 4 反例 / 4 缺事实），校验原工程 SHA256 不变并有独立手算表。
- **独立标定（v0.12.1）**：`tools/calibration.py` 已在公开 fixture 副本上执行 CAL-A/CAL-B **15/15**（当时口径；现由 v0.14 扩充为 CAL-A/B/C/D 28/28，见 `docs/calibration-result.md`）。据此 R-018 分级：无过孔/无覆铜/轴对齐焊盘+走线的简单路径给 **P1 deterministic**，含过孔/覆铜/非轴对齐焊盘仍为 inferred；`cli_drc.summarize_drc` 修复真实违规 `passed=false` 被误判为取证不完整的问题（`complete=true, all_green=false`）。结果见 `docs/calibration-result.md`。

### v0.11.0 判定可信度加固（Trust & Soundness）

- **全量参数 schema（`scripts/bdrc/schema.py`）**：`pullups/rails/signals/states/roles/injection_checks/interlocks/rc_models/protection/fuses/timing/sequence_requirements/power_budget/geometry` 全部在启动时校验：未知顶层字段、类型错误、逆序或非有限区间、非法枚举、缺失必填字段均返回 `ok:false`、退出码 2，不再静默失效或抛 traceback。
- **统一区间语义（`scripts/bdrc/interval.py`）**：仅当区间下限确定越界才给 deterministic；区间跨界降级为 inferred（R-005/006/007/009/012/013/014）。R-006 多电源域必须用 `roles.supply_pin/supply_net` 绑定参考供电；R-007 校验 victim 实际网络；R-008 搜索全部可达断电轨；R-009 支持 `事件名` 与 `事件名.valid_ms` 两种 timing 键；R-011 修正阈值定义域并拒绝裸数字电容值（如 `104` 不再当作 104F）；R-012 Vc 只认同脉冲同电流条件点，更高电流点记未知项；R-013 仅把 0Ω/电感/二极管/MOS 等直流通路计为旁路（电容不计），未知阻值/有源器件记未知项；R-014 必须 `complete=true`、源器件连接该轨、负载位号存在且非负。
- **手册事实 v2（`datasheet.py`）**：`id` 唯一、`sha256` 64 位十六进制、`pin` 精确匹配、value/unit/condition/kind 任一不同按冲突处理；`kind="typical"` 的典型值不得支撑 P0，自动降级为 P2 inferred 并在 claim 标注。
- **铜图/几何修正**：修复 `segment_rect_distance` 漏算矩形边到线段内部距离（原先会制造假开路）；POURED 填充按外环/孔洞层级拆成独立铜岛，描边按折线拆分，避免不相连的环被误合并；焊盘按旋转后的轴向包围盒修正宽高，NPTH 不跨层，重复焊盘号/缺失尺寸记未知项；ARC 按弦高误差 ≤0.01mm 自适应采样；R-018 缺几何改为未知项，近似几何开路降级为 P1 inferred。
- **报告契约**：`rule_runs` 增加 `configured/status`（`not_configured/evaluated/evaluated_with_unknowns/abstained`），`summary.coverage` 增加 `rules_configured/rules_evaluated/rules_abstained/rules_not_configured`，新增 `missing_inputs[]`；`meta.input` 记录 params/datasheet 的路径与 sha256；未知项去重键包含 `about`；删除“器件手册类参数未纳入本次判定”的固定错误尾注，改为按实际输入生成说明。
- **合成基准 benchmark_v2（`tools/benchmark_v2.py`）**：10 类能力 × 3（违规/反例/缺事实）共 30 个预声明样本，覆盖耐压、相对供电、反灌注入、反灌路径、时序、TVS、保险丝、电源预算、去耦几何、铜连通；输出可由 `--out` 落盘，明确声明为合成事实矩阵而非真实板/独立盲测。

### 工程约束与铜连通规则（v0.11；约束规则需 `--params` 设计意图文件与/或 `--datasheet` 手册事实文件，R-018 仅需工程几何）

| 规则 | 失效类 | 检查内容 | 输入 | 严重度/通道 |
| :--- | :--- | :--- | :--- | :--- |
| R-005 | FC-I01 | 网络电压区间超过引脚手册绝对最大额定 | params `signals/rails` + datasheet `pin.abs_max_voltage` | P0 确定越界 / P2 区间跨界 inferred |
| R-006 | FC-I01 | 信号相对本地供电偏移区间超过手册允许值（多电源域须绑定参考轨；确定越界 P0 / 区间跨界 P2 inferred） | params `signals/rails/roles` + datasheet `pin.max_offset_from_supply` | P0 / P2 inferred |
| R-007 | FC-P02 | 断电钳位注入电流（`Iinj = max(0,(Vdriver−Voff−Vf)/Rtotal)`）超过引脚允许值；仅 `guaranteed` 钳位事实可给 P0，`assumed/typical` 只给 P1 inferred“模型假设” | params `injection_checks` + datasheet `pin.clamp_model` / `pin.injection_current_max` / `pin.power_off_tolerant` | P0（保证钳位）/ P1 inferred（模型假设或区间跨界） |
| R-008 | FC-P02 | 声明状态下，已上电轨到断电轨存在经声明二极管/体二极管模型的导电路径 | params `states` + `roles`（diode/mos 方向） | P1 inferred |
| R-009 | FC-P07 | 声明上电顺序区间不满足最小间隔 | params `timing` + `sequence_requirements` | P1 确定违反 / P2 边界推断 |
| R-010 | FC-P07 | 声明的 PG→EN 硬件互锁缺失：EN 被固定电平/上下拉固定、直连电平相反或网表未见连接 | params `interlocks`（可选 `rails` / `*_active_level`） | P1 deterministic / inferred |
| R-011 | FC-P07 | RC 复位释放时间估算（`t=-RC·ln(1−Vth/Vstep)`，含容差）超出声明范围 | params `rc_models` + 工程 R/C Value | P1 确定超界 / P2 区间跨界，均 inferred |
| R-012 | FC-P04 | TVS 参数匹配：VRWM 低于正常电压（区间跨界 P2 inferred），或同脉冲同电流条件点 Vc 超限（声明允许值 P1 选型保证缺口 / victim abs max 近似 P1 inferred；更高电流点记未知项；回流端须接地） | params `protection` + datasheet `tvs.vrwm` / `tvs.clamping_voltage` / `pin.abs_max_voltage` | P1 / P2 |
| R-013 | FC-P04 | 一次性保险丝未串联、直流通路旁路（≤1Ω 电阻/电感/磁珠；电容与 D/Q 方向未建模不计）、额定电压/分断能力区间交叉、预熔/切断时间超限；PPTC 事实（`ptc.*`）不适用直接弃判 | params `fuses` + datasheet `fuse.rated_voltage` / `fuse.breaking_capacity` / `fuse.trip_time` | P0 / P1 / P2（区间跨界/时间 inferred） |
| R-014 | FC-P01 | 同时工作负载预算：最小合计>额定才 P0，仅预算上界超额定为 P1 inferred 保证缺口；推荐值/假设值不可支撑 P0；要求 `complete=true`、输出脚、负载经直流通路接该轨 | params `power_budget` + datasheet `regulator.output_current_max` | P0（最小合计确定超）/ P1 inferred（上界/推荐值）/ P2 |
| R-015 | FC-G01 | 去耦电容焊盘中心到目标引脚焊盘中心距超过声明阈值 | params `geometry.decap_max_mm` + `roles` + 离线 geometry facts | P1 deterministic（中心距近似） |
| R-016 | FC-G02 | 散热焊盘区域（轴向包围盒）内同网络、满足孔径的过孔数少于声明要求 | params `roles` thermal_pad + `geometry.thermal_via_min` + 离线 geometry facts | P1 deterministic（层跨度记为未知项） |
| R-017 | FC-G03 | 禁布区（源器件包围盒或 `bbox_mm`，可外扩）内被禁止的走线/过孔/覆铜/器件：走线与旋转矩形焊盘精确 SAT/距离，非矩形焊盘仅包围盒重叠降 P2 inferred | params `geometry.keepouts` + 离线几何 | P1 deterministic / P2 inferred |
| R-018 | FC-I08 | 同一网络焊盘分成多个连通组：仅无过孔/覆铜/近似焊盘且无未解析图元/未知项时给 P1 deterministic（CAL-B）；含过孔/覆铜/非轴对齐焊盘/缺几何/未解析图元为 inferred 或未知项 | 工程几何（焊盘/走线/过孔/POURED 填充） | P1 deterministic/inferred |
| R-019 | FC-G04 | 差分对：同层同一层、`|len_p−len_n| ≤ max_skew_mm`、过孔 ≤ `max_vias`、层 ∈ `layers`、线宽区间、成对耦合比例 ≥ `min_ratio`（边缘间距 ≤ `max_gap_mm`，0.1mm 采样 inferred） | params `routing.diff_pairs` + 离线几何 | P1 deterministic/inferred |
| R-020 | FC-G05 | 高速网：走线总长（中心线）≤ `max_length_mm`、过孔 ≤ `max_vias`、层 ∈ `layers`、线宽区间；几何不完整降 inferred | params `routing.high_speed.nets` + 离线几何 | P1 deterministic/inferred |
| R-021 | FC-G06 | 高速/差分走线下方相邻层参考网络铜连续无覆盖长度 ≤ `max_plane_gap_mm`（0.05mm 采样） | params `routing.reference_nets/max_plane_gap_mm` + 离线几何 | P1 inferred |
| R-022 | FC-G07 | 高速/差分网桩线/分支拓扑：主路径外分支或悬空桩线 ≤ `max_stub_mm`；`point_to_point` 须恰 2 个焊盘终端且无分支 | params `routing.*.max_stub_mm/topology` + 离线几何 | P1 deterministic/inferred |
| R-023 | FC-G08 | 等长组内走线长度差（最长−最短）≤ `max_delta_mm`（成员≥2，中心线长度） | params `routing.length_groups` + 离线几何 | P1 deterministic/inferred |
| R-024 | FC-G09 | 等长绕线 `meander`：同网平行段最小边缘间距 ≥ `min_self_gap_mm`；边缘间距 ≤ `coupling_range_mm` 的平行段重叠合计 ≤ `max_coupled_length_mm`；与本层其它网络（差分对成员排除配对网）最小边缘间距 ≥ `min_other_gap_mm` | params `routing.*.meander` + 离线几何 | P1 deterministic/inferred |
| R-025 | FC-G10 | 拐角 `corner.max_turn_deg`：同层走线交汇点最陡转折角（容差 0.05°，T 节点切分）不超限；幅度 `amplitude{min_mm,max_mm,max_delta_mm}`：同网发夹支腿中心线距在范围内且极差受控 | params `routing.*.corner / amplitude` + 离线几何 | P1 deterministic/inferred |

`--datasheet` 读入逐条可溯源的 `datasheet_facts.json`（`id/mpn/pin/property/value/unit/condition/kind/source{file,sha256,revision,page,quote}`；schema_version 1/2/3，示例与真实基准使用 3）；`kind∈{guaranteed,recommended,typical,assumed,unspecified}`，缺失按 `unspecified`；仅 `guaranteed` 且无不可核验 condition 的事实支撑 P0（`typical`→P2 inferred，`recommended/assumed/unspecified`/环境条件→P1 inferred）。未提供对应 params 段时规则标记 `not_configured`，`missing_inputs`/`next_questions` 会告诉 Agent 还缺什么。

明确边界：R-008 只按声明的二极管/体二极管方向建模，未建模栅极/内部开关；R-011 为理想阶跃一阶 RC 估算，不是实测波形；R-012/R-013 在提供铜几何时用铜连通图检查入口/保护器件/被保护端是否连通，并用代表性点最短路近似判断先后顺序（含覆铜或距离接近时仍记未知项）；R-015/R-016/R-017/R-018 使用焊盘旋转后轴向包围盒/中心距/走线中心线与 POURED 填充多边形（拆分为独立铜岛 + 孔洞奇偶）近似，未做焊盘真实轮廓布尔或任意曲线覆铜；几何能力限定为已标定的双层正片板（层 1/2），多层、负片内电层、盲埋孔层跨度、重复焊盘号、非金属化孔带网络、不可解析覆铜等按影响范围记未知项而不是硬下结论。对已声明电压/时序/预算/手册参数的判定不等于仿真或实测。R-019~R-021 只判声明阈值与几何量：长度为铜中心线长度（不含过孔垂直段），不计算欧姆级阻抗/介质延迟/眼图（`.eprj3` 不含叠层/介质参数）；参考平面仅按相邻层参考网络铜覆盖判定；耦合与平面覆盖为采样模型。R-022 拓扑由走线中心线/端点（0.02mm 容差）、过孔与焊盘中心构建，未建模焊盘内走线与器件内部连接；R-023 等长按中心线总长比较，未折算介质延迟与过孔垂直段；R-024 绕线质量只按同层走线线段几何判定（平行 ≤5°、边缘间距、投影重叠），未建模拐角/圆弧、过孔/焊盘、覆铜与三维耦合；R-025 拐角按线段方向夹角（T 节点切分、容差 0.05°）、幅度按 U 形相连支腿中心线距，未识别圆弧半径。

## 安装与要求

- Python 3.10+，无第三方依赖。
- 作为 Agent Skill 使用时，将仓库目录放入宿主的 skills 目录，或让 Agent 读取 `SKILL.md`。

```bash
git clone https://github.com/mqorty/beyond-drc.git
cd beyond-drc
```

## 使用

```bash
# ① 读板：输出功能假设与确认问题（只用工程文件）
python scripts/beyond_drc.py describe tests/fixtures/AD5941-EIS --out out/describe

# ② 确认：复制 answers.template.json 为 answers.json，填 yes/no/corrected，删 _status 后提交
python scripts/beyond_drc.py confirm out/describe/board_function.json --answers answers.json

# ③ 从已确认的功能假设生成意图草案与问题（I-xx）
python scripts/beyond_drc.py intent tests/fixtures/AD5941-EIS \
  --board-function out/describe/board_function.confirmed.json --out out/intent

# ③' 回答 intent.answers.template.json（填 value 或 {"skip": true}）后合并成合法 intent.json
python scripts/beyond_drc.py intent tests/fixtures/AD5941-EIS \
  --board-function out/describe/board_function.confirmed.json \
  --answers answers.json --out out/intent

# ④ 用已确认的功能假设 + 生成的 intent 复核（不一致为 revised 时 verdict 强制 review_required）
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS \
  --board-function out/describe/board_function.confirmed.json \
  --params out/intent/intent.json --out out/review

# 抽取确定性事实（project.json / components.json / nets.json / geometry.json）
python scripts/beyond_drc.py facts tests/fixtures/AD5941-EIS --out out/facts

# 运行规则并生成报告（report.json / report.md）
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --out out/review

# 带设计意图参数：声明需要上拉的网络与目标电源轨
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --params examples/intent.example.json --out out/review-params

# 附带 DRC：在临时副本上调用 lceda-pro 无头会话，执行 PCB 与原理图 DRC/ERC
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --drc --out out/review-drc

# 带手册事实：提供 datasheet_facts.json（逐条来源）
python scripts/beyond_drc.py review <工程> --params intent.json --datasheet datasheet_facts.json --out out/review
```

`review` 的标准输出为一行 JSON 摘要：

```json
{"ok": true, "out": "out/review", "files": ["report.json", "report.md"], "verdict": "review_required", "findings": 3, "unknowns": 5}
```

输入错误、参数文件非法或 `--out` 位于工程目录内时返回 `{"ok": false, "error": "..."}`，退出码 2。

### 参数文件 `--params`

当前字段：

```json
{
  "pullups": [
    {"net": "CS#", "rail": "IOVDD", "min_ohm": 1000, "max_ohm": 10000}
  ]
}
```

| 字段 | 必填 | 含义 |
| :--- | :--- | :--- |
| `net` | 是 | 声明需要上拉的信号网络名 |
| `rail` | 是 | 上拉目标电源网络名 |
| `min_ohm` / `max_ohm` | 否 | 允许的等效上拉阻值范围（Ω），用于范围判定 |

格式/类型/范围非法（`pullups` 非数组、缺少 `net`/`rail`、非数值、非有限、负值、`min_ohm > max_ohm`）返回 `ok:false`（退出码 2）。`net` 或 `rail` 不在网表、电阻 `Value` 无法解析、阻值为 0Ω（无论是否声明范围）记入未知项；未提供 `pullups` 时 R-004 输出一条“无输入”未知项。R-004 的 finding 证据包含电阻 `Value` 与 `value_source`（`pcb_instance`/`device_default`/`schematic_instance`）以及 `--params` 声明摘要（含参数文件 sha256 前缀）。

### DRC 接口（`--drc`）

- 依赖本机 `lceda-pro`（仓库实测版本 4.1.128，`lceda-pro.exe` 在 PATH 或默认安装目录；其他版本未验证）。
- 流程：把工程复制到临时目录 → `lceda-pro open --headless true` → 对每个 PCB 调 `pcb_Drc.check` / `getDrcResult`，对每页原理图调 `sch_Drc.check` → `session close --destroy`；原工程不被打开或修改。
- 结果写入 `report.json` 的 `meta.external.drc` 与 `summary.drc`（`all_green`、`complete`、`pcb_passed`、`pcb_violations`、`sch_errors`、`sch_warnings`、`issues`、`lceda_pro_version`），`report.md` 增加「DRC 状态」段；提供 DRC 后不再输出「DRC 结果未提供」未知项。
- 判定口径：只有预期 PCB 文档数/原理图页数一致、每个文档都成功返回有效结果、PCB `passed=true` 且违规 0、原理图 error/fatalError 为 0 时 `all_green=true` 且 `complete=true`。缺页、打开失败、返回结构异常会让 `complete=false`、`all_green=false` 并新增一条未知项；原理图 `warn` 单独计数并在报告列出规则名，不阻断。`all_green=false` 时 verdict 记为 `review_required`。
- `lceda-pro` 不可用或调用失败时返回 `{"ok": false, "error": "..."}`，退出码 2，不修改工程。

### 在 AD5941-EIS 上的结果

`tests/fixtures/AD5941-EIS` 为 42 元件、36 网络的真实工程。默认 `review` 输出（v0.11）：

- 结论 `review_required`：P1 1 / P2 1 / INFO 2，发现 4 项，未知项 5 项；默认未提供参数时 `rules_configured=4/18`，其余 14 条为 `not_configured` 并列入 `missing_inputs`（不再显示“18/18 已评估”）。
- F-001（P1，R-018，inferred）：`DVDD` 网络在铜层分成 5 个连通组（`FB1.1` 孤立、`C6.2/J2.1`、`C7.2/U1.6`、`R3.2/U2.3`、`C1.2/U2.5/U2.6/U3.1`），提示该导出状态下网表同网焊盘未在铜层连成一体。
- F-002（P2，R-002，inferred）：`U2.CT`（TPS3808G33DBVR 的延时配置脚）所在焊盘未连接任何网络，需查手册确认悬空默认行为。
- F-003 / F-004（INFO，R-003）：`J1` 的 3 个引脚（CE/RE/WE）与 `J2` 的 3 个引脚（GPIO0/GPIO1/GPIO2）分别与 `U1` 引脚同网络直连，且这些网络内没有其他器件；`J2.7`（RESET#）因网络上有 R13、C19 不在其列。
- R-001 命中 0：AVDD、DVDD、IOVDD、AVDD_REG、DVDD_REG_1V8 等供电轨均有对地电容；容值是否满足手册要求记为未知项。
- R-004 无输入：未提供 `pullups` 参数，记一条未知项。

带 `examples/intent.example.json`（声明 CS#、RESET# 需上拉至 IOVDD，1000–10000Ω）时：`rules_configured=5/18`；R-004 两条支路（R12、R13 各 10kΩ）均在范围内，无新增发现，未知项 4 项，结论仍为 `review_required`。若再声明一个网表中没有上拉支路的网络（如 `MISO`→`IOVDD`），R-004 输出一条 P1 发现（公开案例合计 5 条发现：R-018 DVDD 开路、R-004 MISO 缺上拉、R-002 CT 孤立、R-003×2）。

报告全文由命令复现，`report.json` 内记录输入文件 sha256、版本与执行命令。

### 公开复现案例与示例

- `examples/public-case/`：公开 fixture + 上拉声明参数 + 预期输出 + 一键复现脚本 `reproduce.py` + 报告样例 `report.sample.md`。

```bash
python examples/public-case/reproduce.py
```

- `examples/agent-walkthrough.md`：Agent 交互实录（用户提问 → 工具调用 → 汇报 / 拒绝越界判断）。
- `examples/intent.example.json`：最小 `--params` 示例；`examples/constraints.example.json` 与 `examples/datasheet_facts.example.json` 展示 v0.14 全部字段格式（手册事实为 schema 3，显式标注 guaranteed/assumed/recommended/typical；数值均为虚构演示）。

`--drc` 实测（lceda-pro 4.1.128）：该 fixture 的 PCB 有 120 条违规（`Safe Spacing` 等）、原理图 0 error / 5 warn，`all_green=false`；因此它只作解析与规则 fixture，**不作 DRC 全绿基线**。DRC 全绿的板见 `docs/validation-boards.md`（f103c8t6、ADS1220 模块、OPA365 前端）。

## 输出结构

`report.json` 顶层字段：

| 字段 | 内容 |
| :--- | :--- |
| `meta` | skill 版本、生成时间、命令、输入路径与文件哈希 |
| `summary` | verdict、按严重度计数、`drc` 摘要（未传 `--drc` 时为 `null`）、覆盖率 |
| `schema_version` | 报告结构版本，当前 `"1.1"` |
| `rule_runs` | 每条规则的配置/状态（`configured/status`）、发现数与未知项数 |
| `missing_inputs` | 未配置规则所需参数/手册事实及获取方式（含 `target/field/reason_code`） |
| `next_questions` | `Q-xxx`：合并未配置输入与未知项的结构化问题（`rule/target/field/reason_code/question/how_to_get`） |
| `findings` | `F-xxx`：`fingerprint/target_key/reason_code`、规则、失效类、severity、channel、claim、evidence、unknowns、impact、verify、suggestion |
| `unknowns` | `U-xxx`：`about/target/field/reason_code/missing/how_to_get` |
| `evidence` | `E-xxx`：source、locator、excerpt |

`report.json` 的 `meta.external` 记录 `lceda_pro` 版本与 `drc` 明细（PCB 违规列表、原理图每页 error/warn 计数与规则名）。

`report.md` 按固定顺序渲染：结论、覆盖与未知项、发现、未知项、验证清单、证据索引、覆盖范围。

## 发布包

```bash
python tools/build_release.py   # 生成 dist/beyond-drc-<version>.zip（确定性压缩，输出 sha256）
```

发布包采用白名单：只含 `SKILL.md`、`README.md`、`LICENSE`、`scripts/`、`references/`、`examples/`（其中 `examples/public-case/AD5941-EIS` 为随案例打包的公开 fixture，保证解压后可运行 `reproduce.py`）；`tools/`、`tests/`、`docs/`、`out/` 不入包。重复构建字节一致。

## 测试

```bash
python -m unittest discover -s tests -v
```

582 个测试，覆盖记录流解析、fixture 事实抽取、25 条规则的正负例/未知项、严格 schema（含嵌套字段/成对 timing）、事实强度分级（guaranteed/recommended/assumed/typical/unspecified）、R-014 最小/最大预算语义、R-013 PPTC 弃判、只读守卫、报告 schema 1.1/指纹/reason_code/next_questions、DRC Netlist 门控、几何/铜图完整性、公开重放清单、工程基准与发布包确定性。DRC 实机会话（`--drc`）依赖本机 `lceda-pro`，不在默认单元测试内启动编辑器。

## 外部验证集

除公开 fixture 外，6 块 OSHWHub 开源工程（电源 2 块、MCU 接口 2 块、模拟 2 块，元件 25–101）已完成本地验证，六板 `unresolved_pins` 全部为 0；来源、解析统计与规则命中见 `docs/validation-boards.md`。变异基准（6 个缺陷变异 + 6 个合理反例 + 3 块原板）在 DRC 全绿基线上完成，6 缺陷全部命中、6 反例 0 误报，见 `docs/mutations.md`。

## 目录结构

```
beyond-drc/
├── SKILL.md                       # Agent Skill 入口
├── README.md
├── references/
│   ├── rules.md                   # 规则表、参数/手册/DRC 细节与 v0.21 边界（按需加载）
│   ├── scope.md                   # 范围与只读约定
│   ├── architecture.md            # 数据流与模块职责
│   ├── failure-taxonomy.md        # 失效类目录（FC-xx）
│   └── output-contract.md         # 报告字段与编号约定
├── examples/
│   ├── intent.example.json        # --params 最小示例
│   ├── constraints.example.json   # --params 完整字段示例（演示数值）
│   ├── routing.example.json       # routing（高速/差分走线）示例（演示数值）
│   ├── datasheet_facts.example.json # datasheet_facts 格式示例（演示数值）
│   ├── agent-walkthrough.md       # Agent 交互实录示例
│   └── public-case/               # 公开可复现案例（参数/预期/复现脚本/报告样例）
├── scripts/
│   ├── beyond_drc.py              # CLI 入口：facts / describe / confirm / correct / intent / review
│   ├── template_facts.py          # 生成未确认 params/datasheet 模板
│   └── bdrc/
│       ├── records.py             # .esch2/.epcb2 记录流读取
│       ├── eprj3.py               # 工程索引与 PCB 事实抽取
│       ├── describe.py            # 功能假设推断、确认、结构化更正与门控（describe/confirm/correct/verify）
│       ├── nl_correct.py          # 自然语言主功能原话 → 绑定的 corrections JSON（parse-correction / correct --text）
│       ├── intent.py              # 已确认功能假设 → --params 草案/问题/answers 合并（intent）
│       ├── routing.py             # 高速/差分走线与参考平面检查（R-019 ~ R-021）
│       ├── topology.py            # 桩线/分支拓扑与等长组匹配（R-022 ~ R-023）
│       ├── meander.py             # 等长绕线自耦合与间距（R-024）
│       ├── corner.py              # 拐角转折角与绕线幅度几何质量（R-025）
│       ├── schema.py              # --params 全量严格 schema 校验（嵌套字段/区间/timing）
│       ├── interval.py            # 区间归一化与上下限比较语义
│       ├── io_guard.py            # 只读输出守卫（拒绝工程内/符号链接输出）
│       ├── rules.py               # 规则 R-001 ~ R-025（拓扑 + 工程约束 + 铜连通 + 高速/差分走线 + 拓扑/等长 + 绕线质量 + 拐角/幅度）
│       ├── copper.py              # 铜连通图（Union-Find/最短路）与多边形/孔洞布尔
│       ├── datasheet.py           # datasheet_facts v3 加载/强度分级/值域/精确匹配/冲突
│       ├── geometry.py            # 离线焊盘/走线/过孔/覆铜边界与 POURED 填充（含自适应 ARC 采样）抽取
│       ├── report.py              # report.json / report.md
│       └── cli_drc.py             # --drc：lceda-pro 无头 DRC（临时副本）
├── tests/
│   ├── fixtures/                  # 测试样本（不随 skill 分发）
│   │   ├── README.md              # 来源、授权与变异登记
│   │   └── AD5941-EIS/            # 公开 fixture（42 元件 / 36 网络）
│   ├── test_release.py            # 发布包白名单与确定性
│   ├── test_engineering_rules.py  # P0 规则与 datasheet/geometry 测试
│   ├── test_p1_rules.py           # P1 规则测试（反灌/互锁/RC/TVS/散热过孔）
│   ├── test_p2_rules.py           # P2 规则测试（保险丝/禁布区净空/覆铜路径）
│   ├── test_copper.py             # 铜连通/覆铜布尔/坐标变换/顺序检查测试
│   ├── test_v011_trust.py         # v0.11 schema/区间/手册 v2/报告契约测试
│   ├── test_v012_evidence.py      # v0.12 事实适用性/几何/指纹/DRC 门控/模板/真实手册清单测试
│   ├── test_v014_soundness.py     # v0.14 强度分级/预算区间/PPTC/只读守卫/schema 1.1/重放测试
│   ├── test_v015_describe.py      # v0.15 功能假设/确认门控/篡改拒绝/报告段/CLI 全链路测试
│   ├── test_v016_intent.py        # v0.16 意图问题/派生/合并校验/交叉校验/CLI 全链路测试
│   ├── test_v017_routing.py       # v0.17 高速/差分布线规则（R-019~R-021）与 schema 测试
│   ├── test_v018_topology.py      # v0.18 桩线/分支拓扑（R-022）与等长组（R-023）测试
│   ├── test_v019_meander.py       # v0.19 等长绕线自耦合/间距（R-024）与 schema 测试
│   ├── test_v020_corner_amplitude.py # v0.20 拐角/绕线幅度质量（R-025）测试
│   ├── test_v021_review.py        # v0.21 底层坐标/更正/分组/来源/报告修复测试
│   └── test_*.py                  # 其余 unittest 测试（共 582 个）
├── tools/                         # 仓库级开发工具（不随 skill 分发）
│   ├── build_release.py           # 白名单发布包（dist/beyond-drc-<version>.zip）
│   ├── mutate_project.py          # 统一变异器（改值/删件/断引脚/短接删件 + PCB 修复）
│   ├── mutate_sch_value.py        # 早期 Value 单点变异工具
│   ├── benchmark_v2.py            # 30 个合成规则矩阵（违规/反例/缺事实）基准
│   ├── benchmark_project.py       # 工程级 CLI 基准运行器（registered/executed/skipped 汇总）
│   ├── benchmark_replay.py        # 16 个公开最小事实重放（公开官方手册事实 JSON）
│   ├── calibration.py             # CAL-A/B/C/D：编辑器回读/手算/完整 DRC 违规列表差分（28 项）
│   ├── prepare_bench_project.py   # 本地派生 stm32 保护链走线（真实手册 TVS/保险丝基准）
│   └── apply_import_changes.py    # 无头 importChanges 同步原理图→PCB
├── docs/
│   ├── decisions.md               # 决策记录
│   ├── roadmap.md                 # 里程碑
│   ├── status.md                  # 进度与投稿素材
│   ├── validation-boards.md       # 6 块外部验证板台账（含 DRC 状态）
│   ├── mutations.md               # 变异基准记录（6 目标变异 + 6 反例 + 3 原板）
│   ├── blind-test.md              # ADS1220 冻结规则准盲测（检出/误报/弃判）
│   ├── benchmark-v2.md            # v0.11 合成基准与 v0.10 评审缺陷修复对照
│   ├── calibration-plan.md        # CAL-A/CAL-B 标定方案与边界
│   ├── calibration-result.md      # CAL-A/B/C/D 实际结果（28/28，完整违规列表差分）
│   ├── real-datasheet-benchmark.md # 7 份官方手册来源与修订后的真实手册基准
│   ├── v014-review.md             # v0.13 GPT 评审要点与 v0.14 修复对照
│   └── submission-2000.md         # 2000 字作品简述
└── LICENSE                        # Apache-2.0
```

## 文档

- 范围与边界：`references/scope.md`
- 架构与数据结构：`references/architecture.md`
- 失效类目录：`references/failure-taxonomy.md`
- 输出契约：`references/output-contract.md`
- 决策与计划：`docs/decisions.md`、`docs/roadmap.md`、`docs/status.md`
- 验证与变异：`docs/validation-boards.md`、`docs/mutations.md`、`docs/blind-test.md`、`docs/benchmark-v2.md`、`docs/v014-review.md`
- 投稿简述：`docs/submission-2000.md`

## 许可

Apache-2.0，见 [LICENSE](LICENSE)。
