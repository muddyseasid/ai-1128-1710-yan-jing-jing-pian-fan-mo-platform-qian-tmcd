from dataclasses import replace
from datetime import timedelta

import pytest

from lensbench.reground_pairs.contracts import PairWorklistCapacity, PairWorklistCandidate
from lensbench.reground_pairs.domain import pair_worklist_eligibility, pair_worklist_protected_units
from lensbench.reground_pairs.service import prepare_pair_worklist, propose_pair_worklist_line
from lensbench.settings import CHANNEL_LIMITS


def job(key, bench_section='东区', pair_worklist_priority=4, cost=(1, 1, 1), clamp_units=1, gate=None):
    return PairWorklistCandidate(key, bench_section, 'fixture-group', cost, clamp_units, pair_worklist_priority, gate, '验证申请', 8, 2)


def test_protected_receipts_hold_even_under_large_budget(pair_worklist_desk):
    pair_worklist = pair_worklist_desk.pair_worklist(150)
    decisions = {item['key']: item for item in pair_worklist['rows']}
    protected = [row for row in pair_worklist_desk.active_lens_envelopes.values() if row.prescription_pending]
    assert protected
    for row in protected:
        assert decisions[row.key]['status'] == 'held'
        assert decisions[row.key]['reason'] == 'custody_locked'


def test_zero_budget_only_queues_eligible_rows(pair_worklist_desk):
    document = pair_worklist_desk.pair_worklist(0)
    assert document['audit']['spent'] == 0
    assert document['audit']['counts']['scheduled'] == 0
    assert document['audit']['counts']['held'] > 0
    assert document['audit']['counts']['queued'] > 0
    assert all(row['reason'] == 'budget_exhausted' for row in document['rows'] if row['status'] == 'queued')


def test_shared_area_quota_prevents_same_area_from_occupying_every_slot():
    rows = [job('C', bench_section='西区'), job('A'), job('B')]
    sheet = prepare_pair_worklist(rows, PairWorklistCapacity(5, (6, 6, 6), 1))
    decisions = {row.propose_pair_worklist_line.key: row for row in sheet.rows}
    assert decisions['A'].status == decisions['C'].status == 'scheduled'
    assert decisions['B'].reason == 'area_limit'
    assert sheet.remaining == 3


def test_trap_19_priority_is_order_independent():
    # TRAP-19
    before = [job('B'), job('D', pair_worklist_priority=10), job('A')]
    cap = PairWorklistCapacity(2, (6, 6, 6), 3)
    a, b = prepare_pair_worklist(before, cap), prepare_pair_worklist(list(reversed(before)), cap)
    assert a == b
    assert [r.propose_pair_worklist_line.key for r in a.pair_worklist_selected()] == ['D', 'A']


def test_failed_channel_does_not_partially_debit_other_channels():
    cap = PairWorklistCapacity(9, (4, 0, 5), 3)
    impossible = job('X', pair_worklist_priority=9, cost=(3, 1, 0))
    pair_worklist_possible = job('Y', pair_worklist_priority=1, cost=(2, 0, 1))
    sheet = prepare_pair_worklist([impossible, pair_worklist_possible], cap)
    assert sheet.rows[0].reason == 'channel_exhausted:1'
    assert sheet.rows[1].status == 'scheduled'
    assert sheet.remaining == 8
    assert all(balance >= 0 for balance in sheet.pair_worklist_unused_channels)


def test_duplicate_work_order_is_rejected_without_returning_partial_plan():
    with pytest.raises(ValueError, match='duplicate_dispatch_key'):
        prepare_pair_worklist([job('same'), job('same', bench_section='西区')], PairWorklistCapacity(10, (10, 10, 10), 2))


def test_due_at_exact_freeze_is_hold(pair_worklist_desk, pair_worklist_eligible):
    review = pair_worklist_desk.forecasts[pair_worklist_eligible.key]
    due = replace(pair_worklist_eligible, rack_deadline=pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at)
    result = propose_pair_worklist_line(due, review, pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at)
    assert result.pair_worklist_hours_left == 0
    assert result.pair_worklist_hold_reason == 'missed_window'


def test_contract_cannot_reserve_more_than_exists():
    for limit in [(0, 0, 0), CHANNEL_LIMITS]:
        reserve = pair_worklist_protected_units(PairWorklistCapacity(30, limit, 4))
        assert len(reserve) == len(limit)
        assert all(0 <= amount <= count for amount, count in zip(reserve, limit))


def test_domain_constraint_is_seen_from_plan_evidence(pair_worklist_desk):
    for entry in pair_worklist_desk.pair_worklist()['rows']:
        row = pair_worklist_desk.active_lens_envelopes[entry['key']]
        hours = (row.rack_deadline - pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at).total_seconds() / 3600
        pair_worklist_resource_units, hold, rule, weight = pair_worklist_eligibility(row, hours)
        assert pair_worklist_resource_units == entry['costs']
        assert rule == entry['rule']
        assert weight > 0


def test_budget_alternative_reports_exactly_the_added_and_removed_work_orders(pair_worklist_desk):
    before, after = pair_worklist_desk.pair_worklist(0), pair_worklist_desk.pair_worklist(25)
    net = pair_worklist_desk.alternatives(0, 25)
    existing = {x['key'] for x in before['rows'] if x['status'] == 'scheduled'}
    upcoming = {x['key'] for x in after['rows'] if x['status'] == 'scheduled'}
    assert set(net['in']) == upcoming - existing
    assert set(net['out']) == existing - upcoming
    assert net['before_scheduled'] == len(existing)
    assert net['after_scheduled'] == len(upcoming)
    prescription_pending = {x['key'] for x in before['rows'] if x['reason'] == 'custody_locked'}
    assert not prescription_pending.intersection(row['key'] for row in net['changes'])
    assert not pair_worklist_desk.alternatives(25,25)['changes']


def test_unmet_orders_reference_a_real_accepted_order_not_an_imaginary_slot():
    from lensbench.reground_pairs.service import pair_worklist_unmet
    rows = [job('accepted', bench_section='东区', pair_worklist_priority=9, cost=(1, 2, 3)), job('waiting', bench_section='东区', pair_worklist_priority=2, cost=(1, 1, 0))]
    pair_worklist = prepare_pair_worklist(rows, PairWorklistCapacity(1, (6, 6, 6), 2))
    blocked = pair_worklist_unmet(rows, pair_worklist)
    assert len(blocked) == 1
    assert blocked[0]['blocked'] == 'waiting'
    assert blocked[0]['used'] == 'accepted'
    assert blocked[0]['priority_gap'] > 0
    assert work_order_balance(pair_worklist) == PairWorklistCapacity(1, (6, 6, 6), 2).total


def work_order_balance(pair_worklist):
    return sum(row.propose_pair_worklist_line.clamp_units for row in pair_worklist.pair_worklist_selected()) + pair_worklist.remaining
