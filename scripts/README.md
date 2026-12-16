# 脚本目录（待实现）

W1 计划的最小结构（随实现调整，不提前过度设计）：

```
scripts/
├── beyond_drc.py          # 唯一入口：review / facts 两个子命令
└── bdrc/
    ├── parse/             # .eprj3 读取：记录流、文档分段、元件/引脚/网络/几何
    ├── rules/             # 每条规则一个函数：吃 facts + params，出 finding/unknown
    └── report/            # report.json / report.md 生成
```

约束：

- Python ≥ 3.10，仅标准库。
- 只读工程目录；写操作只允许落在 `--out` 指定目录（默认 `out/`）。
- 解析取记录流中最大 ticket 为当前状态；历史残留过滤要有测试覆盖。
- 规则不直接读工程文件，只吃 `facts`；参数（阈值/降额/手册值）显式传入并在报告里标出来源。
- 相同输入与版本 → 相同输出（除 meta 时间戳）。

入口的**目标**用法（当前不可运行）：

```bash
python scripts/beyond_drc.py facts  <工程.eprj3> --out out/facts
python scripts/beyond_drc.py review <工程.eprj3> --out out/review
```
