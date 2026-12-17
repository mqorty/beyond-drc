# 真实官方手册基准（v0.13.0）

2026-12-17 下载并读取了 7 份官方 PDF 手册（TI / Analog Devices / Bourns），抽取真实最大/限制额定与来源原文，写入 `benchmark/datasheet_facts_*.json`（PDF 本身不入库，来源 URL 与 sha256 记录在每条事实的 `source` 中，可重新下载核验）。随后用完整 CLI 运行 `benchmark/real_datasheet_manifest.json`，**18/18 通过**（6 违规 / 6 反例 / 6 弃判）。

## 手册来源

| 文件 | 器件 | 官方 URL | 版本 | SHA256 |
|---|---|---|---|---|
| `ads1220.pdf` | ADS1220IPWR | https://www.ti.com/lit/ds/symlink/ads1220.pdf | SBAS501D (rev. MAY 2026) | `04750dca978c823b…` |
| `tps7a20.pdf` | TPS7A2033PDBVR | https://www.ti.com/lit/ds/symlink/tps7a20.pdf | SBVS338H (rev. JUL 2024) | `05954c8f40c65207…` |
| `tps3808.pdf` | TPS3808G33DBVR | https://www.ti.com/lit/ds/symlink/tps3808.pdf | SBVS050N (rev. AUG 2026) | `b25476cfb25be6ec…` |
| `tps22918.pdf` | TPS22918DBVR | https://www.ti.com/lit/ds/symlink/tps22918.pdf | SLVSD76C (rev. JUL 2017) | `766d8364c068a616…` |
| `ad5940.pdf` | AD5941BCPZ | https://www.analog.com/media/en/technical-documentation/data-sheets/AD5940.pdf | Rev. G | `b4842afc9c3558cd…` |
| `smaj_bourns.pdf` | SMAJ5.0CA | https://www.bourns.com/docs/Product-Datasheets/SMAJ.pdf | Bourns SMAJ series | `39fd714538fc4ff8…` |
| `mf_usmf.pdf` | MF-USMF005-2 | https://www.bourns.com/docs/Product-Datasheets/MF-USMF.pdf | K2540 08/26R | `6d2c2eeff73645a0…` |

完整 sha256 见各 JSON 的 `source.sha256`。

## 抽取的真实事实

| 事实文件 | 器件/引脚 | 参数 | 值 | 手册依据 |
|---|---|---|---|---|
| `datasheet_facts_public.json` | AD5941BCPZ DVDD/IOVDD/AVDD | `pin.abs_max_voltage` | 3.9 V | Table 5 p18: `DVDD to DGND −0.3 V to +3.9 V` 等 |
| 同上 | TPS3808G33DBVR VDD/RESET#/MR#/SENSE | `pin.abs_max_voltage` | 7 V | 6.1 p5: `VDD –0.3 7 V`、`VRESET, VMR, VSENSE –0.3 7 V` |
| 同上 | TPS3808G33DBVR CT | `pin.max_offset_from_supply` | 0.3 V | 6.1 p5: `VCT –0.3 VDD + 0.3 V` |
| 同上 | TPS22918DBVR VIN/VOUT/ON | `pin.abs_max_voltage` | 6 V | 6.1 p4: `VIN –0.3 6 V` 等 |
| `datasheet_facts_ads1220.json` | ADS1220IPWR AVDD/DVDD | `pin.abs_max_voltage` | 7 V | 6.1 p5: `AVDD to AVSS –0.3 7 V`、`DVDD to DGND –0.3 7 V` |
| 同上 | ADS1220IPWR AIN0/CS | `pin.max_offset_from_supply` | 0.3 V | 6.1 p5: `Analog input ... AVSS – 0.3 AVDD + 0.3 V`、`Digital input ... DGND – 0.3 DVDD + 0.3 V` |
| 同上 | ADS1220IPWR AIN0 | `pin.clamp_model` | diode_to_vdd_and_gnd, vf 0.3 V | 8.3.1 p21: `ESD diodes to AVDD and AVSS ... AVSS – 0.3V < V(AINx) < AVDD + 0.3V`（条件标注：0.3 V 为导通边界，不是实测正向压降） |
| 同上 | ADS1220IPWR AIN0 | `pin.injection_current_max` | 10 mA | 6.1 p5: `Input current Continuous, any pin except power supply pins –10 10 mA` |
| 同上 | TPS7A2033PDBVR | `regulator.output_current_max` | 300 mA | 5.3 p5 Recommended Operating Conditions: `IOUT Output current 0 300 mA` |
| `datasheet_facts_stm32rct6.json` | SMAJ5.0CA | `tvs.vrwm` | 5.0 V | Electrical Characteristics p2 row `SMAJ5.0CA ... 5.0` |
| 同上 | SMAJ5.0CA | `tvs.clamping_voltage` | 9.2 V @ 43.5 A, 10/1000 µs；12.0 V @ 217.5 A, 8/20 µs | 同表 p2 |
| 同上 | MF-USMF005-2 | `fuse.rated_voltage` | 30 V (Vmax) | Electrical Characteristics p1 row `MF-USMF005 30 10 ...` |
| 同上 | MF-USMF005-2 | `fuse.breaking_capacity` | 10 A (Imax) | 同表 p1 |

注意：`pin.clamp_model.vf_v=0.3` 取自手册 Equation 3 的“ESD 二极管导通边界”，在事实的 `condition.model_note` 中明确标注不是典型正向压降；这是可追溯的最保守建模选择。

## 工程基准结果（18/18）

```bash
python tools/benchmark_project.py --manifest benchmark/real_datasheet_manifest.json --out out/benchmark_real
```

- **耐压 R-005**（public fixture + AD5941/TPS3808/TPS22918 事实）：`RD-ABS-01` DVDD [4.0,4.2]V 超 AD5941 3.9V → P0；`RD-ABS-02` [3.0,3.6]V 无 finding；`RD-ABS-03` VREF_2V5 无对应手册事实 → 弃判 unknown。
- **相对供电 R-006**（本地 ADS1220 板 + ADS1220 事实）：`RD-REL-01` CS# [3.8,4.0]V 相对 DVDD [3.0,3.3]V 偏移下限 0.5V > 0.3V → P0；`RD-REL-02` 无 finding；`RD-REL-03` DOUT 缺 `pin.max_offset_from_supply` → 弃判。
- **反灌注入 R-007**（本地 ADS1220 板 + 钳位/注入事实）：`RD-INJ-01` 5V 经 100Ω 注入 AIN0 → 下限 45mA > 10mA → P0；`RD-INJ-02` 1.2V/1kΩ → 无 finding；`RD-INJ-03` 声明 net 与 victim 实际网络不一致 → 弃判。
- **电源余量 R-014**（本地 ADS1220 板 U3 TPS7A2033 + 300mA 事实）：`RD-PWR-01` 负载上界 350mA → P0；`RD-PWR-02` 200mA（降额允许 240mA）→ 无 finding；`RD-PWR-03` `complete=false` → 弃判。
- **TVS 保护 R-012**（本地派生 stm32f103rct6 板 + SMAJ5.0CA 事实）：`RD-TVS-01` 10/1000µs、43.5A 下 Vc 9.2V > 声明允许 7V → P1 deterministic（选型保证缺口）；`RD-TVS-02` 允许 15V → 无 finding；`RD-TVS-03` 声明 8/20µs、100A 仅有 217.5A 条件点 → 弃判。
- **保险丝 R-013**（同上板 + MF-USMF005-2 事实）：`RD-FUSE-01` 预期短路电流下限 12A > Imax 10A → P0；`RD-FUSE-02` 2–5A → 无 finding；`RD-FUSE-03` 缺短路电流 → 弃判。

## 诚实披露与复现

- 本地 ADS1220 与 stm32f103rct6 工程来自本机 `Documents/LCEDA-Pro/projects/`，受外部工程许可限制**不入公开仓库**；运行器在缺失本地工程时将这些案例记为 `skipped`，3 个 public fixture 案例（`RD-ABS-*`）始终可复现。
- stm32 原板导出中保护网络 `$1N5069` / `5V` 缺少连接走线；为验证 R-012/R-013 的入口顺序与路径检查，`tools/prepare_bench_project.py` 在本地副本 `out/benchmark_projects/stm32_protection` 添加 3 条走线（入口 SW4.1→TVS D2.2→保险丝 F1.1，保险丝 F1.2→U8.3），原始本地工程不被修改。
- 所有 18 个案例均为**参数场景基准**（用真实手册事实 + 设计意图声明检验规则语义），不宣称实板实测或 DRC 全绿；基线工程哈希前后一致（`project_hashes_unchanged=true`）。
- 与 30 个合成样本 `benchmark_v2`、13 个公开 fixture 工程案例 `project_manifest_v1` 分开统计，不合并宣称泛化准确率。
