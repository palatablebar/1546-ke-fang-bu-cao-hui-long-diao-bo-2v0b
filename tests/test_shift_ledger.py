"""按班次先后推进门店库存余额的回归测试。

覆盖 TRAP-61 至 TRAP-65：同店多班不重复承诺同一批净布草、团房预留跨班
调整、班次时刻未决转人工、打乱单据重算一致，以及门店余量与调拨单守恒。
"""
import pytest

from linenroute.laundry_transfer.shift_ledger import (
    MANUAL_CODE,
    CAGE_SIZE,
    settle_ledger,
    sequential_ledger,
    shift_position,
    store_balance_summary,
)


def note(key, day, zone, measures, *, state='已分派', estimate=0, missing=()):
    return {'key': key, 'zone': zone, 'shift_day': day, 'state': state,
            'estimate': estimate, 'unmeasured': list(missing),
            'measurements': dict(zip(
                ('checked_out', 'on_hand', 'truck_eta', 'towel_issue',
                 'wash_reject', 'concert_rooms'), measures, strict=True))}


def transfers(slips):
    return [row for row in slips if '计划件数' in row]


def test_same_store_later_shift_cannot_repromise_committed_stock():
    # 甲店两个班次共享同一批净布草：旧口径会把同一份余量承诺两次。
    early = note('D-EARLY', 88, '甲店', (20, 300, 60, 10, 0, 0))
    later = note('D-LATER', 89, '甲店', (20, 300, 60, 10, 0, 0))
    receiver = note('R-NEED', 88, '乙店', (60, 40, 200, 20, 0, 30), estimate=200)
    slips, summary = settle_ledger([later, receiver, early])

    donor_views = {row['关联单据']: row for row in summary if row['门店'] == '甲店'}
    raw = shift_position(early).raw_transferable
    promised = donor_views['D-EARLY']['已承诺外拨件数']
    # 后班可外拨量 = 单班余量 - 前班已承诺，而不是再次按全额放出。
    assert donor_views['D-LATER']['本班可外拨件数'] == raw - promised
    assert donor_views['D-EARLY']['本班可外拨件数'] + promised == raw
    # 调拨单累计承诺不得超过任何一班可见的单批余量。
    assert sum(row['计划件数'] for row in transfers(slips)) <= raw


def test_group_reservation_carries_over_and_releases_when_booking_drops():
    # 早班团房预留 80 件，晚班团体回落至 20 件，差额应释放回可外拨余量。
    heavy = note('G-HEAVY', 88, '甲店', (30, 400, 60, 10, 0, 40))
    light = note('G-LIGHT', 89, '甲店', (30, 400, 60, 10, 0, 10))
    summary = store_balance_summary([heavy, light])
    views = {row['关联单据']: row for row in summary}
    assert views['G-HEAVY']['团房预留件'] == 80
    assert views['G-LIGHT']['团房预留件'] == 20
    released = views['G-LIGHT']['本班可外拨件数'] - shift_position(light).raw_transferable
    assert released == 60  # 回落的 30 间团房 × 2 件


def test_group_reservation_increase_withholds_more_for_later_shift():
    # 晚班团体加码，后班必须追加预留，不能把加码部分提前放出。
    light = note('G-LIGHT', 88, '甲店', (30, 400, 60, 10, 0, 10))
    heavy = note('G-HEAVY', 89, '甲店', (30, 400, 60, 10, 0, 40))
    summary = store_balance_summary([light, heavy])
    views = {row['关联单据']: row for row in summary}
    raw_later = shift_position(heavy).raw_transferable
    assert views['G-HEAVY']['本班可外拨件数'] == raw_later - 60


def test_same_day_same_store_shifts_go_manual_without_auto_transfer():
    first = note('S-1', 90, '甲店', (20, 300, 60, 10, 0, 0))
    second = note('S-2', 90, '甲店', (20, 300, 60, 10, 0, 0))
    receiver = note('R-1', 90, '乙店', (60, 40, 200, 20, 0, 30), estimate=200)
    slips = sequential_ledger([first, second, receiver])

    manual = [row for row in slips if row['业务安排'] == '转人工判读']
    assert {row['关联单据'] for row in manual} == {'S-1', 'S-2'}
    assert all(row['原因码'] == MANUAL_CODE and row['允许外拨'] is False for row in manual)
    # 顺序未决的门店本批不自动外拨，接收店只能等洗房回告。
    assert not transfers(slips)
    held = [row for row in store_balance_summary([first, second, receiver])
            if row['门店'] == '甲店']
    assert all(row['顺序未决'] and row['本班可外拨件数'] == 0 for row in held)


def test_unresolved_store_holds_all_its_shifts_but_other_stores_keep_transferring():
    clash_a = note('C-1', 90, '甲店', (20, 300, 60, 10, 0, 0))
    clash_b = note('C-2', 90, '甲店', (20, 300, 60, 10, 0, 0))
    healthy_donor = note('H-D', 90, '丙店', (20, 300, 60, 10, 0, 0))
    receiver = note('H-R', 90, '乙店', (60, 40, 200, 20, 0, 30), estimate=200)
    slips = sequential_ledger([clash_a, clash_b, healthy_donor, receiver])

    held_notices = [row for row in slips
                    if row['关联单据'] in {'C-1', 'C-2'} and row['原因码'] == MANUAL_CODE]
    assert len(held_notices) == 2
    moved = transfers(slips)
    assert moved and all(row['发出门店'] == '丙店' for row in moved)


def test_shuffling_documents_recomputes_identical_ledger():
    early = note('D-EARLY', 88, '甲店', (20, 300, 60, 10, 0, 0))
    later = note('D-LATER', 89, '甲店', (20, 300, 60, 10, 0, 0))
    receiver_one = note('R-1', 88, '乙店', (60, 40, 200, 20, 0, 30), estimate=200)
    receiver_two = note('R-2', 89, '丙店', (40, 50, 120, 10, 0, 10), estimate=120)
    batch = [early, later, receiver_one, receiver_two]
    forward = sequential_ledger(batch)
    reversed_batch = sequential_ledger(list(reversed(batch)))
    assert forward == reversed_batch
    assert store_balance_summary(batch) == store_balance_summary(list(reversed(batch)))


def test_early_shift_fully_drained_before_later_shift_commits():
    # 同一批净布草跨两班，需求足够大时，早班先耗尽，后班只能在剩余内承诺。
    early = note('D-1', 88, '甲店', (10, 400, 60, 0, 0, 0))
    later = note('D-2', 89, '甲店', (10, 400, 60, 0, 0, 0))
    first_need = note('R-1', 88, '乙店', (80, 20, 200, 30, 0, 40), estimate=400)
    second_need = note('R-2', 89, '丙店', (80, 20, 200, 30, 0, 40), estimate=400)
    slips, summary = settle_ledger([early, later, first_need, second_need])

    moved = transfers(slips)
    total_promised = sum(row['计划件数'] for row in moved)
    # 两班各自先扣安全量，合计承诺不得超过两班可外拨头寸之和。
    capacity = shift_position(early).raw_transferable + shift_position(later).raw_transferable
    assert total_promised <= capacity
    donor_views = {row['关联单据']: row for row in summary if row['门店'] == '甲店'}
    assert donor_views['D-1']['本班可外拨件数'] == 0
    assert donor_views['D-2']['本班可外拨件数'] == 0
    # 后班头寸已扣除早班承诺，因此不会把早班借出的同一批布草再承诺一次。
    assert donor_views['D-2']['已承诺外拨件数'] <= shift_position(later).raw_transferable
    # 第二家接收店在整批余量耗尽后只能等待洗房回告。
    waiting = [row for row in slips if row['业务安排'] == '等待洗房回告']
    assert any(row['关联单据'] == 'R-2' for row in waiting)


def test_transfer_slips_conserve_store_surplus_and_full_cages():
    early = note('D-EARLY', 88, '甲店', (20, 300, 60, 10, 0, 0))
    later = note('D-LATER', 89, '甲店', (20, 300, 60, 10, 0, 0))
    receiver = note('R-1', 88, '乙店', (60, 40, 200, 20, 0, 30), estimate=200)
    slips, summary = settle_ledger([early, later, receiver])

    moved = transfers(slips)
    assert all(row['计划件数'] % CAGE_SIZE == 0 for row in moved)
    assert all(row['发出门店'] != row['接收门店'] for row in moved)
    # 门店余量视图与调拨单完全一致：承诺合计等于各单计划件数之和。
    promised = sum(row['已承诺外拨件数'] for row in summary if not row['顺序未决'])
    assert promised == sum(row['计划件数'] for row in moved)
    # 逐班守恒：剩余 + 已承诺 = 该班在扣减前班承诺后的可外拨头寸（非负）。
    for row in summary:
        if row['顺序未决']:
            continue
        assert row['本班可外拨件数'] >= 0 and row['已承诺外拨件数'] >= 0
    raw_early = shift_position(early).raw_transferable
    later_view = next(row for row in summary if row['关联单据'] == 'D-LATER')
    early_view = next(row for row in summary if row['关联单据'] == 'D-EARLY')
    # 后班头寸已扣除早班承诺，因此不可能再次放出同一批净布草。
    assert later_view['本班可外拨件数'] + later_view['已承诺外拨件数'] == raw_early - early_view['已承诺外拨件数']


def test_blocked_and_manual_shifts_never_enter_the_balance_chain():
    paused = note('P-1', 88, '甲店', (20, 300, 60, 10, 0, 0), state='暂停')
    reviewed = note('M-1', 89, '甲店', (20, 300, 60, 10, 0, 0), state='人工判读')
    missing = note('X-1', 90, '甲店', (20, 300, 60, 10, 0, 0), missing=('on_hand',))
    slips = sequential_ledger([paused, reviewed, missing])
    assert all(row['业务安排'] == '核验净衣库存或回车时间' for row in slips)
    assert not transfers(slips)


def test_earliest_room_deadline_orders_receivers_deterministically():
    donor = note('D-1', 88, '丁店', (20, 300, 60, 10, 0, 0))
    # 有团房的接收店最晚备房 75 分钟，应先于无团房的 115 分钟门店。
    urgent = note('U-1', 88, '乙店', (60, 40, 200, 20, 0, 30), estimate=200)
    relaxed = note('U-2', 88, '丙店', (60, 40, 60, 20, 0, 0), estimate=200)
    slips = sequential_ledger([donor, relaxed, urgent])
    moved = transfers(slips)
    assert moved[0]['接收门店'] == '乙店'
    assert moved[0]['最晚备房分钟'] == 75


def test_missing_shift_day_is_rejected():
    broken = note('B-1', 88, '甲店', (20, 300, 60, 10, 0, 0))
    del broken['shift_day']
    with pytest.raises(ValueError, match='工日'):
        sequential_ledger([broken])


def test_sample_ledger_matches_store_balance_view():
    from linenroute.pipeline import preview
    desk = preview()
    rows = desk['rows']
    slips, summary = settle_ledger(rows)
    promised = sum(row['已承诺外拨件数'] for row in summary if not row['顺序未决'])
    assert promised == sum(row['计划件数'] for row in transfers(slips))
    # 滨江店同工日两张班次单必须转人工，且本批无该店发出的自动调拨。
    binjiang = [row for row in summary if row['门店'] == '滨江店']
    assert binjiang and all(row['顺序未决'] for row in binjiang)
    assert all(row['发出门店'] != '滨江店' for row in transfers(slips))


def test_inventory_balance_never_backfills_training_features():
    # 当班库存变化只进入余额台账，不回写拟合期冻结的特征版本与补值参数。
    from linenroute.pipeline import execute, open_fixture, preview
    base = preview()
    document = open_fixture()
    changed = [dict(row) for row in document['records']]
    donor = next(row for row in changed if row['key'] == 'LT-1273')
    donor['on_hand'] = 480
    rerun = execute(changed)
    assert rerun['feature_stamp'] == base['feature_stamp']
    base_moved = {row['发出单据']: row['计划件数']
                  for row in base['sections'][6]['operating_rows'] if '计划件数' in row}
    rerun_moved = {row['发出单据']: row['计划件数']
                   for row in rerun['sections'][6]['operating_rows'] if '计划件数' in row}
    assert rerun_moved['LT-1273'] > base_moved['LT-1273']


def test_full_pipeline_ledger_is_order_invariant():
    from linenroute.pipeline import execute, open_fixture
    document = open_fixture()
    forward = execute(document['records'])
    backward = execute(list(reversed(document['records'])))
    stage_a = forward['sections'][6]
    stage_b = backward['sections'][6]
    assert stage_a['operating_rows'] == stage_b['operating_rows']
    assert stage_a['store_balances'] == stage_b['store_balances']
    assert forward['run_id'] == backward['run_id']
