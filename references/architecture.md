# 架构与数据流（architecture）

## 一句话

**脚本负责“事实”，规则负责“判定”，宿主模型负责“解释与验证建议”**；三者产物分开存放、编号互引。

## 数据来源

`.eprj3` 是文件夹工程：`.esch2`（原理图页）、`.epcb2`（PCB）、`.epan2`（拼板）为逐行 JSON 记录流。

- 主干：Python 标准库直接读工程目录，产出 `facts`，无 GUI、无网络、可复现。
- 增强：`--drc` 把工程复制到临时目录，用 `lceda-pro` 无头会话取 PCB DRC 与逐页原理图 ERC；缺失时规则照跑，DRC 状态记为 `U-xxx`。

## 数据流

```
工程目录 .eprj3 + 索引 .eprj3      --params intent.json（可选）
   │  bdrc.records / bdrc.eprj3（只读）
   ▼
facts（bdrc facts --out out/facts）
   ├── project.json      # 名称、板/页/PCB 列表、文件清单、sha256、计数与冲突记录
   ├── components.json   # 位号、器件、料号、Value 及来源、封装、坐标/角度/面、引脚
   ├── nets.json         # 网络名 → [{designator, pad, pin, type}]
   └── geometry.json     # pads（变换后焊盘中心/尺寸/网络）、tracks、vias（含孔径/类型）、pours
   │  bdrc.schema / interval（输入契约与区间语义）
  │  bdrc.rules（纯函数，只读 facts、params 与 datasheet）
   ▼
hits + rule_unknowns（R-001 ~ R-018）  →  bdrc.report
   ▼
report.json / report.md（F/E/U 编号、覆盖表、验证清单）
```

## facts 结构（v0.6）

`project.json`（示例字段，AD5941-EIS）：

```json
{
  "name": "AD5941-EIS",
  "index_file": "AD5941-EIS.eprj3",
  "boards": [{"uuid": "...", "title": "Board1"}],
  "sheets": [{"uuid": "...", "title": "AD5941 Front End", "schematic": "Schematic1", "path": "sch/Schematic1/AD5941 Front End.esch2", "exists": true}],
  "pcbs": [{"uuid": "...", "title": "PCB1", "path": "pcb/PCB1.epcb2", "exists": true}],
  "pcb_files": ["pcb/PCB1.epcb2"],
  "files": {"AD5941-EIS.eprj3": "<sha256>", "pcb/PCB1.epcb2": "<sha256>"},
  "value_conflicts": [],
  "stats": {
    "components": 42, "nets": 36, "connected_pads": 128, "unconnected_pads": 20,
    "pad_rows": 148, "unresolved_pins": 0, "extra_pads": 0,
    "ignored_padnet_records": 0, "invalid_padnet_records": 0,
    "missing_padnet_fields": 0, "orphan_padnet_records": 0,
    "ignored_component_records": 23, "schematic_value_overrides": 0, "value_conflicts": 0
  }
}
```

`stats` 字段口径：
- `unresolved_pins`：焊盘号在符号引脚表中找不到、**且网络非空**的焊盘数（可能映射错误，需排查）。
- `extra_pads`：找不到符号引脚定义、但网络为空的焊盘（封装机械焊盘/屏蔽脚/TAB 等）。
- `ignored_padnet_records`：焊盘号为空的 `PAD_NET` 记录行（历史/原始记录），跳过不参与映射。
- `invalid_padnet_records`：`PAD_NET` 的 id 不是合法 JSON 数组/长度不足/焊盘引用不是字符串等无法解析的行。
- `missing_padnet_fields`：`PAD_NET` 记录缺少 `padNet` 字段的行；对应引脚 `net_known=false`，规则不把它当作显式未连接。
- `orphan_padnet_records`：`PAD_NET` 指向不存在的元件 id 的行。
- `ignored_component_records`：无属性或无位号的 `COMPONENT` 记录（占位/未放置）。
- `schematic_value_overrides` / `value_conflicts`：原理图实例 `Value` 覆盖的元件数 / 多页原理图同一位号取值冲突数（冲突项记入 `project.json.value_conflicts`，不应用覆盖）。

`components.json` 每项：

```json
{
  "designator": "U1",
  "device": "AD5941BCPZ",
  "manufacturer_part": "AD5941BCPZ",
  "supplier_part": "C503573",
  "value": null,
  "value_source": null,
  "symbol": "1d73814978be24e7",
  "footprint": "5d59ec90c91a80ee",
  "placement": {"x": 780, "y": 560, "angle": 0, "layer": "top"},
  "pins": [{"pad": "1", "pin": "RC0_2", "type": "Undefined", "net": "", "net_known": true}]
}
```

`value_source` 取值：`pcb_instance` / `device_default` / `schematic_instance` / `null`。

`nets.json`：`{"AVDD": [{"designator": "U1", "pad": "30", "pin": "AVDD", "type": "Undefined"}]}`。

## 解析要点

- 记录行：`{record}||{attrs}|`，无属性时为 `{record}|||`；`DOCHEAD` 开启新文档。
- PCB 文档（`docType=PCB`）：`COMPONENT` 提供坐标/角度/面；`ATTR` 提供 `Designator` / `Device` / `Footprint`，同一 `(parentId, key)` 取最大 ticket；`PAD_NET` 的 id 为 `["PAD_NET", 元件 id, 焊盘号, 引脚引用]`，`padNet` 为网络名。
  - 同一 `.epcb2` 内多个 `PCB` 文档会合并解析；`PAD_NET` 的 `padNet` 字段缺失与显式空值分开记账（`net_known`）。
- 器件元数据链：`Device`（uuid）→ `DEVICE` 文档的 `META.attributes`，含 `Symbol`、`Manufacturer Part`、`Supplier Part`、`Value`。
- 元件 `Value` 取值优先级：PCB `COMPONENT.attrs.attrs.Value`（`pcb_instance`）→ `DEVICE.META.attributes.Value`（`device_default`），再由原理图页实例 `ATTR Value` 覆盖（`schematic_instance`）。同一 `Value` 在多个原理图页取值冲突时不覆盖，记入 `project.json.value_conflicts`。
- 引脚名映射：`Symbol` → `SYMBOL` 文档的 `PIN` 记录 → `ATTR(key=Pin Number|Pin Name|Pin Type)`；以焊盘号等于引脚号匹配。匹配不到时 `pin` 为 `null`，按网络是否为空计入 `unresolved_pins` 或 `extra_pads`。
- 无属性或无位号的 `COMPONENT` 记录（未放置/占位）被跳过并计入 `ignored_component_records`。
- `PAD_NET` 焊盘号为空（`["PAD_NET", 元件id, "", 引用]`）视为历史/原始记录，计入 `ignored_padnet_records`（XL6019 工程实测 251 行）。
- 多 PCB 文件：空 PCB 文件被忽略；**只支持一个非空 PCB 板**，检测到多个非空 PCB 文件时直接报错（`multiple populated boards`），避免不同板同名网络被合并。
- 网表来自 PCB 侧 `PAD_NET`；原理图页只用于 `Value` 覆盖。`describe` 的角色候选（`device_roles[]`）对每颗 IC 保存 `support/oppose/selected`，`voltage_supervisor` 需复位类 + SENSE/CT/MR 等监控专用脚，`NRST+VDD` 不足以成立；MCU 线索（多 GPIO/调试/BOOT/时钟）作为反对证据；主器件排序不排除功率器件。接口信号角色用经串阻追踪到的远端引脚名；电源脚方向初始 `undetermined`。`geometry.json` 由 `bdrc.geometry` 抽取：`COMPONENT(x,y,angle,layerId)` + `FOOTPRINT.PAD` 局部坐标；顶层按 `center + R(angle)·(local_x, local_y)`，**底面按 `center + R(angle)·(local_x, −local_y)`**（经 lceda-pro 4.1.128 无头会话回读 Q1 三脚非对称封装顶/底面 × 0/90/180/270° 共 8 组焊盘坐标标定，2026-12-23；旧版按顶面处理导致底面三脚器件两焊盘互换并造成 R-018 假开路）；焊盘为旋转后轴向包围盒近似；`LINE` 记录若有 `id` 写入 `primitive_id` 供几何规则保留原始图元映射；`LINE`/`VIA`/`POUR` 解析记录属性；`POURED` 填充按 `["POURED", pourId]` 关联到 `POUR`，坐标单位为 0.01 inch（×0.254mm），`L`/`ARC` 命令解析为多边形环（ARC 以 ≤15° 弦采样），`fill:false` 描边片段保留为带宽度连接条；`VIA` 无起始/结束层字段，非 NORMAL 过孔类型使对应网络连通性记未知项。
- 多页原理图在 `project.json.sheets` 记录页清单与哈希，并抽取各页实例属性用于 `Value` 覆盖（冲突见上）。
- 实际解析过的工程：公开 fixture AD5941-EIS（42 元件 / 36 网络）、6 块 OSHWHub 外部验证板（25–101 元件，见 `docs/validation-boards.md`）以及本机 PromptBadge-32x8（四页，338 元件 / 112 网络，仅本地冒烟）；上述工程 `unresolved_pins` 均为 0。

## 参数文件（--params）

`review --params <file.json>` 读入设计意图，顶层为对象：

```json
{
  "pullups": [{"net": "CS#", "rail": "IOVDD", "min_ohm": 1000, "max_ohm": 10000}],
  "rails": {"3V3": {"voltage_v": [3.135, 3.465]}},
  "states": {"startup": {"3V3": "on", "1V8": "off"}},
  "signals": {"SIG": {"high_v": [3.0, 3.465]}},
  "roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"}},
  "injection_checks": [{"victim": "U2.5", "off_voltage_v": [0, 0.3], "driver_voltage_v": [3.0, 3.3], "total_resistance_ohm": 100}],
  "interlocks": [{"pg": "U1.PG", "en": "U2.EN"}],
  "rc_models": [{"target": "U1.NRST", "resistor": "R2", "capacitor": "C1", "vstep_v": [3.135, 3.465], "vth_v": [0.5, 1.2], "min_release_ms": 1.0}],
  "protection": [{"net": "VBUS", "entry": "J1.VBUS", "victim": "U2.VBUS", "device": "D1", "pulse": "8/20us", "peak_a": 5}],
  "timing": {"3V3.valid_ms": [1, 2]},
  "sequence_requirements": [{"first": "3V3", "second": "1V8", "min_delay_ms": 1.5}],
  "power_budget": {"3V3": {"source": "U3", "loads_ma": {"U1": [50, 100]}, "reserve_ratio": 0.2, "complete": true}},
  "geometry": {"decap_max_mm": 2.0, "thermal_via_min": 4}
}
```

完整字段示例见 `examples/constraints.example.json`（数值均为演示）。

- `pullups` 必须是数组；每项必须是对象；`net`、`rail` 必须是非空字符串；`min_ohm` / `max_ohm` 若给出必须为正的有限数值且 `min_ohm ≤ max_ohm`。违反任一条件返回 `{"ok": false, "error": "..."}`，退出码 2。
- CLI 会把参数文件路径与 sha256 写入内部 `_meta`，R-004 的 finding 证据会引用参数文件路径与 `pullups[i]` 声明摘要。
- 内容级问题（`net` 或 `rail` 不在网表、电阻 `Value` 无法解析、0Ω 无法算等效阻值）进入未知项，不产生 finding。
- 未提供 `pullups` 或未传 `--params`：R-004 输出一条规则级未知项（`about=R-004`）。

## 模块职责

| 文件 | 职责 |
| :--- | :--- |
| `scripts/beyond_drc.py` | CLI：`facts` / `review`（含 `--params` / `--datasheet` / `--drc`），只读输出目录校验、参数校验、DRC 先行的 Netlist 门控、JSON 输出、错误码 |
| `scripts/bdrc/records.py` | 记录流解码、`DOCHEAD` 分段 |
| `scripts/bdrc/eprj3.py` | 工程索引解析、PCB 事实抽取、Value 来源/冲突、facts 写盘 |
| `scripts/bdrc/schema.py` | `--params` 全量 schema 校验（类型/必填/有限值/区间顺序/枚举/引用格式），错误路径精确到字段 |
| `scripts/bdrc/interval.py` | 区间归一化（拒绝逆序/非有限）与 `compare_upper/compare_lower` 判定语义 |
| `scripts/bdrc/rules.py` | 规则规格 `RuleSpec`、`validate_params`（委托 schema）、R-001 ~ R-018、事实强度门控 `_apply_fact_quality/_fact_blockers`、阻容解析、规则级未知项、`rule_configured`/`run_rules` 状态 |
| `scripts/bdrc/datasheet.py` | `datasheet_facts.json` v1/2/3 加载、显式 kind（缺失为 unspecified）、属性/单位/区间值域校验、1 与 1.0 归一签名、pin 精确匹配与冲突检测 |
| `scripts/bdrc/io_guard.py` | 只读输出守卫（工程内输出/符号链接/输出文件回指工程一律拒绝），CLI/模板/基准工具共用 |
| `scripts/bdrc/geometry.py` | 离线焊盘坐标变换与旋转后轴向尺寸、走线/过孔/覆铜边界与 POURED 填充（自适应 ARC 采样、描边）抽取、重复/不完整焊盘记账 |
| `scripts/bdrc/copper.py` | 铜连通图（同网同层接触建边、通孔/过孔跨层、Union-Find）、焊盘/覆铜多边形布尔与孔洞奇偶、代表点最短路 |
| `scripts/bdrc/report.py` | 编号分配（顶层 `E-` / 功能假设 `BF-E-` 命名空间）、证据/未知项去重、DRC 状态段、triage 与 finding assessment、更正记录与参数来源、JSON 与 Markdown 渲染 |
| `scripts/bdrc/cli_drc.py` | `--drc`：临时副本 + 无头会话逐文档执行 DRC/ERC；`summarize_drc` 完整性判定 |

## 规则契约

- 规则函数签名 `rule_xxx(facts, params=None) -> (hits, unknowns)`；只读 facts 与 params，不读工程文件。
- hit 字段：`rule`、`cls`、`severity`、`channel`、`claim`、`impact`、`verify`、`evidence[]`、`unknowns[]`。
- 证据项：`source`（依据文件相对路径，参数证据为 `--params` 文件路径）、`locator`、`excerpt`；R-004 的电阻证据包含 `Value` 与 `value_source`，参数证据包含 `pullups[i]` 与参数文件 sha256 前缀。
- 规则级未知项：`{"missing": ..., "how_to_get": ...}`，由 `run_rules` 自动补 `about=规则号` 后并入报告。
- 新规则须同时在 `tests/test_rules.py` 提供正例与负例，并在 `references/failure-taxonomy.md` 登记映射。

## DRC 取证（--drc）

- 只读保证：工程先 `copytree` 到临时目录（忽略 `.git`），用绝对路径 `lceda-pro open --headless true` 打开副本；结束后 `session close --session <id> --destroy`。原工程不被打开。
- 接口：`dmt_Project.waitForReady()` 轮询就绪 → `dmt_Pcb.getAllPcbsInfo()` → 逐个 `openDocument` + `waitForDocumentReady` + `pcb_Drc.check(true,false,false)` + `pcb_Drc.getDrcResult()`；`dmt_Schematic.getAllSchematicsInfo()` → 逐页 `openDocument` + `sch_Drc.check(true,false,true)`（返回非数组视为错误）。
- JS 返回原始明细与 `expected: {pcb, sch_pages}`；Python `summarize_drc` 重新计算权威摘要并校验完整性：
  - 预期 PCB 文档数/原理图页数必须与实际返回条目数一致；
  - 每个 PCB 必须 `passed === true`、无 `error`、`result.totalCount` 为整数且与 `state` 不矛盾；
  - 每页原理图必须无 `error` 且 `counts.fatalError/error/warn` 为整数；
  - 任何不满足都会进入 `summary.issues`，`complete=false`、`all_green=false`，并在报告中新增一条未知项。
- `summary.all_green = complete && pcb_passed && pcb_violations == 0 && sch_errors == 0`；`all_green=false` 时 verdict 强制 `review_required`。`sch_warn` 仅计数与列规则名。
- 结果：`meta.external.drc = {version, expected, pcb[], sch[], summary}`；`summary.drc` 保留 `all_green / complete / pcb_passed / pcb_violations / sch_errors / sch_warnings / issues / lceda_pro_version`。
- 缺 `lceda-pro`、打开失败、会话超时（默认 300s，invoke 预算 270s）均抛 `ProjectError`，由 CLI 转为 `{"ok": false, "error": ...}` 退出码 2。

## 确定性约定

- Python ≥ 3.10，仅标准库。
- 相同输入与版本 → 相同输出；唯一变化字段是 `meta.generated_at`（以及 `--drc` 的外部编辑器结果顺序）。
- 排序：元件按自然序（`C2 < C10`），网络按字典序，发现按 `severity → rule → claim`（`P0 < P1 < P2 < INFO`）。
- 输出行尾为 `\n`，JSON 缩进 2、`ensure_ascii=False`。

## v0.21 数据流补充

- `confirm` 产出 `confirmation.status=revised` 时写 `unresolved_blocks/unresolved_questions`，每个 mismatch 带 `status="unresolved"`。
- `correct` 读 revised 确认文件与 `corrections.json`，在内存中改写接口/块/电源树/问题，输出未确认的 `board_function.corrected.json`（`confirmed=false`）；`prior_confirmation` 保存修订前摘要与不一致项，`corrections_applied` 保存 `K-xx` 原话/对象/字段/来源/结果。再 `confirm` 后 `corrections_applied` 随文件保留，`confirmation.after_corrections=true`。
- `intent` 生成的 `intent.json` 在 `_generated` 保存 `section_sources/section_hashes/generated_params_sha256`；`review` 加载时用 `analyze_params_provenance` 对照生成摘要，把改动/新增段标为外部补充，写入 `meta.input.params.provenance` 与 Markdown「## 意图参数来源」。
- `corner._merge_collinear`（R-025）：按同层同宽、顶点度=2、共线连续合并线段，合并结果带 `source_indexes/source_ids`；拆段不影响拐角/幅度结果。无可测支腿/仅 1 对支腿时产生动态未知项。

## v0.22 数据流补充

- `describe_facts(facts, input_display, corrections=...)` 可接受当前生效的结构化更正列表；电源轨来源/类别、滤波链、接口电源方向与标签、标题、块语句、问题与未知项在同一次生成中派生，不修改 `facts`。
- `apply_corrections` 以 `correction_history`（含 `superseded_by`）保留历史、以 `active_corrections/corrections_applied` 保存唯一生效值；每次输出都重新执行 `describe_facts`，并重算 `hypothesis_revision`。
- `answers_template` 与 `apply_answers` 校验 `hypothesis_revision`，防止旧答卷确认新版问题。
- `analyze_params_provenance` 在 CLI 写入运行元数据 `_meta` 之前调用；整体摘要与分段共用 `_business_payload`（排除 `_*` 和 `schema_version`）。
- `corner._merge_collinear` 逆向遍历恢复正序时使用原始 `entry_end`，任意记录顺序/端点方向表示下几何结果一致。

## v0.23 数据流补充

- `intent.normalize_requirements` 校验独立规格文件（原句必填、边界正数、未知字段拒绝）；`build_intent_plan(facts, bf, requirements=None)` 输出 `required_pullups/observed_pullups`，合并时两类条目各自保留 origin，不互相覆盖。
- `rules.rule_pullup_network` 把每条上拉 outcome（origin/scope/status/detail/quote/source）写入 `facts["_evaluations"]["pullups"]`；`report._requirements_summary` 汇总为 `summary.requirements` 并渲染 Markdown 章节，只把 required 计入已核对分母。

## v0.24 数据流补充

- `origins.normalize_declared_origins(params)` 在 `run_rules` 入口执行：清空上一轮 `facts["_evaluations"]`、迁移/标注来源、生成稳定要求/观察 ID、去重与冲突合并；规则只看到规范化副本，不改写输入文件。
- `report._finalize_requirement_outcomes` 在派生汇总前应用 Netlist Error 门控并登记 outcome 证据与 `finding_ids/evidence_ids/unknown_ids` 链接；`summary.requirements` 的最终状态、Markdown 与 CLI 摘要使用同一份最终结果。
- `intent` 草案/答卷/正式产物绑定 `requirements_digest/requirements_snapshot`；`beyond_drc.py review` 对带 `_generated` 的 params 强制校验 `project_digest`，`--compare-observed` 只允许纯 observed 漂移对比。

## v0.25 数据流补充

- `rules._parse_observed_sources/_observed_drift_change` 按 `_from` 位号/阻值对照当前可信支路派生 `drift_kind`；`parse_resistance_exact` 与 `_parse_bound` 全程使用 `Fraction`，不经过二进制浮点。
- `rule_pullup_network` 以迭代替换递归固定深度/32 路径限制，枚举目标可及的全部简单路径，并检查私有中间节点；`PULLUP_MAX_PATHS/STEPS/EDGES` 超限时返回 `unverified`（保留 `paths`）。`run_rules` 把 R-004 的 outcomes、来源规范化信息与比较上下文附着到本轮 `rule_runs[].evaluations`；`report._requirements_summary` 按传入 `runs` 读取，不依赖 `facts` 的可变 `_evaluations`。
- `origins.compare_observed_projection` 在 CLI 执行规则前把比较输入限制为 observed 上拉并生成忽略段清单；`origins.verify_generated_requirements` 在 CLI 来源核验阶段比对正式意图的规格快照与当前 required 子集（删改拒绝、显式新增记录）；`summary.requirements.binding` 与 `meta.input.params.requirements_binding` 同源。

## v0.26 数据流补充

- `describe_facts(facts, input_display, corrections, focus_rules, target_nets)`：反馈脚网络（`FB/VFB/ADJ`）驱动 `passives.feedback_dividers` 分类；`focus_rules` 经 `RULE_FOCUS_AREAS` 选出相关块与问题，`target_nets` 解析网络名/`位号.引脚`/唯一引脚名并生成 `confirmation_scope.target_facts`；`board_main_function` 更正重写 `main_function`/标题与整板块证据但不改动其他事实段。
- `apply_corrections` 保留 `confirmation_scope` 重算，比较新旧问题块/claim 生成 `carried_over_answers/affected_questions`；`apply_answers` 合并携带答案并记录 `confirmation.scope/partial`；`answers_template` 只列受影响问题。
- `intent.build_intent_plan` 通过 `focus_rules_from_bf/focus_intent_kinds` 过滤数值问题并按 `confirmation_scope.target_nets` 过滤 observed 上拉；`rules.run_rules(only_rules=...)` 将范围外规则标 `out_of_scope`（R-004 范围外时消耗空评估状态）；`report.build_report/render_markdown` 展示局部范围、目标网络连接事实与 `rules_out_of_scope`。

## v0.27 数据流补充

- 新增 `scripts/bdrc/nl_correct.py`（仅依赖标准库与 `describe` 的校验辅助）：`parse_main_function_text(text, known_designators)` 是纯函数（不读文件），按分句→线索分类→主功能标签（identity 优先于 purpose，否定/对比/未解析分别处理）→位号规范化与冲突检查产出解析结果；`build_main_function_correction_doc(bf, text)` 校验 `bf` 为 revised、定位整板功能块与对应 mismatch，组装并 `_validate_correction_doc` 校验完整的绑定 `corrections_doc`；失败抛 `ValueError`（不返回半成品）。
- `beyond_drc.py`：`parse-correction` 只调用解析并把 `corrections_doc` 放 stdout，`--out` 写 JSON 文件前走 `ensure_output_safe`；`correct --text` 复用同一解析函数，应用成功后把绑定 JSON 写入输出目录 `corrections.nl.json`，不改变原有 `--corrections` 应用/重算/只重问受影响问题链路；`apply_corrections` 与 `describe_facts` 未改动。
