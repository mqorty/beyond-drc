---
name: beyond-drc
description: 面向嘉立创EDA专业版 .eprj3 工程的只读复核（DRC 之后、打板之前），只做四类可解析检查：供电网络是否已有跨接至地的电容、控制/延时类命名引脚是否孤立、连接器位号是否与 IC 位号同网直连、声明的上拉网络是否有电阻支路且等效阻值在范围内。输出带证据编号的 JSON/Markdown 报告与未知项。当用户问“这块板 DRC 过了能不能打样”“帮我看看 .eprj3 的供电去耦/悬空控制脚/接口直连/上拉”“读一下这个 .eprj3 工程”时使用；不能判断器件耐压、反灌、保护效果、时序或回路稳定性。
license: Apache-2.0
metadata:
  version: 0.7.0
---

# beyond-drc

在 DRC 之后、打板之前复核 `.eprj3` 工程。每条结论都带证据编号；数据不足的部分记为未知项。

## 何时使用

- 用户给出 `.eprj3` 工程路径，问能不能打样、DRC 过了是否就够、有没有隐患。
- 用户关注以下四类问题之一：
  1. 供电网络是否存在跨接至地的电容（不核对容值/数量是否符合手册）。
  2. 控制/延时类命名引脚是否悬空或只形成单引脚网络（按引脚名匹配，不判定输入/输出方向）。
  3. 连接器位号与 IC 位号是否同网直连（按位号前缀识别，不判定器件类型或保护功能）。
  4. 用户显式声明的上拉网络是否有至目标轨的电阻支路、并联等效阻值是否在声明范围内。

不适用：器件耐压/绝对最大额定、反灌与上电时序、保护器件选型与效果、电平兼容、环路稳定性、EMC/热/几何检查；也不支持自动改板、仿真或实测、`.epro2`/`.epru` 旧格式、只有截图没有工程文件。遇到这些需求，说明超出范围，不要把未知项说成通过。

## 运行

在仓库根目录执行（Python 3.10+，仅标准库）：

```bash
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --params intent.json --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --drc --out out/review
python scripts/beyond_drc.py facts  <工程目录或 .eprj3 文件> --out out/facts
```

- `--out` 不能位于工程目录内，否则返回 `ok:false`（退出码 2）。
- `--params` 当前只支持 `pullups`：`{"pullups":[{"net":"CS#","rail":"IOVDD","min_ohm":1000,"max_ohm":10000}]}`。格式/类型/范围非法（如 `min_ohm > max_ohm`、非数值、负值）返回 `ok:false`（退出码 2）；网络或电源轨不在网表、`Value` 无法解析、0Ω 不可算等效阻值记入未知项。未提供 `pullups` 时 R-004 不产生发现并记一条未知项。
- `--drc` 在工程临时副本上启动 `lceda-pro` 无头会话（实测 4.1.128），逐个 PCB 与逐页原理图取 DRC/ERC。只有全部预期文档都成功返回有效结果、PCB 0 违规且原理图 0 error/fatalError 时 `all_green=true`；任何缺页、打开失败、结果格式异常都会使 `complete=false`、`all_green=false`，并新增一条未知项。本机没有 `lceda-pro` 或调用失败返回 `ok:false`（退出码 2）。
- 缺少工程文件或脚本不存在：直接说明，不得编造带 `E-` 编号的结论，也不得引用旧报告。

输出：`report.json`（`meta` / `summary` / `rule_runs` / `findings` / `unknowns` / `evidence`）与 `report.md`（结论、覆盖、DRC 状态、发现、未知项、验证清单、证据索引、覆盖范围）。

## Agent 决策流程

1. 用户只想要网表/连接关系 → 运行 `facts`，不要强行输出风险结论。
2. 用户问打样风险或在不在范围内 → 运行 `review`，有 DRC 结果可用时加 `--drc`。
3. 用户要检查上拉但没给目标轨/范围 → 先询问设计意图；**不得**替用户猜测 `rail`、阻值范围或把缺参数当成通过。
4. 脚本返回 `ok:false` 或报告缺失 → 原样报告错误；不要用上一次的报告替代。
5. 报告里的 `P0/P1/P2`、`INFO`、`inferred`、未知项按原文转述，不改 severity。

## 汇报口径

1. 先报 `verdict` 与计数：`review_required`（存在 P0/P1/P2，或 DRC 非全绿/取证不完整）、`no_finding_within_scope`（本版本规则与已读数据范围内没有待处理项，可能含 INFO 与未知项）。只有这两种 verdict；输入无法解析时 CLI 返回 `ok:false`，不是报告 verdict。
2. 若 `summary.drc` 非空，先报 `all_green`、`complete`、每个 PCB 的 `state` 与违规数、每页原理图 error/warn 数；`complete=false` 时列出 `issues`，不能称为全绿。
3. 逐条报 `F-xxx`：严重度、规则与失效类、通道、claim、证据编号及定位、影响、验证方法。`inferred` 的“待验证”前缀保留；`INFO` 按观察陈述，不表述为缺陷。
4. 单列未知项 `U-xxx`：缺什么、怎么补；最后给验证清单与证据索引。

## 规则表（v0.6）

| 规则 | 失效类 | 检查内容 | 通道 | 严重度 | 输入 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| R-001 | FC-P05 | 供电命名网络上未见任一电容跨接至地（`*VDD`/`VDD*`/`*VCC`/`VCC*`/`VIN`/`VBAT`/`VBUS`/`V+` 引脚；不含 `VREF*`） | deterministic | P2 | facts |
| R-002 | FC-P03 | 控制/延时类命名候选引脚（EN/RESET/CT/BOOT 等；不含 PG/PGOOD/POK 状态输出）所在网络为空或仅含自身引脚（未判定引脚方向） | inferred | P2 | facts |
| R-003 | FC-I07 | 信号网络成员仅含连接器位号与 IC 位号（位号前缀识别，不含其他位号），按连接器聚合 | deterministic | INFO | facts |
| R-004 | FC-I04 | 声明的上拉网络缺少至声明电源轨的电阻支路，或并联等效阻值超出声明范围 | deterministic | P1 / P2 | facts + params |
| R-005 | FC-I01 | 网络电压区间超过引脚手册绝对最大额定 | deterministic/inferred | P0 / P2 | facts + params + datasheet |
| R-006 | FC-I01 | 信号相对本地供电偏移超过手册允许值 | deterministic | P0 | facts + params + datasheet |
| R-009 | FC-P07 | 声明上电顺序区间不满足最小间隔 | deterministic/inferred | P1 / P2 | params |
| R-014 | FC-P01 | 负载预算超出源器件额定/降额能力 | deterministic | P0 / P1 | facts + params + datasheet |
| R-015 | FC-G01 | 去耦电容焊盘中心距超过声明阈值 | deterministic | P1 | facts + params + geometry |

## 边界

- 只读工程目录：不写入、不重命名、不删除；产物只写到 `--out` 指定目录（默认 `out/`），且拒绝 `--out` 指向工程目录内部。
- `--drc` 只在工程临时副本上操作；不执行仿真或实测，报告缺少 `--drc` 时把 DRC 状态记为 `U-xxx`。
- 器件手册参数不凭记忆填写：未知即 `U-xxx`，获取方式写入未知项与 finding 的验证字段。
- 规则按失效类别组织，不绑定具体位号或芯片型号；设计意图来自 `--params`，不内置于规则。
- 结论限定在本版本规则与已读取数据范围内；单工程只支持一个有效（非空）PCB 板，多个非空 PCB 板直接报错。

## 参考

- `references/scope.md`：实际覆盖与未覆盖边界、只读约定
- `references/architecture.md`：解析口径、facts 字段、参数校验、DRC 完整性
- `references/failure-taxonomy.md`：失效类与四条规则映射
- `references/output-contract.md`：报告字段、编号与 verdict 语义
- `docs/capability-plan.md`：六类能力（耐压/反灌/时序/保护/余量/几何）升级路线
- `examples/intent.example.json`：`--params` 示例
- `docs/`：评审记录、变异基准、盲测与进度
