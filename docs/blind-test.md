# 冻结规则准盲测：ADS1220

目的：在规则冻结后，对一块未参与规则开发的板（`#5 ADS1220模块 24位ADC SPI`，62 元件 / 36 网络）
统计 **检出 / 误报 / 弃判**，并保留预期先于结果的记录。

透明性说明：ADS1220 在 W2 已做解析与基线复核（1 条 R-003 INFO），在 W4 的 D-006 变异中用作基线；
因此它不是严格意义上“从未见过”的盲测板，本文按 **冻结规则 + 预先登记预期** 的准盲测执行，
结果全部如实记录，不宣称统计泛化。隐藏样本与预期由作者在运行前写入本地 `out/blind/expectations.json`，属内部预登记，不作为独立第三方盲测证据。

## 冻结快照

- 代码：`git 6a6ade5`，`beyond-drc 0.5.0`
- 规则与解析文件 sha256：

| 文件 | sha256 |
| :--- | :--- |
| `scripts/bdrc/rules.py` | `da3b0f40b9edfd1085c29772ac6f5d29e72d7b4b072caf92413a4e7135dd425f` |
| `scripts/bdrc/eprj3.py` | `29f455c1d9447b207d974b336752b4e44d28f176db88e19da31cce0b7404b3aa` |
| `scripts/bdrc/report.py` | `5c1608b164c51e06e2aa2c19f2b5d8c9e903c373b07a2e8b49627fbe4360558b` |
| `scripts/beyond_drc.py` | `0836c379656c87ffb9c2687dbde1653e99ded3d1b32c7217f5bf706709363689` |

- 冻结时 `python -m unittest discover -s tests`：54 个测试通过；盲测期间未修改规则、参数解析与报告代码。

## 一、原板盲测（无参数，带 DRC）

命令：`python scripts/beyond_drc.py review "<ADS1220 工程>" --drc --out out/blind/ADS1220-orig`

结果：`no_finding_within_scope`；P0/P1/P2 = 0/0/0，INFO = 1，unknowns = 3。
DRC：PCB passed、违规 0；原理图 error 0、warn 224（均为旧式记录导出的 `NETOBJECTONGRID` 类警告）。

| 输出 | 内容 | 人工核对 | 分类 |
| :--- | :--- | :--- | :--- |
| F-001 · INFO · R-003 | 连接器 CN1 的 1 个引脚直连 IC：`5→U1.DOUT/DRDY#（DOUT）` | 网表 `DOUT` 恰好只有 `CN1.5` 与 `U1.15` 两个成员，记录可复现；是否构成风险取决于接口外露与绝对最大额定（已在 U-003 弃判） | 检出（结构观察，非缺陷断言） |
| U-001 · R-001 | 各供电轨的手册去耦容值/数量要求未核对 | 规则只检查“是否存在跨接电容”，不读手册容值 | 弃判 |
| U-002 · R-004 | 未提供 `pullups` 设计意图，规则无输入 | 提供 `DRDY→DVDD 1k–10kΩ` 参数后该未知项消失 | 弃判 |
| U-003 · R-003 | 所列器件类型/接口外露/绝对最大额定未知 | 需器件手册与接口规格 | 弃判 |

补充核对（规则 0 命中的确定性项）：
- R-001：`+5V` 有 `C1/C2/C3`、`AVDD` 有 `C11/C20`、`DVDD` 有 `C12/C21` 跨接至地；未出现无去耦的供电网络。
- R-002：控制类引脚 `U1.CS#`、`U2.EN`、`U3.EN`、`U4.EN` 均已连接网络，0 命中符合事实。
- 追加参数运行：`--params out/blind/params_drdy.json`（`DRDY→DVDD`，`1k–10kΩ`，R13=10K 在范围内）
  → R-004 仍 0 命中，未知项由 3 降为 2，verdict 不变（`out/blind/ADS1220-orig-params`）。

## 二、隐藏样本盲测（4 例，预期先登记）

预期写在 `out/blind/expectations.json`（生成样本后、运行规则前填写）；样本均由 `tools/mutate_project.py` 在副本上生成，
`importChanges` 同步后再跑 DRC 与冻结规则。统一参数为 `DRDY→DVDD 1k–10kΩ`（B-002 另跑一次无参数对照）。

| ID | 类型 | 改动 | 预期 | 实际（带参数） | DRC PCB / ERC error / warn | 判定 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| B-001 | 缺陷 | 删除 `C12`、`C21`（DVDD 两颗对地电容） | R-001 P2 on DVDD；`review_required` | **1 条 P2**：DVDD 上未见跨接至地的电容（+ R-003 基线 INFO）；`review_required` | 0 违规 / 0 / 222 | **检出** |
| B-002 | 缺陷 | 删除 `R13`（DRDY 到 DVDD 的 10K 上拉） | 带参数：R-004 P1 on DRDY；无参数：弃判 | **1 条 P1**：DRDY 未找到至 DVDD 的电阻支路（R-003 额外出现 `CN1.6→U1.DRDY#` INFO）；`review_required` | 0 违规 / 0 / 223 | **检出**（带参数） |
| B-002' | 同上 | 同上，不带 `--params` | 弃判 | P0/P1/P2=0，1 条 INFO；R-004 输出未知项“未提供设计意图参数 pullups” | 0 违规 / 0 / 223 | **弃判** |
| B-003 | 合理反例 | 仅删除 `C20`（AVDD 仍保留 `C11` 100nF） | 无 P0/P1/P2 | 仅 R-003 基线 INFO，`no_finding_within_scope` | 0 违规 / 0 / 223 | **不误报** |
| B-004 | 合理反例 | `R15`（SPI 串阻）`10K → 4.7k`（已回读 Value=`4.7k`） | 无 P0/P1/P2 | 仅 R-003 基线 INFO，`no_finding_within_scope` | 0 违规 / 0 / 224 | **不误报** |

## 三、汇总

| 集合 | 样本数 | 检出 | 误报 | 弃判 |
| :--- | ---: | ---: | ---: | ---: |
| ADS1220 原板 | 1 | 1（INFO，结构事实成立） | 0 | 3（未知项） |
| 隐藏缺陷变异 | 2 | 2（B-001；B-002 需声明参数） | 0 | 1（B-002 无参数时的对照） |
| 隐藏合理反例 | 2 | — | 0 | 0 |

结论：冻结规则在 ADS1220 原板上没有产生 P0/P1/P2，唯一 INFO 经网表复核为真；
在两种缺陷变异上分别由 R-001 / R-004 命中并使 verdict 翻转为 `review_required`；
两个合理反例未产生误报；缺少设计意图参数时 R-004 明确弃判而非猜测。

边界与限制：
- 本结果仅为一块板的准盲测，不构成统计泛化；ADS1220 此前在 W2/D-006 出现过，已知其 1 条基线 INFO。
- ADS1220 原板与变异板均有 222–224 条原理图 `warn`（旧式记录导出遗留，非 error），PCB DRC 始终 0 违规；
  按本仓库口径 `all_green=true` 指 PCB 0 违规且原理图 0 error。
- B-002 的 R-003 输出增加是附随的拓扑观察（DRDY 网络上拉被删后成为 CN1 与 U1 直连），不是额外缺陷断言。
- 复现命令与中间产物在 `out/blind/`（`out/` 不入库）。
