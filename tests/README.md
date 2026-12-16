# 测试说明

## 运行

```bash
python -m unittest discover -s tests -v
```

仅使用标准库 `unittest`，离线、无 GUI、无网络。

## 测试清单（54 个）

| 文件 | 数量 | 覆盖内容 |
|---|---|---|
| `tests/test_records.py` | 6 | 记录流：`\|\|\|` 无属性行、带属性行、空行、非法 JSON 行号、尾部脏数据、`DOCHEAD` 分段 |
| `tests/test_facts.py` | 13 | fixture 事实：42 元件 / 36 网络 / 128 已连 / 20 未连 / 0 未解析引脚 / 23 占位记录；U1 49 引脚名映射；AVDD、IOVDD、RESET# 网络成员；确定性；缺失工程报错；自然序；供电/地/电容识别（含 `VDDA`、`VDD_1`、`VCCIO`、`VBUS`、`V+`，`VREF*` 不算）；空焊盘号 `PAD_NET` 跳过与 `extra_pads` / `unresolved_pins` 区分；PCB 实例属性 Value 与原理图 Value 覆盖 |
| `tests/test_rules.py` | 23 | 电阻值解析 2；R-001 正负例 5；R-002 正负例 4（含状态输出 `PG/PGOOD/POK` 不报）；R-003 正负例与聚合 6（含 fixture 命中计数 `{R-002: 1, R-003: 2}`）；R-004 正负例与未知项 6 |
| `tests/test_report.py` | 12 | CLI `facts` / `review` 端到端、报告引用完整性、Markdown 版式、错误输入与非法参数返回 `ok:false` + 退出码 2、`--params` 触发 R-004、报告确定性、INFO-only verdict、空 facts verdict、`rule_runs` 与 findings 一致、DRC 结果注入（`summary.drc`、`meta.external.drc`、不再输出 DRC 未知项、「DRC 状态」段、DRC 失败触发 `review_required`） |

> `--drc` 的真实无头会话依赖本机 `lceda-pro`，不在默认单元测试内启动编辑器；DRC 的报告逻辑由注入用例覆盖。

## 规则正负例

- **R-001**：供电网络无对地电容 → 命中（P2）；有 C 连接该网络与 GND → 不命中；电容接在非地网络 → 命中；信号网络 → 不命中；`VREF*` 引脚 → 不命中。
- **R-002**：控制输入引脚（CT）未连接 → 命中（`inferred`）；控制输入引脚已连接 → 不命中；普通引脚未连接 → 不命中；状态输出（`PG`/`PGOOD`/`POK`）未连接 → 不命中。
- **R-003**：连接器与 IC 同网络且无其他器件 → 命中（`INFO`）；网络上有第三个器件 → 不命中；中间有串联电阻 → 不命中；电源/地网络 → 不命中；多网络同连接器 → 聚合为 1 条。
- **R-004**：声明的上拉网络无电阻支路 → 命中（P1）；4.7kΩ 支路在 1k–10k 内 → 不命中；两个 4.7kΩ 并联得 2.35kΩ 低于 3k 下限 → 命中（P2）；`Value="DNP"` → 未知项；网络名不在网表 → 未知项；未提供 `pullups` → 规则级未知项。

## 约定

- 正例（应报）与负例（不应报）成对存在，每条规则均有覆盖。
- 测试不写回 `tests/fixtures/`；CLI 产物写临时目录。
- 报告测试校验每个 `evidence` / `unknowns` 引用都能在对应列表中找到，编号数量与列表长度一致。
