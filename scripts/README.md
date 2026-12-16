# 脚本目录

```
scripts/
├── beyond_drc.py          # CLI 入口：facts / review
└── bdrc/
    ├── __init__.py        # 版本号
    ├── records.py         # .esch2/.epcb2 记录流解码、DOCHEAD 分段
    ├── eprj3.py           # .eprj3 索引解析、PCB 事实抽取、facts 写盘
    ├── rules.py           # 规则 R-001 ~ R-004、电阻值解析、规则级未知项
    └── report.py          # 报告构建（F/E/U 编号）、JSON 与 Markdown 渲染
```

## 用法

```bash
python scripts/beyond_drc.py facts  <工程目录或 .eprj3> --out out/facts
python scripts/beyond_drc.py review <工程目录或 .eprj3> --out out/review
python scripts/beyond_drc.py review <工程目录或 .eprj3> --params intent.json --out out/review
```

- `facts`：写 `project.json`、`components.json`、`nets.json`，标准输出摘要（元件数、网络数、已连/未连焊盘数）。
- `review`：写 `report.json`、`report.md`，标准输出摘要（verdict、发现数、未知项数）。
- `--params`：可选设计意图 JSON（当前字段 `pullups`）；非法 JSON 或顶层非对象时报错退出码 2。
- 两个子命令都接受目录（自动定位其中唯一的 `.eprj3` 文件）或直接接受 `.eprj3` 文件路径。
- 错误输入：标准输出 `{"ok": false, "error": "..."}`，退出码 2。

## 约定

- Python ≥ 3.10，仅标准库。
- 只读工程目录；写操作只落在 `--out` 指定目录。
- 相同输入与版本输出相同，除 `meta.generated_at`。
- 规则函数签名 `(facts, params=None) -> (hits, unknowns)`，不读工程文件；新增规则需同步 `RULES`、测试与 `references/failure-taxonomy.md`。
