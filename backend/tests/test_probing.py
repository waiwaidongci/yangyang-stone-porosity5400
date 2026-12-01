"""偏档探样状态机的规则级测试，覆盖交接口径中的每一条。

运行：在 backend/ 下执行 ``python -m unittest discover -s tests -v``，
或直接 ``python -m tests.test_probing``。只用标准库，不依赖数据库与第三方包。
"""
import unittest

from src.domain.probing import (
    BiasShift,
    Lane,
    OrderKind,
    OrderStatus,
    ProbingError,
    Sample,
    assert_same_shift_offset,
    assign_lane,
    choose_probe,
    prediction_groups,
    split_is_consistent,
    surviving_levels,
)

LEVELS = ("b0", "b1", "b2", "b3")


def shift(samples, levels=LEVELS, tolerance=1.0, threshold=28.0, offset=0.35):
    return BiasShift(shift_id="s1", zero_offset=offset, tolerance=tolerance,
                     levels=tuple(levels), samples=list(samples), threshold=threshold)


class ZeroOffsetTests(unittest.TestCase):
    def test_same_zero_offset_accepted(self):
        a = shift([Sample("x", {})], offset=0.4)
        b = shift([Sample("y", {})], offset=0.4)
        self.assertEqual(assert_same_shift_offset([a, b]), 0.4)

    def test_mismatched_zero_offset_rejected(self):
        a = shift([Sample("x", {})], offset=0.4)
        b = shift([Sample("y", {})], offset=0.5)
        with self.assertRaises(ProbingError) as ctx:
            assert_same_shift_offset([a, b])
        self.assertEqual(ctx.exception.code, "zero_offset_mismatch")


class RoutingAndConsistencyTests(unittest.TestCase):
    def test_lane_boundary_is_inclusive(self):
        self.assertEqual(assign_lane(28.0), Lane.PRIORITY)
        self.assertEqual(assign_lane(27.99), Lane.ROUTINE)

    def test_consistent_split_emits_routine_per_pending_sample(self):
        # 各样品在所有偏档下都落在常规档。
        s1 = Sample("s1", {"b0": 10.0, "b1": 10.4, "b2": 9.8, "b3": 10.2})
        s2 = Sample("s2", {"b0": 12.0, "b1": 12.1, "b2": 11.7, "b3": 12.3})
        sh = shift([s1, s2])
        orders = sh.dispatch_cycle()
        self.assertEqual(len(orders), 2)
        self.assertTrue(all(o.kind == OrderKind.ROUTINE for o in orders))
        self.assertTrue(all(o.lane == Lane.ROUTINE for o in orders))
        self.assertTrue(all(o.bias_levels == LEVELS for o in orders))
        # 第二轮无待派样品，不重复派单。
        self.assertEqual(sh.dispatch_cycle(), [])

    def test_dissenting_split_emits_single_dry_probe(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 10.5, "b2": 11.0, "b3": 11.2})
        s2 = Sample("s2", {"b0": 10.0, "b1": 20.0, "b2": 30.0, "b3": 40.0})
        sh = shift([s1, s2])
        orders = sh.dispatch_cycle()
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0].kind, OrderKind.DRY_PROBE)


class ProbeSelectionTests(unittest.TestCase):
    def test_groups_split_when_gap_exceeds_tolerance(self):
        estimates = {"b0": 10.0, "b1": 10.5, "b2": 12.0, "b3": 12.3}
        groups = prediction_groups(estimates, LEVELS, tolerance=1.0)
        # 10.0/10.5 一组；间隙 1.5 > 1.0 断开；12.0/12.3 一组。
        self.assertEqual(groups, (("b0", "b1"), ("b2", "b3")))

    def test_gap_equal_to_tolerance_stays_in_one_group(self):
        estimates = {"b0": 10.0, "b1": 11.0, "b2": 12.0}
        groups = prediction_groups(estimates, ("b0", "b1", "b2"), tolerance=1.0)
        self.assertEqual(groups, (("b0", "b1", "b2"),))

    def test_choose_probe_minimizes_worst_case_and_ties_keep_order(self):
        # s1 最坏组大小 2；s2 四个预测两两可分，最坏组大小 1 -> 选 s2。
        s1 = Sample("s1", {"b0": 10.0, "b1": 10.5, "b2": 12.0, "b3": 12.4})
        s2 = Sample("s2", {"b0": 10.0, "b1": 12.0, "b2": 14.0, "b3": 16.0})
        choice = choose_probe([s1, s2], LEVELS, tolerance=1.0)
        self.assertEqual(choice.sample_id, "s2")
        self.assertEqual(choice.worst_case, 1)
        # 并列时取靠前样品。
        tie = choose_probe([s1, Sample("s3", dict(s1.estimates))], LEVELS, 1.0)
        self.assertEqual(tie.sample_id, "s1")


class FilteringTests(unittest.TestCase):
    def test_surviving_levels_inclusive_boundary(self):
        estimates = {"b0": 10.0, "b1": 11.0, "b2": 12.5}
        survivors = surviving_levels(estimates, ("b0", "b1", "b2"), 11.0, 1.0)
        self.assertEqual(survivors, ("b0", "b1"))  # 恰好在误差限边界上保留

    def test_dry_probe_return_filters_levels_and_drives_next_cycle(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 12.0, "b2": 14.0, "b3": 16.0})
        # s2 在 b2/b3 跨过优先孔隙率，整班分流出现分歧。
        s2 = Sample("s2", {"b0": 10.2, "b1": 12.1, "b2": 30.2, "b3": 32.1})
        sh = shift([s1, s2])
        probe = sh.dispatch_cycle()[0]
        self.assertEqual(probe.kind, OrderKind.DRY_PROBE)
        # 读数 10.1，误差限 1.0：只有 b0(10.0) 存活。
        result = sh.return_order(probe.id, 10.1)
        self.assertEqual(sh.remaining_levels(), ("b0",))
        # 未入槽单被取代，按余档重排出常规单。
        self.assertEqual(probe.status, OrderStatus.SUPERSEDED)
        replanned = result["replanned"]
        self.assertEqual(len(replanned), 1)
        self.assertEqual(replanned[0].kind, OrderKind.ROUTINE)
        self.assertEqual(replanned[0].bias_levels, ("b0",))
        self.assertTrue(probe.id not in sh.slotted)

    def test_probe_eliminates_every_level_and_cancels(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 20.0, "b2": 30.0, "b3": 40.0})
        sh = shift([s1])
        probe = sh.dispatch_cycle()[0]
        result = sh.return_order(probe.id, 25.0)  # 距所有预测都超过 1.0
        self.assertEqual(sh.remaining_levels(), ())
        self.assertEqual(probe.status, OrderStatus.CANCELLED)
        self.assertEqual(probe.reason, "no_remaining_level")
        self.assertEqual(result["replanned"], [])


class SlotConcurrencyTests(unittest.TestCase):
    def _two_samples(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 10.4, "b2": 9.8, "b3": 10.2})
        s2 = Sample("s2", {"b0": 10.0, "b1": 20.0, "b2": 30.0, "b3": 40.0})
        sh = shift([s1, s2])
        return sh, sh.dispatch_cycle()[0]  # s2 干样单

    def test_slotted_order_completes_on_original_snapshot_but_filters(self):
        sh, probe = self._two_samples()
        sh.mark_slotted(probe.id)
        result = sh.return_order(probe.id, 10.1)  # 仅 b0 存活
        self.assertEqual(probe.status, OrderStatus.COMPLETED)
        self.assertEqual(probe.bias_levels, LEVELS)  # 照原单快照结案
        self.assertEqual(sh.remaining_levels(), ("b0",))  # 实测仍参与筛档
        self.assertEqual(result["replanned"], [])  # 已入槽不重排
        self.assertIn(probe.id, sh.slotted)

    def test_unslotted_return_replans_on_remaining_levels(self):
        sh, probe = self._two_samples()
        # 不入槽直接回单。
        result = sh.return_order(probe.id, 10.1)
        self.assertEqual(probe.status, OrderStatus.SUPERSEDED)
        new_order = result["replanned"][0]
        self.assertEqual(new_order.bias_levels, ("b0",))
        self.assertEqual(new_order.status, OrderStatus.OPEN)

    def test_slot_after_return_conflicts_and_keeps_confirmation_order(self):
        sh, probe = self._two_samples()
        sh.return_order(probe.id, 10.1)  # 回单先确认
        with self.assertRaises(ProbingError) as ctx:
            sh.mark_slotted(probe.id)
        self.assertEqual(ctx.exception.code, "slot_conflict")

    def test_double_slot_rejected(self):
        sh, probe = self._two_samples()
        sh.mark_slotted(probe.id)
        with self.assertRaises(ProbingError) as ctx:
            sh.mark_slotted(probe.id)
        self.assertEqual(ctx.exception.code, "slot_conflict")


class SaturatedMeasurementTests(unittest.TestCase):
    def test_saturated_reading_filters_and_replans_unslotted(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 10.4, "b2": 9.8, "b3": 10.2})
        s2 = Sample("s2", {"b0": 10.0, "b1": 20.0, "b2": 30.0, "b3": 40.0})
        sh = shift([s1, s2])
        probe = sh.dispatch_cycle()[0]  # s2 探档单，保持 open
        outcome = sh.record_saturated("s2", 10.1)  # 仅 b0 存活
        self.assertEqual(outcome["remaining_levels"], ("b0",))
        self.assertEqual(probe.status, OrderStatus.SUPERSEDED)
        self.assertEqual(outcome["replanned"][0].kind, OrderKind.ROUTINE)

    def test_saturated_reading_keeps_slotted_order_running(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 10.4, "b2": 9.8, "b3": 10.2})
        s2 = Sample("s2", {"b0": 10.0, "b1": 20.0, "b2": 30.0, "b3": 40.0})
        sh = shift([s1, s2])
        probe = sh.dispatch_cycle()[0]
        sh.mark_slotted(probe.id)
        outcome = sh.record_saturated("s2", 10.1)
        self.assertEqual(probe.status, OrderStatus.SLOTTED)  # 照原单做完
        self.assertEqual(sh.remaining_levels(), ("b0",))      # 实测仍筛档
        self.assertEqual(outcome["replanned"], [])

    def test_saturated_without_active_order_only_filters(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 20.0, "b2": 30.0, "b3": 40.0})
        sh = shift([s1])
        outcome = sh.record_saturated("s1", 25.0)
        self.assertEqual(outcome["remaining_levels"], ())
        self.assertEqual(outcome["replanned"], [])
        self.assertEqual(outcome["cancelled"], [])


class RetryTests(unittest.TestCase):
    def test_retry_reads_back_snapshot_and_lane_but_does_not_slot(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 20.0, "b2": 30.0, "b3": 40.0})
        sh = shift([s1])
        probe = sh.dispatch_cycle()[0]
        sh.return_order(probe.id, 10.1)  # 未入槽 -> superseded，余 b0
        retry = sh.retry_order(probe.id)
        # 回读派样时的偏档快照（全量）与分流，而非当前余档。
        self.assertEqual(retry.bias_levels, LEVELS)
        self.assertEqual(retry.lane, probe.lane)
        self.assertEqual(retry.kind, OrderKind.DRY_PROBE)
        self.assertEqual(retry.status, OrderStatus.OPEN)
        self.assertNotIn(retry.id, sh.slotted)
        self.assertEqual(retry.reason, f"retry-of:{probe.id}")

    def test_cancelled_order_can_retry_without_touching_slot(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 20.0, "b2": 30.0, "b3": 40.0})
        sh = shift([s1])
        probe = sh.dispatch_cycle()[0]
        sh.return_order(probe.id, 25.0)
        self.assertEqual(probe.status, OrderStatus.CANCELLED)
        retry = sh.retry_order(probe.id)
        self.assertEqual(retry.status, OrderStatus.OPEN)
        self.assertEqual(retry.bias_levels, LEVELS)
        self.assertNotIn(retry.id, sh.slotted)

    def test_completed_slotted_order_cannot_retry(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 10.4, "b2": 9.8, "b3": 10.2})
        sh = shift([s1])
        order = sh.dispatch_cycle()[0]
        sh.mark_slotted(order.id)
        sh.return_order(order.id, 10.0)
        with self.assertRaises(ProbingError) as ctx:
            sh.retry_order(order.id)
        self.assertEqual(ctx.exception.code, "retry_conflict")

    def test_active_order_cannot_retry(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 10.4, "b2": 9.8, "b3": 10.2})
        sh = shift([s1])
        order = sh.dispatch_cycle()[0]
        with self.assertRaises(ProbingError) as ctx:
            sh.retry_order(order.id)
        self.assertEqual(ctx.exception.code, "retry_conflict")


class EndToEndShiftTests(unittest.TestCase):
    def test_full_shift_converges_to_routine_dispatch(self):
        # 两样品逐档估计：b0/b1 在常规档，b2/b3 跨优先档 -> 先探档。
        s1 = Sample("s1", {"b0": 10.0, "b1": 10.5, "b2": 29.0, "b3": 30.0})
        s2 = Sample("s2", {"b0": 11.0, "b1": 11.2, "b2": 28.5, "b3": 31.0})
        sh = shift([s1, s2], tolerance=1.0)
        probe = sh.dispatch_cycle()[0]
        self.assertEqual(probe.kind, OrderKind.DRY_PROBE)
        sh.mark_slotted(probe.id)
        sh.return_order(probe.id, 10.2)  # 入槽照原单完成；筛掉 b2/b3
        self.assertEqual(sh.remaining_levels(), ("b0", "b1"))
        # 余档下两样品分流一致，派常规单。
        routine = sh.dispatch_cycle()
        self.assertEqual(len(routine), 2)
        self.assertTrue(all(o.kind == OrderKind.ROUTINE for o in routine))
        self.assertTrue(all(set(o.bias_levels) == {"b0", "b1"} for o in routine))

    def test_dispatch_without_levels_raises(self):
        s1 = Sample("s1", {"b0": 10.0, "b1": 20.0})
        sh = shift([s1], levels=("b0", "b1"))
        sh.record_saturated("s1", 99.0)
        with self.assertRaises(ProbingError) as ctx:
            sh.dispatch_cycle()
        self.assertEqual(ctx.exception.code, "no_bias_level")


if __name__ == "__main__":
    unittest.main(verbosity=2)
