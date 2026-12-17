# 脚本目录

```
scripts/
├── beyond_drc.py          # CLI 入口：facts / review
└── bdrc/
    ├── __init__.py        # 版本号
    ├── records.py         # .esch2/.epcb2 记录流解码、DOCHEAD 分段
    ├── eprj3.py           # .eprj3 索引解析、PCB 事实抽取、facts 写盘
    ├── rules.py           # 规则 R-001 ~ R-012、R-014 ~ R-016、阻容值解析、规则级未知项
    ├── datasheet.py       # datasheet_facts.json 加载/匹配/冲突
    ├── geometry.py        # 离线焊盘/走线/过孔/覆铜几何抽取
    ├── report.py          # 报告构建（F/E/U 编号）、JSON 与 Markdown 渲染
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
- `--params`：可选设计意图 JSON（字段见 `examples/constraints.example.json`）；非法 JSON、顶层非对象、`pullups` 结构/类型/范围非法（非数值、非有限、负值、`min_ohm > max_ohm`）时报错退出码 2；参数文件路径与 sha256 会写入证据。未提供某段时对应规则不适用；其他段字段缺失/引用错位转为未知项。
- `--datasheet`：可选 `datasheet_facts.json`（每条事实需带 `source{file,sha256,revision,page,quote}`）；缺事实/冲突/单位不符/条件不匹配转为未知项。
- `--drc`：把工程复制到临时目录，通过 `lceda-pro open --headless true` 打开，调用 `pcb_Drc` 与 `sch_Drc` 取证后 `session close --destroy`；原工程不被打开或修改；缺失 `lceda-pro` 或调用失败时报错退出码 2。取证不完整（缺页、打开失败、返回结构异常）记 `complete=false`、`all_green=false` 并新增未知项，不能报全绿。
- 两个子命令都接受目录（自动定位其中唯一的 `.eprj3` 文件）或直接接受 `.eprj3` 文件路径。
- 错误输入：标准输出 `{"ok": false, "error": "..."}`，退出码 2。

## 约定

- Python ≥ 3.10，仅标准库。
- 只读工程目录；写操作只落在 `--out` 指定目录，`--out` 位于工程目录内会报错。
- 同一工程只支持一个非空 PCB 板；多个非空 PCB 文件直接报错。
- 相同输入与版本输出相同，除 `meta.generated_at`。
- 规则函数签名 `(facts, params=None) -> (hits, unknowns)`，不读工程文件；新增规则需同步 `RULES`、测试与 `references/failure-taxonomy.md`。
