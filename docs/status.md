# 进度与“立项目标完成情况”素材

> 用于最终压缩成 ≤2000 字的提交材料；此处只记事实与证据位置。

## 更新：2026-12-24（v0.26.0）

| 项 | 状态 | 证据 |
|---|---|---|
| 整板更正/单项确认/反馈分压 v0.26 | 完成 | 按评审「随后的功能版」（D-041）：`describe` 识别 FB/VFB/ADJ 反馈脚，反馈分压 R1/R2 从普通 pullups/pulldowns 分离为 `passives.feedback_dividers[]`（side rail/ground、feedback_pins、purpose），开关稳压器 SW→电感→VOUT 追踪 output_trace；无源块标注「反馈分压候选，不计作普通上拉/下拉，设定电压未计算」，`intent` 派生 observed 上拉不再含反馈电阻；`describe --rule R-004 --net U1.NRST` 生成 `confirmation_scope`（目标规则/相关块/目标网络 target_facts/已确认与未确认块/required 与 skipped 问题/partial/whole_board_confirmed=false），目标网络支持网络名/位号.引脚/唯一引脚名（F103 NRST→$1N16），公开板 8→3 问、F103 复位 2 问；`confirm` 只问范围问题并记录 partial/scope；`intent` 仅派生目标网络 observed 上拉且只保留相关数值问题（R-004 0 问）；`review` 仅执行目标规则、其余 `out_of_scope`、报告标题「功能范围已确认：R-004；不代表整板」并展示目标网络事实；新增 `board_main_function` 更正（主功能/关联器件/原话/证据，重算标题与 main_function，事实结构不变，未知类型列暂停结论/可答事实/恢复条件）；`carried_over_answers/affected_questions` 沿用未变块，更正模板只列受影响问题，`confirm` 只答受影响项即可（模拟前端 RT9013 标题改为模拟信号调理板并只重问 C-01）；新增 17 项测试，全量 538→555，基准/复现未回归 |
| 深度评审修复 v0.25 | 完成 | 按 `beyond-drc_v0.24.0_深度评审与修改建议.md`（D-040）：`compare_observed_projection` 把 `--compare-observed` 输入投影为仅 observed pullups，其他段剔除并列为 ignored（RC 意图比较时 R-011 not_configured；手写 timing 普通复核触发 R-009 P1，比较模式忽略后无 R-009 发现）；含 required/混合或未提供 --params 退出码 2；observed 漂移新增 value_changed/path_changed 与 `observed_drift_kinds`；R-004 迭代完整枚举简单路径（8/9 链 8k/9k 满足、9k 链||1k=900Ω P2、32/33 并联 1k/969.697Ω、换序不变），预算用尽/边数超限 unverified 保留路径不报缺支路；电阻与边界精确 Fraction 解析（4020/4.02k/4k02 相等、4.019k/4021 越界、901 网格全满足）；答卷 digest/snapshot 强制成对且一致；正式意图删改已绑定要求 exit2、显式补充允许并记录 `requirements_binding`（与 provenance 独立）；`(origin,id)` 链接隔离、1000/1000.0 不冲突、无关 Value 冲突不影响目标上拉、`evaluations` 随该轮 runs 保存支持逆序延迟渲染；新增 20 项测试，全量 518→538，基准/复现未回归 |
| 深度评审修复 v0.24 | 完成 | 按 `beyond-drc_v0.23.0_深度评审与修改建议.md`（D-039）：`intent` 草案/答卷/正式意图绑定 `requirements_digest/requirements_snapshot`，草案与模板保留 `--requirements` 命令，缺少/删除/换轨/改范围/改来源列出差异并拒绝，无规格草案后补充记 `requirements_change=added`，显式 `--requirements null` 退出 2；`origins.normalize_declared_origins` 在规则前统一来源：未改动的 v0.21/v0.22 自动生成物迁移 `observed`（0 要求/3 观察），被改旧生成物拒绝，手写参数/手写补充标 `legacy_handwritten_default_required`/`manual_extension_required`；带 `_generated` 的 params 无 board_function 也校验 `project_digest`，`--compare-observed` 仅限纯 observed 漂移对比；observed 缺支路单列漂移不报 P1，同目标只由 required 产生冲突；Netlist Error 时要求最终状态统一 `unverified` 并保留 `raw_calculation`，`run_rules` 每轮清空状态，R-009 不受门控；R-004 单支路直接取值、多支路 Fraction 精确比较（6.8k/56k/100k 边界满足）、私有串联链（2k+3k=5k）识别、多端/分支/DNP/0Ω/TBD 分别 unverified、并联观察 `_from` 合并、同 ID 去重/冲突交裁定、逐条关联 finding/evidence/unknown 与稳定 ID；Markdown 单边边界 ≤/≥、requirements 增 scope/origin_notes/comparison/observed_drift；公开案例增 `requirements.json` 与 `intent --requirements` 端到端复现；新增 24 项测试，全量 494→518，基准/复现未回归 |
| observed/required 分离 v0.23 | 完成 | 承复审 §6（D-038）：`intent` 自动派生上拉标 `origin=observed`（附 `_from`，不带阻值范围），新增 `--requirements requirements.json` 读独立规格（required，必填 `quote` 原句/`source`，可选阻值范围）并分条合并；schema 拒绝 observed 带阻值/未知 origin；`intent.md`/draft 分列独立要求与工程观察，`_generated` 增 `requirement_origins` 与来源标签；R-004 逐条输出 outcome（origin/scope/status/detail/quote/source）到 `facts._evaluations`，报告新增 `summary.requirements`（required_declared/assessed/satisfied/violated/unverified、observed_declarations、coverage、逐条 items）与 Markdown「## 设计要求核对（observed / required）」；required=0 时明确只核对现状/拓扑一致性，不能回答“该有的上拉齐不齐”。三变体同规格：100kΩ→P2、删件→P1、1kΩ→无发现，required=1 assessed=1；自动意图 required=0 observed=3 不计入分母。新增 9 项测试，全量 485→494，基准与公开复现未回归 |
| 第二轮评审修复 v0.22 | 完成 | 按 `beyond-drc_v0.21.0_复审与修改建议.md`（D-037）：`apply_corrections` 改为从原始事实 + 当前生效更正重算（无全局文本替换），只改 `(接口, 网络)` 最新值、同批冲突拒绝、`correction_history/active_corrections` 分离，输出→输入与直接输入一致；答卷 `hypothesis_revision` 绑定，旧/未绑定答卷被拒绝；`correct` 重算前核对工程摘要；`review` 先做来源分析后附加 `_meta`、整体/分段共用业务摘要（原样 intent `verified=true`、仅改动段被定位、全跳过空段合法）；R-025 逆向共线合并方向修复并新增 698 种等价表示回归；`intent.md` signals 按实际区间逐网分组（JSON/MD 一致，例外/未知保留）；`_norm_pin` 保留极性（OPA192 运放候选、`+IN/-IN` 反对功率通路）、REF 型号识别电压基准、裸 IN/OUT 记证据不足、按角色共用功率脚映射、统一轨道表（`+3.3V/3.3V/3V3`/匿名网，R2 恢复上拉）、USB 差分对候选（极性待核）、主器件优先有角色证据者；报告 `assessment` 四字段且确定性 P2 归明确规格冲突；新增 15 项测试，全量 470→485 |
| 评审修复 v0.21 | 完成 | 按 `beyond-drc_AI-Agent赛道专业评审_2026-12-23.md`（D-036）：底面 8 组编辑器回读确认 `center+R(angle)·(local_x,−local_y)`，修正 Q1 两条 R-018 假开路；`confirm` 未解决块 + `correct` 结构化更正（保留原话/字段/来源/影响），`revised` 阻断 `intent`/`review --params` 且允许工程级检查，报告标题区分已达成一致/已答复；`describe` 角色候选 `support/oppose/selected`、F103 不再误判监控器、主器件不排除功率器件、接口远端引脚角色与 `GND 接 J2.2` 口径；`intent` 信号高电平按可观测拓扑分组 + `exceptions/unknown`；R-025 合并共线连续段（1/2/3/4/7 段一致）与无可测支腿记未知；报告 `BF-E-` 命名空间、参数来源（工程观察/用户确认/外部补充）与 `triage/assessment`；新增 24 项测试，全量 446→470，三项基准与公开复现未回归；SKILL 精简至 88 行并下沉 `references/rules.md`，旧计数同步 |
| 拐角与幅度质量 v0.20 | 完成 | 承 D-034（D-035）：`scripts/bdrc/corner.py` 新增 R-025——`corner.max_turn_deg`（交汇点最陡转折角，T 节点切分、容差 0.05°）与 `amplitude{min_mm,max_mm,max_delta_mm}`（同网发夹支腿中心线距范围与极差）；schema/report/intent 同步；fixture + routing.example 实测 XTALO 90° 拐角 1 处（P1 deterministic），SCLK 45° 拐角与幅度声明通过；测试 421→446，基准/复现未回归 |
| 等长绕线质量 v0.19 | 完成 | 承 D-033（D-034）：`scripts/bdrc/meander.py` 新增 R-024——`meander{min_self_gap_mm, coupling_range_mm+max_coupled_length_mm, min_other_gap_mm}` 同时判同网自耦合间距/耦合长度与邻近网络间距（差分对成员排除配对网）；schema/report/intent 同步；fixture + routing.example 实测 SCLK 与 CS# 边缘间距 0.220mm<0.25mm（P1 deterministic）；测试 402→421，基准/复现未回归 |
| 桩线拓扑与等长组 v0.18 | 完成 | 承 D-032（D-033）：`scripts/bdrc/topology.py` 新增 R-022（高速/差分网桩线与分支拓扑：走线/过孔/焊盘中心建树、点对点校验 2 终端无分支、max_stub_mm 限分支/悬空桩线；环路/多连通/终端不足记未知）与 R-023（等长组内最长−最短 ≤ max_delta_mm）；schema 增 max_stub_mm/topology/length_groups；fixture + routing.example 实测 R-022 0 发现、R-023 1 条（SPI 组 0.852mm>0.2mm）、XTALI 声明点对点命中 3 终端；测试 379→402，基准/复现未回归 |
| 高速/差分布线 v0.17 | 完成 | 开 B（D-032）：新增 `params.routing` 与 `scripts/bdrc/routing.py` 三条规则——R-019 差分对（层一致/等长/过孔/线宽/耦合比例）、R-020 高速网（长度/过孔/层/线宽）、R-021 参考平面（中心线下方相邻层参考网络铜缺口 ≥ 采样）；长度/过孔/层/线宽确定性（几何不完备降 inferred），耦合与平面覆盖为 inferred 采样模型；不计算欧姆级阻抗（无叠层参数）；`examples/routing.example.json`；fixture 上 SCLK 13.684mm>12mm（P1 deterministic）、SCLK 参考覆铜 0.70mm 缺口（P1 inferred）、SCLK/MOSI 差分对 0.319mm 偏斜与 75%/78% 耦合比例；`intent` 候选含高速/差分；测试 342→379，基准/复现未回归 |
| 意图自动生成 v0.16 | 完成 | 承 D-030 的 C 项（D-031）：`intent` 子命令从已确认功能假设生成 --params：派生 pullups（3 条），问题 7 个（AVDD/DVDD/IOVDD 轨电压、信号高电平、RC 复位参数、U1/U3 参考供电域）；答案需全答（`value` 或 `skip`），合并过 schema，skip 不声明；`_generated` 双向摘要 + `review` 交叉校验；公开 fixture 上 `rules_configured` 4→8（新增 R-004/R-005/R-006/R-011），全 skip 时为 5；342 测试通过，三项基准未回归 |
| 功能理解与确认 v0.15 | 完成 | 回归初衷第一步（D-030）：`describe` 从工程推断功能假设（核心/功率器件、电源轨来源与滤波链、去耦、接口与信号路径、时钟、控制网络、无源网络、保护/差分候选、未知项；每块带证据，deterministic/inferred 分通道）；`confirm` 收集 yes/no/corrected，`revised` 出 `M-xx` 不一致项与核对建议；`review --board-function` 只接受已确认且工程未变的文件，报告加「功能假设（用户已确认）」段，`revised` 强制 `review_required`；公开 fixture 上读作「AD5941BCPZ 核心板：接口 2 个（J1 电极；J2 SPI/复位/GPIO/电源输入），轨 AVDD/DVDD/IOVDD，16MHz」；321 测试通过，三项基准未回归 |
| 赛道/形态 | 完成 | AI Agent 赛道，Agent Skill（`SKILL.md`） |
| 仓库与许可 | 完成 | `github.com/mqorty/beyond-drc`，Apache-2.0 |
| `.eprj3` 离线解析 | 完成并加固 | `records.py`、`eprj3.py`：跳过空焊盘号 `PAD_NET` 行、区分 `unresolved_pins` / `extra_pads`、多 PCB 与多页工程合并 |
| 公开 fixture | 完成 | `tests/fixtures/AD5941-EIS/`：42 元件、36 网络、148 焊盘（128 已连 + 20 未连） |
| 规则实现 | 完成 25 条 | 拓扑 4 条：R-001/002/003/004；工程约束 13 条：R-005/006 耐压、R-007/008 反灌、R-009/010/011 时序、R-012/013 保护（TVS/保险丝）、R-014 余量、R-015/016/017 几何（去耦/散热过孔/禁布区）；R-018 铜层开路（Union-Find 铜连通图，底面 Y 镜像标定消除假开路）；R-019~R-025 高速/差分/参考平面/桩线/等长组/绕线质量/拐角幅度（合并共线拆段） |
| 设计意图参数 | 完成 | `review --params`：`pullups/rails/states/signals/roles/injection_checks/interlocks/rc_models/protection/fuses/timing/sequence_requirements/power_budget/geometry`（含 `geometry.keepouts`）；`examples/constraints.example.json` |
| DRC / ERC 自动取证 | 完成 | `review --drc`：lceda-pro 4.1.128 无头会话在临时副本上跑 PCB + 逐页原理图 DRC；结果入 `meta.external.drc` 与「DRC 状态」段 |
| 外部验证集 | 6 块板已跑通 | `docs/validation-boards.md`：电源 2、MCU 接口 2、模拟 2；六板 `unresolved_pins=0`；DRC 全绿 3 块（f103c8t6 0 违规 0 警告、ADS1220、OPA365 前端），3 块有 1 条 `Netlist Error` |
| 可运行测试 | 555 个通过 | `python -m unittest discover -s tests -v` |
| 真实工程结果（公开 fixture） | 已复现 | `review tests/fixtures/AD5941-EIS`：`review_required`，P1 1（R-018 DVDD 铜层 5 个连通组，P1 inferred）+ P2 1 + INFO 2，未知 5；默认 `rules_configured=4/18`，其余 14 条 `not_configured` 并列入 `missing_inputs`；`--drc` 显示 PCB 120 违规 / 原理图 0 error 5 warn（不作 DRC 全绿基线） |
| 六块外部板的规则表现 | 已复现 | #1 P2×2（`U1.EN`、`U2.EN` 悬空待查）；#2 0；#3 INFO×3（GPIO/SWD 排针直连）；#4 P2×1（`USB` 网络无跨接电容）；#5 INFO×1（CN1.5→DOUT）；#6 0 |
| 模型评审 | 已执行 | `gpt-6.3-astra` 红队评审（D-010~D-012）、仓库评审（D-018）、v0.10 可信度评审（D-025）、v0.11 证据评审（D-026）、v0.13 可靠性评审（D-029，修复非保证事实误判 P0/只读守卫/标定自证/基准与报告契约） |
| 变异基准 | 完成（6 目标变异 + 6 反例 + 3 原板） | `docs/mutations.md`：6 个目标变异均 DRC 全绿且产生预期输出（5 个 verdict 翻转、1 个仅新增 INFO）；6 个合理反例未新增待处理项；3 块原板基线 0 待处理项 |
| 盲测 | 完成（ADS1220 冻结规则准盲测） | `docs/blind-test.md`：原板 1 INFO/0 误报/3 弃判；4 个预登记隐藏样本中 2 缺陷均检出（B-002 需参数）、2 合理反例 0 误报；如实披露准盲测局限，不宣称统计泛化 |
| 公开复现案例 | 完成 | `examples/public-case/`（参数 + 预期 + `reproduce.py` + 报告样例）；`examples/agent-walkthrough.md` |
| 发布包 | 完成 | `tools/build_release.py` 生成白名单 ZIP（排除 `tools/tests/docs/out`，确定性压缩） |
| 2000 字简述 | 完成初稿 | `docs/submission-2000.md`（约 1500 字符，截稿前可再压缩） |
| 能力升级 P0+P1+P2+铜连通 | 完成 | P0：R-005/006、R-009、R-014、R-015；P1：R-007/008、R-010/011、R-012、R-016；P2：R-013、R-017；铜连通增强：`copper.py` 铜连通图（焊盘/走线/过孔/通孔焊盘/POURED 填充与描边）+ R-018 开路规则、R-017 覆铜填充孔洞布尔、R-012/R-013 铜层连通与顺序检查；POURED 填充/ARC 解析、底面焊盘变换校准（lceda-pro 4.1.128）；218 测试通过 |
| 能力升级规划 | 完成（GPT-6.3-Astra） | `docs/capability-plan.md`：四层事实 + R-005~R-017 + P0/P1/P2 路线 |
| 可靠性加固 v0.14 | 完成 | GPT 第三轮评审修复（D-029）：schema 3 显式 kind 与 guaranteed 门控（ADS1220 钳位 assumed→R-007 P1 inferred、TPS7A20 recommended→R-014 P1 inferred、PPTC→R-013 弃判）；R-014 最小/最大预算与直流通路域；R-013 区间额定/分断；io_guard 全入口只读守卫；schema 嵌套字段/timing 成对；报告 schema 1.1 + next_questions/reason_code/target_key；完整 DRC 违规差分与 CAL-D 固定真值；benchmark_v2 30/30、公开重放 16/16、真实手册 18 例（5/5/8）、CAL 28 项；300 测试 |
| 真实手册与扩展标定 v0.13 | 完成 | 下载并读取 7 份官方 PDF（TI/ADI/Bourns），真实手册基准 18/18；CAL-A/B/C/D 28/28；`--drc-all-violations`；见 `docs/real-datasheet-benchmark.md`、`docs/calibration-result.md` |
| 独立标定 v0.12.1 | 完成 | `tools/calibration.py`：CAL-A 6/6 + CAL-B 9/9（编辑器坐标回读、104 过孔、手算 1.651mm、圆角近失不误报、删线 DRC 120→122/恢复 120）；R-018 简单路径确定性分级；DRC `passed=false` 取证完整性修正；见 `docs/calibration-result.md` |
| 证据闭环 v0.12 | 完成 | GPT 第二轮评审修复（D-026）：事实适用性/保证缺口/P0 语义、schema 角色/层/时序对象、R-005~R-014 边界、NPTH/多层/圆角净空/逐条覆铜；报告 schema_version/指纹/只读建议/未配置不执行；DRC 先行 + Netlist Error 降级；`scripts/template_facts.py`；`tools/benchmark_project.py` 13/13 CLI 工程案例；`docs/calibration-plan.md` 待执行；270 测试通过 |
| 可信判定加固 v0.11 | 完成 | `schema.py`/`interval.py` 全量参数与区间语义；R-005~R-018 P0 审计与降级；datasheet v2（典型值不得支撑 P0、pin 精确匹配、条件冲突）；铜图距离/多铜岛/描边修正；报告 `configured/status` + `missing_inputs`；`tools/benchmark_v2.py` 30 个合成样本（30/30）；245 测试通过 |
| 演示视频 | 待开始 | W5/W6 |

**当前一句话**：`beyond-drc` v0.26.0 起在打板前「读懂板子」并对齐意图：`describe` 输出带证据的功能假设（角色候选含支持/反对证据、远端引脚角色）、`confirm` 确认并在不一致时暂停旧假设，`correct` 应用带原话/对象/来源的结构化更正并要求重确认，`review --board-function` 在达成一致后按 25 条规则深查缺陷；离线解析真实 `.eprj3` 工程与焊盘/走线/过孔/POURED 填充几何，25 条规则覆盖拓扑、耐压、反灌、时序、保护、余量、布局几何、同网铜通断与高速/差分走线（等长/层/过孔/线宽/耦合/参考平面/桩线分支拓扑/等长组/绕线自耦合与间距/拐角与幅度）；v0.11 按 GPT 评审把全量参数校验、区间语义、手册典型值降级、几何近似边界与报告覆盖状态收紧，缺数据一律未知项；555 个测试、30 个 benchmark_v2 合成样本、16 个公开最小事实重放、13 个工程级 CLI 案例、18 个真实手册基准案例（5 违规/5 反例/8 弃判）与 28 项 CAL-A/B/C/D 独立标定全部通过；缺 kind 事实按 unspecified 处理，仅 guaranteed 且可核验条件支撑 P0。

## 证据索引

- 决策：`docs/decisions.md`
- 计划：`docs/roadmap.md`
- 外部验证板台账：`docs/validation-boards.md`
- 变异基准记录：`docs/mutations.md`
- 输出契约：`references/output-contract.md`
- 失效类目录：`references/failure-taxonomy.md`
- 示例产物：运行 `python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --out out/review` 生成
- 模型评审记录：`.workbuddy/gpt_w2.md`（本地）
