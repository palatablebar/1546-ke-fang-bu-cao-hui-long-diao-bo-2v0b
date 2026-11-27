# 客房布草回笼调拨验证目录

AI/ML · 传统ML · 中型

修改业务链路时先检查受影响模块的测试，再运行整套 `pytest`。回归记录须能够定位到具体单据或计算值。

## 功能模块

| 编号 | 功能 | 核对内容 | 核心文件 | 独立测试 |
|---|---|---|---|---|
| M1 | 回笼笼单 | 单据版次与隔离 | `src/linenroute/linen_cages/service.py` | `tests/test_linen_cages.py` |
| M2 | 楼层班窗 | 截止日和成熟标签 | `src/linenroute/floor_cycles/service.py` | `tests/test_floor_cycles.py` |
| M3 | 用量因素 | 原始数据到特征 | `src/linenroute/turnover_factors/service.py` | `tests/test_turnover_factors.py` |
| M4 | 缺口分位 | 训练及可重复推断 | `src/linenroute/swap_quantiles/service.py` | `tests/test_swap_quantiles.py` |
| M5 | 缺口覆盖 | 回放误差及可信区间 | `src/linenroute/loss_coverage/service.py` | `tests/test_loss_coverage.py` |
| M6 | 入住分组 | 差异定位和外推审查 | `src/linenroute/occupancy_shift/service.py` | `tests/test_occupancy_shift.py` |
| M7 | 调拨安排 | 硬规则与额度分配 | `src/linenroute/laundry_transfer/service.py` | `tests/test_laundry_transfer.py` |
| M8 | 出车清单 | 单据及额度证据 | `src/linenroute/linen_manifest/service.py` | `tests/test_linen_manifest.py` |
| M9 | 班次余额台账 | 跨班库存余额与整笼调拨 | `src/linenroute/laundry_transfer/shift_ledger.py` | `tests/test_shift_ledger.py` |

## 深度登记

| 编号 | 边界 | 判断 | 处理位置 | 测试定位 |
|---|---|---|---|---|
| TRAP-14 | 同版不同读数 | 两条都隔离，换序结论一致 | `src/linenroute/linen_cages/service.py` | `tests/test_linen_cages.py::test_conflicting_same_version_is_order_independent` |
| TRAP-19 | 多个规则或外推标记重叠 | 硬约束优先，保留全部命中码 | `src/linenroute/laundry_transfer/service.py` | `tests/test_laundry_transfer.py::test_hard_rule_precedes_outside_reference` |
| TRAP-23 | 标签落在窗口的终点 | 终点进入隔离段，窗口为半开区间 | `src/linenroute/floor_cycles/service.py` | `tests/test_floor_cycles.py::test_half_open_days` |
| TRAP-32 | 大偏移细方差与常数列 | 中心化后累加，常数列尺度为一 | `src/linenroute/turnover_factors/service.py` | `tests/test_turnover_factors.py::test_cancellation_safe_scaling` |
| TRAP-42 | 拟合窗口后才回传结果 | 依标签成熟时间屏蔽，未来数据不参与拟合 | `src/linenroute/floor_cycles/service.py` | `tests/test_floor_cycles.py::test_mature_label_cannot_cross_partition` |
| TRAP-43 | 回放没有成熟记录 | 记录未定义状态，避免以零误差替代 | `src/linenroute/loss_coverage/service.py` | `tests/test_loss_coverage.py::test_no_outcome_gets_undefined_metrics` |
| TRAP-44 | 校准样本不足 | 分派前转人工判读并保留原因 | `src/linenroute/loss_coverage/service.py` | `tests/test_loss_coverage.py::test_empty_calibration_requires_review` |
| TRAP-53 | 单条推断与混批 | 复用冻结参数，各条估计完全一致 | `src/linenroute/swap_quantiles/service.py` | `tests/test_swap_quantiles.py::test_input_batch_invariance` |
| TRAP-54 | 特征版本与模型不配对 | 拒绝继续推断并要求重拟合 | `src/linenroute/swap_quantiles/service.py` | `tests/test_swap_quantiles.py::test_mismatched_model_input_version_fails` |
| TRAP-61 | 同店多班共享一批净布草 | 前班承诺逐班扣减，后班不重复承诺 | `src/linenroute/laundry_transfer/shift_ledger.py` | `tests/test_shift_ledger.py::test_same_store_later_shift_cannot_repromise_committed_stock` |
| TRAP-62 | 团房预留跨班变化 | 加码补留、回落释放，按余额调整 | `src/linenroute/laundry_transfer/shift_ledger.py` | `tests/test_shift_ledger.py::test_group_reservation_carries_over_and_releases_when_booking_drops` |
| TRAP-63 | 班次先后无法确定 | 同店同工日多单转人工，不自动外拨 | `src/linenroute/laundry_transfer/shift_ledger.py` | `tests/test_shift_ledger.py::test_same_day_same_store_shifts_go_manual_without_auto_transfer` |
| TRAP-64 | 库存余额回填训练 | 台账在推断下游只读当班量测，特征戳不变 | `src/linenroute/pipeline.py` | `tests/test_shift_ledger.py::test_inventory_balance_never_backfills_training_features` |
| TRAP-65 | 单据顺序影响调拨 | 稳定业务键排序，换序重算余量与调拨单一致 | `src/linenroute/laundry_transfer/shift_ledger.py` | `tests/test_shift_ledger.py::test_full_pipeline_ledger_is_order_invariant` |
