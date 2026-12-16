# 输出契约（output contract）

> 目标版 v0（骨架阶段），首个 fixture 跑通后冻结。

## 编号

| 前缀 | 含义 | 例子 |
|---|---|---|
| `FC-xx` | 失效类 | `FC-P01` |
| `R-xxx` | 规则 | `R-001` |
| `E-xxx` | 证据 | `E-012` |
| `U-xxx` | 未知项 | `U-005` |

- 编号在一次报告内唯一、稳定，可被 Markdown 与 JSON 互相引用。
- `E-` 必须可定位：`source`（文件相对路径）+ `locator`（位号/焊盘/网络/坐标/记录 ticket）+ 摘要。
- 同一 E 可被多条 finding 引用；finding 至少 1 条 E。

## 通道

| channel | 含义 | 允许出现在 finding |
|---|---|---|
| `deterministic` | 脚本按公式/比较从事实算出 | 是 |
| `inferred` | 模型基于事实的推断，需写明依据与置信理由 | 是，但 `claim` 必须加“待验证” |
| `unknown` | 数据不足，不形成 finding，只进 unknowns | 否 |

## severity

`P0` 阻断（可能损坏器件/无法工作且有证据）、`P1` 严重隐患、`P2` 提示、`INFO` 说明。模型不得修改 severity。

## report.json（目标结构）

```json
{
  "meta": {
    "skill": "beyond-drc",
    "skill_version": "0.1.0",
    "generated_at": "2026-12-16T00:00:00+08:00",
    "input": {"path": "...", "hashes": {}},
    "external": {"lceda_pro": null, "drc_log": null}
  },
  "summary": {
    "verdict": "review_required | no_finding_within_scope | cannot_review",
    "counts": {"P0": 0, "P1": 0, "P2": 0, "INFO": 0, "unknowns": 0},
    "coverage": {"rules_total": 0, "rules_evaluated": 0, "rules_unknown": 0}
  },
  "findings": [
    {
      "id": "F-001",
      "rule": "R-001",
      "class": "FC-P01",
      "severity": "P1",
      "channel": "deterministic",
      "claim": "...",
      "evidence": ["E-001"],
      "unknowns": ["U-003"],
      "impact": "...",
      "verify": "测量方法 + 判定阈值"
    }
  ],
  "unknowns": [
    {"id": "U-003", "about": "R-001", "missing": "U3 最大输出电流", "how_to_get": "手册第 x 页 Iout(max)"}
  ],
  "evidence": [
    {"id": "E-001", "source": "pcb/xxx.epcb2", "locator": "位号 U3 / 焊盘 1 / NET=5V", "excerpt": "..."}
  ]
}
```

## verdict 语义（重要）

- `review_required`：范围内发现了待处理项（含 P0/P1/P2）。
- `no_finding_within_scope`：**仅指“在本版本规则与已获取数据范围内未发现问题”**，不等于“板子没问题”，报告必须附覆盖与未知项。
- `cannot_review`：输入不足（解析失败、关键文件缺失）。不得用 partially 结果假装完成。

## report.md 版式（固定顺序）

1. 标题 + 工程名 + 版本/时间/命令
2. **结论限定语**（verdict 原文 + 一句自然语言，禁止“安全/通过/可制造”）
3. 覆盖与未知项摘要（覆盖率、U 数量，放前面而不是附录）
4. 发现列表：按 P0 → P1 → P2 排序，每条含：编号、规则/失效类、通道、证据、影响、验证方法
5. 未知项清单：缺什么、怎么补
6. 验证计划：每项写明测点、仪器/条件、通过阈值
7. 限制与未覆盖范围

## 禁止措辞清单

“保证安全”“确保可制造”“已通过仿真/实测”“无风险”“DRC 通过所以没问题”。出现即视为输出缺陷。
