"""按班次先后推进的门店净布草余额台账。

同一门店在一批账上常有多个班次。若对每张班次单独立账，同一批可发净布草
会被重复承诺：早班把余量全部外拨后，后班到店的团房便无货可留。本模块把
同一门店的班次按时间串成一条余额链：

* 每班先守住本班换洗（``turnover``）与团房预留（``hold``）；
* 前班已经外拨承诺的件数从本班未分配余量中扣除，再计算本班可外拨量；
* 团房预留跨班延续，按本班真实预订量调整（预订回落则释放，加码则补留）；
* 班次先后无法确定（同一工日出现多张班次单且无更细时刻）时转人工，
  该门店本批不自动外拨，避免在顺序未知的情况下承诺库存。

整笼调拨每笼 12 件，发出与接收门店必须不同。打乱单据重算时，所有排序都
基于稳定的业务键，结论与输入顺序无关。
"""
from collections import defaultdict
from dataclasses import dataclass
from math import ceil, floor

CAGE_SIZE = 12
MANUAL_CODE = 'SHIFT_SEQUENCE_UNRESOLVED'
MANUAL_MEANING = '同店同工日存在多张班次单且班次时刻无法确定，转人工后再外拨'
BLOCKED_CODE = 'STORE_LEDGER_HELD'
BLOCKED_MEANING = '同店存在未决班次，本批库存暂不外拨'

# 与现场单据状态对齐：暂停与人工判读的班次先核验库存，不进入自动余额链。
BLOCKED_STATES = frozenset({'暂停', '人工判读'})


@dataclass(frozen=True, slots=True)
class ShiftPosition:
    """单张班次在门店余额链上的头寸。"""
    ticket: str
    store: str
    day: int
    clean: int
    turnover: int
    hold: int
    predicted: int
    earliest_room: int
    reject_pct: float
    demand: int
    raw_transferable: int


@dataclass(slots=True)
class ShiftAccount:
    """余额链上一个班次的运行态。"""
    position: ShiftPosition
    promised: int = 0            # 本班实际已承诺外拨件数
    available: int = 0           # 扣除前班承诺与本班已拨后，尚可外拨件数


@dataclass(slots=True)
class _StoreState:
    """门店跨班延续的库存余额状态（构建期内部使用）。"""
    store: str
    reservation: int = 0        # 跨班延续的团房预留（件）
    last_day: int | None = None
    held: bool = False          # 是否因班次顺序未决而整店转人工


def _shift_day(row):
    day = row.get('shift_day')
    if type(day) is not int:
        raise ValueError('班次台账缺少可排序的工日')
    return day


def shift_position(row):
    """复用单班头寸口径，计算本班换洗、团房预留与需求。"""
    levels = row['measurements']
    clean = floor(levels['on_hand'])
    hold = ceil(levels['concert_rooms'] * 2)
    turnover = ceil(levels['checked_out'] * 1.6 + levels['towel_issue'])
    operational = turnover + hold
    before_laundry = max(0, operational - clean)
    predicted = max(0, ceil(row['estimate']))
    truck = ceil(levels['truck_eta'])
    earliest_room = 75 if hold else 115
    # 洗回件在计划备房时刻之前不能记为可用。
    demand = max(before_laundry, predicted) if truck >= earliest_room else before_laundry
    raw_transferable = max(0, clean - operational - max(12, ceil(.07 * turnover)))
    raw_transferable = floor(raw_transferable * max(0, 1 - levels['wash_reject'] / 100))
    return ShiftPosition(row['key'], row['zone'], _shift_day(row), clean, turnover, hold,
                         predicted, earliest_room, levels['wash_reject'], demand,
                         raw_transferable)


def _ordered_store_shifts(rows):
    """按门店归集可自动排程的班次，并检测同店同工日的顺序未决情形。"""
    grouped = defaultdict(list)
    blocked_tickets = []
    for row in rows:
        if row.get('unmeasured') or row.get('state') in BLOCKED_STATES:
            blocked_tickets.append(row)
            continue
        grouped[row['zone']].append(row)
    unresolved = {}
    for store, tickets in grouped.items():
        seen_days = defaultdict(list)
        for row in tickets:
            seen_days[_shift_day(row)].append(row['key'])
        clashes = tuple(sorted((day, tuple(sorted(keys)))
                               for day, keys in seen_days.items() if len(keys) > 1))
        if clashes:
            unresolved[store] = clashes
    # 稳定排序：工日先后，再以单号兜底，保证换序重算结论一致。
    ordered = {store: sorted(tickets, key=lambda item: (_shift_day(item), item['key']))
               for store, tickets in grouped.items()}
    return ordered, unresolved, sorted(blocked_tickets, key=lambda item: item['key'])


def _available_for_transfer(committed, reservation, position):
    """在延续余额上计算本班真正可外拨的件数。

    前班承诺（``committed``）先从未分配余量扣除；团房预留按本班预订量调整，
    预订加码时补留、回落时释放，避免把后班团房的货提前放出。
    """
    delta = position.hold - reservation
    usable = position.raw_transferable - committed - max(0, delta) + max(0, -delta)
    return max(0, usable), delta


def _build_chains(rows):
    """第一阶段：按门店班次链推进余额，得到每班头寸与跨班预留调整。"""
    ordered, unresolved, blocked_rows = _ordered_store_shifts(rows)
    states = {store: _StoreState(store) for store in ordered}
    chains = defaultdict(list)
    held_positions = defaultdict(list)
    slips = []

    for row in blocked_rows:
        slips.append({'业务安排': '核验净衣库存或回车时间', '关联单据': row['key'], '允许外拨': False})

    clash_tickets = set()
    for store in sorted(unresolved):
        states[store].held = True
        for day, keys in unresolved[store]:
            for ticket in keys:
                clash_tickets.add(ticket)
                slips.append({'业务安排': '转人工判读', '关联单据': ticket, '接收门店': store,
                              '班次工日': day, '原因码': MANUAL_CODE,
                              '说明': MANUAL_MEANING, '允许外拨': False})

    for store, tickets in sorted(ordered.items()):
        state = states[store]
        for row in tickets:
            position = shift_position(row)
            if state.held:
                held_positions[store].append(position)
                # 同工日冲突的班次已出具更具体的未决通知，不重复登记。
                if position.ticket not in clash_tickets:
                    slips.append({'业务安排': '转人工判读', '关联单据': position.ticket,
                                  '接收门店': store, '班次工日': position.day,
                                  '原因码': BLOCKED_CODE, '说明': BLOCKED_MEANING,
                                  '允许外拨': False})
                state.last_day = position.day
                continue
            if state.last_day is not None and position.day < state.last_day:
                raise ArithmeticError('班次工日必须非递减推进')
            chains[store].append(ShiftAccount(position))
            state.last_day = position.day
            state.reservation = position.hold
    return chains, held_positions, slips, unresolved


def _refresh_donor_chain(chains, store):
    """沿门店班次链实时复算每班尚可外拨件数，前班承诺逐班扣减。"""
    committed = 0
    reservation = 0
    for account in chains[store]:
        position = account.position
        usable, _ = _available_for_transfer(committed, reservation, position)
        account.available = max(0, usable - account.promised)
        committed += account.promised
        reservation = position.hold


def _match_transfers(chains, slips):
    """第二阶段：按备房紧迫度匹配需求，承诺逐班扣减门店余量。"""
    receivers = [account for store in chains.values() for account in store
                 if account.position.demand > 0]
    receivers.sort(key=lambda account: (account.position.earliest_room, -account.position.hold,
                                        -account.position.demand, account.position.day,
                                        account.position.ticket))
    for account in receivers:
        needed = account.position
        remaining = needed.demand
        for hotel in sorted(chains):
            if hotel == needed.store or not remaining:
                continue
            _refresh_donor_chain(chains, hotel)
            for donor in chains[hotel]:
                if not remaining:
                    break
                sealed = min(donor.available // CAGE_SIZE, remaining // CAGE_SIZE) * CAGE_SIZE
                if not sealed:
                    continue
                donor.available -= sealed
                donor.promised += sealed
                remaining -= sealed
                slips.append({'业务安排': '跨店封笼调拨', '关联单据': needed.ticket,
                              '接收门店': needed.store, '发出门店': hotel,
                              '发出单据': donor.position.ticket, '计划件数': sealed,
                              '最晚备房分钟': needed.earliest_room,
                              '班次工日': needed.day, '已扣出借账': True})
        if remaining:
            slips.append({'业务安排': '等待洗房回告', '关联单据': needed.ticket,
                          '接收门店': needed.store, '尚缺件数': remaining,
                          '原缺件数': needed.demand, '团体预留件': needed.hold,
                          '班次工日': needed.day})


def settle_ledger(rows):
    """一次性结算班次链，返回调拨清册与承诺后的门店余量视图。"""
    chains, held_positions, slips, unresolved = _build_chains(rows)
    _match_transfers(chains, slips)
    if not slips:
        slips = [{'业务安排': '店内库存核查', '欠件清册': '全部满足本班预计需求'}]

    summary = []
    for store in sorted(chains):
        _refresh_donor_chain(chains, store)
        for account in chains[store]:
            position = account.position
            summary.append({'门店': position.store, '关联单据': position.ticket,
                            '班次工日': position.day, '本班可外拨件数': account.available,
                            '已承诺外拨件数': account.promised,
                            '团房预留件': position.hold, '换洗占用件': position.turnover,
                            '顺序未决': False})
    for store in sorted(unresolved):
        # 整店转人工：冲突班次与其余被冻结班次都要在余量台账中留痕。
        clash = {ticket for _, keys in unresolved[store] for ticket in keys}
        for position in held_positions[store]:
            summary.append({'门店': store, '关联单据': position.ticket,
                            '班次工日': position.day, '本班可外拨件数': 0,
                            '已承诺外拨件数': 0,
                            '团房预留件': None if position.ticket in clash else position.hold,
                            '换洗占用件': None if position.ticket in clash else position.turnover,
                            '顺序未决': True})
    summary.sort(key=lambda item: (item['门店'], item['班次工日'], item['关联单据']))
    return slips, summary


def sequential_ledger(rows):
    """按班次先后推进库存余额，生成整笼调拨与等待清册。"""
    return settle_ledger(rows)[0]


def store_balance_summary(rows):
    """供凭证核对的门店余量视图：每班可外拨件数与跨班预留。"""
    return settle_ledger(rows)[1]
