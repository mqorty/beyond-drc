# 规则与输入细节（按需加载）

> 本文件由 SKILL.md 下沉而来：入口只保留适用格式、问题分流、闭环与停止条件。
> 需要核对具体规则语义、字段含义或边界时再读本文件。

### ④ review：确认后查缺陷

- `--board-function` 必须指向**已确认**文件（`confirmed:true`），并会重算 `confirmation.digest` 与 `project.digest`：未确认、确认后被改动、工程已变化 → `ok:false`（退出码 2），提示重新 `describe` → 确认 → `confirm`。
- 不带 `--board-function` 时行为与 v0.14 相同（仅按 `--params`/`--datasheet` 复核），但推荐走 describe→confirm→intent→review 闭环。
- `--out` 不能位于工程目录内（含符号链接/输出文件回指工程），否则 `ok:false`；`scripts/template_facts.py` 与 `tools/` 派生输出共用同一只读守卫。
- `--params` 支持 `pullups/rails/signals/states/roles/injection_checks/interlocks/rc_models/protection/fuses/timing/sequence_requirements/power_budget/geometry/routing`（`geometry.keepouts` 定义禁布区；`routing` 声明高速网与差分对约束、桩线拓扑、等长组、`meander` 绕线质量与 `corner`/`amplitude` 拐角幅度，格式见 `examples/routing.example.json`）；多数段可由 `intent` 从已确认功能假设自动生成，`routing` 的阈值必须由用户声明。**所有参数段都在启动时做严格 schema 校验**：未知顶层/嵌套字段、类型错误、逆序或非有限区间、非法枚举、缺失必填字段、`timing` 只给 `min_ms` 或互斥的 `min_ms`/`max_ms` 逆序均返回 `ok:false`、退出码 2；`_status="unconfirmed_template"` 的模板会被拒绝。语义层面的位号/引脚/网络名不在工程中则在对应规则里转为未知项。未提供某段时规则标记 `not_configured`（不产生发现与未知项）；`--drc-all-violations` 必须与 `--drc` 同时使用。
- `--datasheet` 读入 `datasheet_facts.json`（schema_version 1/2/3；v3 要求每条显式 kind），每条事实必须带 `source{file,sha256(64位十六进制),revision,page,quote}`；`id` 唯一、`pin` 精确匹配、1 与 1.0 归一后比较；`value/unit/condition/kind` 任一不同即冲突记未知项。`kind` 取值：`guaranteed`（手册保证的绝对最大/限制额定）、`recommended`（推荐工作范围）、`typical`（典型值）、`assumed`（建模假设）、`unspecified`（未声明，默认）。**只有 `kind="guaranteed"` 且无无法离线核验的 condition 键的事实才能支撑 P0**；`typical` 降级 P2 inferred，`recommended/assumed/unspecified` 或带未核验环境条件把 P0 降为 P1 inferred，并在 claim 说明依据哪条事实。
- 手册事实按属性校验值域/单位：电压属性必须 V、电流属性 A/mA、模型必须带 type 与有限 vf_v；倒置/NaN 范围、错误单位、非法 schema 直接拒绝。器件 MPN 优先：有 manufacturer_part 时只用该 MPN 匹配手册，不退回库标题 device。
- `scripts/template_facts.py <工程> --out out/templates` 从工程 facts 生成**未确认**的 `params.template.json` 与 `datasheet_facts.template.json`：只列候选位号/MPN/引脚/网络，所有数值/来源留空并带 `_status`；Agent 必须先逐项向用户确认并删除 `_status`，模板本身不能通过校验。
- `--drc-all-violations`（配合 `--drc`）：把每个 PCB 的完整违规列表写入 `meta.external.drc.pcb[].result.violations` 并校验长度与 `totalCount` 一致（默认只保留前 20 条）。
- `--drc` 在工程临时副本上启动 `lceda-pro` 无头会话（实测 4.1.128），预期 PCB/原理图页数取自 `.eprj3` 索引并逐个打开，任何缺页/打开失败/结果结构异常/完整列表长度不符都会使 `complete=false`、`all_green=false` 并新增未知项。**DRC 联合门控**：`--drc` 先于规则运行；若 DRC 报 `Netlist Error`，依赖网表/元件属性的 deterministic finding（除仅依赖参数的 R-009）降级：P0/P1/P2→`P2 inferred`，INFO 保留 INFO 但 channel 改 inferred，并新增 `about=project` 未知项要求重新同步网表。
- 缺少工程文件或脚本不存在：直接说明，不得编造带 `E-` 编号的结论，也不得引用旧报告。

输出：`report.json`（`schema_version="1.1"` / `meta` / `summary` / `board_function`（未传 `--board-function` 为 `null`）/ `rule_runs` / `missing_inputs` / `next_questions` / `findings` / `unknowns` / `evidence`）与 `report.md`（结论、功能假设（已确认）、覆盖、DRC 状态、发现、未知项、下一步问题、验证清单、证据索引、覆盖范围）。
- `rule_runs[]`：`not_configured`（未提供输入，不执行、不产生未知）、`evaluated`（已检查无发现）、`evaluated_with_unknowns`（有发现，或仅剩固定/残留未知项）、`abstained`（有输入但未形成任何 finding，仅由动态缺失项构成）。
- `findings[]`：`fingerprint` 仅由规则与结构身份（位号/焊盘/网络/事实 ID/归一化参数定位，不含文件路径与数组下标）生成；`target_key`、`reason_code` 与只读 `suggestion{action,requires_confirmation=true,note}`。
- `board_function`：已确认功能假设的一句话说、`status`（confirmed/revised）、确认摘要、块表、答复与不一致项（含建议核对）。
- `unknowns[]`：`id/about/target/field/reason_code/missing/how_to_get`；`next_questions[]` 把未配置输入和未知项汇总成 `{id, rule, target, field, reason_code, question, how_to_get}`，Agent 应直接逐条向用户提问并据答复补参数/手册事实。

## 规则表（v0.21）

| 规则 | 失效类 | 检查内容 | 通道 | 严重度 | 输入 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| R-001 | FC-P05 | 供电命名网络上未见任一电容跨接至地（`*VDD`/`VDD*`/`*VCC`/`VCC*`/`VIN`/`VBAT`/`VBUS`/`V+` 引脚；不含 `VREF*`） | deterministic | P2 | facts |
| R-002 | FC-P03 | 控制/延时类命名候选引脚（EN/RESET/CT/BOOT 等）网络为空或仅含自身引脚（未判定引脚方向） | inferred | P2 | facts |
| R-003 | FC-I07 | 信号网络成员仅含连接器位号与 IC 位号，按连接器聚合 | deterministic | INFO | facts |
| R-004 | FC-I04 | 声明的上拉网络缺少至声明电源轨的电阻支路，或并联等效阻值超出声明范围 | deterministic | P1 / P2 | facts + params |
| R-005 | FC-I01 | 网络电压区间超过引脚手册绝对最大额定 | deterministic/inferred | P0 / P2 | facts + params + datasheet |
| R-006 | FC-I01 | 信号相对本地供电偏移区间超过手册允许值（多电源域必须用 `roles.supply_pin/supply_net` 绑定；下限确定越界 P0，区间跨界 P2 inferred） | deterministic/inferred | P0 / P2 | facts + params + datasheet |
| R-007 | FC-P02 | 断电钳位注入电流区间超过引脚允许值；钳位模型仅为 `assumed/typical` 时只能给 P1 inferred（“模型假设”），不称保证下限 | deterministic/inferred | P0 / P1 | facts + params + datasheet |
| R-008 | FC-P02 | 声明状态下已上电轨到断电轨存在模型化方向可达路径（方向可达≠实际导通，未建模压降/偏置/负载） | inferred | P1 | facts + params |
| R-009 | FC-P07 | 声明上电顺序区间不满足最小间隔（拒绝 first==second、空 timing、别名冲突） | deterministic/inferred | P1 / P2 | params |
| R-010 | FC-P07 | 声明的 PG→EN 硬件互锁缺失或连接不符；桥接电阻也检查有效极性 | deterministic/inferred | P1 | facts + params |
| R-011 | FC-P07 | RC 复位释放时间估算超出声明范围（理想阶跃一阶 RC；未声明容差时列未知项，阻容多页值冲突弃判） | inferred | P1 / P2 | facts + params |
| R-012 | FC-P04 | TVS VRWM/Vc 匹配；回流端未确认接地时停止依赖端压的判定；Vc 只认同脉冲同电流条件点，声明允许值超限为 P1 选型保证缺口 | deterministic/inferred | P1 / P2 | facts + params + datasheet |
| R-013 | FC-P04 | 一次性保险丝串联/直流通路旁路/额定电压与分断能力区间/预熔-切断时间；PPTC 事实（`ptc.*`）不适用，直接弃判 | deterministic/inferred | P0 / P1 / P2 | facts + params + datasheet |
| R-014 | FC-P01 | 同时工作负载预算：最小合计>额定才 P0；仅预算上界超额定为 P1 inferred 保证缺口；需 `complete=true`、输出脚、负载确实经直流通路接该轨 | deterministic/inferred | P0 / P1 / P2 | facts + params + datasheet |
| R-015 | FC-G01 | 去耦电容焊盘中心距超过声明阈值（重复焊盘号/目标不唯一/电容未接地弃判） | deterministic | P1 | facts + params + geometry |
| R-016 | FC-G02 | 散热焊盘区域同网络过孔数少于声明要求（按旋转后标称轮廓判断，非轴向包围盒；层跨度残留未知项） | deterministic | P1 | facts + params + geometry |
| R-017 | FC-G03 | 禁布区内走线/过孔/覆铜/器件：走线与旋转矩形焊盘精确相交；非矩形焊盘仅包围盒重叠为 P2 inferred | deterministic/inferred | P1 / P2 | facts + params + geometry |
| R-018 | FC-I08 | 同网络焊盘在铜层未连通/疑似未连通：仅当无过孔/覆铜/近似焊盘且无未解析图元/未知项时给 P1 deterministic（CAL-B 标定）；含过孔/覆铜/非轴对齐焊盘/缺几何/未解析图元为 inferred 或未知项 | deterministic/inferred | P1 | facts + geometry |
| R-019 | FC-G04 | 差分对 `diff_pairs`：两条网须有走线且同层同一层（否则报层不一致/跨层）；`|len_p−len_n|` ≤ `max_skew_mm`；每条网过孔数 ≤ `max_vias`；走线层 ∈ `layers`；线宽 ∈ `[min_width_mm, max_width_mm]`；声明 `coupled` 时同层边缘间距 ≤ `max_gap_mm` 的长度占比 ≥ `min_ratio`（0.1mm 采样，始终 inferred） | deterministic/inferred | P1 | facts + geometry + routing |
| R-020 | FC-G05 | 高速网 `high_speed.nets`：走线总长（中心线，不含过孔垂直段）≤ `max_length_mm`；过孔数 ≤ `max_vias`；走线层 ∈ `layers`；线宽 ∈ `[min_width_mm, max_width_mm]`；几何不完整/网络有未知问题时降 inferred，无走线记未知项 | deterministic/inferred | P1 | facts + geometry + routing |
| R-021 | FC-G06 | 高速网与差分对各成员网：走线中心线下方相邻层（1↔2）参考网络铜（覆铜填充/描边/走线/过孔/焊盘）连续无覆盖长度 ≤ `max_plane_gap_mm`（0.05mm 采样；参考网络与缺口可在 routing 全局或按网/按对覆盖） | inferred | P1 | facts + geometry + routing |
| R-022 | FC-G07 | 高速网与差分对成员网的走线拓扑：按走线中心线/端点（0.02mm 容差）、过孔、焊盘中心建树；悬空桩线或偏离主路径（两最远焊盘终端间直径）的分支长度 ≤ `max_stub_mm`；声明 `topology: "point_to_point"` 时必须恰为 2 个焊盘终端且无分支；环路/多连通部分/终端不足记未知 | deterministic/inferred | P1 | facts + geometry + routing |
| R-023 | FC-G08 | 等长组 `length_groups[]`（`nets ≥ 2`、`max_delta_mm`）：组内走线长度（铜中心线，不含过孔垂直段）最长−最短 ≤ `max_delta_mm`；成员无走线记未知 | deterministic/inferred | P1 | facts + geometry + routing |
| R-024 | FC-G09 | 等长绕线 `meander`（高速网/差分对成员网）：同层平行（≤5°、投影重叠）同网段的最小边缘间距 ≥ `min_self_gap_mm`；声明 `coupling_range_mm`+`max_coupled_length_mm` 时，边缘间距 ≤ coupling_range 的同网平行段重叠长度合计 ≤ 上限；声明 `min_other_gap_mm` 时，与本层其它网络走线（差分对成员排除其配对网）最小边缘间距 ≥ 下限 | deterministic/inferred | P1 | facts + geometry + routing |
| R-025 | FC-G10 | 高速网与差分对成员网：`corner.max_turn_deg` —— 合并同层同宽无分叉共线连续段后，交汇点（端点 0.001mm 量化、T 型节点切分）最陡转折角（0°直线/45°斜切/90°直角/>90°锐角回折，容差 0.05°）≤ 上限；`amplitude{min_mm,max_mm,max_delta_mm}` —— 合并共线连续段后同网 U 形相连支腿（≤2 段连接）中心线距在 [min,max] 内且极差 ≤ max_delta_mm；无可测支腿记未知项而非静默通过 | deterministic/inferred | P1 | facts + geometry + routing |

## 边界

- 只读工程目录：不写入、不重命名、不删除；产物只写到 `--out` 指定目录（默认 `out/`），且拒绝 `--out` 指向工程目录内部。
- 功能假设只来自工程文件本身，全部为“假设 + 证据”：`deterministic` 块是直读事实，`inferred` 块必须经用户确认；`confirm` 的 `answers` 必须来自用户答复，不得代答；`--board-function` 只接受已确认且与当前工程一致的文件。
- `routing` 只判声明阈值与几何量：长度为铜中心线长度（不含过孔垂直段），不计算欧姆级阻抗/介质延迟/眼图；参考平面仅按相邻层参考网络铜覆盖判定（未建模叠层、阻抗、缝合孔效应）；仅支持已标定双层 1/2；耦合比例与参考平面覆盖为采样模型（始终 `inferred`），长度/过孔/层/线宽/桩线分支/等长组在几何完备且该网无未知问题时 `deterministic`；题述电阻/叠层参数缺失时不做阻抗数值判断。R-022 拓扑由走线中心线/端点、过孔与焊盘中心构建（容差 0.02mm），未建模焊盘内走线、器件内部连接与鼠线；R-023 等长按中心线总长比较，未折算介质传播延迟与过孔延时；R-024 绕线质量只按同层走线线段几何判定（夹角 ≤5° 的平行段、边缘间距、投影重叠长度；与其它网络取同层线段最小边缘间距，差分对成员排除其配对网），未建模拐角/圆弧、过孔/焊盘、覆铜与三维耦合，自耦合累计长度为成对重叠长度之和；R-025 拐角按相邻走线段方向夹角计算（端点 0.001mm 量化、角度容差 0.05°、T 节点切分，圆弧以折线逐段计入，未识别圆弧半径/倒角尺寸），幅度按 U 形相连支腿（≤2 段连接）的中心线距计算，未建模过孔/焊盘/覆铜与三维场。
- `intent` 只把“已确认假设 + 用户答案”翻译成 params：拓扑声明（pullups、RC 的 target/resistor/capacitor）可自动派生且不带数值要求；数值型意图必须由用户回答，答案非法由 `validate_params` 拒绝，`skip` 即不声明；`_generated` 记录双向摘要并在 `review` 中交叉校验。
- `--drc` 只在工程临时副本上操作；不执行仿真或实测，报告缺少 `--drc` 时把 DRC 状态记为 `U-xxx`。
- 器件手册参数不凭记忆填写：未知即 `U-xxx`，获取方式写入未知项与 finding 的验证字段。
- 规则按失效类别组织，不绑定具体位号或芯片型号；设计意图来自 `--params`，手册事实来自 `--datasheet`。
- 数值一律区间化：仅当区间下限确定越界时才 deterministic P0；区间跨阈值记 inferred（P1/P2），不使用经验默认值（如“去耦必须 <2mm”）。
- 手册事实分保证/推荐/典型/假设/未声明：只有 `guaranteed` 且条件可核验才可支撑 P0；缺失 kind 按 unspecified 处理，`typical` 降 P2 inferred，`recommended/assumed/unspecified` 或环境条件无法核验降 P1 inferred；同条件/引脚/单位冲突一律弃判。
- 多页原理图缺失页或 Value/MPN 冲突会进入 `about=project` 未知项；R-004/R-011 对应冲突器件弃判。
- 独立标定：`tools/calibration.py` 在公开 fixture 副本上通过 lceda-pro 坐标回读、手算距离与完整违规列表差分验证 CAL-A/B/C/D（结果见 `docs/calibration-result.md`）；R-018 仅对无过孔/覆铜/近似焊盘且几何完整的简单路径给 deterministic；R-012/R-013 入口顺序遇覆铜/额外分支焊盘按未知项弃判。
- 几何能力限定为已标定的双层正片板（层 1/2）：焊盘轮廓按旋转后标称尺寸（R-016 精确、R-017 SAT；非矩形仅包围盒并降 P2 inferred），POURED 多铜岛/孔洞奇偶与描边拆分，ARC 弦高 ≤0.01mm；缺坐标/缺失宽高/不可解析图元记未知项并阻断 `exact_simple`。
- 结论限定在本版本规则与已读取数据范围内；单工程只支持一个有效（非空）PCB 板，多个非空 PCB 板直接报错。

## v0.26 补充约定（按需参考）

- **反馈分压候选 vs 普通上/下拉**：接在 IC 反馈脚（`FB/VFB/ADJ` 系列）网络与输出轨/地/输出网络之间的电阻记入 `passives.feedback_dividers[]`，不再进入 `pullups/pulldowns`；无源块明确标注「反馈分压候选…不计作普通上拉/下拉；设定电压未计算，缺基准/手册事实」。开关稳压器沿 `SW/LX → 电感 → 输出轨` 追踪并写 `output_trace`。`intent` 的 observed 上拉派生不包含反馈分压电阻。
- **单项确认范围**：`describe --rule R-004 [--net U1.NRST]` 只纳入与目标规则相关块区的问题（公开板 8→3 问；F103 复位上拉 2 问）；`confirmation_scope` 记录规则、目标网络连接事实（`target_facts`：引脚、电阻连接、候选轨、证据）、已确认/未确认块与 partial/whole_board_confirmed=false。`review` 只执行目标规则，其余 `out_of_scope`；报告标题写明局部范围且不抬升为整板确认。`intent` 只派生目标网络 observed 上拉并只问相关数值问题（R-004 为 0 问）。
- **整板主功能更正**：`kind=board_main_function`，`target={"field":"main_function"}`，`value` 为字符串或 `{main_function, devices?, note?}`（`devices` 须在功能假设器件清单内），`quote` 保留用户原话。仅改标题/整板块语句/`main_function` 与证据，不改动引脚/网络/电源树/接口/角色事实；`corrections_applied` 记录 `field=summary.main_function` 与前后标签。
- **只重问受影响问题**：更正后未变块的问题/断言沿用上次确认（`carried_over_answers`），模板仅列 `affected_questions` 并附 `carried_over`；只答受影响问题即可重新确认（完整作答仍兼容）。未知更正类型会列出暂停结论、仍可回答的工程事实和恢复条件。

## v0.27 补充约定（按需参考）

- **自然语言主功能更正**：`parse-correction <修订确认文件> --text "用户原话" [--out corrections.json]` 把原话解析成绑定的 `corrections_doc`（`kind=board_main_function`，`value={main_function, devices, note?}`，`quote` 原文，`source=user`）；`correct --text` 解析并一步应用且保存 `corrections.nl.json`。支持「这是一块X板」「这块板其实是X」「主功能是X」「整板用于X」「用来/用作X」「其实是X」「不是A而是B」「A而不是B」及简单英文 `This is a/an X`、`main function is X`/`purpose is X`（逗号/分号/句号/问叹号分句，句中小数点不拆句，故 `3.3V` 保持完整）。
- **器件归属**：`主功能器件/负责主功能/主功能由…/核心器件` 等后的位号进入 `devices`（只能是功能假设器件清单中的位号）；`仅/只…供电/电源/辅助/外围/接口/时钟/复位/保护`、`负责供电/电源`、`是电源芯片`、`不负责/不参与/不代表主功能` 等进入 `excluded_devices` 并把原分句写入 `note`；`不仅…` 不视为排除；先剔除排除短语再判包含线索。未提到的器件不推断（`devices: []` + 警告）；只含位号但无角色线索的分句列 `unparsed_clauses` 与警告，不悄悄写入。`U8 是电源芯片`、`U8 仅负责供电`、`U5 负责主功能` 等典型句可用；`主功能器件是核心芯片` 这类无位号句不会变成标签，解析失败并提示。
- **拒绝且不生成 JSON**：缺主功能表述；同组多个不同主功能表述（如 `主功能是A，其实是B`）；未知位号；位号同时被说成主功能器件和排除；同一分句混用两类器件线索；`board_function.confirmed.json` 不是 `revised` 或整板功能块没有不一致项；空原话。`parse-correction`/`correct --text` 只接受整板主功能更正，接口电源方向仍用 `corrections.json` 手写或后续扩展，规格数值仍手写 `requirements.json`。

## v0.25 补充约定（按需参考）

- **R-004 数值与搜索**：电阻值（含 `4.02k`、`4k02`）与 `min_ohm/max_ohm` 边界都用精确十进制有理数（`Fraction`）解析，4020Ω 三写法不与 4020 边界冲突；1.00–10.00kΩ 十进制步进输入无浮点误报。支路由直接两端电阻或“内部网表成员恰为相邻两只电阻”的任意长度串联链构成；迭代枚举全部源→目标简单路径（不是固定深度/32 条截断），8/9 长链与 33 条并联支路均计入。`PULLUP_MAX_PATHS/STEPS/EDGES` 预算耗尽时记 `unverified` 并保留已找到路径与原因，不能由此证明缺支路或等效值满足/违规。只检查相关路径上的 Value 冲突/装配状态；隔离网络中的无关电阻冲突只保留 project 全局提示，不降低本条可信度。
- **观察差异**：`observed` 上拉缺支路为 `missing_branch`；记录 `_from` 的位号/阻值与当前可信支路比较，阻值不同为 `value_changed`、支路组合不同为 `path_changed`；三者均属现状差异，不计入独立要求分母、不产生冲突/补件要求。
- **比较模式**：`--compare-observed` 只把 `params` 投影为 observed 上拉传入规则（其他参数段列入 `comparison.projection.ignored_sections` 并忽略，不能驱动 R-009/R-011 等规则）；含 required/混合条目或无 `--params` 直接拒绝。
- **独立要求绑定**：答卷 `requirements_digest` 与 `requirements_snapshot` 必须成对且一致；正式 `intent.json` 的已绑定要求被删改时 `review` 退出码 2，显式补充允许并记 `added`；`meta.input.params.requirements_binding` 是内容核验记录，与 `provenance` 的段来源独立。

## v0.24 补充约定（按需参考）

- **R-004 判定模型**：仅 `origin=required` 可产生规格冲突；`observed` 缺支路只记 `drift`（上次看见、本次未见，不推导补件）。直接两端电阻与“仅含私有中间节点（网表成员恰为相邻两只电阻）的串联电阻链”共同构成支路；单支路直接取解析值、多支路用 `Fraction` 精确并联比较（边界等值满足，不受倒数往返误差影响）；多端电阻缺内部配对、中间节点有分支/其它器件、DNP/0Ω/TBD 分别 `unverified` 并给出不同原因；并联观察 `_from` 合并列出全部电阻。
- **要求 ID 与关联**：每条结果带稳定 `requirement_id/observation_id`、`finding_ids/evidence_ids/unknown_ids`；同 ID 相同声明去重，同 ID 不同内容合并为一条 `unverified`（`versions[]`）交用户裁定。Netlist Error 门控下要求项统一 `unverified`（保留 `raw_calculation`），R-009 不受门控。

## v0.23 补充约定（按需参考）

- **上拉声明的 origin**：`pullups[]` 可带 `origin`（缺省 `required`）；自动意图派生条目为 `observed`（只记录现状、不得带阻值范围），`--requirements` 文件条目标 `required` 且必须保留原句 `quote`。R-004 对两种 origin 都运行一致性核对，但报告只把 `required` 计入「已核对要求」分母。
- **报告要求核对**：`summary.requirements` 给出 required 的 declared/assessed/satisfied/violated/unverified 与 observed_declarations；Markdown「## 设计要求核对（observed / required）」逐条列出状态、范围（支路+阻值/仅支路存在性）、原句与来源。`required=0` 时不得据此回答“本来应该有的上拉齐不齐”。

## v0.22 补充约定（按需参考）

- **更正重算与版本绑定**：`correct` 每次从未改动的工程事实 + 当前生效更正重算（`describe_facts(corrections=…)`），仅 `(interface, net)` 最新值生效；同批冲突值报错；`correction_history` 保留被覆盖记录（`superseded_by`）；输出后再改回输入的最终结构与直接输入一致；只改目标接口/电源轨的文字，其他接口不变。`answers.corrected.template.json` 与所有 `answers` 绑定 `hypothesis_revision`（工程摘要 + 生效更正 + 问题清单），旧/未绑定答卷被拒绝。
- **角色与轨道**：`+IN/-IN` 成对模拟输入 → 运放/比较器候选并反对功率通路；`REF*/ADR*/LM40*` 等型号线索 → 电压基准候选；仅 `IN/OUT` 且无使能脚/型号线索 → 不选中功率开关并写明证据不足；`VI/VO`、`IN/OUT` 按角色映射到 `vin_net/vout_net`。无源上拉分类复用电源轨表（`+3.3V`/`3.3V`/`3V3`/匿名供电网）。差分对 `USB_P/USB_N` 汇总为接口 `USB（候选，极性待核）`。
- **报告分栏**：`assessment` 分 `judged_object/known_result/system_impact/priority/evidence_strength/consequence/next_step`；确定性结论（含 P2 越界）为 `spec_conflict`，`inferred` 为 `risk_to_verify`，`INFO` 为 `observation`。

## v0.21 补充约定（按需参考）

- **结构化更正**：`confirm` 出现 `no/corrected` 时，`confirmation.status=revised`、`unresolved_blocks/unresolved_questions` 标注未解决块；此时 `intent` 拒绝（旧假设不能继续生成意图），`review --board-function` 仍可运行但只允许不带 `--params` 的工程级检查（R-001/002/003/018），报告标题为「功能假设（已答复，尚未达成一致）」。用 `correct` 提交结构化更正（`interface_power_direction`，保留 `quote` 原话、`source`、`target`、`value`），产出未确认的 `board_function.corrected.json`（含 `corrections_applied` 与影响摘要），必须再次 `confirm` 后才回到「功能假设（已达成一致）」并可继续 `intent`/`review --params`。无法解析的更正直接 `ok:false`（退出码 2），修订记录保持暂停。
- **意图分组**：数字/控制信号高电平按可观测拓扑分为 `connector_side`、`device_side_after_series`、`onboard_control_clock`、`other_signals` 组，逐组提问并列出全部网络；支持 `{"value":[lo,hi],"exceptions":{"NET":[lo,hi]},"unknown":["NET"]}`，组内例外/未知不得默认共用。
- **来源标注**：`intent.json` 的 `_generated` 记录 `section_sources/section_hashes/generated_params_sha256`；`review` 报告 `meta.input.params.provenance` 与「意图参数来源」章节逐段标注「工程观察 / 用户确认 / 外部补充」并给出改动摘要；手工扩展仍被接受，但被标为外部补充，不代表确认过的功能假设。
- **证据命名空间**：报告顶层 `evidence` 为 `E-xxx`，内嵌 `board_function` 证据为 `BF-E-xxx`，块/问题/答复/不一致项引用同步改写；引用单个编号时必须带上命名空间。报告 summary 增加 `triage`（明确规格冲突/待验证风险/观察、证据强度、待补未知项、下一步动作），finding 增加 `assessment{evidence_strength,consequence,next_step}`。
- **底面焊盘变换**：底面器件焊盘 `center + R(angle)·(local_x, −local_y)`（经 lceda-pro 4.1.128 对 Q1 三脚非对称封装顶/底面 × 0/90/180/270° 八组回读标定）；旧版把底面当顶面处理会让三脚器件两焊盘互换坐标并造成 R-018 假开路。
- **共线拆段**：R-025 物理形状不变时，编辑器中同一连续线段拆成 1/2/3/4… 段不影响拐角/幅度判定；合并仅在同一层、同宽、顶点度=2（无分叉/T 节点）且共线连续时进行，保留原始图元 ID/段索引映射；无可测支腿或仅有 1 对支腿无法判极差时记未知项。
