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
- `E-xxx` 字段：`source`（文件相对路径）+ `locator`（位号/焊盘/引脚/网络）+ `excerpt`（记录摘要）。
- 同一证据可被多条 finding 引用；每条 finding 至少关联 1 条证据。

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

severity 由规则定义，不由模型调整。verdict 只由 `P0/P1/P2` 决定：存在任一 `P0/P1/P2` 为 `review_required`，否则为 `no_finding_within_scope`。

## report.json

```json
{
  "meta": {
    "skill": "beyond-drc",
    "skill_version": "0.5.0",
    "generated_at": "2026-12-16T16:20:00+08:00",
    "command": "python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS",
    "input": {"path": "tests/fixtures/AD5941-EIS", "hashes": {"pcb/PCB1.epcb2": "<sha256>"}},
    "external": {"lceda_pro": null, "drc_log": null, "drc": null}
  },
  "summary": {
    "verdict": "review_required",
    "counts": {"P0": 0, "P1": 0, "P2": 1, "INFO": 2, "findings": 3, "unknowns": 5},
    "drc": null,
    "coverage": {"rules_total": 4, "rules_evaluated": 4, "rules_with_findings": 2, "components": 42, "nets": 36}
  },
  "rule_runs": [
    {"rule": "R-001", "class": "FC-P05", "title": "供电网络上没有跨接至地的电容", "findings": 0, "unknowns": 1}
  ],
  "findings": [
    {
      "id": "F-001",
      "rule": "R-002",
      "class": "FC-P03",
      "severity": "P2",
      "channel": "inferred",
      "claim": "待验证：控制/延时类引脚 U2.CT（焊盘 4）所在焊盘未连接任何网络，是否允许悬空需查手册",
      "evidence": ["E-001"],
      "unknowns": ["U-003"],
      "impact": "...",
      "verify": "..."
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

## DRC 字段（可选，`review --drc`）

- `summary.drc`：`{all_green, pcb_passed, pcb_violations, sch_errors, sch_warnings, lceda_pro_version}`；未传 `--drc` 时为 `null`，并输出一条 `U-xxx`「DRC 结果未提供」。
- `meta.external.lceda_pro`：编辑器版本号（未传 `--drc` 时为 `null`）。
- `meta.external.drc`：完整明细 `{version, pcb:[{name, uuid, passed, result:{state,totalCount,failedItems,violations[≤20]}, error}], sch:[{schematic, page, counts:{fatalError,error,warn,other}, entries[≤20], error}], summary}`。
- `report.md` 在覆盖与未知项之后插入「## DRC 状态」；verdict：`all_green=false` 时强制 `review_required`。

## verdict 语义

- `review_required`：存在至少一条 `P0/P1/P2` finding，或 `summary.drc.all_green=false`。
- `no_finding_within_scope`：没有 `P0/P1/P2` finding；报告可能仍含 `INFO` 观察项与未知项，需与覆盖表一并阅读。
- `cannot_review`：输入不足（工程无法解析、关键文件缺失）。

## report.md 版式（固定顺序）

1. 标题、结论（verdict 原文 + 计数）、输入路径、生成时间/版本/命令、输入哈希
2. 覆盖与未知项：规则表（规则、失效类、检查内容、发现数、未知数）+ 覆盖统计
3. 发现：按 P0 → P1 → P2 → INFO 排序，每条含 claim、证据编号与定位、影响、验证方法、关联未知项
4. 未知项表：编号、关联对象、缺失信息、获取方式
5. 验证清单：finding 的验证方法与未知项的获取方式
6. 证据索引：编号、来源、定位、摘录
7. 覆盖范围：数据来源、规则集范围、未执行的检查

## 措辞约定

- 结论使用“发现 / 待验证 / 验证方法”三类表述。
- `inferred` finding 的 claim 保留“待验证”前缀；`INFO` 条目按观察陈述。
- 不出现超出规则覆盖范围的保证性结论（如“保证安全”“确保可制造”）。
