# 输出契约（output contract）

## 编号

| 前缀 | 含义 | 例子 |
|---|---|---|
| `FC-xx` | 失效类 | `FC-P05` |
| `R-xxx` | 规则 | `R-001` |
| `F-xxx` | 发现 | `F-001` |
| `E-xxx` | 证据 | `E-001` |
| `U-xxx` | 未知项 | `U-001` |
| `B-xx` | 功能假设块（`describe` 产物 `board_function.json`） | `B-01` |
| `C-xx` | 功能假设待确认问题（`describe` 生成，`confirm` 收集答复） | `C-01` |
| `M-xx` | 功能假设不一致项（报告「功能假设」段内，引用 `C-xx`） | `M-01` |
| `K-xx` | 结构化更正记录（`correct` 产物 `corrections_applied[]`，关联 `C-xx/B-xx`） | `K-01` |

- 编号在一次报告内唯一，Markdown 与 JSON 共用同一组编号（`B-/C-/K-` 属于功能假设文件，`M-` 只在 report 中按顺序编号）。
- **证据命名空间（v0.21）**：报告顶层 `evidence[]` 仍为 `E-xxx`；内嵌 `board_function` 段的证据统一改写为 `BF-E-xxx`（块/问题/答复/不一致项的引用同步改写）。摘要引用单个编号必须带命名空间，不能混用。
- `E-xxx` 字段：`source`（工程依据文件的相对路径；R-004 的参数依据为 `--params` 文件路径）+ `locator` + `excerpt`。
- 同一证据可被多条 finding 引用；每条 finding 至少关联 1 条证据。
- `unknowns[].about` 必填：关联的规则号（`R-001`…）或 `project`（如 DRC 未提供/取证不完整）。

## 通道

| channel | 含义 | 出现在 finding |
|---|---|---|
| `deterministic` | 规则从事实与参数直接算出 | 是 |
| `inferred` | 基于事实的推断，`claim` 以“待验证”开头 | 是 |
| `unknown` | 数据不足，不形成 finding，只进 `unknowns` | 否 |

## severity

| severity | 含义 |
|---|---|
| `P0` | 阻断：可能损坏器件或无法工作，证据充分 |
| `P1` | 严重隐患：已声明的要求被违反，或明确缺失 |
| `P2` | 提示：需要核对的事项 |
| `INFO` | 观察：结构性事实，本身不要求动作 |

severity 由规则定义，不由模型调整。

## verdict 语义

只有两种 verdict：

- `review_required`：存在至少一条 `P0/P1/P2` finding，或 `summary.drc.all_green=false`（含 DRC 取证不完整），或 `summary.board_function.status="revised"`（用户确认时否定了功能假设的某些条目，尚未达成一致）。
- `no_finding_within_scope`：以上都不成立；报告可能仍含 `INFO` 观察项与未知项，需与覆盖表一并阅读。
- `revised` 状态下：`intent` 拒绝生成；`review --board-function <revised>` 不带 `--params` 仍可运行（只执行工程级规则 R-001/002/003/018），报告标题为「## 功能假设（已答复，尚未达成一致）」并列出 `unresolved_blocks`；带 `--params` 一律 `ok:false`（退出码 2），旧意图不得继续生效。`confirmed` 时标题为「## 功能假设（已达成一致）」。

输入无法解析（工程缺失、格式错误、参数非法、DRC 调用失败、`--board-function` 未确认或与工程不符、`revised` 仍携带 `--params`、更正文件无法解析）时 CLI 返回 `{"ok": false, "error": "..."}`、退出码 2，不生成报告，因此不存在第三种 verdict。

## report.json

```json
{
  "schema_version": "1.1",
  "meta": {
    "skill": "beyond-drc",
    "skill_version": "0.15.0",
    "generated_at": "2026-12-16T16:20:00+08:00",
    "command": "python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --out out/review",
    "input": {"path": "tests/fixtures/AD5941-EIS", "hashes": {"pcb/PCB1.epcb2": "<sha256>"}, "params": {"path": "examples/public-case/intent.json", "sha256": "<sha256>"}, "datasheet": null, "board_function": {"path": "out/describe/board_function.confirmed.json", "sha256": "<sha256>", "confirmation_digest": "sha256:<64 hex>", "status": "confirmed"}},
    "external": {"lceda_pro": null, "drc_log": null, "drc": null}
  },
  "summary": {
    "verdict": "review_required",
    "counts": {"P0": 0, "P1": 0, "P2": 1, "INFO": 2, "findings": 3, "unknowns": 5},
    "drc": null,
    "board_function": {"confirmed": true, "status": "confirmed", "digest": "sha256:<64 hex>", "blocks": 10, "mismatches": 0},
    "coverage": {
      "rules_total": 18,
      "rules_configured": 5,
      "rules_executed": 5,
      "rules_evaluated": 5,
      "rules_abstained": 0,
      "rules_not_configured": 13,
      "rules_with_findings": 4,
      "rules_with_unknowns": 3,
      "components": 42,
      "nets": 36
    }
  },
  "board_function": {
    "present": true, "confirmed": true, "status": "confirmed", "digest": "sha256:<64 hex>",
    "headline": "AD5941BCPZ（U1）核心板：接口 2 个（J1 电极/模拟；J2 SPI/复位/GPIO/电源输入），供电轨 AVDD/DVDD/IOVDD（另 4 个内部/基准轨），时钟 1 个（16MHz）",
    "blocks": [{"id": "B-01", "area": "topology", "title": "整板功能", "statement": "...", "channel": "inferred", "confidence": "medium", "evidence": ["E-027"]}],
    "questions": [{"id": "C-01", "block": "B-01", "question": "整板功能：我读作「…」——这与你的设计意图一致吗？", "claim": "...", "evidence": ["E-027"]}],
    "answers": [{"question": "C-01", "block": "B-01", "claim": "...", "answer": "yes", "correction": null, "evidence": ["E-027"]}],
    "mismatches": [],
    "unknowns": [],
    "evidence": [{"id": "E-001", "source": "pcb/PCB1.epcb2", "locator": "网络 DVDD: C1.2, U2.5, …", "excerpt": "net DVDD nodes=11"}]
  },
  "rule_runs": [
    {"rule": "R-001", "class": "FC-P05", "title": "供电网络上没有跨接至地的电容", "findings": 0, "unknowns": 1, "configured": true, "status": "evaluated"},
    {"rule": "R-014", "class": "FC-P01", "title": "电源轨负载预算超出降额后输出能力", "findings": 0, "unknowns": 0, "configured": false, "status": "not_configured"}
  ],
  "missing_inputs": [
    {"rule": "R-014", "target": "project", "field": "params.power_budget + datasheet_facts.json", "reason_code": "r-014.not_configured", "need": "params.power_budget + datasheet_facts.json", "how_to_get": "声明逐轨负载预算（complete=true）并补充稳压器输出电流手册事实"}
  ],
  "next_questions": [
    {"id": "Q-001", "rule": "R-014", "target": "project", "field": "params.power_budget + datasheet_facts.json", "reason_code": "r-014.not_configured", "question": "请提供 params.power_budget + datasheet_facts.json：声明逐轨负载预算（complete=true）并补充稳压器输出电流手册事实", "how_to_get": "..."}
  ],
  "findings": [
    {
      "id": "F-001",
      "fingerprint": "sha256:<16 hex>",
      "target_key": "D:U2|P:4",
      "reason_code": "floating_control_pin.inferred",
      "rule": "R-002",
      "class": "FC-P03",
      "severity": "P2",
      "channel": "inferred",
      "claim": "待验证：控制类名称候选引脚 U2.CT（焊盘 4）所在焊盘未连接任何网络（引脚方向未判定），是否允许悬空需查手册",
      "evidence": ["E-001"],
      "unknowns": ["U-003"],
      "impact": "...",
      "verify": "...",
      "suggestion": {"action": "review_pin_termination", "requires_confirmation": true, "note": "只读建议..."}
    }
  ],
  "unknowns": [
    {"id": "U-003", "about": "R-002", "target": "U2", "field": "pin", "reason_code": "r-002.missing_fact", "missing": "...", "how_to_get": "..."}
  ],
  "evidence": [
    {"id": "E-001", "source": "pcb/PCB1.epcb2", "locator": "位号 U2 / 焊盘 4 / 引脚 CT / 网络 (未连接)", "excerpt": "PAD_NET designator=U2 pad=4 pin=CT net="}
  ]
}
```

- `schema_version`：报告结构版本（当前 `"1.1"`；v1.0→1.1 增加 `next_questions`、finding `target_key/reason_code`、unknown `target/field/reason_code`，并改变指纹为结构身份）。
- `rule_runs[].configured` 表示所需输入是否提供；`status`：`not_configured`（未配置，规则不执行、不产生发现/未知项）、`evaluated`（已检查且无发现）、`evaluated_with_unknowns`（有发现，或已检查但仅剩固定/残留未知项：R-001 固定去耦容值范围说明、R-016 过孔层跨度说明、R-012/R-013 几何入口顺序残留说明）、`abstained`（有输入但无任何 finding，且所有未知项均为动态缺失/弃判）。项目型规则 R-001/002/003/018 恒为 configured。
- `findings[].fingerprint`：`sha256:<16 hex>`，由 `rule` 与 `_stable_tokens`（位号 `D:`、焊盘 `P:`、网络 `N:`、手册事实 `DS-*`、去掉数组下标的参数定位 `L:`）规范化 JSON 计算；不含来源文件路径、数组下标、文案、严重度与 F 编号。`target_key` 是这些结构 token 的拼接；`reason_code` 为 `<规则语义>.<violation|inferred>`（规则语义表在 `report.py::RULE_REASON_CODES`）。`suggestion` 仍为只读方向 `{action, requires_confirmation:true, note}`。
- `unknowns[]`：除 `id/about/missing/how_to_get` 外有 `target`（尽量提取位号或 about）、`field`（反引号/属性名/参数路径）、`reason_code`（`<rule>.<missing_fact|conflict|reference_mismatch|missing_input|non_guaranteed_fact|unverified_condition|unknown>`）；去重键为 `(about, missing, how_to_get)`。
- `next_questions[]`：由 `missing_inputs` 与 `unknowns` 合并生成 `Q-xxx`，字段 `{id, rule, target, field, reason_code, question, how_to_get}`；Agent 可直接按问题向用户收集参数/手册事实。
- **v0.26 功能版字段**：`describe` 增 `passives.feedback_dividers[]{designator,value,feedback_net,other_net,side(ground|rail),purpose="feedback_divider",feedback_pins[]}`、开关器件 `sw_net/output_trace{from,inductor,to,evidence}`、`main_function{label,inferred_label,source,correction_id,devices,quote,note?,evidence?}`、`confirmation_scope`（rule_focus 时 `{mode,rules,rule_areas,target_nets,target_facts[]{requested,net,resolved_via,pins[],resistor_connections[]{designator,value,other_net,to(ground|rail|feedback|signal)},rail_candidates[],evidence[]},in_scope_blocks,out_of_scope_blocks,required_questions,skipped_questions,partial:true,whole_board_confirmed:false,label,note}`；每块 `confirmation_scope=in_scope|out_of_scope`）。`answers.template.json` 增可选 `confirmation_scope`（范围摘要）与 `carried_over[]{question,block,answer,claim,reason}`；更正后的模板 `answers` 只含 `affected_questions`，`carried_over` 列沿用项。`confirm` 记录 `confirmation.scope/partial`；确认答案可含 `carried_over:true`（沿用上次确认）。`review`/`run_rules(only_rules)`：范围外规则 `status="out_of_scope"`、`configured=false`、不计入 `missing_inputs/next_questions`；`summary.coverage.rules_out_of_scope`；`summary.board_function` 增 `partial/scope_rules`；报告 `board_function` 段增 `main_function/confirmation_scope/carried_over_questions`；Markdown 标题为「## 功能假设（局部范围已确认：R-xxx；不代表整板）」并展示目标网络连接事实与范围约束。`intent.draft.json._scope/_generated.scope` 记录范围；范围化 `intent` 只保留相关数值问题与目标网络 observed 上拉。`corrections_applied[]` 对 `board_main_function` 记 `{kind,target:{field:"main_function"},value:{main_function,devices,note?},field:"summary.main_function",result{interface:null,field,label_before,label_after,devices,quote},...}`；增量字段 `carried_over_answers[]{question,block,answer,correction,claim,carried_from_digest,reason}`、`affected_questions[]`，`impact` 增 `main_function{before,after,devices}` 与携带/受影响问题列表。
- `summary.requirements`（v0.25）：在 v0.24 基础上增 `binding`（`meta.input.params.requirements_binding` 同源；`{bound, verified, snapshot_count, current_required, removed[], changed[], added[], snapshot_ids[], snapshot_digest, declared_digest, summary}`，旧版无快照时 `bound=false, verified=null`）、`sections.pullups.observed_items[].drift_kind ∈ {missing_branch,value_changed,path_changed}`、`observed_drift[]` 增 `drift_kind/observed_recorded/equivalent_ohm`、`sections.pullups.observed_drift_kinds{missing_branch,value_changed,path_changed}`；`comparison` 增 `mode/mode_label/projection{sections,entry_count,ignored_sections,ignored_field_counts}/note`，比较模式实际传入规则的参数仅有 observed 上拉。`summary.requirements` 最终条目仍按内部门控状态派生；运行态来自该轮 `rule_runs[].evaluations`（见下），两轮执行后逆序渲染互不影响。
- `summary.requirements`（v0.24）：在 v0.23 字段基础上新增 `scope:{rules:["R-004"],sections:["pullups"],note}`、`observed_drift_count`、`observed_drift[]`、`origin_notes:{generated,skill_version,migrated_observed,legacy_handwritten_required,manual_extension_required,explicit,deduplicated,conflicts}`、`comparison`（`--compare-observed` 时含前后 project_digest，否则 null）；`sections.pullups.observed_items[]` 状态可为 `drift`（上次看见、本次未见）；`items[]`（required）增 `requirement_id`、`origin_basis`、`reason`、`evidence_valid`、`raw_calculation:{status,detail}`、`paths[]`、`equivalent_ohm`、`finding_ids[]`、`evidence_ids[]`、`unknown_ids[]`（`status` 仍为 `satisfied/violated/unverified`；冲突版本带 `versions[]`）。Netlist Error 门控下所有 required 项最终为 `unverified`、`evidence_valid=false`、`reason=netlist_error_gate`，`raw_calculation` 保留原判定；计数满足+违规+缺证据=声明数。Markdown 单边边界显示 `≤`/`≥`，条目附 ID 与关联发现/证据/未知项。
- `summary.requirements`（v0.23）：`{required_declared, required_assessed, required_satisfied, required_violated, required_unverified, observed_declarations, coverage:{assessed,declared,ratio}, sections:{pullups:{required_total, required_assessed, required_satisfied, required_violated, required_unverified, observed_declarations, items[], observed_items[]}}, note}`。分母只计 `origin=required` 的独立声明；`required_assessed = satisfied + violated`（`unverified` 单列，不计入分子）；`observed_declarations` 只记录工程现状，不计入分母。`items[]` 含 `{section,index,net,rail,origin,scope,status,detail,min_ohm?,max_ohm?,quote?,source?,_from?}`，`status` 为 `satisfied/violated/unverified`，`scope` 为 `branch_only/branch_and_range`；`required=0` 时 `note` 明示只核对现状/拓扑一致性，不能回答“本来应该有的上拉是否齐全”。Markdown 对应章节 `## 设计要求核对（observed / required）`。
- `coverage` 与 `missing_inputs`：`rules_executed` 只统计 configured 规则；`missing_inputs[]` 含 `target/field/reason_code/need/how_to_get`。`rules_with_findings` / `rules_with_unknowns` 分别统计有发现、含未知项的规则数。
- `meta.input.params` / `meta.input.datasheet`：未提供时为 `null`；提供时记录路径、sha256（datasheet 另含 `schema_version` 与事实条数）。
- `meta.input.board_function`：未传 `--board-function` 时为 `null`；传了则记录确认文件路径、sha256、`confirmation_digest` 与 `status`。`board_function` 顶层段未传时为 `null`；传了则内嵌 `headline/agreed/status/digest/blocks/questions/answers/mismatches/unknowns/evidence/corrections_applied/unresolved_blocks/unresolved_questions/prior_confirmation/after_corrections`。**证据编号统一为 `BF-E-xxx`**（与顶层 `E-xxx` 永不重叠）。
- `meta.input.params.provenance`：由 `intent` 生成的 params 含 `_generated.section_sources/section_hashes/generated_params_sha256`；加载时先对业务参数计算（运行元数据 `_meta`/`_*` 与 `schema_version` 不参与摘要），再输出 `{generated, verified, sections:[{section,source,verified,expected_sha256,actual_sha256}], sections_declared, modified_sections, added_sections, removed_sections, summary}`。全跳过且没有任何业务段时 `verified=true, sections_declared=[]`。手工新增/改动的段标为「外部补充（手工改动/手工添加，未由确认文件生成）」，手写无 `_generated` 的 params 全部标「外部补充」。手工扩展仍被接受，但报告「## 意图参数来源」章节与 `summary` 会给出改动摘要。
- DRC 联合门控：`summary.drc.netlist_errors` 统计全部 PCB 违规中的 `Netlist Error` 数；发现 Netlist Error 时除 R-009（仅依赖时序参数）外的原 deterministic finding 降级：P0/P1/P2→`P2 inferred`、INFO 保留 INFO 但 channel→inferred，claim 加“待验证（DRC 报 Netlist Error…）”，并追加 `about=project` 未知项。`not_configured` 规则不执行，也不产生 R-004 等“未提供参数”未知项。
- 手册事实强度：`kind="guaranteed"` 且无未核验环境条件才可支撑 P0；`typical` 降 `P2 inferred`；`recommended/assumed/unspecified` 或条件无法核验把 P0 降为 `P1 inferred`，并在 claim 标注事实 ID 与阻塞原因。缺失 `kind` 按 `unspecified` 处理。
- `meta.command` 记录实际复核命令（含 `--params`、`--datasheet`、`--out`、`--drc`、`--drc-all-violations`；含空格路径加双引号）。

## 功能假设文件（`describe` / `confirm` 产物）

`python scripts/beyond_drc.py describe <工程> --out out/describe` 写出 3 个文件：

- `board_function.json`：`{schema_version:"1.0", kind:"board_function_hypothesis", skill_version, project:{name,path,digest}, confirmed:false, confirmation:null, summary:{headline,blocks,inferred_blocks,deterministic_blocks,components,nets,core_ics,external_rails,internal_rails}, blocks[], questions[], power:{devices,rails,filter_chains}, interfaces[], clocks[], control_nets[], passives:{pullups,pulldowns,series}, protection:{candidates}, differential_pairs[], unknowns[], evidence[]}`。全部由工程文件推出，不使用 `--params` / `--datasheet`；`project.digest` 是工程名+工程文件 sha256 表的摘要，用于发现工程被改动。
- `board_function.md`：同一内容的可读版（一句话、模块假设、电源树表、接口与信号路径表、控制网络与时钟、未知项、需要用户确认的问题或确认记录/不一致项、证据索引）。
- `answers.template.json`：`{schema_version, project:{name,digest}, hypothesis_revision, answers:{"C-01":{"answer":"","correction":""},…}, _status:"unconfirmed_template", _note}`。`hypothesis_revision = sha256(canonical{project.digest, headline, 生效更正(id,target,value), questions(id,block,claim)})`，绑定本轮问题版本；必须逐条填写并删除 `_status` 后才能提交。

`confirm <board_function.json> --answers answers.json [--out DIR]`：校验 `answers` 全部问题已答、`answer ∈ {yes,no,corrected}`、`corrected` 必须带 `correction`，写出 `board_function.confirmed.json` 与 `board_function.confirmed.md`：

- `confirmed:true`，`confirmation:{status:"confirmed"|"revised", answered, answers:[{question,block,claim,answer,correction,evidence}], mismatches:[{question,block,claimed,answer,correction,evidence,suggested_checks[]}], digest}`；`status="revised"` 当且仅当至少一条答复为 `no/corrected`。
- `confirmation.digest = sha256(canonical{project.digest, headline, blocks(id,title,statement,channel), questions(id,block,claim), answers(question,answer,correction)})`；`review --board-function` 会重算该摘要，确认后改动任何断言/答复都会被拒绝（`ok:false`，退出码 2）。
- 门控：`review --board-function` 只接受 `confirmed:true`、摘要一致且 `project.digest` 与当前工程一致的确认文件；`confirmed:false`（`describe`/`correct` 未再确认文件）或工程已改动的文件一律 `ok:false` 退出码 2，不生成报告。`status=revised` 可进入报告但不带 `--params`（只跑工程级规则）；带 `--params` 一律拒绝。不带 `--board-function` 的 `review` 行为与旧版一致。

### v0.21 补充：未解决块、结构化更正与重新确认

- `describe` 新增/调整字段：`device_roles[]`（每颗 IC 的角色候选 `{kind,label,support,oppose,supported,selected}`；可同时含选中与反对候选；`voltage_supervisor` 需复位类引脚加 `SENSE/CT/MR` 等监控专用引脚，不能仅凭 `NRST+VDD`）、`summary.unknown_rails`、`interfaces[].unconnected_pads`、`interfaces[].power_pins[{pad,net,direction:"undetermined",direction_source:"netlist_only"}]`、`interfaces[].label` 不再写「电源输入」而写「电源（方向待确认）」，接口语句显式给出「共 N 个焊盘，M 个有网络，未连焊盘…待查封装用途」与「GND 接 J2.2（共 1 个接地焊盘）」。信号角色使用经串阻追踪到的远端 IC 引脚名（`DIN/DOUT` 等）。
- `confirm` 写出 `confirmation.unresolved_blocks`、`unresolved_questions`、`after_corrections`；每个 mismatch 增 `status:"unresolved"`。`status=revised` 即这些块未解决。
- **`correct <board_function.confirmed.json> (--corrections corrections.json | --text "原话") [project] [--out DIR]`**：只接受 `status=revised` 的确认文件；`--corrections` 与 `--text` 互斥且必选其一（`--text` 仅用于整板主功能，见 v0.27 节，生成的绑定 JSON 另存于 `DIR/corrections.nl.json`）。`corrections.json`：`{schema_version:"1.0", project:{digest}, board_function:{confirmation_digest}, corrections:[{question,block?,kind,target,value,quote,source?}]}`；`source ∈ {user,datasheet,measured,other}`（默认 `user`）；`quote` 必填（用户原话）；`question` 必须属于本次 mismatch，`block` 若给出须与该问题所属块一致。当前 `kind` 仅支持 `interface_power_direction`：`target{interface,net}` 必须是该接口的电源引脚网络，`value ∈ {input,output,bidirectional,unknown}`；另有 `kind="board_main_function"`（整板主功能，见 v0.27 节）。
- 成功时写出未确认的 `board_function.corrected.json`（`confirmed:false, confirmation:null`）与 `.md`、`answers.corrected.template.json`：应用 `interface_power_direction` 会改写接口标签/电源方向、对应块语句、电源树（如 `output` 移除连接器来源，`DVDD` 及依赖其滤波链的 `AVDD` 改 `unknown` 并移除链、增加 `unknowns`）、`summary.external_rails/unknown_rails/headline` 与受影响 `questions` 的 `claim`，并把 `corrections_applied[]{id:K-xx,question,block,kind,target,value,output_label?,quote,source,field,applied,result}`、`prior_confirmation` 写入文件。输出目录中 `impact` 给出受影响块/轨/问题/链/外部轨前后差异。**必须对 corrected 文件再次 `confirm` 后才回到 `confirmed` 并可继续 `intent`/`review --params`。**
- 无法解析/不支持的更正（`kind` 未知、目标/问题/块不匹配、空 `quote`、摘要不符等）→ `ok:false`（退出码 2），不写出 corrected 文件，原 `revised` 记录保持暂停。

### v0.22 补充：从事实重算、历史/生效分离与答卷版本绑定

- `apply_corrections` 每次以 `describe_facts(facts, corrections=当前生效更正)` 重算：电源轨/滤波链/接口标签与电源针脚文案/标题/块语句/问题/未知项均由同一结构生成，不再对旧文本做全局替换。更正粒度 `(interface, net)`；同一批对同一对象给出冲突值直接拒绝（相同值去重）；同批更正可涉及多个对象。
- `board_function.corrected.json` 额外包含：`hypothesis_revision`、`correction_history[]{id,question,block,kind,target,value,quote,source,superseded_by?,active}`、`active_corrections`（等同 `corrections_applied`，仅当前生效值）、`interfaces[].power_directions/corrections`、`interfaces[].base_label`。被新更正覆盖的旧记录保留在 `correction_history` 并标 `superseded_by`/`active:false`，不参与计算；同一对象输出→改回输入的最终结构与从头直接设为输入一致（允许 K 编号与历史元数据不同）。接口有多个电源轨且方向不一致时标签逐轨显示（如 `电源（+5V 方向待确认、+3.3V 输出）`），只更正一个 (`interface`, `net`) 不改动其他接口的文字与方向。
- `correct` 在重算前核对当前工程摘要与确认摘要；工程已变化或更正文件不合法 → `ok:false`（退出码 2）。
- `confirm` 校验 `answers.hypothesis_revision`：功能假设含 `corrections_applied` 时，缺少或不匹配一律拒绝并列出需按新版 `answers.corrected.template.json` 重新确认的问题编号（CLI 退出码 2）；未更正的假设若提供该字段也须匹配。
- 报告 `board_function` 段增 `correction_history` 与 `hypothesis_revision`；`assessment` 为 `{judged_object, known_result, system_impact, priority, evidence_strength, consequence, next_step}`。`consequence`：`INFO`→`observation`；`deterministic`（含 P2 阈值越界）→`spec_conflict`；`inferred`→`risk_to_verify`。
- `intent.md` 派生 signals 按最终参数实际区间分组列出网名（`N 网 X～Y V（网…）`）并单列未知网；回答记录保留 `exceptions/unknown`。`intent.json` 的 `generated_params_sha256` 与来源分析共用业务载荷（排除 `_*` 与 `schema_version`），CLI 原样复核不再误判手工改动。

## 意图参数文件（`intent` 产物，v0.16）

`python scripts/beyond_drc.py intent <工程> --board-function <confirmed.json> --out out/intent` 需要已确认功能假设与当前工程一致（否则 `ok:false`，退出码 2）。

- **不带 `--answers`** 写出 3 个文件：
  - `intent.draft.json`：`{schema_version:2, _status:"unconfirmed_template", _note, _generated:{by,skill_version,project_digest,board_function_confirmation_digest,derived:{pullups}}, _questions[], _candidates{}, pullups[]?}`。带 `_status` 会被 `validate_params` 拒绝，不能直接用于 `review`。`_questions[]` 字段：`{id:"I-xx", kind, target, value_type, question, effect, value_hint?, options?, evidence[]}`。
  - `intent.answers.template.json`：`{schema_version:"1.0", project:{digest}, board_function:{confirmation_digest}, answers:{"I-01":{"value":null},…}, _note}`。
  - `intent.md`：派生声明、问题、候选、未自动声明的段。
- **v0.21 信号分组**：`signal_high_v` 不再一问覆盖所有网，而是按可观测拓扑拆为 `signal_groups`（`connector_side`、`device_side_after_series`、`onboard_control_clock`、`other_signals`，按 net 去重，顺序确定），每问带 `group/label/nets/note/why`。回答支持 `{"value":[lo,hi],"exceptions":{"NET":[lo,hi]},"unknown":["NET"]}`：`exceptions` 覆盖组内个别网络，`unknown` 的网不写入 `signals`；未知编号/组外网络/两者重叠/非组问题带 exceptions 一律拒绝。`answered[]` 记录 `applied_nets/unknown_nets/exceptions`。
- **observed / required 分离（v0.23）**：`params.pullups[]` 允许 `origin`（`required`/`observed`，缺省 required）、`quote`、`source`；`origin=observed` 禁止 `min_ohm/max_ohm`。`intent` 自动派生条目标 `origin:"observed"` 与 `_from`（位号/阻值）；`--requirements requirements.json`（`{schema_version:"1.0", pullups:[{net,rail,min_ohm?,max_ohm?,quote,source?}]}`，`quote` 必填原句）经校验后作为 `origin:"required"` 与 observed 分条合并。`intent.draft.json`/`intent.md` 分列「独立要求（required，计入分母）」与「工程观察（observed，不计入分母）」；`_generated` 增 `derived.required_pullups`、`requirement_origins.pullups{required,observed}`，`section_sources.pullups` 分别标「独立要求（用户/规格提供…）」与「工程观察（已确认功能假设派生…）」。
- **比较模式与正式意图绑定（v0.25）**：`review --compare-observed` 必须同时提供 `--params` 且输入只能是纯 `observed` 上拉条目（同工程含 required/混合也拒绝）；CLI 用 `compare_observed_projection` 投影为 `{schema_version, pullups(observed)}` 再执行规则，`rc_models/rails/signals/roles/timing/sequence_requirements` 等段被剔除并在 `comparison.projection.ignored_sections` 与 Markdown 列出、无法驱动规则；observed 条目的 `_from` 位号/阻值会与当前可信支路比较，差异记 `drift_kind=value_changed`（阻值变化）或 `path_changed`（支路变化），缺支路为 `missing_branch`，三者均为观察差异，不产生规格冲突。正式生成 `intent.json` 的 `_generated.requirements_digest/requirements_snapshot` 必须成对且自洽；`review` 的 `verify_generated_requirements` 比较当前 required 子集与快照：`removed/changed` 非空直接退出码 2，`added` 允许并记入 `meta.input.params.requirements_binding.added`（与 `provenance` 分栏记录），`summary.requirements.binding` 与 Markdown「规格绑定校验」显示 `summary`。答卷 `requirements_digest/requirements_snapshot` 缺一、类型非法或快照摘要与声明不一致均拒绝；仅草案无独立要求且旧版答卷两字段均缺失时兼容。R-004 路径搜索以 `PULLUP_MAX_PATHS/PULLUP_MAX_STEPS/PULLUP_MAX_EDGES` 为预算，超限记 `unverified` 并保留 `paths[]` 与原因，不证明缺支路/等效满足；阻值与边界用 `Fraction` 精确解析。
- **规格版本绑定与来源迁移（v0.24）**：`requirements.json` 条目允许 `id`（缺省 `REQ:PULLUP:<net>-><rail>`，observed 为 `OBS:PULLUP:<net>-><rail>`）；`intent.draft.json._generated` 与 `answers.template.json` 保存 `requirements_digest`、`requirements_snapshot`，模板 `_note` 与 `intent.md` 保留完整 `--requirements <文件>` 合并命令；正式 `intent.json._generated` 再保存 `requirements_digest/requirements_snapshot/requirements_change`。合并时若答卷绑定的摘要与本次规格不一致：删除/换轨/改范围/改来源会按快照列「移除/新增/修改」并拒绝（退出码 2），无规格草案→补充要求记 `requirements_change{kind:/"added/",added[]}` 并允许；缺少 `requirements_digest` 且当前有要求拒绝。CLI `--requirements` 显式 `null`/数组/标量退出码 2。规则执行前 `origins.normalize_declared_origins` 迁移旧生成物（未改动的 v0.21/v0.22 派生条目→`observed`；被改/含混→拒绝并提示重新生成）、手写参数→`required`（`origin_basis=legacy_handwritten_default_required`）、v0.23+ 生成物中手写补充→`required`（`manual_extension_required`）；同 ID 重复去重、冲突版本单条 `unverified`（`reason=conflict`，`versions[]`）。`review` 对任何带 `_generated` 的 params 校验当前 `project_digest`（即使未传 `--board-function`）；`--compare-observed` 仅允许纯 observed 旧意图做漂移对比，含 required 仍拒绝。
- **问题种类与映射**：`rail_voltage`（target=轨名，value `[min,max]`V → `rails.<net>.voltage_v`）；`signal_high_v`（target="signals"，value `[min,max]`V → 每个数字/控制信号 `signals.<net>.high_v`）；`rc_reset`（target=复位网络，value `{vstep_v,vth_v,min_release_ms?,max_release_ms?,r_tolerance?,c_tolerance?}` → `rc_models[]`，`target/resistor/capacitor` 取自工程）；`role_supply_domain`（target=位号，value=轨名字符串，`options` 列出候选轨 → `roles.<位号>.supply_by_pad` 覆盖该 IC 所有信号焊盘）。问题顺序固定：轨电压（自然序）→ 信号高电平 → RC → 参考供电域。
- **带 `--answers`** 写出 `intent.json` 与 `intent.md`：
  - `intent.json`：`schema_version:2`，`_generated:{by, skill_version, project_digest, board_function_confirmation_digest, answers_digest, answered[], skipped[], derived:{pullups}, sections[], section_sources{}, section_hashes{}, generated_params_sha256, note}`，随后是按需出现的 `pullups/rails/signals/roles/rc_models`；必须通过 `validate_params`（否则 `ok:false`）。`section_sources` 区分「工程观察（已确认功能假设派生）」与「用户确认（intent 回答）」；`review` 据此标注手工改动为外部补充。
  - `answers.json`：`{schema_version:"1.0", project:{digest}, board_function:{confirmation_digest}, answers:{"I-xx":{"value":…}|{"skip":true},…}, _note}`；必须逐条作答，`value:null`/空串、`skip` 与 `value` 同时给出、未知编号/字段、摘要不符、`_status=unconfirmed_template` 均拒绝；`skip` 的条目不写入任何段。
  - `role_supply_domain` 的轨名必须已在本次 `rails` 中声明（对应轨电压问题被 skip 时报错，要求先回答该轨或把本问题 skip）。
- **交叉校验**：`review` 同时收到 `--params`（含 `_generated`）与 `--board-function` 时：`board_function_confirmation_digest != confirmation.digest` → `ok:false`（退出码 2，“params 是由另一个功能假设确认生成的 intent…”）；`project_digest != 当前工程摘要` → `ok:false`（“params 是由旧版本工程生成的 intent…”）。无 `_generated` 的手写 params 不做此校验。
- 摘要：`answers_digest = sha256(canonical{project, board_function, answers(规范化后的 {skip,value})})`。

## DRC 字段（可选，`review --drc`）

- `summary.drc`：`{all_green, complete, pcb_passed, pcb_violations, sch_errors, sch_warnings, issues, lceda_pro_version}`；未传 `--drc` 时为 `null`，并输出一条 `U-xxx`「DRC 结果未提供」。
- `meta.external.lceda_pro`：编辑器版本号（未传 `--drc` 时为 `null`）。
- `meta.external.drc`：完整明细 `{version, expected:{pcb, sch_pages}, pcb:[{name, uuid, passed, result:{state,totalCount,failedItems,netlistErrors,allViolations,violationsComplete,violations[≤20 或 --drc-all-violations 全部]}, error}], sch:[{schematic, page, counts:{fatalError,error,warn,other}, entries[≤20], error}], summary}`；`expected` 的数量取自 `.eprj3` 索引而非编辑器自报。
- 完整性：`complete=true` 要求预期 PCB 文档数/原理图页数与实际条目一致、每个 PCB `passed===true` 且 `result.totalCount` 为整数、每页原理图 `counts` 的三个整数字段齐全且无 `error`。任何不满足记入 `issues`，`complete=false`、`all_green=false`，并新增一条 `about=project` 的未知项。
- `all_green` 仅在 `complete=true`、`pcb_passed=true`、`pcb_violations==0`、`sch_errors==0` 时为真；`sch_warnings` 单独计数不阻断。未传 `--drc` 时，末尾“覆盖范围与限制”写明未执行 DRC/ERC；传了 `--drc` 时改为说明已在临时副本执行 DRC/ERC、未做仿真/实测。
- `report.md` 在覆盖与未知项之后插入「## DRC 状态」；`all_green=false` 时 verdict 强制 `review_required`。

## report.md 版式（固定顺序）

1. 标题、结论（verdict 原文 + 计数 + 分栏）、输入路径、生成时间/版本/命令、输入哈希
   - （仅 `--board-function`）紧接其后为「## 功能假设（已达成一致）」或 `revised` 时的「## 功能假设（已答复，尚未达成一致）」：一句话、确认状态与确认摘要、块数、未解决块、已应用结构化更正 `K-xx`（原话/对象/字段/来源）、`revised` 时的不一致项 `M-xx` 与核对建议、块表（证据为 `BF-E-xxx`）、确认答复列表
2. 覆盖与未知项：规则表（规则、失效类、检查内容、状态、发现数、未知数）+ 规则状态统计（已配置/已检查/弃判/未配置）+ 未配置规则的输入需求（来自 `missing_inputs`）+ 未知项总数
3. DRC 状态（仅 `--drc`）：来源与版本、`all_green`、`complete`、不完整时的 `issues`、每个 PCB 的 `state`/违规数、每页原理图 error/warn 数
4. 发现：按 P0 → P1 → P2 → INFO 排序，每条含 claim、证据编号与定位、影响、验证方法、关联未知项
5. 未知项表：编号、关联对象、缺失信息、获取方式
5b. 「## 意图参数来源」（有 `--params` 时）：生成记录、完整性、逐段来源表（工程观察/用户确认/外部补充）与变更摘要；手工改动的段不得表述为用户确认过的假设
6. 下一步问题（`next_questions`）：`Q-xxx · rule · target · reason_code · question`
7. 验证清单：无 finding 且有未知项时写明“无 finding 待处理项；以下为未知项核实路径”；仅当 finding 与未知项都为空时才写“无待验证项”
8. 证据索引：编号、来源、定位、摘录
9. 覆盖范围与限制：数据来源、是否提供 params/datasheet（路径与 sha256 前缀，按实际输入生成说明）、是否执行了 DRC/ERC/仿真/实测

## 措辞约定

- 结论使用“发现 / 待验证 / 验证方法”三类表述。
- `inferred` finding 的 claim 保留“待验证”前缀；`INFO` 条目按观察陈述。R-007 钳位模型为 assumed 时只报“模型假设”P1 inferred，不称保证下限；R-014 仅预算上界超额定为 P1 inferred 保证缺口，最小合计超额定才 P0。
- 不出现超出规则覆盖范围的保证性结论（如“保证安全”“确保可制造”）；R-001/R-002/R-003 的 claim 只陈述由网表/位号前缀得到的事实，不判定器件手册参数、器件类型或保护效果。

## v0.27 自然语言主功能解析（`parse-correction` / `correct --text`）

- **`parse-correction <board_function.confirmed.json> --text "用户原话" [--out corrections.json] [project]`**：只解析不应用。仅接受 `confirmed=true` 且 `confirmation.status=revised`、`confirmation.mismatches` 含整板功能块（`B-01`，`area=topology,title=整板功能`）问题的确认文件；否则 `ok:false`（退出码 2）且不写文件。stdout：`{ok:true, status:"correction_json_ready", main_function, devices, excluded_devices, note, parsed, corrections_doc, out}`。
- `parsed`：`{ok, text, main_function, devices, excluded_devices, note, clauses:[{text, role:"main_function"|"include_devices"|"exclude_devices"|"negation"|"unparsed"|"ambiguous", devices, label?}], unparsed_clauses, warnings, errors}`。`devices` 只含原话明确说成主功能器件的位号（`主功能器件是/负责主功能/主功能由…`）；`excluded_devices` 含仅供电/辅助/电源芯片/不负责主功能等被排除位号；`note` 按原顺序拼接排除/否定分句（保留原文，如 `U8 仅负责供电；不代表整板主功能`）。原话未提到的器件保持 `devices: []` 并给警告，不推断；仅提及位号但无角色线索的分句进入 `unparsed_clauses` 与警告，不写入 JSON。
- `corrections_doc`：完整 `{schema_version:"1.0", project:{digest}, board_function:{confirmation_digest}, corrections:[{question, block, kind:"board_main_function", target:{field:"main_function"}, value:{main_function, devices, note?}, quote, source:"user"}]}`；`question` 为不一致项中整板功能块问题，`quote` 为原话去首尾空白后的原文（内部空白保留），`note` 仅在存在排除/否定分句时出现。生成物经 `_validate_correction_doc` 校验，可直接交给 `correct --corrections`。`--out` 是 JSON 文件路径（不是目录），走只读守卫（不能位于工程目录内/符号链接）。
- **解析失败（`ok:false`，退出码 2，不生成/不写 JSON）**：未能解析出主功能（提示明确句式，如「这是一块X板」「主功能是X」「用于X」，并列出未解析分句）；多个不同的 identity 表述（如 `主功能是A，其实是B`）；位号不在功能假设器件清单；位号同时出现在主功能器件与排除表述；同一分句同时含两类器件线索（请用逗号分开）。不得替用户补写。
- **`correct ... --text "用户原话"`**：解析→应用→写出 corrected 文件，并把生成的绑定 JSON 保存为 `DIR/corrections.nl.json`；payload 在原有字段外增 `corrections_source:"natural_language"`、`corrections_json`（保存路径）、`nl_parsed{main_function, devices, excluded_devices, note, unparsed_clauses, warnings}`，`files` 末尾含 `corrections.nl.json`；文件模式仍为 `corrections_source:"file"`。解析/校验/应用失败退出码 2 且不写任何输出；后续仍须对 `board_function.corrected.json` 重新 `confirm`（只答受影响问题）。
