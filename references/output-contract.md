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

- 编号在一次报告内唯一，Markdown 与 JSON 共用同一组编号（`B-/C-` 属于功能假设文件，`M-` 只在 report 中按顺序编号）。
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

- `review_required`：存在至少一条 `P0/P1/P2` finding，或 `summary.drc.all_green=false`（含 DRC 取证不完整），或 `summary.board_function.status="revised"`（用户确认时否定了功能假设的某些条目）。
- `no_finding_within_scope`：以上都不成立；报告可能仍含 `INFO` 观察项与未知项，需与覆盖表一并阅读。

输入无法解析（工程缺失、格式错误、参数非法、DRC 调用失败、`--board-function` 未确认或与工程不符）时 CLI 返回 `{"ok": false, "error": "..."}`、退出码 2，不生成报告，因此不存在第三种 verdict。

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
- `coverage` 与 `missing_inputs`：`rules_executed` 只统计 configured 规则；`missing_inputs[]` 含 `target/field/reason_code/need/how_to_get`。`rules_with_findings` / `rules_with_unknowns` 分别统计有发现、含未知项的规则数。
- `meta.input.params` / `meta.input.datasheet`：未提供时为 `null`；提供时记录路径、sha256（datasheet 另含 `schema_version` 与事实条数）。
- `meta.input.board_function`：未传 `--board-function` 时为 `null`；传了则记录确认文件路径、sha256、`confirmation_digest` 与 `status`。`board_function` 顶层段未传时为 `null`（旧行为不变）；传了则内嵌该功能假设文件的 `headline/blocks/questions/answers/mismatches/unknowns/evidence`（证据编号 `E-` 是功能假设文件内自编的，与报告 rule finding 的 `E-xxx` 分属两张证据表，按所在对象区分）。
- DRC 联合门控：`summary.drc.netlist_errors` 统计全部 PCB 违规中的 `Netlist Error` 数；发现 Netlist Error 时除 R-009（仅依赖时序参数）外的原 deterministic finding 降级：P0/P1/P2→`P2 inferred`、INFO 保留 INFO 但 channel→inferred，claim 加“待验证（DRC 报 Netlist Error…）”，并追加 `about=project` 未知项。`not_configured` 规则不执行，也不产生 R-004 等“未提供参数”未知项。
- 手册事实强度：`kind="guaranteed"` 且无未核验环境条件才可支撑 P0；`typical` 降 `P2 inferred`；`recommended/assumed/unspecified` 或条件无法核验把 P0 降为 `P1 inferred`，并在 claim 标注事实 ID 与阻塞原因。缺失 `kind` 按 `unspecified` 处理。
- `meta.command` 记录实际复核命令（含 `--params`、`--datasheet`、`--out`、`--drc`、`--drc-all-violations`；含空格路径加双引号）。

## 功能假设文件（`describe` / `confirm` 产物）

`python scripts/beyond_drc.py describe <工程> --out out/describe` 写出 3 个文件：

- `board_function.json`：`{schema_version:"1.0", kind:"board_function_hypothesis", skill_version, project:{name,path,digest}, confirmed:false, confirmation:null, summary:{headline,blocks,inferred_blocks,deterministic_blocks,components,nets,core_ics,external_rails,internal_rails}, blocks[], questions[], power:{devices,rails,filter_chains}, interfaces[], clocks[], control_nets[], passives:{pullups,pulldowns,series}, protection:{candidates}, differential_pairs[], unknowns[], evidence[]}`。全部由工程文件推出，不使用 `--params` / `--datasheet`；`project.digest` 是工程名+工程文件 sha256 表的摘要，用于发现工程被改动。
- `board_function.md`：同一内容的可读版（一句话、模块假设、电源树表、接口与信号路径表、控制网络与时钟、未知项、需要用户确认的问题或确认记录/不一致项、证据索引）。
- `answers.template.json`：`{schema_version, project:{name,digest}, answers:{"C-01":{"answer":"","correction":""},…}, _status:"unconfirmed_template", _note}`。必须逐条填写并删除 `_status` 后才能提交。

`confirm <board_function.json> --answers answers.json [--out DIR]`：校验 `answers` 全部问题已答、`answer ∈ {yes,no,corrected}`、`corrected` 必须带 `correction`，写出 `board_function.confirmed.json` 与 `board_function.confirmed.md`：

- `confirmed:true`，`confirmation:{status:"confirmed"|"revised", answered, answers:[{question,block,claim,answer,correction,evidence}], mismatches:[{question,block,claimed,answer,correction,evidence,suggested_checks[]}], digest}`；`status="revised"` 当且仅当至少一条答复为 `no/corrected`。
- `confirmation.digest = sha256(canonical{project.digest, headline, blocks(id,title,statement,channel), questions(id,block,claim), answers(question,answer,correction)})`；`review --board-function` 会重算该摘要，确认后改动任何断言/答复都会被拒绝（`ok:false`，退出码 2）。
- 门控：`review --board-function` 只接受 `confirmed:true`、摘要一致且 `project.digest` 与当前工程一致的确认文件；`confirmed:false`（`describe` 原文件）或工程已改动的文件一律 `ok:false` 退出码 2，不生成报告。不带 `--board-function` 的 `review` 行为与 v0.14 完全一致。

## DRC 字段（可选，`review --drc`）

- `summary.drc`：`{all_green, complete, pcb_passed, pcb_violations, sch_errors, sch_warnings, issues, lceda_pro_version}`；未传 `--drc` 时为 `null`，并输出一条 `U-xxx`「DRC 结果未提供」。
- `meta.external.lceda_pro`：编辑器版本号（未传 `--drc` 时为 `null`）。
- `meta.external.drc`：完整明细 `{version, expected:{pcb, sch_pages}, pcb:[{name, uuid, passed, result:{state,totalCount,failedItems,netlistErrors,allViolations,violationsComplete,violations[≤20 或 --drc-all-violations 全部]}, error}], sch:[{schematic, page, counts:{fatalError,error,warn,other}, entries[≤20], error}], summary}`；`expected` 的数量取自 `.eprj3` 索引而非编辑器自报。
- 完整性：`complete=true` 要求预期 PCB 文档数/原理图页数与实际条目一致、每个 PCB `passed===true` 且 `result.totalCount` 为整数、每页原理图 `counts` 的三个整数字段齐全且无 `error`。任何不满足记入 `issues`，`complete=false`、`all_green=false`，并新增一条 `about=project` 的未知项。
- `all_green` 仅在 `complete=true`、`pcb_passed=true`、`pcb_violations==0`、`sch_errors==0` 时为真；`sch_warnings` 单独计数不阻断。未传 `--drc` 时，末尾“覆盖范围与限制”写明未执行 DRC/ERC；传了 `--drc` 时改为说明已在临时副本执行 DRC/ERC、未做仿真/实测。
- `report.md` 在覆盖与未知项之后插入「## DRC 状态」；`all_green=false` 时 verdict 强制 `review_required`。

## report.md 版式（固定顺序）

1. 标题、结论（verdict 原文 + 计数）、输入路径、生成时间/版本/命令、输入哈希
   - （仅 `--board-function`）紧接其后为「## 功能假设（用户已确认）」：一句话、确认状态与确认摘要、块数与已答问题数、`revised` 时的不一致项 `M-xx` 与核对建议、块表（块/模块/断言/通道/证据定位）、确认答复列表
2. 覆盖与未知项：规则表（规则、失效类、检查内容、状态、发现数、未知数）+ 规则状态统计（已配置/已检查/弃判/未配置）+ 未配置规则的输入需求（来自 `missing_inputs`）+ 未知项总数
3. DRC 状态（仅 `--drc`）：来源与版本、`all_green`、`complete`、不完整时的 `issues`、每个 PCB 的 `state`/违规数、每页原理图 error/warn 数
4. 发现：按 P0 → P1 → P2 → INFO 排序，每条含 claim、证据编号与定位、影响、验证方法、关联未知项
5. 未知项表：编号、关联对象、缺失信息、获取方式
6. 下一步问题（`next_questions`）：`Q-xxx · rule · target · reason_code · question`
7. 验证清单：无 finding 且有未知项时写明“无 finding 待处理项；以下为未知项核实路径”；仅当 finding 与未知项都为空时才写“无待验证项”
8. 证据索引：编号、来源、定位、摘录
9. 覆盖范围与限制：数据来源、是否提供 params/datasheet（路径与 sha256 前缀，按实际输入生成说明）、是否执行了 DRC/ERC/仿真/实测

## 措辞约定

- 结论使用“发现 / 待验证 / 验证方法”三类表述。
- `inferred` finding 的 claim 保留“待验证”前缀；`INFO` 条目按观察陈述。R-007 钳位模型为 assumed 时只报“模型假设”P1 inferred，不称保证下限；R-014 仅预算上界超额定为 P1 inferred 保证缺口，最小合计超额定才 P0。
- 不出现超出规则覆盖范围的保证性结论（如“保证安全”“确保可制造”）；R-001/R-002/R-003 的 claim 只陈述由网表/位号前缀得到的事实，不判定器件手册参数、器件类型或保护效果。
