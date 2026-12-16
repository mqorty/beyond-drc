---
name: beyond-drc
description: 面向嘉立创EDA专业版 .eprj3 工程的只读设计复核（DRC 之后、打板之前），覆盖电源与上电通路、引脚级电气边界等失效类，输出带证据编号的 JSON/Markdown 报告与验证清单。当用户问“这块板 DRC 过了能不能打样”“帮我复核这块板的供电/上电/接口有没有隐患”“读一下这个 .eprj3 工程”时使用。
license: Apache-2.0
metadata:
  version: 0.2.0
---

# beyond-drc

在 DRC 之后、打板之前复核 `.eprj3` 工程。每条结论都带证据编号；数据不足的部分记为未知项。

## 何时使用

- 用户给出 `.eprj3` 工程路径，问能不能打样、DRC 过了是否就够、有没有隐患。
- 用户关注供电轨、稳压器、反灌、使能与复位、保护器件、引脚耐压、接口防护等问题。
- 用户需要可核对的复核报告，而不是口头判断。

不适用：要改板或自动修复、要仿真/实测结论、`.epro2`/`.epru` 旧格式、只有截图没有工程文件。这些情况说明不支持并指向对应工具。

## 运行

在仓库根目录执行（Python 3.10+，仅标准库）：

```bash
python scripts/beyond_drc.py review <工程目录或 .eprj3 文件> --out out/review
python scripts/beyond_drc.py facts  <工程目录或 .eprj3 文件> --out out/facts
```

输出文件：

- `report.json`：结构化报告（`meta` / `summary` / `rule_runs` / `findings` / `unknowns` / `evidence`）
- `report.md`：可读报告，顺序固定为结论、覆盖表、发现、未知项、验证清单、证据索引、覆盖范围

若脚本不存在，说明当前环境缺少 beyond-drc 仓库，不得生成带 `E-` 编号的结论。

## 汇报口径

1. 先报 `verdict` 与计数：`review_required`（有待处理或待核对项）、`no_finding_within_scope`（本版本规则与已读数据范围内未发现问题）、`cannot_review`（输入不足）。
2. 报覆盖表：每条形如 `R-001 FC-P05 供电网络缺少对地电容 发现 0 未知 1`。
3. 逐条报 finding：编号、严重度、规则与失效类、通道、claim、证据编号及定位、影响、验证方法。`inferred` 条目的 claim 原文带“待验证”，转述时保留。
4. 单列未知项 `U-xxx`：缺什么、怎么补。
5. 不修改 severity；`P0` 条目原样转述。

## 流程

1. `facts` 阶段（`bdrc.eprj3`）：读 `.eprj3` 索引与 `pcb/*.epcb2`，解析符号引脚表、器件属性、`PAD_NET` 焊盘网络，产出 `project.json` / `components.json` / `nets.json`。
2. `review` 阶段（`bdrc.rules`）：按规则表逐条评估，触发时生成带证据引用与关联未知项的 finding。
3. 报告阶段（`bdrc.report`）：去重证据与未知项、分配 `F/E/U` 编号、写 JSON 与 Markdown。

细节见 `references/architecture.md`，字段定义见 `references/output-contract.md`。

## 规则表（v0.2）

| 规则 | 失效类 | 检查内容 | 通道 | 严重度 |
| :--- | :--- | :--- | :--- | :--- |
| R-001 | FC-P05 | 供电网络上没有连接在该网络与地之间的电容 | deterministic | P1 |
| R-002 | FC-P03 | 控制/延时类引脚（EN/RESET/CT/BOOT 等）未连接任何网络 | inferred | P2 |
| R-003 | FC-I07 | 外部连接器与器件引脚位于同一信号网络直连，路径上无串联器件 | deterministic | P2 |

## 边界

- 只读工程目录：不写入、不重命名、不删除；产物只写到 `--out` 指定目录（默认 `out/`）。
- 不执行 DRC/ERC、仿真或实测；报告缺少 DRC 状态时记为 `U-xxx`。
- 器件手册参数不凭记忆填写：未知即 `U-xxx`，获取方式写入未知项与 finding 的验证字段。
- 规则按失效类别组织，不绑定具体位号或芯片型号。
- 结论限定在本版本规则与已读取数据范围内。

## 目录导航

- `references/scope.md`：覆盖范围、非目标、只读约定、缺数据处理
- `references/architecture.md`：数据流、facts 结构、模块职责、确定性约定
- `references/failure-taxonomy.md`：失效类目录与规则映射
- `references/output-contract.md`：报告字段、编号与通道定义
- `docs/`：决策记录、路线图、进度
