---
name: beyond-drc
description: 面向嘉立创EDA专业版 .eprj3 工程的只读复核（DRC 之后、打板之前）。离线解析元件/网表/焊盘几何，运行 18 条规则：供电去耦存在性、控制类命名引脚孤立、连接器-IC 位号直连、声明上拉支路与阻值；并在提供 --params 设计意图与 --datasheet 手册事实时核对耐压/相对供电偏移、断电钳位注入与二极管/MOS 反灌路径、上电顺序、PG→EN 互锁、RC 复位释放、TVS/保险丝选型匹配、电源负载余量、去耦距离、散热过孔、禁布区净空与同网络铜层连通性（开路检查）。输出带证据编号的 JSON/Markdown 报告与未知项；可选 --drc 无头调用 lceda-pro 取 PCB DRC 与逐页 ERC。当用户问“这块板 DRC 过了能不能打样”“帮我看看 .eprj3 的耐压/反灌/时序/保护/电源余量/布局”“读一下这个 .eprj3 工程”时使用。缺参数或手册事实时只给未知项，不做仿真或实测。
license: Apache-2.0
metadata:
  version: 0.13.0
---

# beyond-drc

在 DRC 之后、打板之前复核 `.eprj3` 工程。每条结论都带证据编号；数据不足的部分记为未知项。

## 何时使用

- 用户给出 `.eprj3` 工程路径，问能不能打样、DRC 过了是否就够、有没有隐患。
- 用户要求检查以下任一类别（前提是提供对应数据）：
  1. **拓扑类（仅需工程）**：去耦电容存在性（R-001）；控制类命名引脚孤立（R-002）；连接器位号与 IC 位号同网（R-003）；声明上拉支路与阻值（R-004，需 `pullups`）。
  2. **耐压**：网络电压区间 vs 引脚绝对最大额定（R-005）；信号相对本地供电偏移（R-006）。
  3. **反灌**：断电钳位注入电流（R-007）；声明状态下二极管/体二极管有向反灌路径（R-008）。
  4. **时序**：声明上电顺序间隔（R-009）；PG→EN 硬件互锁（R-010）；RC 复位释放估算（R-011）。
  5. **保护**：TVS 的 VRWM 与指定脉冲下 Vc 匹配（R-012）；保险丝串联路径、额定电压、分断能力与切断时间（R-013）。
  6. **电源余量**：声明负载预算 vs 源器件额定/降额输出（R-014）。
  7. **布局与铜连通**：去耦电容到目标引脚焊盘中心距（R-015）；散热焊盘区域过孔计数（R-016）；禁布区内被禁止的走线/过孔/覆铜/器件（R-017）；同网络焊盘在铜层分成多个连通组（R-018，仅需工程几何）。

不适用/不能判断：器件内部结构建模与任意模拟电路求解、栅极动态与完整上电波形仿真、完整三维覆铜布尔、回流/EMC/热分析、焊盘旋转轮廓精算、电平兼容、自动改板、`.epro2`/`.epru` 旧格式、只有截图没有工程文件。遇到这些需求，说明超出范围，不要把未知项说成通过。

## 运行

在仓库根目录执行（Python 3.10+，仅标准库）：

```bash
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --params intent.json --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --params intent.json --datasheet datasheet_facts.json --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --drc --out out/review
python scripts/beyond_drc.py facts  <工程目录或 .eprj3 文件> --out out/facts
```

- `--out` 不能位于工程目录内，否则返回 `ok:false`（退出码 2）。
- `--params` 支持 `pullups` 与 v0.11 的 `rails/states/signals/roles/injection_checks/interlocks/rc_models/protection/fuses/timing/sequence_requirements/power_budget/geometry`（`geometry.keepouts` 定义禁布区）；格式见 `examples/constraints.example.json`。**所有参数段都在启动时做严格 schema 校验**（未知顶层字段、类型错误、逆序/非有限区间、非法枚举、缺失必填字段均返回 `ok:false`、退出码 2，不会崩溃或静默跳过）；语义层面的位号/引脚/网络名不在工程中则在对应规则里转为未知项。未提供某段时，对应规则在 `rule_runs` 中标记 `not_configured`（不产生发现与未知项）。
- `--datasheet` 读入 `datasheet_facts.json`（schema_version 1/2），每条事实必须带 `source{file,sha256(64位十六进制),revision,page,quote}`；`id` 唯一、`pin` 精确匹配（带引脚的事实不会匹配其他引脚或元件级查询）；事实的 value/unit/condition/kind 任一不同即按冲突记未知项。`kind="typical"` 的典型值/估算值**不得支撑 P0**，命中时自动降级为 `P2 inferred` 并在 claim 标注“典型值”；缺事实、冲突、单位不符、条件不匹配一律记未知项，不猜测。
- `scripts/template_facts.py <工程> --out out/templates` 可从工程 facts 生成**未确认**的 `params.template.json` 与 `datasheet_facts.template.json`：只列候选位号/MPN/引脚/网络，所有电气数值与手册来源留空。Agent 必须先向用户逐项确认，不得把模板当作有效事实或已确认参数填入 review。
- `--drc-all-violations`（配合 `--drc`）：把每个 PCB 的完整违规列表写入 `meta.external.drc.pcb[].result.violations`（默认只保留前 20 条），供标定/差分工作流使用。
- `--drc` 在工程临时副本上启动 `lceda-pro` 无头会话（实测 4.1.128），逐个 PCB 与逐页原理图取 DRC/ERC。只有全部预期文档都成功返回有效结果、PCB 0 违规且原理图 0 error/fatalError 时 `all_green=true`；任何缺页、打开失败、结果格式异常都会使 `complete=false`、`all_green=false`，并新增一条未知项。本机没有 `lceda-pro` 或调用失败返回 `ok:false`（退出码 2）。**DRC 联合门控**：`--drc` 先于规则运行；若 DRC 报 `Netlist Error`（原理图与 PCB 网表不一致），所有依赖网表/元件属性的 deterministic finding 统一降级为 `P2 inferred` 并加“待验证（DRC 报 Netlist Error…）”，同时新增一条 `about=project` 未知项要求重新同步网表。
- 缺少工程文件或脚本不存在：直接说明，不得编造带 `E-` 编号的结论，也不得引用旧报告。

输出：`report.json`（`schema_version` / `meta` / `summary` / `rule_runs` / `missing_inputs` / `findings` / `unknowns` / `evidence`）与 `report.md`（结论、覆盖、DRC 状态、发现、未知项、验证清单、证据索引、覆盖范围）。
- `rule_runs[]` 每条规则含 `configured` 与 `status`：`not_configured`（未提供所需参数，规则**不会被执行**，也不产生未知项）、`evaluated`（已检查且无发现）、`evaluated_with_unknowns`（有发现或存在残留未知项，如 R-001/012/013/016/017）、`abstained`（有输入但无结论、全部落入未知项）。每条 finding 另有稳定结构指纹 `fingerprint` 与只读建议 `suggestion{action,requires_confirmation,note}`（不会自动修改工程）。`summary.coverage` 给出 `rules_configured/rules_evaluated/rules_abstained/rules_not_configured` 等计数；`missing_inputs[]` 列出未配置规则还缺什么输入，Agent 应据此向用户提出最小补充问题，而不是笼统说“都检查过了”。

## Agent 决策流程

1. 用户只想要网表/连接关系 → 运行 `facts`，不要强行输出风险结论。
2. 用户问打样风险或在不在范围内 → 运行 `review`，有 DRC 结果可用时加 `--drc`。
3. 用户要检查上拉/耐压/反灌/时序/保护/余量/布局但没给设计意图或手册事实 → 先询问电压区间、额定值、引脚方向、阈值等；**不得**替用户猜 `rail`、阻值范围、手册数值或默认断电电压，也不得把缺参数当成通过。
4. 脚本返回 `ok:false` 或报告缺失 → 原样报告错误；不要用上一次的报告替代。
5. 报告里的 `P0/P1/P2`、`INFO`、`inferred`、未知项按原文转述，不改 severity；`inferred` 的“待验证”前缀保留。

## 汇报口径

1. 先报 `verdict` 与计数：`review_required`（存在 P0/P1/P2，或 DRC 非全绿/取证不完整）、`no_finding_within_scope`（本版本规则与已读数据范围内没有待处理项，可能含 INFO 与未知项）。只有这两种 verdict；输入无法解析时 CLI 返回 `ok:false`，不是报告 verdict。
2. 若 `summary.drc` 非空，先报 `all_green`、`complete`、每个 PCB 的 `state` 与违规数、每页原理图 error/warn 数；`complete=false` 时列出 `issues`，不能称为全绿。
3. 逐条报 `F-xxx`：严重度、规则与失效类、通道、claim、证据编号及定位、影响、验证方法。`inferred` 的“待验证”前缀保留；`INFO` 按观察陈述，不表述为缺陷。
4. 单列未知项 `U-xxx`：缺什么、怎么补；最后给验证清单与证据索引。
5. 覆盖表必须如实：`rules_configured` 才表示规则有输入；未配置的规则（`not_configured`）不得说成“已检查”或“通过”，应结合 `missing_inputs` 向用户说明还缺哪些参数/手册事实；`abstained` 表示因缺数据未下结论。

## 规则表（v0.11）

| 规则 | 失效类 | 检查内容 | 通道 | 严重度 | 输入 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| R-001 | FC-P05 | 供电命名网络上未见任一电容跨接至地（`*VDD`/`VDD*`/`*VCC`/`VCC*`/`VIN`/`VBAT`/`VBUS`/`V+` 引脚；不含 `VREF*`） | deterministic | P2 | facts |
| R-002 | FC-P03 | 控制/延时类命名候选引脚（EN/RESET/CT/BOOT 等）网络为空或仅含自身引脚（未判定引脚方向） | inferred | P2 | facts |
| R-003 | FC-I07 | 信号网络成员仅含连接器位号与 IC 位号，按连接器聚合 | deterministic | INFO | facts |
| R-004 | FC-I04 | 声明的上拉网络缺少至声明电源轨的电阻支路，或并联等效阻值超出声明范围 | deterministic | P1 / P2 | facts + params |
| R-005 | FC-I01 | 网络电压区间超过引脚手册绝对最大额定 | deterministic/inferred | P0 / P2 | facts + params + datasheet |
| R-006 | FC-I01 | 信号相对本地供电偏移区间超过手册允许值（多电源域必须用 `roles.supply_pin/supply_net` 绑定；下限确定越界 P0，区间跨界 P2 inferred） | deterministic/inferred | P0 / P2 | facts + params + datasheet |
| R-007 | FC-P02 | 断电钳位注入电流区间超过引脚允许注入电流 | deterministic/inferred | P0 / P1 | facts + params + datasheet |
| R-008 | FC-P02 | 声明状态下已上电轨到断电轨存在模型化反灌路径 | inferred | P1 | facts + params |
| R-009 | FC-P07 | 声明上电顺序区间不满足最小间隔 | deterministic/inferred | P1 / P2 | params |
| R-010 | FC-P07 | 声明的 PG→EN 硬件互锁缺失或连接不符 | deterministic/inferred | P1 | facts + params |
| R-011 | FC-P07 | RC 复位释放时间估算超出声明范围（理想阶跃一阶 RC） | inferred | P1 / P2 | facts + params |
| R-012 | FC-P04 | TVS 的 VRWM/Vc 与正常电压或允许瞬态不匹配（Vc 仅按同脉冲同电流（μs/us 归一）条件点判断；手册最大保证值超限为 P1 选型保证缺口，不宣称实际必然过压；更高电流点记未知项；回流端须接地） | deterministic/inferred | P1 / P2 | facts + params + datasheet |
| R-013 | FC-P04 | 保险丝未串联/被直流通路旁路（仅 ≤1Ω 电阻/电感/磁珠；电容与未建模方向的 D/Q 不计）/额定电压或分断能力不足/预熔-切断时间超限（区间跨界降级为 inferred） | deterministic/inferred | P0 / P1 / P2 | facts + params + datasheet |
| R-014 | FC-P01 | 按声明负载最大合计（假设同时工作）超出源器件额定/降额能力（要求 `complete=true`、`source_pin` 或输出类引脚名确认输出端、负载位号存在且非负） | deterministic/inferred | P0 / P1 / P2 | facts + params + datasheet |
| R-015 | FC-G01 | 去耦电容焊盘中心距超过声明阈值 | deterministic | P1 | facts + params + geometry |
| R-016 | FC-G02 | 散热焊盘区域同网络过孔数少于声明要求 | deterministic | P1 | facts + params + geometry |
| R-017 | FC-G03 | 禁布区内存在被禁止的走线/过孔/覆铜/器件（POURED 填充+孔洞奇偶） | deterministic | P1 | facts + params + geometry |
| R-018 | FC-I08 | 同网络焊盘在铜层未连通/疑似未连通（分成多个连通组）：无过孔、无覆铜、仅轴对齐矩形焊盘与走线的简单路径已通过 CAL-B 标定，可给 P1 deterministic；含过孔/覆铜/非轴对齐焊盘仍为 P1 inferred | deterministic/inferred | P1 | facts + geometry |

## 边界

- 只读工程目录：不写入、不重命名、不删除；产物只写到 `--out` 指定目录（默认 `out/`），且拒绝 `--out` 指向工程目录内部。
- `--drc` 只在工程临时副本上操作；不执行仿真或实测，报告缺少 `--drc` 时把 DRC 状态记为 `U-xxx`。
- 器件手册参数不凭记忆填写：未知即 `U-xxx`，获取方式写入未知项与 finding 的验证字段。
- 规则按失效类别组织，不绑定具体位号或芯片型号；设计意图来自 `--params`，手册事实来自 `--datasheet`。
- 数值一律区间化：仅当区间下限确定越界时才 deterministic P0；区间跨阈值记 inferred（P1/P2），不使用经验默认值（如“去耦必须 <2mm”）。
- 手册事实分保证值/典型值：`kind="typical"` 不得支撑 P0；同条件/引脚/单位/条件冲突一律弃判。
- 独立标定：`tools/calibration.py` 在公开 fixture 副本上通过 lceda-pro 读回坐标、手算距离与 DRC 差分验证 CAL-A/B/C/D（24/24，见 `docs/calibration-result.md`）；R-018 仅对简单路径给 deterministic，含过孔/覆铜仍为 inferred；R-012/R-013 入口顺序遇覆铜或额外 T 分支焊盘按未知项弃判。
- 几何能力限定为已标定的双层正片板（层 1/2）：焊盘用旋转后的轴向包围盒，POURED 填充按外环+孔洞奇偶拆分独立铜岛、描边按折线拆分，ARC 按误差 ≤0.01mm 自适应采样；多层/负片内电层/盲埋孔（层跨度未知）、重复焊盘号、非金属化孔带网络、不可解析覆铜均记未知项，不硬下结论。R-018 铜层开路为近似几何结论（P1 inferred）。
- 结论限定在本版本规则与已读取数据范围内；单工程只支持一个有效（非空）PCB 板，多个非空 PCB 板直接报错。

## 参考

- `references/scope.md`：实际覆盖与未覆盖边界、只读约定
- `references/architecture.md`：解析口径、facts 字段、参数校验、DRC 完整性
- `references/failure-taxonomy.md`：失效类与规则映射
- `references/output-contract.md`：报告字段、编号与 verdict 语义
- `docs/capability-plan.md`：六类能力（耐压/反灌/时序/保护/余量/几何）升级路线
- `examples/intent.example.json`、`examples/constraints.example.json`、`examples/datasheet_facts.example.json`：参数与手册事实格式
- `docs/`：评审记录、变异基准、盲测与进度
