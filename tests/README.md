# 测试说明

## 运行

```bash
python -m unittest discover -s tests -v
```

仅使用标准库 `unittest`，离线、无 GUI、无网络。

## 测试清单（35 个）

| 文件 | 数量 | 覆盖内容 |
|---|---|---|
| `tests/test_records.py` | 6 | 记录流：`\|\|\|` 无属性行、带属性行、空行、非法 JSON 行号、尾部脏数据、`DOCHEAD` 分段 |
| `tests/test_facts.py` | 10 | fixture 事实：42 元件 / 36 网络 / 128 已连 / 20 未连 / 0 未解析引脚 / 23 占位记录；U1 49 引脚名映射；AVDD、IOVDD、RESET# 网络成员；确定性；缺失工程报错；供电/地/电容识别函数 |
| `tests/test_rules.py` | 13 | R-001/R-002/R-003 各 3–4 条正负例（见下）；fixture 规则命中计数 `{R-002: 1, R-003: 7}` |
| `tests/test_report.py` | 6 | CLI `facts` 与 `review` 端到端、报告字段引用完整性、Markdown 版式、错误输入返回 `ok:false` + 退出码 2、报告确定性、无命中时 verdict、`rule_runs` 与 findings 一致 |

## 规则正负例

- **R-001**：供电网络无对地电容 → 命中；有 C 连接该网络与 GND → 不命中；电容接在非地网络 → 命中；信号网络 → 不命中。
- **R-002**：控制引脚（CT）未连接 → 命中（`inferred`）；控制引脚已连接 → 不命中；普通引脚未连接 → 不命中。
- **R-003**：连接器与 IC 同网络 → 命中；中间有串联电阻分流 → 不命中；电源/地网络 → 不命中。

## 约定

- 正例（应报）与负例（不应报）成对存在，每条规则均有覆盖。
- 测试不写回 `fixtures/`；CLI 产物写临时目录。
- 报告测试校验每个 `evidence` / `unknowns` 引用都能在对应列表中找到，编号数量与列表长度一致。
