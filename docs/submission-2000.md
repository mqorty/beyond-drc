# beyond-drc 作品简述

## 问题

DRC 通过不等于可以打样。去耦电容缺失、控制类引脚悬空、连接器直连 IC、上拉支路缺失或阻值越界，都可能被 DRC 放过。让大模型直接读原理图容易把“连接关系”复述成“风险”，缺少可核对证据；人工复核又耗时。

## 方案

beyond-drc 是面向嘉立创 EDA 专业版 `.eprj3` 工程的只读 Agent Skill，分工是“脚本负责事实与判定，宿主 Agent 负责解释与验证建议”：

1. **离线解析**：Python 标准库直读 `.eprj3` 记录流，产出 project/components/nets 三份 facts，记录输入 sha256、引脚映射、Value 来源与解析异常计数。
2. **四条确定性规则**：R-001 供电命名网络未见跨接至地电容（P2）；R-002 控制类命名候选引脚网络为空或仅含自身（P2、inferred、待验证）；R-003 连接器位号与 IC 位号同网直连（INFO、按连接器聚合）；R-004 按 `--params` 声明的上拉网络缺支路（P1）或并联等效阻值越界（P2）。
3. **证据与弃判**：每条发现有 F/E 编号、来源定位、影响与验证方法；缺手册参数、非法参数、0Ω、网络不在网表等进入 U 编号未知项；严重度由规则固定，Agent 不得改写或把未知说成通过。
4. **DRC 取证**：`review --drc` 在工程临时副本上启动 `lceda-pro` 无头会话，逐 PCB、逐页原理图取 DRC/ERC；校验预期文档数、返回结构与计数，缺页或异常时 `complete=false`、`all_green=false`，避免取证失败仍报全绿。

## 验证

- 公开 fixture AD5941-EIS：42 元件、36 网络，默认输出 P2 1 + INFO 2；`examples/public-case` 提供参数、预期输出与一键复现脚本。
- 6 块 OSHWHub 外部板仅本地验证（协议原因不入库），`unresolved_pins` 全为 0。
- 变异基准：6 个目标变异在 PCB DRC 0 违规、ERC 0 error 的副本上执行并产生预期输出（5 个 verdict 翻转、1 个仅新增 INFO）；6 个合理反例未新增待处理项；3 块原板基线与 ADS1220 冻结规则准盲测（原板 1 INFO、0 误报、3 弃判；隐藏样本 2/2 缺陷检出、2/2 反例不误报）均已记录并披露局限。
- 186 个 unittest 全部通过；决策、失败边界与参数校验规则记录在 `docs/` 和 `references/`。

## 局限与边界

v0.9 已补 13 条参数/手册驱动的工程约束规则：耐压与相对供电偏移、断电钳位注入与二极管/体二极管反灌路径、上电顺序、PG→EN 互锁、RC 复位释放、TVS 匹配、保险丝串联路径/额定电压/分断能力/切断时间、电源预算余量、去耦焊盘中心距、散热过孔计数与禁布区净空；走线铜连通图与完整覆铜布尔仍按路线待实现；无手册事实或设计意图时只给未知项，不做仿真或实测。结论限定在本版本规则与已读取数据范围内。

## 复现

```bash
python -m unittest discover -s tests
python examples/public-case/reproduce.py
python tools/build_release.py
```

仓库：`github.com/mqorty/beyond-drc`（Apache-2.0）。
