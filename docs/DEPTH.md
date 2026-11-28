# 模块与边界

领域 AI/ML / 传统ML。高折射片须成对占用夹位，边厚余量不足时整副留置。模型是梯度提升回归。

## 功能模块

| 模块 | 职责 | 子包 | 核心源码 | 独立验证 |
| --- | --- | --- | --- | --- |
| M1 | 单据接收与隔离 | lens_envelopes | `src/lensbench/lens_envelopes/service.py` `src/lensbench/lens_envelopes/contracts.py` | `tests/test_lens_envelopes.py` |
| M2 | 时点修订与回执切片 | prescription_locks | `src/lensbench/prescription_locks/service.py` `src/lensbench/prescription_locks/contracts.py` | `tests/test_prescription_locks.py` |
| M3 | 信号编码与样本分布 | optics_signature | `src/lensbench/optics_signature/service.py` `src/lensbench/optics_signature/contracts.py` | `tests/test_optics_signature.py` |
| M4 | 模型训练和单据估值 | decenter_boost | `src/lensbench/decenter_boost/service.py` `src/lensbench/decenter_boost/contracts.py` | `tests/test_decenter_boost.py` |
| M5 | 基线回验与拒识 | fit_holdout | `src/lensbench/fit_holdout/service.py` `src/lensbench/fit_holdout/contracts.py` | `tests/test_fit_holdout.py` |
| M6 | 工位和容量分派 | reground_pairs | `src/lensbench/reground_pairs/service.py` `src/lensbench/reground_pairs/contracts.py` | `tests/test_reground_pairs.py` |
| M7 | 渠道会计和历史效果回放 | optical_balance | `src/lensbench/optical_balance/service.py` `src/lensbench/optical_balance/contracts.py` | `tests/test_optical_balance.py` |
| M8 | 签发事务、重试与归档 | lens_certificate | `src/lensbench/lens_certificate/service.py` `src/lensbench/lens_certificate/contracts.py` | `tests/test_lens_certificate.py` |
| M9 | 回执撤回、重训与台签续用 | lens_certificate / prescription_locks | `src/lensbench/lens_certificate/continuation.py` `src/lensbench/prescription_locks/service.py` | `tests/test_continuation.py` |

## 边界复核

| 编号 | 业务或模型后果 | 处理位置 | 验证用例 |
| --- | --- | --- | --- |
| TRAP-31 | 非有限标签会污染拟合 | `src/lensbench/decenter_boost/service.py` | `tests/test_decenter_boost.py::test_trap_31_nonfinite_training_target_is_rejected` |
| TRAP-32 | 常量读数导致缩放除零 | `src/lensbench/optics_signature/service.py` | `tests/test_optics_signature.py::test_trap_32_constant_signal_keeps_nonzero_scale` |
| TRAP-37 | 缺失和真实中位数不可混成一类 | `src/lensbench/optics_signature/service.py` | `tests/test_optics_signature.py::test_trap_37_missing_flag_has_its_own_feature` |
| TRAP-41 | 未来修订污染当时计划 | `src/lensbench/prescription_locks/service.py` | `tests/test_prescription_locks.py::test_trap_41_future_revision_is_not_visible` |
| TRAP-42 | 未成熟标签进训练窗 | `src/lensbench/prescription_locks/service.py` | `tests/test_prescription_locks.py::test_trap_42_training_label_at_cutoff_is_mature` |
| TRAP-43 | 未知类别静默自动派工 | `src/lensbench/fit_holdout/service.py` | `tests/test_fit_holdout.py::test_trap_43_unknown_cohort_cannot_be_automatically_dispatched` |
| TRAP-44 | 空校准桶显示假零 | `src/lensbench/fit_holdout/service.py` | `tests/test_fit_holdout.py::test_trap_44_empty_reliability_bins_have_no_fake_zero` |
| TRAP-51 | 相同冻结窗重复拟合漂移 | `src/lensbench/decenter_boost/service.py` | `tests/test_decenter_boost.py::test_trap_51_retraining_same_frozen_window_is_reproducible` |
| TRAP-54 | 批推理顺序影响个单结果 | `src/lensbench/decenter_boost/service.py` | `tests/test_decenter_boost.py::test_trap_54_batch_order_does_not_change_a_forecast` |
| TRAP-19 | 裁决顺序随输入排序变化 | `src/lensbench/reground_pairs/service.py` | `tests/test_reground_pairs.py::test_trap_19_priority_is_order_independent` |
| TRAP-23 | 隔离窗边界被重复归档 | `src/lensbench/prescription_locks/service.py` | `tests/test_prescription_locks.py::test_trap_23_embargo_membership_is_half_open` |
| TRAP-26 | 旧版本覆盖签发 | `src/lensbench/lens_certificate/service.py` | `tests/test_lens_certificate.py::test_trap_26_stale_version_preserves_signed_document` |
| TRAP-61 | 撤回命中回验样本导致标签泄漏 | `src/lensbench/prescription_locks/service.py` | `tests/test_continuation.py::test_withdrawal_cannot_pull_a_holdout_sample_into_training` |
| TRAP-62 | 撤回只认单号不认修订 | `src/lensbench/prescription_locks/service.py` | `tests/test_continuation.py::test_withdrawal_only_matches_same_revision_of_original_order` |
| TRAP-63 | 重训只换模型不换补值/缩放 | `src/lensbench/lens_certificate/continuation.py` | `tests/test_continuation.py::test_retraining_refits_imputation_centers_and_scaling_together` |
| TRAP-64 | 新候补急单挤掉已排急单 | `src/lensbench/reground_pairs/service.py` | `tests/test_continuation.py::test_scheduled_urgent_orders_are_pinned_against_new_candidates` |
| TRAP-65 | 两个急单重复占用同一夹位 | `src/lensbench/lens_certificate/continuation.py` | `tests/test_continuation.py::test_two_urgent_orders_on_one_clamp_slot_are_adjudicated_once` |
| TRAP-66 | 边厚不足仍按整副派工 | `src/lensbench/lens_certificate/continuation.py` | `tests/test_continuation.py::test_short_edge_margin_after_refit_retires_whole_pair` |
| TRAP-67 | 重复执行追加复核版本或改写原签 | `src/lensbench/lens_certificate/service.py` | `tests/test_continuation.py::test_original_release_is_archived_and_repeat_run_adds_no_review_version` |
