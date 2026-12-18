# beyond-drc 作品简述

## 问题

DRC 通过不等于可以打样。去耦电容缺失、控制类引脚悬空、上拉支路缺失、器件耐压/反灌/时序/保护选型/电源余量/布局净空问题都可能被 DRC 放过。让大模型直接读原理图容易把“连接关系”复述成风险，缺少可核对证据；人工复核又耗时。

## 方案

beyond-drc 是面向嘉立创 EDA 专业版 `.eprj3` 工程的只读 Agent Skill，分工是“脚本负责事实与判定，宿主 Agent 负责解释、追问与验证建议”：

1. **离线事实与几何**：标准库直读 `.eprj3` 记录流，产出 project/components/nets/geometry facts；支持 POURED 填充/孔洞/ARC、铜连通图、焊盘旋转轮廓、Value 来源与多页冲突记账；`scripts/template_facts.py` 生成未确认的参数/手册模板。
2. **18 条规则**：4 条拓扑规则（去耦存在性、控制引脚孤立、连接器直连、上拉支路/等效阻值）与 14 条工程约束：绝对耐压、相对供电偏移、断电钳位注入、二极管/体二极管反灌路径、上电顺序、PG→EN 互锁、RC 复位释放、TVS 匹配、保险丝、电源预算、去耦距离、散热过孔、禁布区净空、铜层开路。
3. **证据与弃判**：`--params` 声明设计意图、`--datasheet` 提供带来源与 `kind` 的手册事实（guaranteed/recommended/typical/assumed/unspecified）。只有 guaranteed 且条件可核验的事实支撑 P0；典型/推荐/假设/缺失值按规则降级或在 claim 标明依据；缺数据、冲突、近似都输出 `U-xxx` 或 inferred，不猜测。每条发现有 F/E 编号、结构指纹、reason_code、只读建议；`next_questions` 把缺口汇总成可向用户逐条追问的问题。
4. **DRC 联合取证**：`review --drc` 在工程临时副本上调用 lceda-pro 无头会话，按 `.eprj3` 索引校验预期页数并逐页取 DRC/ERC；`--drc-all-violations` 导出完整违规列表；Netlist Error 会使依赖网表的确定性发现降级，仅参数时序规则不受影响。所有入口共用只读输出守卫，拒绝工程内输出/符号链接。

## 验证

- 公开 fixture AD5941-EIS（42 元件、36 网络）默认 `review_required`：R-018 DVDD 铜层 5 个连通组（P1 inferred）、R-002、R-003×2 与 4 个未知项；`examples/public-case` 提供参数、预期与一键复现脚本。
- 6 块 OSHWHub 外部板仅本地验证（协议原因不入库），`unresolved_pins` 全 0；变异基准（6 缺陷变异、6 反例、3 原板）与 ADS1220 冻结规则准盲测结果如实披露局限。
- 300 个 unittest；30 个合成规则样本 `benchmark_v2`；16 个公开最小事实重放 `benchmark/replay_manifest_v1.json`（使用公开官方手册事实，无需私有工程）；13 个公开 fixture 工程级 CLI 案例；18 个真实手册案例（7 份 TI/ADI/Bourns 官方 PDF，按资料性质修订后 5 违规/5 反例/8 弃判）；CAL-A/B/C/D 独立标定（完整 DRC 违规列表多重集差分与固定真值）。

## 局限与边界

- 规则限定在本版本 18 条与已读取数据范围内；缺手册事实/设计意图时只给未知项，不做仿真或实测。
- 几何限定为已标定双层正片板（层 1/2）：非矩形/异形焊盘仅包围盒近似，多层/负片内电层/盲埋孔层跨度、重复焊盘号、NPTH 带网络、不可解析覆铜均记未知项；不自动改板。
- 本地 ADS1220/stm32 工程受许可限制不入库，真实手册基准在缺失本地工程时自动跳过并单列；公开重放只复现规则语义，不冒充工程级测试。

## 复现

```bash
python -m unittest discover -s tests
python examples/public-case/reproduce.py
python tools/build_release.py
```

仓库：`github.com/mqorty/beyond-drc`（Apache-2.0）。
