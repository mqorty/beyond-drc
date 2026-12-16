# beyond-drc

面向原理图与 PCB 的通用 AI 设计复核（Agent Skill）。

beyond-drc 读取嘉立创 EDA 专业版 `.eprj3` 工程，在 DRC 之后、打板之前做设计复核：解析网表、器件属性与符号引脚表，按失效类别运行确定性规则，输出带证据编号的 JSON / Markdown 报告与验证清单。默认只读。

`#嘉立创EDA AI生态热身赛`

## 能力

- **离线解析 `.eprj3`**：`.esch2` / `.epcb2` 为逐行 JSON 记录流，Python 标准库直读，不依赖编辑器窗口。
- **证据可追溯**：失效类 `FC-xx`、规则 `R-xxx`、发现 `F-xxx`、证据 `E-xxx`、未知项 `U-xxx`。
- **三条通道**：`deterministic`（规则算得）、`inferred`（推断，claim 标“待验证”）、`unknown`（数据不足，只进未知项）。
- **只读**：产物写到 `out/`，不改工程文件。

## 已实现规则（v0.2）

| 规则 | 失效类 | 检查内容 | 通道 | 严重度 |
| :--- | :--- | :--- | :--- | :--- |
| R-001 | FC-P05 | 供电网络上没有连接在该网络与地之间的电容 | deterministic | P1 |
| R-002 | FC-P03 | 控制/延时类引脚（EN/RESET/CT/BOOT 等）未连接任何网络 | inferred | P2 |
| R-003 | FC-I07 | 外部连接器与器件引脚位于同一信号网络直连，路径上无串联器件 | deterministic | P2 |

## 安装与要求

- Python 3.10+，无第三方依赖。
- 作为 Agent Skill 使用时，将仓库目录放入宿主的 skills 目录，或让 Agent 读取 `SKILL.md`。

```bash
git clone https://github.com/mqorty/beyond-drc.git
cd beyond-drc
```

## 使用

```bash
# 抽取确定性事实（project.json / components.json / nets.json）
python scripts/beyond_drc.py facts fixtures/AD5941-EIS --out out/facts

# 运行规则并生成报告（report.json / report.md）
python scripts/beyond_drc.py review fixtures/AD5941-EIS --out out/review
```

`review` 的标准输出为一行 JSON 摘要：

```json
{"ok": true, "out": "out/review", "files": ["report.json", "report.md"], "verdict": "review_required", "findings": 8, "unknowns": 4}
```

输入错误时返回 `{"ok": false, "error": "..."}`，退出码 2。

### 在 AD5941-EIS 上的结果

`fixtures/AD5941-EIS` 为一块 42 元件、36 网络的真实工程。`review` 输出：

- 结论 `review_required`：P0 0 / P1 0 / P2 8，未知项 4。
- R-002 命中 1 项：`U2.CT`（TPS3808G33DBVR 的延时配置脚）未连接任何网络，标注为 `inferred`，需查手册确认悬空默认行为。
- R-003 命中 7 项：`J1` 的 CE/RE/WE 与 `J2` 的 RESET#/GPIO0/GPIO1/GPIO2 直接连到 `U1`（AD5941）引脚，路径上没有串联电阻或保护器件。
- R-001 命中 0 项：AVDD、DVDD、IOVDD、AVDD_REG、DVDD_REG_1V8 等供电轨均有对地电容；容值是否满足手册要求记为未知项。

报告全文由命令复现，`report.json` 内记录输入文件 sha256、版本与执行命令。

## 输出结构

`report.json` 顶层字段：

| 字段 | 内容 |
| :--- | :--- |
| `meta` | skill 版本、生成时间、命令、输入路径与文件哈希 |
| `summary` | verdict、按严重度计数、覆盖率 |
| `rule_runs` | 每条规则的发现数与未知项数 |
| `findings` | `F-xxx`：规则、失效类、severity、channel、claim、evidence、unknowns、impact、verify |
| `unknowns` | `U-xxx`：关联对象、缺失信息、获取方式 |
| `evidence` | `E-xxx`：source、locator、excerpt |

`report.md` 按固定顺序渲染：结论、覆盖与未知项、发现、未知项、验证清单、证据索引、覆盖范围。

## 测试

```bash
python -m unittest discover -s tests -v
```

35 个测试，覆盖记录流解析、fixture 事实抽取（元件/网络/引脚计数、符号引脚名映射）、三条规则的正例与负例（含串联电阻、电源网络、对地电容）、报告结构与确定性、CLI 错误路径。

## 目录结构

```
beyond-drc/
├── SKILL.md                       # Agent Skill 入口
├── README.md
├── references/
│   ├── scope.md                   # 范围与只读约定
│   ├── architecture.md            # 数据流与模块职责
│   ├── failure-taxonomy.md        # 失效类目录（FC-xx）
│   └── output-contract.md         # 报告字段与编号约定
├── scripts/
│   ├── beyond_drc.py              # CLI 入口：facts / review
│   └── bdrc/
│       ├── records.py             # .esch2/.epcb2 记录流读取
│       ├── eprj3.py               # 工程索引与 PCB 事实抽取
│       ├── rules.py               # 规则 R-001 ~ R-003
│       └── report.py              # report.json / report.md
├── fixtures/
│   ├── README.md                  # fixture 来源、授权与变异登记
│   └── AD5941-EIS/                # 公开 fixture（42 元件 / 36 网络）
├── tests/                         # unittest 测试（35 个）
├── docs/
│   ├── decisions.md               # 决策记录
│   ├── roadmap.md                 # 里程碑
│   └── status.md                  # 进度与投稿素材
└── LICENSE                        # Apache-2.0
```

## 文档

- 范围与边界：`references/scope.md`
- 架构与数据结构：`references/architecture.md`
- 失效类目录：`references/failure-taxonomy.md`
- 输出契约：`references/output-contract.md`
- 决策与计划：`docs/decisions.md`、`docs/roadmap.md`、`docs/status.md`

## 许可

Apache-2.0，见 [LICENSE](LICENSE)。
