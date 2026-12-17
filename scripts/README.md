# 脚本目录

```
scripts/
├── beyond_drc.py          # CLI 入口：facts / review
└── bdrc/
    ├── __init__.py        # 版本号
    ├── records.py         # .esch2/.epcb2 记录流解码、DOCHEAD 分段
    ├── eprj3.py           # .eprj3 索引解析、PCB 事实抽取、facts 写盘
    ├── schema.py          # --params 全量严格 schema 校验
    ├── interval.py        # 区间归一化与上下限比较语义
    ├── rules.py           # 规则 R-001 ~ R-018、阻容值解析、规则配置/未知项
    ├── copper.py          # 铜连通图（Union-Find/最短路）与覆铜/孔洞布尔
    ├── datasheet.py       # datasheet_facts.json v2 加载/精确匹配/冲突/typical 标记
    ├── geometry.py        # 离线焊盘/走线/过孔/覆铜几何抽取（POURED、自适应 ARC）
    ├── report.py          # 报告构建（F/E/U 编号、规则状态、missing_inputs）
    └── cli_drc.py         # --drc：临时副本 + lceda-pro 无头会话运行 PCB/原理图 DRC
```

## 用法

```bash
python scripts/beyond_drc.py facts  <工程目录或 .eprj3> --out out/facts
python scripts/beyond_drc.py review <工程目录或 .eprj3> --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3> --params intent.json --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3> --drc --out out/review
```

- `facts`：写 `project.json`、`components.json`、`nets.json`、`geometry.json`，标准输出摘要（元件数、网络数、已连/未连焊盘数）。
- `review`：写 `report.json`、`report.md`，标准输出摘要（verdict、发现数、未知项数）。
- `--params`：可选设计意图 JSON（字段见 `examples/constraints.example.json`）；所有参数段都由 `schema.py` 严格校验（未知顶层字段、类型错误、非有限/逆序区间、非法枚举、必填缺失均报错退出码 2）；语义层面的位号/引脚/网络名不存在时在对应规则转为未知项。参数文件路径与 sha256 写入证据与 `meta.input.params`。未提供某段时规则标记 `not_configured` 并列入 `missing_inputs`。
- `--datasheet`：可选 `datasheet_facts.json` v2（id 唯一、sha256 为 64 位十六进制、pin 精确匹配、value/unit/condition/kind 冲突弃判、`kind="typical"` 不得支撑 P0）；缺事实/冲突/单位不符/条件不匹配转为未知项。
- `--drc`：把工程复制到临时目录，通过 `lceda-pro open --headless true` 打开，调用 `pcb_Drc` 与 `sch_Drc` 取证后 `session close --destroy`；原工程不被打开或修改；缺失 `lceda-pro` 或调用失败时报错退出码 2。取证不完整（缺页、打开失败、返回结构异常）记 `complete=false`、`all_green=false` 并新增未知项，不能报全绿。
- 两个子命令都接受目录（自动定位其中唯一的 `.eprj3` 文件）或直接接受 `.eprj3` 文件路径。
- 错误输入：标准输出 `{"ok": false, "error": "..."}`，退出码 2。

## 约定

- Python ≥ 3.10，仅标准库。
- 只读工程目录；写操作只落在 `--out` 指定目录，`--out` 位于工程目录内会报错。
- 同一工程只支持一个非空 PCB 板；多个非空 PCB 文件直接报错。
- 相同输入与版本输出相同，除 `meta.generated_at`。
- 规则函数签名 `(facts, params=None) -> (hits, unknowns)`，不读工程文件；新增规则需同步 `RULES`、测试与 `references/failure-taxonomy.md`。
