# beyond-drc

> 面向原理图与 PCB 的通用 AI 设计复核（Agent Skill）

beyond-drc 读取嘉立创 EDA 专业版 `.eprj3` 工程的网表、BOM、PCB 几何与 DRC/ERC 结果，在 **DRC 之后、打板之前** 做设计复核，输出带证据编号的发现、覆盖情况与验证计划。默认**只读**：不改工程、不自动修复、不画板。

`#嘉立创EDA AI生态热身赛`

## 当前状态：仓库骨架（v0.1.0-skeleton）

本仓库目前只有**契约与计划**：`SKILL.md`、`references/` 下的范围/架构/失效类候选目录/输出契约、`docs/` 下的决策与路线图。

- 解析器、规则引擎、报告生成器：**尚未实现**
- 测试与 fixture：**尚未入库**
- README 与 SKILL.md 中提到的命令与产物是**目标接口**，不是可运行现状

真实进度以 [docs/status.md](docs/status.md) 为准。

## 它要解决什么

DRC 只验证工具模型内是否自洽（间距、短路、未连接）。有一类失效 DRC 天然看不见：需要**器件语义、手册参数、网络拓扑意图**才能判定。例如：

- 供电轨上的负载之和超过稳压器额定（DRC 不算电流）；
- 上电瞬间，未上电电源域的 IO 被已上电域经体二极管反灌；
- 使能脚 / BOOT 配置脚悬空，上电默认状态不可预期；
- 3.3V 输出直连 1.8V 耐压引脚，或推挽输出对推挽输出；
- 保护器件位置或选型不成立（TVS 在限流之后、反接保护 MOS 的 Vgs 超限）。

beyond-drc 把这类失效按**失效类别**组织（不绑定某颗芯片或某块板），每条结论必须引用证据编号；没有证据就输出为未知项，不猜。

## V1 范围（刻意收窄）

| 主线 | 状态（骨架阶段） |
|---|---|
| 电源与上电通路：供电余量、反灌与倒灌、时序/使能、保护器件 | 失效类候选已列出，未实现 |
| 引脚级电气边界：耐压、电平、双驱动、上下拉/strap、专用引脚误用 | 失效类候选已列出，未实现 |
| 布局几何粗检：去耦电容距离、散热焊盘过孔、晶振/天线净空 | 仅限可直接几何计算的项 |

明确**不做**：回流路径/热/信号完整性仿真、自动修复、自动布局布线、全领域大而全检查表、任何“保证安全/可制造”的宣称。

## 目录结构

```
beyond-drc/
├── SKILL.md                    # Agent Skill 入口（按 Agent Skills 规范，渐进披露）
├── references/                 # 按需加载的细则
│   ├── scope.md                # 定位、非目标、只读边界
│   ├── architecture.md         # 数据流：离线解析为主干，CLI 为可选增强
│   ├── failure-taxonomy.md     # 失效类候选目录（FC-xx）与 DRC 盲区说明
│   └── output-contract.md      # 输出契约：R/FC/E/U 编号、通道、severity
├── scripts/                    # （待实现）确定性解析与规则脚本
├── fixtures/                   # （待入库）真实工程与最小变异样本
├── tests/                      # （待实现）可运行测试
├── docs/                       # 决策记录、路线图、进度
└── LICENSE                     # Apache-2.0
```

## 数据入口

`.eprj3` 是文件夹化工程，`.esch2` / `.epcb2` 是逐行 JSON 记录流，**纯文本、可离线只读解析**。因此设计是：

- **主干**：Python 标准库直接读取工程目录，抽成确定性事实文件，不依赖 GUI；
- **可选增强**：`lceda-pro` 官方 CLI 用于取 DRC/ERC 结果、导出网表/BOM 与 `format validate` 校验；它需要运行中的编辑器窗口，不能作为硬依赖。

## 与最接近的同类项目的差异

| 对比 | 我们的做法 |
|---|---|
| BoardProof | 它有 ngspice 仿真；我们不拼仿真，拼 `.eprj3` 原生离线解析、DRC 盲区分层、未知项记账 |
| dsh-eda-review | 它面向 `.epro2/.epru` 旧格式、绑定 DSH 宿主；我们面向 `.eprj3`、宿主无关 |
| easyeda-mcp-pro | 它是 MCP 工具集；我们是可移植的 Skill |

## 使用（目标接口，当前不可运行）

```bash
# 期望形态（待实现后再更新为真实用法）
# python scripts/beyond_drc.py review <工程.eprj3 路径> --out out/review
```

## 参考

- 仓库：<https://github.com/mqorty/beyond-drc>
- Anthropic Agent Skills 规范：<https://claude.com/docs/skills/how-to>
- 嘉立创 EDA 专业版 CLI 文档：<https://prodocs.lceda.cn/cn/api/guide/cli.html>

## 许可

Apache-2.0，见 [LICENSE](LICENSE)。
