# 测试说明

## 运行

```bash
python -m unittest discover -s tests -v
```

仅使用标准库 `unittest`，离线、无 GUI、无网络。

## 测试清单（582 个）

| 文件 | 数量 | 覆盖内容 |
|---|---|---|
| `tests/test_records.py` | 6 | 记录流：`\|\|\|` 无属性行、带属性行、空行、非法 JSON 行号、尾部脏数据、`DOCHEAD` 分段 |
| `tests/test_facts.py` | 17 | fixture 事实：42 元件 / 36 网络 / 128 已连 / 20 未连 / 0 未解析引脚 / 23 占位记录；U1 49 引脚名映射；AVDD、IOVDD、RESET# 网络成员；确定性；缺失工程报错；自然序；供电/地/电容识别（含 `VDDA`、`VDD_1`、`VCCIO`、`VBUS`、`V+`，`VREF*` 不算）；空焊盘号 `PAD_NET` 跳过与 `extra_pads` / `unresolved_pins` 区分；PCB 实例属性 Value 与原理图 Value 覆盖；缺失/非法/孤儿 `PAD_NET` 记账；多非空 PCB 拒绝与空 PCB 忽略；多页原理图 Value 冲突记录 |
| `tests/test_rules.py` | 29 | 电阻值解析 2；R-001 正负例 5；R-002 正负例 7（含状态输出 `PG/PGOOD/POK` 不报、单引脚网络）；R-003 正负例与聚合 6（含 fixture 命中计数 `{R-002: 1, R-003: 2}`）；R-004 正负例与未知项 11（含错轨道名、0Ω 无范围、非法范围、Value/参数证据） |
| `tests/test_report.py` | 26 | CLI `facts` / `review` 端到端、报告引用完整性、Markdown 版式、错误输入与非法参数（含 `pullups` schema 6 组）返回 `ok:false` + 退出码 2、`--out` 位于工程目录内被拒绝、`--params` 触发 R-004、报告确定性、INFO-only verdict、空 facts verdict、`rule_runs` 与 findings 一致、DRC 结果注入与 `summarize_drc` 完整性（缺页/未就绪/计数异常/页数不一致均不能全绿、不完整 DRC 加未知项且 `review_required`）、报告文案一致性（有 DRC 不再写“未执行 DRC/ERC”、无 finding 但有未知项不写“无待验证项”）、规则未知项 `about` 归因 |

| `tests/test_engineering_rules.py` | 20 | R-005/006 耐压与相对供电偏移正负例/跨界/未知；R-009 时序违反/边界/缺数据；R-014 余量超额/降额/单位/不完整；R-015 几何距离/阈值/缺坐标；datasheet 加载冲突/非法；fixture 离线焊盘抽取 |
| `tests/test_p1_rules.py` | 56 | R-007 钳位注入（P0 下限超限/P1 区间跨界/掉电耐受/缺模型/缺断电电压/无钳位）；R-008 有向反灌路径（二极管/NMOS/PMOS 体二极管/背靠背阻断/缺模型）；R-010 PG→EN 互锁（固定电平/上拉固定/直连/桥接电阻/断连/反相电平/未建模器件）；R-011 RC 释放估算（电容解析/过快/跨界/过慢/容差/缺阈值/额外负载/缺要求/接地错误）；R-012 TVS 匹配（Vc 超声明值 P0/超 abs max inferred/正常/VRWM 不足/峰值未覆盖/脉冲不匹配/未接网络/入口不一致）；R-016 散热过孔（不足/达标/全局阈值/缺几何/属性缺失/缺阈值） |
| `tests/test_p2_rules.py` | 38 | R-013 保险丝（合规/额定电压 P0/分断能力 P0 与跨界 inferred/并联旁路/同网未串联/未跨接/缺电路电压与 rails 回退/缺短路电流/缺手册事实/时间-电流超限/曲线未覆盖/缺器件）；R-017 禁布区（走线/过孔/覆铜/器件冲突、豁免、层过滤、bbox_mm、穿越矩形、大覆铜包含区域、margin、缺源器件几何、缺区域定义、空铜几何、覆铜无法解析、非法 margin/forbid）；覆铜路径解析与 fixture 覆铜多边形 |
| `tests/test_copper.py` | 41 | 铜连通图（走线/间隙/异网/过孔跨层/通孔焊盘/覆铜填充与孔洞/描边连接/缺几何与未知过孔类型/最短路）；POURED 路径与 ARC 采样/填充与描边解析/区域孔洞布尔；底面器件坐标变换（局部 Y 镜像后旋转；顶/底面 × 四角度 8 组编辑器读数）；R-018 开路/连通/单焊盘/未知/无几何/fixture DVDD 开路；R-017 孔洞内不冲突/铜面冲突/描边冲突；R-012/R-013 铜层连通与入口顺序正反例 |
| `tests/test_release.py` | 3 | 发布包白名单（含运行时文件、排除 `tools/tests/docs/out` 与缓存）、ZIP 确定性与禁止条目、CLI 构建与 sha256 |
| `tests/test_v011_trust.py` | 17 | 全量参数 schema（25 组畸形输入 + CLI 退出码 2 无 traceback）、区间逆序/跨界比较、R-006 多电源域绑定与跨界降级、R-007 网络绑定与对称限值、R-008 多断电轨、手册 v2（id 唯一/sha256/精确引脚/条件冲突/typical 降级）、报告 configured/status、missing_inputs 与未知项按 about 去重 |
| `tests/test_v012_evidence.py` | 27 | v0.12 证据闭环：schema 角色/层/时序对象/null、R-005 显式事实、R-006 supply_by_pad 与声明轨连接、R-007 正向限值/空网络、R-008 虚构轨、R-009 别名冲突、R-011 vstep/2F、R-012 脉冲归一/保证缺口/回流端、R-013 旁路分类/CN、R-014 source_pin、NPTH/多层/圆角净空/重复焊盘、报告指纹/建议/DRC Netlist 门控/R-016 状态、模板与工程清单 |
| `tests/test_v014_soundness.py` | 20 | v0.14：schema 3 显式 kind/区间与单位/1vs1.0、recommended/assumed/环境条件降级、R-007 模型假设、R-014 最小/最大与直流供电域、R-006 supply_by_pad、R-013 PPTC/区间交叉、DNP 电容/值冲突、重名引脚、R-017 SAT/包围盒降级、R-018 未解析图元阻断 exact_simple、timing 成对/嵌套字段/模板拒绝、只读守卫、报告 schema 1.1/reason_code/next_questions、Netlist 门控保留 R-009、公开重放清单 |
| `tests/test_v015_describe.py` | 21 | v0.15 功能假设：shape/headline、电源器件/轨道/接口/时钟/控制/未知项、仅 inferred 生问、确认答复与篡改/摘要拒绝、报告 revised 翻转与全链路、out 只读守卫 |
| `tests/test_v016_intent.py` | 21 | v0.16 意图：问题顺序（轨电压/信号分组/RC/参考域）、派生 pullups、候选不自动声明、模板/缺答/未知编号/双向摘要拒绝、非法区间与 RC 字段、参考域需已声明轨、全答/全 skip、review 交叉校验与只读守卫 |
| `tests/test_v017_routing.py` | 37 | v0.17 R-019~R-021：差分对等长/层/过孔/线宽/耦合、高速网长度/过孔/层/线宽、参考平面缺口、几何不完整降级、schema 与 CLI 夹具实跑 |
| `tests/test_v018_topology.py` | 23 | v0.18 R-022 桩线/分支树拓扑（点对点/悬空/环路/多连通/跨层过孔）与 R-023 等长组极差、schema 与 CLI |
| `tests/test_v019_meander.py` | 19 | v0.19 R-024 同网自耦合间距/耦合长度与其它网络间距（差分伙伴排除）、采样与降级、schema 与 CLI |
| `tests/test_v020_corner_amplitude.py` | 25 | v0.20 R-025 拐角转折角（T 节点/容差/折线弧）与绕线幅度范围/极差、schema 与 CLI |
| `tests/test_v021_review.py` | 24 | v0.21 评审修复：底面 8 组编辑器读数与假开路消除、角色候选支持/反对（MCU 不误判监控器）、远端引脚接口角色与接口措辞、意图信号分组与 exceptions/unknown、更正传播与重新确认/非法更正拒绝、R-025 共线拆段不变性与无可测支腿未知、BF-E 命名空间/分栏/来源标注 |
| `tests/test_v022_review.py` | 15 | v0.22 第二轮评审修复：更正限定对象与从事实重算（只改 J2 不动其他接口；输出→输入与直接输入一致；历史/生效分离；同批冲突拒绝）、`hypothesis_revision` 绑定与旧答卷拒绝（含 CLI）、R-025 698 种乱序/反向等价表示、CLI 原样 intent 来源通过/修改定位/全跳过空段、信号区间 JSON 与 Markdown 逐网一致、运放/电压基准/歧义器件区分、统一轨道表（小数与匿名轨）、USB 候选极性待核、功率板主器件排序、确定性 P2 规格冲突与四字段评估 |
| `tests/test_v023_requirements.py` | 9 | v0.23 observed/required 分离：schema 拒绝 observed 带阻值/未知 origin，requirements 必填原句，自动意图仅 observed 且 required=0 不冒充分母，同一独立规格在三变体（100kΩ/删件/1kΩ）分别 P2 越界/P1 缺失/无发现且删件后要求仍在，报告 `summary.requirements` 五计数+分母与 Markdown 章节，意图 JSON/MD/来源标签区分两种 origin，CLI `intent --requirements` 合并与非法拒绝 |
| `tests/test_v024_review.py` | 24 | v0.24 深度评审修复：草案/答卷/正式意图 requirements 摘要绑定与差异拒绝、无规格补充记新增、CLI `--requirements null` 拒绝；v0.22 生成物迁移 observed/改动拒绝/手写来源标注；跨工程 params 无确认文件也拦截与 `--compare-observed`；observed 缺支路漂移不报 P1；Netlist Error 下要求统一 unverified 且保留 raw_calculation、R-009 不受影响、第二轮状态清空；6.8k/56k/100k 精确边界、私有串联链、多端/分支/DNP/0Ω/TBD 弃判、并联 `_from` 合并、同 ID 去重与冲突、稳定 ID 与 finding/evidence/unknown 链接、单边边界显示 |
| `tests/test_v025_review.py` | 20 | v0.25 深度评审修复：4020/4.02k/4k02 与 901 网格边界精确解析；8/9 长链与混合并联、32/33 并联、换序不变与预算耗尽保留路径 unverified；比较投影仅 observed、忽略 RC/时序且不产出 R-011/R-009 发现、同板 required 与缺 params 拒绝、观察阻值/路径漂移分类；答卷摘要/快照缺一或冲突拒绝、正式意图删改绑定要求拒绝/显式补充记录且 binding 与 provenance 独立、1000 与 1000.0 不冲突；无关 Value 冲突不降低目标判定、跨类别同名 ID 不串发现/证据、两轮后逆序延迟渲染使用各自运行状态 |
| `tests/test_v026_function.py` | 17 | v0.26 功能版：反馈分压候选从普通上拉/下拉分离（FB 上下臂、side/purpose/feedback_pins、块语句）、SW 经电感追踪输出轨、intent 不派生反馈电阻为 observed 上拉；`describe --rule/--net` 生成局部 confirmation_scope 与 target_facts（网络/位号.引脚解析、公开板问题缩减、F103 复位上拉）、confirm 只问范围问题与 partial 范围记录、intent 目标网络观察与 0 数值问题、review 仅执行目标规则其余 out_of_scope 与报告局部声明；整板主功能更正（标题/主功能/关联器件/原话/BF-E 证据、事实结构不变、未知类型暂停/可答/恢复条件）、carried_over 未变块沿用与只重问受影响问题、模板复制提交、CLI 全链路 |\n
| `tests/test_v027_nl_correction.py` | 27 | v0.27 自然语言主功能解析：标签/器件/排除/否定/用途/英文变体、缺主功能/歧义/未知位号/角色冲突/同句混用拒绝、未解析分句与不推断器件；绑定 revised 确认记录生成可直接 `apply_corrections` 的 `corrections_doc`（digest/question/value/quote 原样）；`parse-correction` CLI 输出与写文件/坏原话不写文件/非 revised 拒绝；`correct --text` 一步解析应用、保存 `corrections.nl.json`、失败无输出、全链路重确认到 `review` |
> 合计 582 个用例（`python -m unittest discover -s tests`）；v0.27 新增 27 项均已通过。

> `--drc` 的真实无头会话依赖本机 `lceda-pro`，不在默认单元测试内启动编辑器；DRC 的报告逻辑由注入用例覆盖。

## 规则正负例

- **R-001**：供电网络无对地电容 → 命中（P2）；有 C 连接该网络与 GND → 不命中；电容接在非地网络 → 命中；信号网络 → 不命中；`VREF*` 引脚 → 不命中。
- **R-002**：控制类命名引脚（CT）网络为空或仅含自身 → 命中（`inferred`）；已连接其他器件 → 不命中；普通引脚未连接 → 不命中；状态输出（`PG`/`PGOOD`/`POK`）未连接 → 不命中；`padNet` 字段缺失 → 未知项。
- **R-003**：连接器与 IC 同网络且无其他器件 → 命中（`INFO`）；网络上有第三个器件 → 不命中；中间有串联电阻 → 不命中；电源/地网络 → 不命中；多网络同连接器 → 聚合为 1 条。
- **R-004**：声明的上拉网络无电阻支路 → 命中（P1）；4.7kΩ 支路在 1k–10k 内 → 不命中；两个 4.7kΩ 并联得 2.35kΩ 低于 3k 下限 → 命中（P2）；`Value="DNP"`、网络名或轨道名不在网表、0Ω（无论是否声明范围）、非法范围 → 未知项；未提供 `pullups` → `not_configured` 并列入 `missing_inputs`/`next_questions`；finding 证据包含 `Value`/`value_source` 与参数声明摘要。

## 约定

- 正例（应报）与负例（不应报）成对存在，每条规则均有覆盖。
- 测试不写回 `tests/fixtures/`；CLI 产物写临时目录。
- 报告测试校验每个 `evidence` / `unknowns` 引用都能在对应列表中找到，编号数量与列表长度一致。
- **R-005 ~ R-016**：见 `tests/test_engineering_rules.py` 与 `tests/test_p1_rules.py`；每条规则覆盖违规、合规、缺事实（未知项）与边界值。
- **R-013 / R-017**：见 `tests/test_p2_rules.py`，覆盖违规、合规、缺事实（未知项）与边界值。
- **v0.11 可信度测试**：见 `tests/test_v011_trust.py`；铜图新增矩形边-线段距离、多外环铜岛、独立描边折线等测试在 `tests/test_copper.py`。
