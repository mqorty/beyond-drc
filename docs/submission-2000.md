# beyond-drc 作品简述

## 问题

DRC 通过不等于能打样。去耦缺失、控制脚悬空、上拉支路缺失、器件耐压/反灌/时序/保护/余量/净空问题都可能被 DRC 放过。大模型易把连接关系说成风险却无证据；人工复核耗时。

## 方案

beyond-drc 是面向嘉立创 EDA 专业版 `.eprj3` 的只读 Agent Skill：脚本负责事实与判定，Agent 负责解释、追问与验证。流程先读懂再查缺陷：`describe` 读工程推断功能假设（角色候选含支持/反对证据、电源树/接口/控制/时钟、反馈分压候选与普通上拉分离）；`confirm` 收集用户答复，未解决块暂停旧假设；`correct` 支持接口电源方向与整板主功能更正（保存关联器件/原话/证据并从事实重算；未变块沿用、只重问受影响问题）；`intent` 从已确认假设生成意图（自动上拉仅标 observed，独立规格 `--requirements` 标 required 并绑定规格摘要；信号按拓扑分组、支持例外/未知）；`review` 按失效类运行规则（精确边界/完整支路/比较仅投影 observed 上拉）；单项模式 `describe --rule/--net` 只确认相关事实/执行目标规则并声明局部范围。

1. **离线事实与几何**：标准库直读 `.eprj3` 记录流产出事实；支持 POURED/孔洞/ARC、铜连通、焊盘轮廓、Value 来源与多页冲突。底面三脚封装经 lceda-pro 八组回读标定（局部 Y 镜像后旋转），消除 R-018 假开路。`template_facts.py` 生成参数/手册模板。
2. **25 条规则**：4 条拓扑、14 条电气/工程约束（耐压、偏移、钳位注入、反灌、上电顺序、互锁、RC 复位、TVS、保险丝、电源预算、去耦距离、散热过孔、禁布区、铜层开路）与 7 条布线几何（差分对、高速网、参考平面、桩线拓扑、等长组、绕线自耦合/间距、拐角/幅度）。
3. **证据与弃判**：`--params` 声明意图、`--datasheet` 提供带来源与 `kind` 的手册事实（guaranteed/recommended/typical/assumed/unspecified）；只有 guaranteed 且条件可核验的事实支撑 P0，其余降级或在 claim 标明依据。缺数据、冲突、近似一律 `U-xxx` 或 inferred。报告以 `BF-E-`/`E-` 分离假设与规则证据，`triage`/`assessment` 按判定对象/已知结果/影响/优先级分栏（P2 也按结果性质分栏），`summary.requirements` 分列 observed/required，分母只算 required，参数逐段标注来源，独立要求绑定快照并在复核时拦截删改；每条发现含指纹、reason_code 与只读建议。
4. **DRC 联合取证**：`review --drc` 在临时副本上调用 lceda-pro 无头会话，逐页校验 DRC/ERC；`--drc-all-violations` 导出完整违规列表；Netlist Error 使相关发现降级、要求项转 unverified；入口共用只读守卫。

## 验证

- 公开 fixture AD5941-EIS（42 元件/36 网络）默认 `review_required`：R-018 DVDD 5 个连通组（P1 inferred）、R-002、R-003×2 与 4 未知项；`examples/public-case` 可一键复现。
- 6 块外部板仅本地验证；基准、ADS1220 准盲测与边界如实披露。
- 555 个 unittest；30 个合成规则样本；16 个公开最小事实重放；13 个公开 CLI 工程案例；18 个真实手册案例（5 违规/5 反例/8 弃判）；CAL-A/B/C/D 独立标定。

## 局限

- 限于本版本 25 条与已读数据；缺手册/意图只给未知项，不仿真/实测。
- 几何限定已标定双层正片；非矩形焊盘仅包围盒，多层/负片/盲埋孔、重复焊盘、NPTH、不可解析覆铜记未知项；不自动改板。
- 私有工程受许可限制不入库；公开重放只复现规则语义，不冒充工程级测试。

## 复现

```bash
python -m unittest discover -s tests
python examples/public-case/reproduce.py
python tools/build_release.py
```

仓库：`github.com/mqorty/beyond-drc`（Apache-2.0）。
