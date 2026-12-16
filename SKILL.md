---
name: beyond-drc
description: 面向嘉立创EDA专业版 .eprj3 工程的只读设计复核（DRC 之后、打板之前），覆盖电源与上电通路、引脚级电气边界等失效类，输出带证据编号的 JSON/Markdown 报告与验证清单。当用户问“这块板 DRC 过了能不能打样”“帮我复核这块板的供电/上电/接口有没有隐患”“读一下这个 .eprj3 工程”时使用。
license: Apache-2.0
metadata:
  version: 0.5.0
---

# beyond-drc

在 DRC 之后、打板之前复核 `.eprj3` 工程。每条结论都带证据编号；数据不足的部分记为未知项。

## 何时使用

- 用户给出 `.eprj3` 工程路径，问能不能打样、DRC 过了是否就够、有没有隐患。
- 用户关注供电轨、稳压器、反灌、使能与复位、上拉/strap、接口防护等问题。
- 用户需要可核对的复核报告，而不是口头判断。

不适用：要改板或自动修复、要仿真/实测结论、`.epro2`/`.epru` 旧格式、只有截图没有工程文件。这些情况说明不支持并指向对应工具。

## 运行

在仓库根目录执行（Python 3.10+，仅标准库）：

```bash
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --params intent.json --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --drc --out out/review
python scripts/beyond_drc.py facts  <工程目录或 .eprj3 文件> --out out/facts
```

`--drc` 在工程临时副本上启动 `lceda-pro` 无头会话，运行 PCB DRC 与各页原理图 DRC，结果写入 `report.json`（`meta.external.drc`、`summary.drc`）并在 `report.md` 增加「DRC 状态」段；不打开或修改原工程。本机没有 `lceda-pro` 时该选项返回 `ok:false`（退出码 2）。

`--params` 是可选的设计意图参数文件，当前支持声明需要上拉的网络：

```json
{"pullups": [{"net": "CS#", "rail": "IOVDD", "min_ohm": 1000, "max_ohm": 10000}]}
```

未提供 `pullups` 时，R-004 不产生发现，并记一条未知项。

输出文件：

- `report.json`：结构化报告（`meta` / `summary` / `rule_runs` / `findings` / `unknowns` / `evidence`）
- `report.md`：可读报告，顺序固定为结论、覆盖表、发现、未知项、验证清单、证据索引、覆盖范围

若脚本不存在，说明当前环境缺少 beyond-drc 仓库，不得生成带 `E-` 编号的结论。

## 汇报口径

1. 先报 `verdict` 与计数：`review_required`（存在 P0/P1/P2 待处理项，或 DRC 存在 error/违规）、`no_finding_within_scope`（本版本规则与已读数据范围内没有待处理项，可能含 INFO 观察与未知项）、`cannot_review`（输入不足）。
2. 若 `summary.drc` 非空，先报 DRC 状态：`all_green`、每个 PCB 的 `state` 与违规数、每页原理图的 error/warn 数及规则名。`all_green=false` 时即使发现列表为空也属 `review_required`。
3. 报覆盖表：每条形如 `R-001 FC-P05 供电网络上没有跨接至地的电容 发现 0 未知 1`。
3. 逐条报 finding：编号、严重度、规则与失效类、通道、claim、证据编号及定位、影响、验证方法。`inferred` 条目的 claim 原文带“待验证”，转述时保留；`INFO` 条目按观察陈述，不表述为缺陷。
4. 单列未知项 `U-xxx`：缺什么、怎么补。
5. 不修改 severity；`P0` 条目原样转述。

## 流程

1. `facts` 阶段（`bdrc.eprj3`）：读 `.eprj3` 索引与 `pcb/*.epcb2`，解析符号引脚表、器件属性、`PAD_NET` 焊盘网络，产出 `project.json` / `components.json` / `nets.json`。
2. `review` 阶段（`bdrc.rules`）：读 facts 与可选 `--params`，逐条规则评估，返回 findings 与规则级未知项；证据与未知项在报告阶段统一编号。
3. 报告阶段（`bdrc.report`）：去重证据与未知项、分配 `F/E/U` 编号、写 JSON 与 Markdown。

细节见 `references/architecture.md`，字段定义见 `references/output-contract.md`。

## 规则表（v0.4）

| 规则 | 失效类 | 检查内容 | 通道 | 严重度 | 输入 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| R-001 | FC-P05 | 供电网络上没有连接该网络与地的电容（`*VDD`/`VDD*`/`*VCC`/`VCC*`/`VIN`/`VBAT`/`VBUS`/`V+` 引脚） | deterministic | P2 | facts |
| R-002 | FC-P03 | 控制/延时类输入引脚（EN/RESET/CT/BOOT 等；不含 PG/PGOOD/POK 等状态输出）所在焊盘网络为空 | inferred | P2 | facts |
| R-003 | FC-I07 | 网络仅由连接器引脚与 IC 引脚组成（无其他器件），按连接器聚合 | deterministic | INFO | facts |
| R-004 | FC-I04 | 声明的上拉网络无通向声明电源轨的电阻支路，或并联等效阻值超出声明范围 | deterministic | P1 / P2 | facts + params |

## 边界

- 只读工程目录：不写入、不重命名、不删除；产物只写到 `--out` 指定目录（默认 `out/`）。
- 不执行仿真或实测；报告缺少 `--drc` 时，把 DRC 状态记为 `U-xxx`。
- 器件手册参数不凭记忆填写：未知即 `U-xxx`，获取方式写入未知项与 finding 的验证字段。
- 规则按失效类别组织，不绑定具体位号或芯片型号；设计意图来自 `--params`，不内置于规则。
- 结论限定在本版本规则与已读取数据范围内。

## 目录导航

- `references/scope.md`：覆盖范围、非目标、只读约定、缺数据处理
- `references/architecture.md`：数据流、facts 结构、params 格式、模块职责
- `references/failure-taxonomy.md`：失效类目录与规则映射
- `references/output-contract.md`：报告字段、编号与通道定义
- `examples/intent.example.json`：`--params` 示例
- `docs/`：决策记录、路线图、进度
