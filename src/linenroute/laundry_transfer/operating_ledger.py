"""门店班次整笼调拨台账（兼容入口）。

历史实现按单条班次独立计算可外拨量，同一门店多个班次在本批账上时会重复
承诺同一批净布草。实际排程已迁移到 :mod:`shift_ledger`，按班次先后推进
门店库存余额。本模块保留 ``stock_position`` 单班口径和 ``operating_ledger``
入口，便于旧调用方平滑切换。
"""
from dataclasses import dataclass

from .shift_ledger import sequential_ledger, shift_position


@dataclass(frozen=True, slots=True)
class LinenNeed:
    store: str
    ticket: str
    units: int
    surplus: int
    last_minutes: int
    booked_units: int


def stock_position(row):
    """单班头寸（不含跨班余额扣减），仅用于逐单复核展示。"""
    position = shift_position(row)
    return LinenNeed(position.store, position.ticket, position.demand,
                     position.raw_transferable, position.earliest_room, position.hold)


def operating_ledger(rows):
    """按班次先后推进门店库存余额，输出整笼调拨与等待清册。"""
    return sequential_ledger(rows)
