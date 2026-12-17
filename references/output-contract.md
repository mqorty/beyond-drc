# 输出契约（output contract）

## 编号

| 前缀 | 含义 | 例子 |
|---|---|---|
| `FC-xx` | 失效类 | `FC-P05` |
| `R-xxx` | 规则 | `R-001` |
| `F-xxx` | 发现 | `F-001` |
| `E-xxx` | 证据 | `E-001` |
| `U-xxx` | 未知项 | `U-001` |

- 编号在一次报告内唯一，Markdown 与 JSON 共用同一组编号。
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

- `review_required`：存在至少一条 `P0/P1/P2` finding，或 `summary.drc.all_green=false`（含 DRC 取证不完整）。
- `no_finding_within_scope`：没有 `P0/P1/P2` finding 且 DRC 未报非全绿；报告可能仍含 `INFO` 观察项与未知项，需与覆盖表一并阅读。

输入无法解析（工程缺失、格式错误、参数非法、DRC 调用失败）时 CLI 返回 `{"ok": false, "error": "..."}`、退出码 2，不生成报告，因此不存在第三种 verdict。

## report.json

```json
{
  "schema_version": "1.0",
  "meta": {
    "skill": "beyond-drc",
    "skill_version": "0.13.0",
    "generated_at": "2026-12-16T16:20:00+08:00",
    "command": "python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --out out/review",
    "input": {"path": "tests/fixtures/AD5941-EIS", "hashes": {"pcb/PCB1.epcb2": "<sha256>"}, "params": {"path": "examples/public-case/intent.json", "sha256": "<sha256>"}, "datasheet": null},
    "external": {"lceda_pro": null, "drc_log": null, "drc": null}
  },
  "summary": {
    "verdict": "review_required",
    "counts": {"P0": 0, "P1": 0, "P2": 1, "INFO": 2, "findings": 3, "unknowns": 5},
    "drc": null,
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
  "rule_runs": [
    {"rule": "R-001", "class": "FC-P05", "title": "供电网络上没有跨接至地的电容", "findings": 0, "unknowns": 1, "configured": true, "status": "evaluated"},
    {"rule": "R-014", "class": "FC-P01", "title": "电源轨负载预算超出降额后输出能力", "findings": 0, "unknowns": 0, "configured": false, "status": "not_configured"}
  ],
  "missing_inputs": [
    {"rule": "R-014", "need": "params.power_budget + datasheet_facts.json", "how_to_get": "声明逐轨负载预算（complete=true）并补充稳压器输出电流手册事实"}
  ],
  "findings": [
    {
      "id": "F-001",
      "fingerprint": "sha256:<16 hex>",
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
    {"id": "U-003", "about": "R-002", "missing": "...", "how_to_get": "..."}
  ],
  "evidence": [
    {"id": "E-001", "source": "pcb/PCB1.epcb2", "locator": "位号 U2 / 焊盘 4 / 引脚 CT / 网络 (未连接)", "excerpt": "PAD_NET designator=U2 pad=4 pin=CT net="}
  ]
}
```

- `schema_version`：报告结构版本（当前 `"1.0"`）。
- `rule_runs[].configured` 表示该规则所需输入（参数段/工程数据）是否提供；`status` 取值：`not_configured`（未配置，规则不执行、不产生发现/未知项）、`evaluated`（已检查且无发现）、`evaluated_with_unknowns`（有发现，或属于 R-001/012/013/016/017 这类带残留未知项的已检查规则）、`abstained`（有输入但无结论、全部落入未知项）。项目型规则 R-001/002/003/018 恒为 configured。
- `findings[].fingerprint`：`sha256:<16 hex>`，由 `rule` 与排序后的证据定位（去掉数据源前缀路径）规范化 JSON 计算；不包含文案、严重度、F 编号，便于跨报告跟踪同一结构问题。`findings[].suggestion`：`{action, requires_confirmation:true, note}` 只读修改方向，不生成改板指令。
- `coverage.rules_executed` 仅统计 `configured` 的规则数（与 `rules_configured` 相同），不得把未配置规则宣称为已检查；`rules_evaluated`、`rules_abstained`、`rules_not_configured` 分别计数。`missing_inputs[]` 列出每个未配置规则需要的输入与获取方式。`rules_with_findings` / `rules_with_unknowns` 分别统计有发现、含未知项的规则数（`rule_runs[].unknowns` 按 `about=规则号` 统计，含该规则 finding 关联的未知项；未知项去重键为 `(about, missing, how_to_get)`）。
- `meta.input.params` / `meta.input.datasheet`：未提供时为 `null`；提供时记录路径、sha256（datasheet 另含 `schema_version` 与事实条数）。
- DRC 联合门控：`summary.drc.netlist_errors` 统计全部 PCB 违规中的 `Netlist Error` 数；`review --drc` 先执行 DRC，发现 Netlist Error 时所有原 deterministic finding 降级为 `P2 inferred`（claim 加“待验证（DRC 报 Netlist Error…）”）并追加 `about=project` 未知项。`rules.py::run_rules` 对 `not_configured` 规则不再调用，也不产生 R-004 等“未提供参数”未知项（改由 `missing_inputs` 表达）。
- 手册事实 `kind="typical"` 不得支撑 P0：命中时报告会给出 `P2 inferred` 且在 claim 标注“典型值”。
- `meta.command` 记录实际复核命令（含 `--params`、`--out`、`--drc`；含空格的路径会加双引号）。

## DRC 字段（可选，`review --drc`）

- `summary.drc`：`{all_green, complete, pcb_passed, pcb_violations, sch_errors, sch_warnings, issues, lceda_pro_version}`；未传 `--drc` 时为 `null`，并输出一条 `U-xxx`「DRC 结果未提供」。
- `meta.external.lceda_pro`：编辑器版本号（未传 `--drc` 时为 `null`）。
- `meta.external.drc`：完整明细 `{version, expected:{pcb, sch_pages}, pcb:[{name, uuid, passed, result:{state,totalCount,failedItems,violations[≤20]}, error}], sch:[{schematic, page, counts:{fatalError,error,warn,other}, entries[≤20], error}], summary}`。
- 完整性：`complete=true` 要求预期 PCB 文档数/原理图页数与实际条目一致、每个 PCB `passed===true` 且 `result.totalCount` 为整数、每页原理图 `counts` 的三个整数字段齐全且无 `error`。任何不满足记入 `issues`，`complete=false`、`all_green=false`，并新增一条 `about=project` 的未知项。
- `all_green` 仅在 `complete=true`、`pcb_passed=true`、`pcb_violations==0`、`sch_errors==0` 时为真；`sch_warnings` 单独计数不阻断。未传 `--drc` 时，末尾“覆盖范围与限制”写明未执行 DRC/ERC；传了 `--drc` 时改为说明已在临时副本执行 DRC/ERC、未做仿真/实测。
- `report.md` 在覆盖与未知项之后插入「## DRC 状态」；`all_green=false` 时 verdict 强制 `review_required`。

## report.md 版式（固定顺序）

1. 标题、结论（verdict 原文 + 计数）、输入路径、生成时间/版本/命令、输入哈希
2. 覆盖与未知项：规则表（规则、失效类、检查内容、状态、发现数、未知数）+ 规则状态统计（已配置/已检查/弃判/未配置）+ 未配置规则的输入需求（来自 `missing_inputs`）+ 未知项总数
3. DRC 状态（仅 `--drc`）：来源与版本、`all_green`、`complete`、不完整时的 `issues`、每个 PCB 的 `state`/违规数、每页原理图 error/warn 数
4. 发现：按 P0 → P1 → P2 → INFO 排序，每条含 claim、证据编号与定位、影响、验证方法、关联未知项
5. 未知项表：编号、关联对象、缺失信息、获取方式
6. 验证清单：无 finding 且有未知项时写明“无 finding 待处理项；以下为未知项核实路径”，不写“无待验证项”；仅当 finding 与未知项都为空时才写“无待验证项”
7. 证据索引：编号、来源、定位、摘录
8. 覆盖范围与限制：数据来源、是否提供 params/datasheet（路径与 sha256 前缀，按实际输入生成说明）、是否执行了 DRC/ERC/仿真/实测

## 措辞约定

- 结论使用“发现 / 待验证 / 验证方法”三类表述。
- `inferred` finding 的 claim 保留“待验证”前缀；`INFO` 条目按观察陈述。
- 不出现超出规则覆盖范围的保证性结论（如“保证安全”“确保可制造”）；R-001/R-002/R-003 的 claim 只陈述由网表/位号前缀得到的事实，不判定器件手册参数、器件类型或保护效果。
