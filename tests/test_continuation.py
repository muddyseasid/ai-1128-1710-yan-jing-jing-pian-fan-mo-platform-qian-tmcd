from pathlib import Path

import pytest

from lensbench.decenter_boost.service import fit
from lensbench.lens_certificate.continuation import (normalize_withdrawals, prepare_continuation, read_continuation,
                                                     sign_continuation, training_receipts)
from lensbench.lens_certificate.contracts import PublishError, StalePlan
from lensbench.lens_certificate.export import digest
from lensbench.lens_certificate.service import optical_register_history, read_optical_register, sign_pair_worklist
from lensbench.lens_certificate.storage import OpticalRegister
from lensbench.settings import CHANNELS, EDGE_MARGIN_FLOOR, URGENT_PRIORITY


@pytest.fixture
def archive(tmp_path):
    return OpticalRegister(tmp_path / 'work' / 'register.sqlite3')


def signed_baseline(archive, desk):
    base = desk.pair_worklist()
    return base, sign_pair_worklist(archive, base, digest(base), 0, '班长')


def training_identity(desk, index=0):
    sample = desk.lens_envelope_population.decentration_estimate_training[index]
    return {'key': sample.lens_envelope.key, 'revision': sample.lens_envelope.edging_revision}


def test_withdrawal_only_matches_same_revision_of_original_order(pair_worklist_desk, archive):
    signed_baseline(archive, pair_worklist_desk)
    training = next(sample for sample in pair_worklist_desk.lens_envelope_population.decentration_estimate_training)
    with pytest.raises(ValueError, match='withdrawal_revision_mismatch'):
        prepare_continuation(pair_worklist_desk, archive, 1, [{'key': training.lens_envelope.key, 'revision': training.lens_envelope.edging_revision + 1}])
    active = next(iter(pair_worklist_desk.active_lens_envelopes.values()))
    with pytest.raises(ValueError, match='withdrawal_not_in_training'):
        prepare_continuation(pair_worklist_desk, archive, 1, [{'key': active.key, 'revision': active.edging_revision}])
    with pytest.raises(PublishError, match='invalid_withdrawal_revision'):
        normalize_withdrawals([{'key': training.lens_envelope.key, 'revision': 0}])


def test_withdrawal_cannot_pull_a_holdout_sample_into_training(pair_worklist_desk, archive):
    signed_baseline(archive, pair_worklist_desk)
    holdout = pair_worklist_desk.lens_envelope_population.fitting_check_holdout[0]
    request = [{'key': holdout.lens_envelope.key, 'revision': holdout.lens_envelope.edging_revision}]
    with pytest.raises(ValueError, match='withdrawal_targets_holdout'):
        prepare_continuation(pair_worklist_desk, archive, 1, request)
    plan = prepare_continuation(pair_worklist_desk, archive, 1, [training_identity(pair_worklist_desk)])['plan']
    guard = plan['leakage_guard']
    assert guard['training_holdout_disjoint'] and guard['withdrawn_out_of_holdout']
    assert guard['holdout_count'] == len(pair_worklist_desk.lens_envelope_population.fitting_check_holdout)


def test_retraining_refits_imputation_centers_and_scaling_together(pair_worklist_desk, archive):
    signed_baseline(archive, pair_worklist_desk)
    withdrawn = [training_identity(pair_worklist_desk, index) for index in (0, 5, 11)]
    plan = prepare_continuation(pair_worklist_desk, archive, 1, withdrawn)['plan']
    retrained = plan['retrained']
    assert retrained['training_before'] - retrained['training_after'] == len(withdrawn)
    assert retrained['imputation_retrained'] and retrained['scaling_retrained']
    removed = {(item['key'], item['revision']) for item in withdrawn}
    remaining = tuple(sample for sample in pair_worklist_desk.lens_envelope_population.decentration_estimate_training
                      if sample.lens_envelope.lens_envelope_identity not in removed)
    fresh = fit(remaining).lens_envelope_reference.lens_envelope_scales
    for (name, *_), scale in zip(plan['retrained']['scales_after'].items(), fresh, strict=True):
        assert name in plan['retrained']['scales_after']
        assert plan['retrained']['scales_after'][name]['center'] == scale.center
        assert plan['retrained']['scales_after'][name]['span'] == scale.span
    assert any(plan['retrained']['scales_before'][name] != plan['retrained']['scales_after'][name]
               for name in plan['retrained']['scales_after'])


def test_scheduled_urgent_orders_are_pinned_against_new_candidates(pair_worklist_desk, archive):
    base, _ = signed_baseline(archive, pair_worklist_desk)
    plan = prepare_continuation(pair_worklist_desk, archive, 1, [training_identity(pair_worklist_desk)])['plan']
    rows = {row['key']: row for row in plan['rows']}
    pinned = [row for row in base['rows'] if row['status'] == 'scheduled'
              and pair_worklist_desk.active_lens_envelopes[row['key']].remake_priority >= URGENT_PRIORITY]
    assert pinned
    for row in pinned:
        if rows[row['key']]['retired']:
            continue
        assert rows[row['key']]['status'] == 'scheduled'
        assert rows[row['key']]['pinned'] is True
        assert rows[row['key']]['basis'] == '原签已排急单保留，不作临时让位'


def test_two_urgent_orders_on_one_clamp_slot_are_adjudicated_once(pair_worklist_desk, archive):
    signed_baseline(archive, pair_worklist_desk)
    plan = prepare_continuation(pair_worklist_desk, archive, 1, [training_identity(pair_worklist_desk)])['plan']
    rows = {row['key']: row for row in plan['rows']}
    for decision in plan['adjudications']:
        assert decision['channel_exhausted'] is True
        assert not set(decision['awarded']) & set(decision['waiting'])
        assert decision['awarded'] and decision['waiting']
        for key in decision['awarded']:
            assert rows[key]['status'] == 'scheduled'
        for key in decision['waiting']:
            assert rows[key]['status'] == 'queued'
    used = [0] * len(CHANNELS)
    for row in plan['rows']:
        if row['status'] == 'scheduled':
            for index, cost in enumerate(row['costs']):
                used[index] += cost
    assert tuple(used) == plan['audit']['channels_used']
    assert not set(plan['unmet'] and [item['blocked'] for item in plan['unmet']]) & {row for decision in plan['adjudications'] for row in decision['awarded']}


def test_urgent_queue_priority_is_recomputed_not_copied(pair_worklist_desk, archive):
    base, _ = signed_baseline(archive, pair_worklist_desk)
    base_rows = {row['key']: row for row in base['rows']}
    plan = prepare_continuation(pair_worklist_desk, archive, 1, [training_identity(pair_worklist_desk)])['plan']
    assert any(round(row['priority'], 6) != round(base_rows[row['key']]['priority'], 6) for row in plan['rows'])
    for row in plan['rows']:
        assert row['previous_priority'] == base_rows[row['key']]['priority']
        assert row['previous_forecast'] == base_rows[row['key']]['forecast']
        assert row['basis']


def test_short_edge_margin_after_refit_retires_whole_pair(pair_worklist_desk, archive):
    signed_baseline(archive, pair_worklist_desk)
    plan = prepare_continuation(pair_worklist_desk, archive, 1, [training_identity(pair_worklist_desk)])['plan']
    retired = [row for row in plan['rows'] if row['status'] == 'retired']
    assert retired
    for row in retired:
        assert row['retired'] is True
        assert row['edge_margin_mm'] is not None and row['edge_margin_mm'] < EDGE_MARGIN_FLOOR
        assert '整副停用' in row['basis']
        assert not row['operational_evidence']['quantities']
    assert plan['audit']['counts'].get('retired', 0) == len(retired)
    assert plan['audit']['spent'] == sum(row['demand'] for row in plan['rows'] if row['status'] == 'scheduled')
    assert plan['audit']['spent'] <= plan['audit']['capacity']


def test_original_release_is_archived_and_repeat_run_adds_no_review_version(pair_worklist_desk, archive):
    base, baseline = signed_baseline(archive, pair_worklist_desk)
    withdrawn = [training_identity(pair_worklist_desk)]
    preview = prepare_continuation(pair_worklist_desk, archive, baseline['version'], withdrawn)
    first = sign_continuation(pair_worklist_desk, archive, baseline['version'], withdrawn, None,
                              preview['document'], preview['version'], '班长')
    assert first['kind'] == 'receipt_withdrawal_review' and first['baseline_version'] == baseline['version']
    repeat = sign_continuation(pair_worklist_desk, archive, baseline['version'], withdrawn, None,
                               preview['document'], 0, '第二班')
    assert repeat['replay'] is True and repeat['version'] == first['version']
    assert [entry['version'] for entry in optical_register_history(archive)] == [2, 1]
    original = read_optical_register(archive, baseline['version'])
    assert original['release']['document'] == baseline['document']
    assert original['release']['kind'] == 'dispatch'
    assert digest(original['plan']) == digest(base)
    assert read_continuation(archive, baseline['version']) is None
    assert read_continuation(archive, first['version'])['plan']['baseline_version'] == baseline['version']


def test_same_review_key_with_a_changed_plan_is_refused(pair_worklist_desk, archive):
    signed_baseline(archive, pair_worklist_desk)
    withdrawn = [training_identity(pair_worklist_desk)]
    preview = prepare_continuation(pair_worklist_desk, archive, 1, withdrawn)
    sign_continuation(pair_worklist_desk, archive, 1, withdrawn, None, preview['document'], preview['version'], '班长')
    with pytest.raises(StalePlan, match='plan_changed'):
        sign_continuation(pair_worklist_desk, archive, 1, withdrawn, None, digest({'budget': 0}), 2, '班长')


def test_review_requires_a_dispatch_baseline_and_known_receipts(pair_worklist_desk, archive):
    with pytest.raises(PublishError, match='baseline_not_found'):
        prepare_continuation(pair_worklist_desk, archive, 1, [training_identity(pair_worklist_desk)])
    signed_baseline(archive, pair_worklist_desk)
    preview = prepare_continuation(pair_worklist_desk, archive, 1, [training_identity(pair_worklist_desk)])
    review = sign_continuation(pair_worklist_desk, archive, 1, [training_identity(pair_worklist_desk)], None,
                               preview['document'], preview['version'], '班长')
    with pytest.raises(PublishError, match='baseline_not_dispatch'):
        prepare_continuation(pair_worklist_desk, archive, review['version'], [training_identity(pair_worklist_desk, 1)])
    assert training_receipts(pair_worklist_desk)


def test_legacy_register_gains_review_columns_without_losing_history(tmp_path):
    import sqlite3
    from lensbench.lens_certificate.service import active_lens_envelopes as newest_version
    legacy = tmp_path / 'legacy.sqlite3'
    with sqlite3.connect(legacy) as raw:
        raw.executescript("""
        CREATE TABLE signed_documents (document TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE signed_entries (version INTEGER PRIMARY KEY, document TEXT UNIQUE NOT NULL REFERENCES signed_documents(document),
            issued_at TEXT NOT NULL, operator TEXT NOT NULL, budget INTEGER NOT NULL CHECK(budget >= 0), item_count INTEGER NOT NULL CHECK(item_count > 0));
        INSERT INTO signed_documents VALUES ('a', '{}');
        INSERT INTO signed_entries VALUES (1, 'a', '2026-01-01T00:00:00+00:00', '旧班长', 18, 3);
        """)
    migrated = OpticalRegister(legacy)
    assert newest_version(migrated) == 1
    entry = optical_register_history(migrated)[0]
    assert entry['kind'] == 'dispatch' and entry['baseline_version'] is None
    with migrated.connection() as ledger:
        columns = {row['name'] for row in ledger.execute('PRAGMA table_info(signed_entries)')}
    assert {'kind', 'baseline_version', 'review_key'} <= columns


def test_pinned_order_beats_a_newly_raised_candidate():
    from lensbench.reground_pairs.contracts import PairWorklistCapacity, PairWorklistCandidate
    from lensbench.reground_pairs.service import prepare_pair_worklist

    def candidate(key, priority):
        return PairWorklistCandidate(key, '东区', 'fixture-group', (1, 1, 1), 1, priority, None, '验证申请', 8, 2)

    pinned_urgent, newly_raised = candidate('pinned', 3.0), candidate('raised', 9.0)
    sheet = prepare_pair_worklist([pinned_urgent, newly_raised], PairWorklistCapacity(9, (1, 2, 2), 3), pinned={'pinned'})
    decisions = {row.propose_pair_worklist_line.key: row for row in sheet.rows}
    assert decisions['pinned'].status == 'scheduled'
    assert decisions['raised'].reason == 'channel_exhausted:0'
    assert sheet.remaining == 8


def test_retired_pairs_do_not_consume_any_slot():
    from lensbench.reground_pairs.contracts import PairWorklistCapacity, PairWorklistCandidate
    from lensbench.reground_pairs.service import prepare_pair_worklist

    retired = PairWorklistCandidate('retired', '东区', 'fixture-group', (2, 2, 2), 2, 9.0, None, '验证申请', 8, 2)
    kept = PairWorklistCandidate('kept', '东区', 'fixture-group', (1, 1, 1), 1, 1.0, None, '验证申请', 8, 2)
    capacity = PairWorklistCapacity(1, (2, 2, 2), 3)
    sheet = prepare_pair_worklist([retired, kept], capacity, retired={'retired'})
    decisions = {row.propose_pair_worklist_line.key: row for row in sheet.rows}
    assert decisions['retired'].status == 'retired'
    assert decisions['kept'].status == 'scheduled'
    assert sheet.remaining == 0
    assert sheet.pair_worklist_unused_channels == (1, 0, 1)
    assert all(balance >= 0 for balance in sheet.pair_worklist_unused_channels)
