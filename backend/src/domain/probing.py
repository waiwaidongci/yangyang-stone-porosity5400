"""偏档探样与派单状态机。

规则来源（班次交接口径）：

* 同班样片的吸液仪零偏相同；
* 用获批堆叠模型按班前列出的偏档逐档估孔隙率；
* 各档分流一致才发常规单，有分歧则按班定误差限挑干样探档，
  选“最坏情况下也能排除最多偏档”的干样；
* 饱水实测按同一误差限共同筛档；
* 回单与入槽并发，按确认先后判：已入槽的照原单做完（实测仍参与筛档），
  未入槽的按余档重排，无档就撤单；
* 重试不重复入槽，按单回读派样时的偏档快照与分流。

本模块只用标准库、不做 I/O。堆叠模型逐档估计的结果由调用方写入
``Sample.estimates``，与 ``src.domain.algorithm`` 的纯函数风格保持一致。
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from enum import StrEnum

# 与 algorithm.PRIORITY_POROSITY 一致；本模块不反向引入 numpy/sklearn 依赖。
PRIORITY_POROSITY = 28.0


class Lane(StrEnum):
    ROUTINE = "routine_saturation"
    PRIORITY = "priority_saturation"


class OrderKind(StrEnum):
    ROUTINE = "routine"
    DRY_PROBE = "dry_probe"


class OrderStatus(StrEnum):
    OPEN = "open"
    SLOTTED = "slotted"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


class ProbingError(ValueError):
    """状态机冲突；``code`` 与 HTTP 解耦，由路由层自行映射。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# 纯函数：分流、分组、筛档
# ---------------------------------------------------------------------------

def assign_lane(estimate, threshold=PRIORITY_POROSITY):
    """单条估计的分流：达到优先孔隙率进优先档，否则常规档。"""
    return Lane.PRIORITY if estimate >= threshold else Lane.ROUTINE


def split_is_consistent(samples, levels, threshold=PRIORITY_POROSITY):
    """每个样品在全部余档下的分流都相同，才算整班分流一致。"""
    for sample in samples:
        lanes = {assign_lane(sample.estimates[level], threshold) for level in levels}
        if len(lanes) != 1:
            return False
    return True


def prediction_groups(estimates, levels, tolerance):
    """把预测值在误差限内不可区分的偏档聚为一组。

    按预测值排序后，相邻间隙大于 ``tolerance`` 即断开；间隙等于误差限仍属同组。
    """
    ordered = sorted(levels, key=lambda level: estimates[level])
    groups, current, last = [], [], None
    for level in ordered:
        value = estimates[level]
        if current and value - last > tolerance:
            groups.append(tuple(current))
            current = []
        current.append(level)
        last = value
    if current:
        groups.append(tuple(current))
    return tuple(groups)


def choose_probe(samples, levels, tolerance):
    """挑干样：最坏情况下不可区分组最小（即能排除最多偏档），并列按样品次序。"""
    best = None
    for sample in samples:
        groups = prediction_groups(sample.estimates, levels, tolerance)
        worst_case = max(len(group) for group in groups)
        if best is None or worst_case < best.worst_case:
            best = ProbeChoice(sample_id=sample.id, worst_case=worst_case, groups=groups)
    if best is None:
        raise ProbingError("no_sample", "没有可派干样的样品。")
    return best


def surviving_levels(estimates, levels, reading, tolerance):
    """读数与某档预测之差在误差限内（含边界）则该档保留。"""
    return tuple(level for level in levels
                 if abs(estimates[level] - reading) <= tolerance)


def assert_same_shift_offset(shifts):
    """同班样片的吸液仪零偏必须相同。"""
    offsets = {shift.zero_offset for shift in shifts}
    if len(offsets) != 1:
        raise ProbingError("zero_offset_mismatch", "同班样片的吸液仪零偏必须相同。")
    return next(iter(offsets))


# ---------------------------------------------------------------------------
# 状态对象
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Sample:
    id: str
    # 偏档编号 -> 获批堆叠模型在该档下的孔隙率估计
    estimates: dict[str, float]


@dataclass(frozen=True)
class ProbeChoice:
    sample_id: str
    worst_case: int
    groups: tuple[tuple[str, ...], ...]


@dataclass
class Order:
    id: str
    sample_id: str
    kind: OrderKind
    lane: Lane
    # 派单时的余档快照，回单/重试一律回读此快照
    bias_levels: tuple[str, ...]
    status: OrderStatus = OrderStatus.OPEN
    reading: float | None = None
    reason: str = ""
    slotted_seq: int | None = None
    returned_seq: int | None = None


@dataclass
class BiasShift:
    shift_id: str
    zero_offset: float
    tolerance: float
    levels: tuple[str, ...]
    samples: list[Sample]
    threshold: float = PRIORITY_POROSITY
    orders: dict[str, Order] = field(default_factory=dict)
    slotted: set[str] = field(default_factory=set)
    # 偏档编号 -> 排除原因
    eliminations: dict[str, str] = field(default_factory=dict)
    _seq: itertools.count = field(default_factory=lambda: itertools.count(1))
    _counter: itertools.count = field(default_factory=lambda: itertools.count(1))

    def remaining_levels(self):
        return tuple(level for level in self.levels if level not in self.eliminations)

    # -- 内部辅助 --------------------------------------------------------

    def _sample(self, sample_id):
        for sample in self.samples:
            if sample.id == sample_id:
                return sample
        raise ProbingError("sample_missing", f"样品 {sample_id} 不在本班。")

    def _require_order(self, order_id):
        try:
            return self.orders[order_id]
        except KeyError:
            raise ProbingError("order_missing", f"单 {order_id} 不存在。") from None

    def _active_order(self, sample_id):
        return next((order for order in self.orders.values()
                     if order.sample_id == sample_id
                     and order.status in (OrderStatus.OPEN, OrderStatus.SLOTTED)), None)

    def _new_order(self, sample, kind, lane, levels):
        order_id = f"{self.shift_id}-ord-{next(self._counter):03d}"
        order = Order(order_id, sample.id, kind, lane, tuple(levels))
        self.orders[order_id] = order
        return order

    def _eliminate(self, survivors, reason):
        for level in self.remaining_levels():
            if level not in survivors:
                self.eliminations[level] = reason

    def _replan_unslotted(self, sample, origin):
        """未入槽回单：按余档重排，无档则撤单。"""
        levels = self.remaining_levels()
        if not levels:
            origin.status = OrderStatus.CANCELLED
            origin.reason = "no_remaining_level"
            return []
        origin.status = OrderStatus.SUPERSEDED
        lane = assign_lane(sample.estimates[levels[0]], self.threshold)
        if split_is_consistent([sample], levels, self.threshold):
            return [self._new_order(sample, OrderKind.ROUTINE, lane, levels)]
        # 单样品仍跨档分歧：继续以它自身做干样探档。
        return [self._new_order(sample, OrderKind.DRY_PROBE, lane, levels)]

    # -- 派单 ------------------------------------------------------------

    def dispatch_cycle(self):
        """按班规派一轮单，返回本轮新建的单。

        分流一致 -> 给每个待派样品发常规单；有分歧 -> 只发一张干样探档单。
        已有活动单（open/slotted）的样品不会重复派单。
        """
        levels = self.remaining_levels()
        if not levels:
            raise ProbingError("no_bias_level", "全部偏档已排除，无档可派。")
        pending = [sample for sample in self.samples if self._active_order(sample.id) is None]
        if not pending:
            return []
        if split_is_consistent(pending, levels, self.threshold):
            orders = []
            for sample in pending:
                lane = assign_lane(sample.estimates[levels[0]], self.threshold)
                orders.append(self._new_order(sample, OrderKind.ROUTINE, lane, levels))
            return orders
        choice = choose_probe(pending, levels, self.tolerance)
        sample = self._sample(choice.sample_id)
        lane = assign_lane(sample.estimates[levels[0]], self.threshold)
        return [self._new_order(sample, OrderKind.DRY_PROBE, lane, levels)]

    # -- 入槽 / 回单（并发按确认先后判） ----------------------------------

    def mark_slotted(self, order_id):
        """确认入槽。只有 open 单可入槽，已回单的单再入槽即冲突。"""
        order = self._require_order(order_id)
        if order.status != OrderStatus.OPEN:
            raise ProbingError("slot_conflict",
                               f"单 {order_id} 状态为 {order.status}，不能入槽。")
        order.status = OrderStatus.SLOTTED
        order.slotted_seq = next(self._seq)
        self.slotted.add(order_id)
        return order

    def return_order(self, order_id, reading):
        """回单（干样读数或饱水实测值），按入槽与否分流处理。"""
        reading = _finite(reading)
        order = self._require_order(order_id)
        if order.status not in (OrderStatus.OPEN, OrderStatus.SLOTTED):
            raise ProbingError("return_conflict",
                               f"单 {order_id} 状态为 {order.status}，不能回单。")
        sample = self._sample(order.sample_id)
        order.reading = reading
        order.returned_seq = next(self._seq)
        survivors = surviving_levels(sample.estimates, self.remaining_levels(),
                                     reading, self.tolerance)
        self._eliminate(survivors, reason=f"return {order_id} reading={reading}")
        if order.status == OrderStatus.SLOTTED:
            # 已入槽：照原单做完，保留派单时的偏档快照；筛档结果仍写入全班。
            order.status = OrderStatus.COMPLETED
            return {"order": order, "replanned": []}
        return {"order": order, "replanned": self._replan_unslotted(sample, order)}

    def record_saturated(self, sample_id, measured):
        """饱水实测：同一误差限共同筛档，并连带处理该样品的未入槽活动单。

        已入槽单不动（照原单做完），实测照样参与全班筛档；未入槽单按余档
        重排，无档则撤单。没有活动单的实测只做筛档。
        """
        measured = _finite(measured)
        sample = self._sample(sample_id)
        survivors = surviving_levels(sample.estimates, self.remaining_levels(),
                                     measured, self.tolerance)
        self._eliminate(survivors, reason=f"saturated {sample_id}={measured}")
        replanned, cancelled = [], []
        active = self._active_order(sample_id)
        if active is not None and active.status == OrderStatus.OPEN:
            result = self._replan_unslotted(sample, active)
            if active.status == OrderStatus.CANCELLED:
                cancelled.append(active)
            else:
                replanned.extend(result)
        return {"sample_id": sample_id, "measured": measured,
                "remaining_levels": self.remaining_levels(),
                "replanned": replanned, "cancelled": cancelled}

    # -- 重试 ------------------------------------------------------------

    def retry_order(self, order_id):
        """重试：回读原单偏档快照与分流，新单保持 open，绝不自动入槽。"""
        origin = self._require_order(order_id)
        if origin.status in (OrderStatus.OPEN, OrderStatus.SLOTTED):
            raise ProbingError("retry_conflict", "活动单不能重试，先回单或撤单。")
        if origin.status == OrderStatus.COMPLETED:
            raise ProbingError("retry_conflict",
                               "已入槽完成的单照原单结案，不重试、不重复入槽。")
        sample = self._sample(origin.sample_id)
        retry = self._new_order(sample, origin.kind, origin.lane, origin.bias_levels)
        retry.reason = f"retry-of:{origin.id}"
        if origin.status != OrderStatus.CANCELLED:
            origin.status = OrderStatus.SUPERSEDED
        return retry


def _finite(value):
    value = float(value)
    if not math.isfinite(value):
        raise ProbingError("invalid_reading", "读数必须是有限数值。")
    return value
