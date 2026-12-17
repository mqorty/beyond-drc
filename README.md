# beyond-drc

面向原理图与 PCB 的通用 AI 设计复核（Agent Skill）。

beyond-drc 读取嘉立创 EDA 专业版 `.eprj3` 工程，在 DRC 之后、打板之前做设计复核：解析网表、器件属性与符号引脚表，按失效类别运行确定性规则，输出带证据编号的 JSON / Markdown 报告与验证清单。默认只读。

`#嘉立创EDA AI生态热身赛`

## 能力

- **离线解析 `.eprj3`**：`.esch2` / `.epcb2` 为逐行 JSON 记录流，Python 标准库直读，不依赖编辑器窗口。
- **证据可追溯**：失效类 `FC-xx`、规则 `R-xxx`、发现 `F-xxx`、证据 `E-xxx`、未知项 `U-xxx`。
- **事实与风险分离**：`P0/P1/P2` 为待处理项，`INFO` 为观察项，`inferred` 条目的 claim 以“待验证”开头，`unknown` 只进未知项表。
- **设计意图参数**：`--params` 接收 `pullups` 等声明；未声明时对应规则记未知项而不猜测。
- **只读**：产物写到 `out/`，不改工程文件。

## 已实现规则（v0.10.0）

| 规则 | 失效类 | 检查内容 | 通道 | 严重度 |
| :--- | :--- | :--- | :--- | :--- |
| R-001 | FC-P05 | 供电命名网络（`*VDD`/`VDD*`/`*VCC`/`VCC*`/`VIN`/`VBAT`/`VBUS`/`V+` 引脚）上未见任一跨接至地的电容；不核对容值/数量是否符合手册 | deterministic | P2 |
| R-002 | FC-P03 | 控制/延时类命名候选引脚（EN/RESET/CT/BOOT 等）所在网络为空或仅含自身引脚；按引脚名匹配，不判定引脚方向 | inferred | P2 |
| R-003 | FC-I07 | 信号网络成员仅含连接器位号与 IC 位号、无其他位号；按连接器聚合，不判定器件类型或保护效果 | deterministic | INFO |
| R-004 | FC-I04 | 声明的上拉网络缺少通向声明电源轨的电阻支路，或并联等效阻值超出声明范围 | deterministic | P1 / P2 |

### 工程约束与铜连通规则（v0.10；约束规则需 `--params` 设计意图文件与/或 `--datasheet` 手册事实文件，R-018 仅需工程几何）

| 规则 | 失效类 | 检查内容 | 输入 | 严重度/通道 |
| :--- | :--- | :--- | :--- | :--- |
| R-005 | FC-I01 | 网络电压区间超过引脚手册绝对最大额定 | params `signals/rails` + datasheet `pin.abs_max_voltage` | P0 确定越界 / P2 区间跨界 inferred |
| R-006 | FC-I01 | 信号最高电压相对本地供电最低电压偏移超过手册允许值 | params `signals/rails/roles` + datasheet `pin.max_offset_from_supply` | P0 deterministic |
| R-007 | FC-P02 | 断电钳位注入电流区间（`Iinj = max(0,(Vdriver−Voff−Vf)/Rtotal)`）超过引脚允许注入电流 | params `injection_checks` + datasheet `pin.clamp_model` / `pin.injection_current_max` / `pin.power_off_tolerant` | P0 下限超限 / P1 区间可能超限 inferred |
| R-008 | FC-P02 | 声明状态下，已上电轨到断电轨存在经声明二极管/体二极管模型的导电路径 | params `states` + `roles`（diode/mos 方向） | P1 inferred |
| R-009 | FC-P07 | 声明上电顺序区间不满足最小间隔 | params `timing` + `sequence_requirements` | P1 确定违反 / P2 边界推断 |
| R-010 | FC-P07 | 声明的 PG→EN 硬件互锁缺失：EN 被固定电平/上下拉固定、直连电平相反或网表未见连接 | params `interlocks`（可选 `rails` / `*_active_level`） | P1 deterministic / inferred |
| R-011 | FC-P07 | RC 复位释放时间估算（`t=-RC·ln(1−Vth/Vstep)`，含容差）超出声明范围 | params `rc_models` + 工程 R/C Value | P1 确定超界 / P2 区间跨界，均 inferred |
| R-012 | FC-P04 | TVS 参数匹配：VRWM 低于正常电压上限（P1），或指定脉冲下 Vc 超过允许瞬态（P0 声明允许值 / P1 以 victim abs max 近似 inferred） | params `protection` + datasheet `tvs.vrwm` / `tvs.clamping_voltage` / `pin.abs_max_voltage` | P0 / P1 |
| R-013 | FC-P04 | 保险丝未串联在声明输入/输出之间、存在并联旁路、额定电压低于电路电压、分断能力不足或时间-电流曲线切断时间超限 | params `fuses` + datasheet `fuse.rated_voltage` / `fuse.breaking_capacity` / `fuse.trip_time` | P0 / P1（区间跨界或切断时间 inferred） |
| R-014 | FC-P01 | 电源轨负载最大合计超出额定输出或降额后余量 | params `power_budget` + datasheet `regulator.output_current_max` | P0 超额定 / P1 超降额余量 |
| R-015 | FC-G01 | 去耦电容焊盘中心到目标引脚焊盘中心距超过声明阈值 | params `geometry.decap_max_mm` + `roles` + 离线 geometry facts | P1 deterministic（中心距近似） |
| R-016 | FC-G02 | 散热焊盘区域（轴向包围盒）内同网络、满足孔径的过孔数少于声明要求 | params `roles` thermal_pad + `geometry.thermal_via_min` + 离线 geometry facts | P1 deterministic（层跨度记为未知项） |
| R-017 | FC-G03 | 禁布区（源器件焊盘包围盒或 `bbox_mm`，可外扩 `margin_mm`）内存在被禁止的走线/过孔/覆铜/其他器件（覆铜用 POURED 填充多边形 + 孔洞奇偶判定） | params `geometry.keepouts` + 离线几何（走线/过孔/覆铜填充/焊盘） | P1 deterministic（轴向包围盒/中心线近似） |
| R-018 | FC-I08 | 同一网络的焊盘在铜层连通图中分成多个连通组（开路/断线/仅鼠线连接） | 工程几何（焊盘/走线/过孔/POURED 填充） | P1 deterministic；缺几何/覆铜不可解析记未知项 |

`--datasheet` 读入逐条可溯源的 `datasheet_facts.json`（`id/mpn/pin/property/value/unit/condition/source{file,sha256,revision,page,quote}`）；缺事实、事实冲突、单位不符、参数缺失时一律输出未知项，不做无参数猜测。未提供对应 params 段时，新规则不适用（不产生发现与未知项）。

明确边界：R-008 只按声明的二极管/体二极管方向建模，未建模栅极/内部开关；R-011 为理想阶跃一阶 RC 估算，不是实测波形；R-012/R-013 在提供铜几何时用铜连通图检查入口/保护器件/被保护端是否连通，并用代表性点最短路近似判断先后顺序（含覆铜或距离接近时仍记未知项）；R-015/R-016/R-017 使用焊盘中心距/轴向包围盒/走线中心线与 POURED 填充多边形（含孔洞）近似，未做焊盘旋转轮廓布尔或任意曲线覆铜；无法解析的覆铜填充或未知层跨度过孔会让对应网络记为未知项而不下结论。对已声明电压/时序/预算/手册参数的判定不等于仿真或实测。

## 安装与要求

- Python 3.10+，无第三方依赖。
- 作为 Agent Skill 使用时，将仓库目录放入宿主的 skills 目录，或让 Agent 读取 `SKILL.md`。

```bash
git clone https://github.com/mqorty/beyond-drc.git
cd beyond-drc
```

## 使用

```bash
# 抽取确定性事实（project.json / components.json / nets.json / geometry.json）
python scripts/beyond_drc.py facts tests/fixtures/AD5941-EIS --out out/facts

# 运行规则并生成报告（report.json / report.md）
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --out out/review

# 带设计意图参数：声明需要上拉的网络与目标电源轨
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --params examples/intent.example.json --out out/review-params

# 附带 DRC：在临时副本上调用 lceda-pro 无头会话，执行 PCB 与原理图 DRC/ERC
python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS --drc --out out/review-drc

# 带手册事实：提供 datasheet_facts.json（逐条来源）
python scripts/beyond_drc.py review <工程> --params intent.json --datasheet datasheet_facts.json --out out/review
```

`review` 的标准输出为一行 JSON 摘要：

```json
{"ok": true, "out": "out/review", "files": ["report.json", "report.md"], "verdict": "review_required", "findings": 3, "unknowns": 5}
```

输入错误、参数文件非法或 `--out` 位于工程目录内时返回 `{"ok": false, "error": "..."}`，退出码 2。

### 参数文件 `--params`

当前字段：

```json
{
  "pullups": [
    {"net": "CS#", "rail": "IOVDD", "min_ohm": 1000, "max_ohm": 10000}
  ]
}
```

| 字段 | 必填 | 含义 |
| :--- | :--- | :--- |
| `net` | 是 | 声明需要上拉的信号网络名 |
| `rail` | 是 | 上拉目标电源网络名 |
| `min_ohm` / `max_ohm` | 否 | 允许的等效上拉阻值范围（Ω），用于范围判定 |

格式/类型/范围非法（`pullups` 非数组、缺少 `net`/`rail`、非数值、非有限、负值、`min_ohm > max_ohm`）返回 `ok:false`（退出码 2）。`net` 或 `rail` 不在网表、电阻 `Value` 无法解析、阻值为 0Ω（无论是否声明范围）记入未知项；未提供 `pullups` 时 R-004 输出一条“无输入”未知项。R-004 的 finding 证据包含电阻 `Value` 与 `value_source`（`pcb_instance`/`device_default`/`schematic_instance`）以及 `--params` 声明摘要（含参数文件 sha256 前缀）。

### DRC 接口（`--drc`）

- 依赖本机 `lceda-pro`（仓库实测版本 4.1.128，`lceda-pro.exe` 在 PATH 或默认安装目录；其他版本未验证）。
- 流程：把工程复制到临时目录 → `lceda-pro open --headless true` → 对每个 PCB 调 `pcb_Drc.check` / `getDrcResult`，对每页原理图调 `sch_Drc.check` → `session close --destroy`；原工程不被打开或修改。
- 结果写入 `report.json` 的 `meta.external.drc` 与 `summary.drc`（`all_green`、`complete`、`pcb_passed`、`pcb_violations`、`sch_errors`、`sch_warnings`、`issues`、`lceda_pro_version`），`report.md` 增加「DRC 状态」段；提供 DRC 后不再输出「DRC 结果未提供」未知项。
- 判定口径：只有预期 PCB 文档数/原理图页数一致、每个文档都成功返回有效结果、PCB `passed=true` 且违规 0、原理图 error/fatalError 为 0 时 `all_green=true` 且 `complete=true`。缺页、打开失败、返回结构异常会让 `complete=false`、`all_green=false` 并新增一条未知项；原理图 `warn` 单独计数并在报告列出规则名，不阻断。`all_green=false` 时 verdict 记为 `review_required`。
- `lceda-pro` 不可用或调用失败时返回 `{"ok": false, "error": "..."}`，退出码 2，不修改工程。

### 在 AD5941-EIS 上的结果

`tests/fixtures/AD5941-EIS` 为 42 元件、36 网络的真实工程。默认 `review` 输出（v0.10）：

- 结论 `review_required`：P1 1 / P2 1 / INFO 2，发现 4 项，未知项 5 项。
- F-001（P1，R-018，deterministic）：`DVDD` 网络在铜层分成 5 个连通组（`FB1.1` 孤立、`C6.2/J2.1`、`C7.2/U1.6`、`R3.2/U2.3`、`C1.2/U2.5/U2.6/U3.1`），提示该导出状态下网表同网焊盘未在铜层连成一体。
- F-002（P2，R-002，inferred）：`U2.CT`（TPS3808G33DBVR 的延时配置脚）所在焊盘未连接任何网络，需查手册确认悬空默认行为。
- F-003 / F-004（INFO，R-003）：`J1` 的 3 个引脚（CE/RE/WE）与 `J2` 的 3 个引脚（GPIO0/GPIO1/GPIO2）分别与 `U1` 引脚同网络直连，且这些网络内没有其他器件；`J2.7`（RESET#）因网络上有 R13、C19 不在其列。
- R-001 命中 0：AVDD、DVDD、IOVDD、AVDD_REG、DVDD_REG_1V8 等供电轨均有对地电容；容值是否满足手册要求记为未知项。
- R-004 无输入：未提供 `pullups` 参数，记一条未知项。

带 `examples/intent.example.json`（声明 CS#、RESET# 需上拉至 IOVDD，1000–10000Ω）时：R-004 两条支路（R12、R13 各 10kΩ）均在范围内，无新增发现，未知项 4 项，结论仍为 `review_required`。若再声明一个网表中没有上拉支路的网络（如 `MISO`→`IOVDD`），R-004 输出一条 P1 发现（公开案例合计 5 条发现：R-018 DVDD 开路、R-004 MISO 缺上拉、R-002 CT 孤立、R-003×2）。

报告全文由命令复现，`report.json` 内记录输入文件 sha256、版本与执行命令。

### 公开复现案例与示例

- `examples/public-case/`：公开 fixture + 上拉声明参数 + 预期输出 + 一键复现脚本 `reproduce.py` + 报告样例 `report.sample.md`。

```bash
python examples/public-case/reproduce.py
```

- `examples/agent-walkthrough.md`：Agent 交互实录（用户提问 → 工具调用 → 汇报 / 拒绝越界判断）。
- `examples/intent.example.json`：最小 `--params` 示例；`examples/constraints.example.json` 与 `examples/datasheet_facts.example.json` 展示 v0.10 全部字段格式（数值均为虚构演示）。

`--drc` 实测（lceda-pro 4.1.128）：该 fixture 的 PCB 有 120 条违规（`Safe Spacing` 等）、原理图 0 error / 5 warn，`all_green=false`；因此它只作解析与规则 fixture，**不作 DRC 全绿基线**。DRC 全绿的板见 `docs/validation-boards.md`（f103c8t6、ADS1220 模块、OPA365 前端）。

## 输出结构

`report.json` 顶层字段：

| 字段 | 内容 |
| :--- | :--- |
| `meta` | skill 版本、生成时间、命令、输入路径与文件哈希 |
| `summary` | verdict、按严重度计数、`drc` 摘要（未传 `--drc` 时为 `null`）、覆盖率 |
| `rule_runs` | 每条规则的发现数与未知项数 |
| `findings` | `F-xxx`：规则、失效类、severity、channel、claim、evidence、unknowns、impact、verify |
| `unknowns` | `U-xxx`：关联对象、缺失信息、获取方式 |
| `evidence` | `E-xxx`：source、locator、excerpt |

`report.json` 的 `meta.external` 记录 `lceda_pro` 版本与 `drc` 明细（PCB 违规列表、原理图每页 error/warn 计数与规则名）。

`report.md` 按固定顺序渲染：结论、覆盖与未知项、发现、未知项、验证清单、证据索引、覆盖范围。

## 发布包

```bash
python tools/build_release.py   # 生成 dist/beyond-drc-0.10.0.zip（确定性压缩，输出 sha256）
```

发布包采用白名单：只含 `SKILL.md`、`README.md`、`LICENSE`、`scripts/`、`references/`、`examples/`（其中 `examples/public-case/AD5941-EIS` 为随案例打包的公开 fixture，保证解压后可运行 `reproduce.py`）；`tools/`、`tests/`、`docs/`、`out/` 不入包。重复构建字节一致。

## 测试

```bash
python -m unittest discover -s tests -v
```

218 个测试，覆盖记录流解析、fixture 事实抽取（元件/网络/引脚计数、符号引脚名映射、Value 来源与多页冲突、空焊盘号过滤、缺失/非法/孤儿 `PAD_NET` 记账、多非空 PCB 拒绝、`extra_pads` 区分）、拓扑与工程约束规则的正例与负例、电阻/电容值解析与并联等效计算、参数 schema 校验与报错、`--out` 只读目录限制、DRC 完整性判定（缺页/失败/异常结构不能全绿）、报告一致性与确定性、CLI 错误路径、发布包白名单与确定性、R-005/006/009/014/015 正负例与未知项、R-007/008/010/011/012/016 正负例/边界/未知项（钳位注入、有向反灌路径、互锁拓扑、RC 估算、TVS 匹配、散热过孔计数）、CAP 值解析、手册事实加载/冲突/非法、离线几何焊盘抽取；R-013 保险丝（串联/旁路/VR/分断/曲线）与 R-017 禁布区（走线/过孔/覆铜/器件/层过滤/豁免/缺几何）正负例与未知项、覆铜/描边路径与 ARC 解析；铜连通图（走线/过孔跨层/通孔焊盘/覆铜填充与孔洞/描边、未知类型与缺几何降级、最短路）与 R-018 开路规则、R-012/R-013 铜层顺序检查、底面器件坐标变换校准。DRC 实机会话（`--drc`）依赖本机 `lceda-pro`，不在默认单元测试内启动编辑器。

## 外部验证集

除公开 fixture 外，6 块 OSHWHub 开源工程（电源 2 块、MCU 接口 2 块、模拟 2 块，元件 25–101）已完成本地验证，六板 `unresolved_pins` 全部为 0；来源、解析统计与规则命中见 `docs/validation-boards.md`。变异基准（6 个缺陷变异 + 6 个合理反例 + 3 块原板）在 DRC 全绿基线上完成，6 缺陷全部命中、6 反例 0 误报，见 `docs/mutations.md`。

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
├── examples/
│   ├── intent.example.json        # --params 最小示例
│   ├── constraints.example.json   # --params 完整字段示例（演示数值）
│   ├── datasheet_facts.example.json # datasheet_facts 格式示例（演示数值）
│   ├── agent-walkthrough.md       # Agent 交互实录示例
│   └── public-case/               # 公开可复现案例（参数/预期/复现脚本/报告样例）
├── scripts/
│   ├── beyond_drc.py              # CLI 入口：facts / review
│   └── bdrc/
│       ├── records.py             # .esch2/.epcb2 记录流读取
│       ├── eprj3.py               # 工程索引与 PCB 事实抽取
│       ├── rules.py               # 规则 R-001 ~ R-018（拓扑 + 工程约束 + 铜连通）
│       ├── copper.py              # 铜连通图（Union-Find/最短路）与多边形/孔洞布尔
│       ├── datasheet.py           # datasheet_facts.json 加载/匹配/冲突
│       ├── geometry.py            # 离线焊盘/走线/过孔/覆铜边界与 POURED 填充（含 ARC 采样）抽取
│       ├── report.py              # report.json / report.md
│       └── cli_drc.py             # --drc：lceda-pro 无头 DRC（临时副本）
├── tests/
│   ├── fixtures/                  # 测试样本（不随 skill 分发）
│   │   ├── README.md              # 来源、授权与变异登记
│   │   └── AD5941-EIS/            # 公开 fixture（42 元件 / 36 网络）
│   ├── test_release.py            # 发布包白名单与确定性
│   ├── test_engineering_rules.py  # P0 规则与 datasheet/geometry 测试
│   ├── test_p1_rules.py           # P1 规则测试（反灌/互锁/RC/TVS/散热过孔）
│   ├── test_p2_rules.py           # P2 规则测试（保险丝/禁布区净空/覆铜路径）
│   ├── test_copper.py             # 铜连通/覆铜布尔/坐标变换/顺序检查测试
│   └── test_*.py                  # 其余 unittest 测试（共 218 个）
├── tools/                         # 仓库级开发工具（不随 skill 分发）
│   ├── build_release.py           # 白名单发布包（dist/beyond-drc-<version>.zip）
│   ├── mutate_project.py          # 统一变异器（改值/删件/断引脚/短接删件 + PCB 修复）
│   ├── mutate_sch_value.py        # 早期 Value 单点变异工具
│   └── apply_import_changes.py    # 无头 importChanges 同步原理图→PCB
├── docs/
│   ├── decisions.md               # 决策记录
│   ├── roadmap.md                 # 里程碑
│   ├── status.md                  # 进度与投稿素材
│   ├── validation-boards.md       # 6 块外部验证板台账（含 DRC 状态）
│   ├── mutations.md               # 变异基准记录（6 目标变异 + 6 反例 + 3 原板）
│   ├── blind-test.md              # ADS1220 冻结规则准盲测（检出/误报/弃判）
│   └── submission-2000.md         # 2000 字作品简述
└── LICENSE                        # Apache-2.0
```

## 文档

- 范围与边界：`references/scope.md`
- 架构与数据结构：`references/architecture.md`
- 失效类目录：`references/failure-taxonomy.md`
- 输出契约：`references/output-contract.md`
- 决策与计划：`docs/decisions.md`、`docs/roadmap.md`、`docs/status.md`
- 验证与变异：`docs/validation-boards.md`、`docs/mutations.md`、`docs/blind-test.md`
- 投稿简述：`docs/submission-2000.md`

## 许可

Apache-2.0，见 [LICENSE](LICENSE)。
