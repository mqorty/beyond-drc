# 架构与数据流（architecture）

## 一句话

**脚本负责“事实”，规则负责“判定”，宿主模型负责“解释与验证建议”**；三者产物分开存放、编号互引。

## 数据来源

`.eprj3` 是文件夹工程：`.esch2`（原理图页）、`.epcb2`（PCB）、`.epan2`（拼板）为逐行 JSON 记录流。`lceda-pro` 的 `invoke` 需要编辑器窗口在运行，因此：

- 主干：Python 标准库直接读工程目录，产出 `facts`，无 GUI、无网络、可复现。
- 增强：`lceda-pro` 用于 DRC/ERC 结果、官方导出与 `format validate`；缺失时规则照跑，DRC 状态记为 `U-xxx`。

## 数据流

```
工程目录 .eprj3 + 索引 .eprj3      --params intent.json（可选）
   │  bdrc.records / bdrc.eprj3（只读）
   ▼
facts（bdrc facts --out out/facts）
   ├── project.json      # 名称、板/页/PCB 列表、文件清单、sha256、计数
   ├── components.json   # 位号、器件、料号、Value、封装、坐标/角度/面、引脚（含未连接）
   └── nets.json         # 网络名 → [{designator, pad, pin, type}]
   │  bdrc.rules（纯函数，只读 facts 与 params）
   ▼
hits + rule_unknowns（R-001 ~ R-004）  →  bdrc.report
   ▼
report.json / report.md（F/E/U 编号、覆盖表、验证清单）
```

## facts 结构（v0）

`project.json`：

```json
{
  "name": "AD5941-EIS",
  "index_file": "AD5941-EIS.eprj3",
  "boards": [{"uuid": "...", "title": "Board1"}],
  "sheets": [{"uuid": "...", "title": "AD5941 Front End", "schematic": "Schematic1", "path": "sch/Schematic1/AD5941 Front End.esch2", "exists": true}],
  "pcbs": [{"uuid": "...", "title": "PCB1", "path": "pcb/PCB1.epcb2", "exists": true}],
  "pcb_files": ["pcb/PCB1.epcb2"],
  "files": {"AD5941-EIS.eprj3": "<sha256>", "pcb/PCB1.epcb2": "<sha256>"},
  "stats": {"components": 42, "nets": 36, "connected_pads": 128, "unconnected_pads": 20, "pad_rows": 148, "unresolved_pins": 0, "extra_pads": 0, "ignored_padnet_records": 0, "ignored_component_records": 23}
}
```

`stats` 字段口径：
- `unresolved_pins`：焊盘号在符号引脚表中找不到、**且网络非空**的焊盘数（可能映射错误，需排查）。
- `extra_pads`：找不到符号引脚定义、但网络为空的焊盘（封装机械焊盘/屏蔽脚/TAB 等）。
- `ignored_padnet_records`：焊盘号为空的 `PAD_NET` 记录行（历史/原始记录），跳过不参与映射。
- `ignored_component_records`：无属性或无位号的 `COMPONENT` 记录（占位/未放置）。

`components.json` 每项：

```json
{
  "designator": "U1",
  "device": "AD5941BCPZ",
  "manufacturer_part": "AD5941BCPZ",
  "supplier_part": "C503573",
  "value": null,
  "symbol": "1d73814978be24e7",
  "footprint": "5d59ec90c91a80ee",
  "placement": {"x": 780, "y": 560, "angle": 0, "layer": "top"},
  "pins": [{"pad": "1", "name": "RC0_2", "type": "Undefined", "net": ""}]
}
```

`nets.json`：`{"AVDD": [{"designator": "U1", "pad": "30", "pin": "AVDD", "type": "Undefined"}]}`。

## 解析要点

- 记录行：`{record}||{attrs}|`，无属性时为 `{record}|||`；`DOCHEAD` 开启新文档。
- PCB 文档（`docType=PCB`）：`COMPONENT` 提供坐标/角度/面；`ATTR` 提供 `Designator` / `Device` / `Footprint`，同一 `(parentId, key)` 取最大 ticket；`PAD_NET` 的 id 为 `["PAD_NET", 元件 id, 焊盘号, 引脚引用]`，`padNet` 为网络名。
- 器件元数据链：`Device`（uuid）→ `DEVICE` 文档的 `META.attributes`，含 `Symbol`、`Manufacturer Part`、`Supplier Part`、`Value`。
- 元件 `Value` 取值优先级：PCB `COMPONENT.attrs.attrs.Value` → `DEVICE.META.attributes.Value`，再由原理图页实例 `ATTR Value` 覆盖；`stats.schematic_value_overrides` 记录原理图覆盖的元件数（库默认值不可信：f103c8t6 的 PCB DEVICE 默认 1k，实际 R2=10k）。
- 引脚名映射：`Symbol` → `SYMBOL` 文档的 `PIN` 记录 → `ATTR(key=Pin Number|Pin Name|Pin Type)`；以焊盘号等于引脚号匹配。匹配不到时 `pin` 为 `null` 并计入 `unresolved_pins`。
- 无属性或无位号的 `COMPONENT` 记录（未放置/占位）被跳过并计入 `ignored_component_records`。
- `PAD_NET` 的 id 若焊盘号为空（`["PAD_NET", 元件id, "", 引用]`），视为原始/历史记录跳过并计入 `ignored_padnet_records`（XL6019 工程实测 251 行）。
- 多 PCB 文件的工程逐个解析后合并；空 PCB 文件不产生元件（XL6019 工程含 1 个空 PCB + 1 个有效 PCB）。
- 当前版本只解析 PCB 侧网表；原理图页图形、BOM 表格、PCB 走线几何未进入 facts。
- 多页原理图工程只在 `project.json.sheets` 记录页清单与哈希，网表取 PCB 记录流。
- 已在 7 块真实工程验证：AD5941-EIS（42 元件 / 36 网络）、PromptBadge-32x8（四页，338 元件 / 112 网络）与 6 块外部验证板（25–101 元件，见 `docs/validation-boards.md`），`unresolved_pins` 均为 0。

## 参数文件（--params）

`review --params <file.json>` 读入设计意图，顶层为对象：

```json
{
  "pullups": [
    {"net": "CS#", "rail": "IOVDD", "min_ohm": 1000, "max_ohm": 10000}
  ]
}
```

- `pullups[].net`、`rail` 必填；`min_ohm` / `max_ohm` 可选。
- 非法 JSON 或顶层不是对象：返回 `{"ok": false, "error": "..."}`，退出码 2。
- 内容级问题（网络不在网表、电阻 Value 无法解析、0Ω 无法算等效）进入未知项，不产生 finding。
- 未提供 `pullups`：R-004 输出一条规则级未知项。

## 模块职责

| 文件 | 职责 |
| :--- | :--- |
| `scripts/beyond_drc.py` | CLI：`facts` / `review`（含 `--params`），参数解析、JSON 输出、错误码 |
| `scripts/bdrc/records.py` | 记录流解码、`DOCHEAD` 分段 |
| `scripts/bdrc/eprj3.py` | 工程索引解析、PCB 事实抽取、facts 写盘 |
| `scripts/bdrc/rules.py` | 规则规格 `RuleSpec`、R-001 ~ R-004、电阻值解析、规则级未知项 |
| `scripts/bdrc/report.py` | 编号分配、证据/未知项去重、DRC 状态段、JSON 与 Markdown 渲染 |
| `scripts/bdrc/cli_drc.py` | `--drc`：复制工程到临时目录，`lceda-pro` 无头会话依次执行 PCB DRC 与逐页原理图 DRC，关闭会话后返回结果 |

## 规则契约

- 规则函数签名 `rule_xxx(facts, params=None) -> (hits, unknowns)`；只读 facts 与 params，不读工程文件。
- hit 字段：`rule`、`cls`、`severity`、`channel`、`claim`、`impact`、`verify`、`evidence[]`、`unknowns[]`。
- 证据项：`source`（相对路径）、`locator`（位号/焊盘/引脚/网络）、`excerpt`（记录摘要）。
- 规则级未知项：`{"missing": ..., "how_to_get": ...}`，由 `run_rules` 并入 `about=规则号` 的未知项。
- 新规则须同时在 `tests/test_rules.py` 提供正例与负例，并在 `references/failure-taxonomy.md` 登记映射。

## DRC 取证（--drc）

- 只读保证：工程先 `copytree` 到临时目录（忽略 `.git`），用绝对路径 `lceda-pro open --headless true` 打开副本；结束后 `session close --session <id> --destroy`。原工程不被打开。
- 接口：`dmt_Project.waitForReady()` 轮询就绪 → `dmt_Pcb.getAllPcbsInfo()` → 逐个 `openDocument` + `waitForDocumentReady` + `pcb_Drc.check(true,false,false)` + `pcb_Drc.getDrcResult()`；`dmt_Schematic.getAllSchematicsInfo()` → 逐页 `openDocument` + `sch_Drc.check(true,false,true)`（数组条目按 `type` 统计 `fatalError/error/warn`）。
- 结果：`meta.external.drc = {version, pcb[], sch[], summary}`；`summary.drc` 仅保留 `all_green / pcb_passed / pcb_violations / sch_errors / sch_warnings / lceda_pro_version`。
- `all_green = pcb_violations == 0 且 pcb_passed != false 且 sch_errors == 0`；`all_green=false` 时 verdict 强制 `review_required`。`sch_warn` 仅计数与列规则名。
- 缺 `lceda-pro`、打开失败、会话超时（默认 300s，invoke 预算 270s）均抛 `ProjectError`，由 CLI 转为 `{"ok": false, "error": ...}` 退出码 2。

## 确定性约定

- Python ≥ 3.10，仅标准库。
- 相同输入与版本 → 相同输出；唯一变化字段是 `meta.generated_at`。
- 排序：元件按自然序（`C2 < C10`），网络按字典序，发现按 `severity → rule → claim`（`P0 < P1 < P2 < INFO`）。
- 输出行尾为 `\n`，JSON 缩进 2、`ensure_ascii=False`。
