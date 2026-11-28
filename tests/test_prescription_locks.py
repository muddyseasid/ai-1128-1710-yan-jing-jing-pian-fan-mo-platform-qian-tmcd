from dataclasses import replace
from datetime import timedelta

import pytest

from lensbench.lens_envelopes.contracts import FittingInspection
from lensbench.lens_envelopes.service import load_lens_envelope_packet
from lensbench.prescription_locks.contracts import PrescriptionEditionWindow
from lensbench.prescription_locks.service import reconstruct_lens_envelope_history
from lensbench.workflow import ROOT


def test_trap_41_future_revision_is_not_visible(pair_worklist_desk, visible):
    # TRAP-41
    later = replace(visible, edging_revision=visible.edging_revision + 1, technician_received=pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at + timedelta(seconds=1))
    result = reconstruct_lens_envelope_history([visible, later], [], pair_worklist_desk.prescription_edition_window)
    assert result.active_lens_envelopes == (visible,)
    now = replace(later, technician_received=pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at)
    result = reconstruct_lens_envelope_history([visible, now], [], pair_worklist_desk.prescription_edition_window)
    assert result.active_lens_envelopes == (now,)


def test_trap_42_training_label_at_cutoff_is_mature(pair_worklist_desk):
    # TRAP-42
    sample = pair_worklist_desk.lens_envelope_population.decentration_estimate_training[2]
    edge = replace(sample.fitting_inspection, technician_received=pair_worklist_desk.prescription_edition_window.decentration_estimate_fit_end)
    future = replace(edge, technician_received=edge.technician_received + timedelta(microseconds=1))
    visible = reconstruct_lens_envelope_history([sample.lens_envelope], [edge], pair_worklist_desk.prescription_edition_window)
    excluded = reconstruct_lens_envelope_history([sample.lens_envelope], [future], pair_worklist_desk.prescription_edition_window)
    assert visible.decentration_estimate_training[0].fitting_inspection == edge
    assert not excluded.decentration_estimate_training
    assert excluded.excluded == {'late_receipt': 1}


def test_training_and_holdout_partition_disjoint(pair_worklist_desk):
    refractive_class = pair_worklist_desk.lens_envelope_population
    assert not {p.lens_envelope.key for p in refractive_class.decentration_estimate_training} & {p.lens_envelope.key for p in refractive_class.fitting_check_holdout}
    assert max(p.lens_envelope.inspected_at for p in refractive_class.decentration_estimate_training) < pair_worklist_desk.prescription_edition_window.decentration_estimate_fit_end
    assert min(p.lens_envelope.inspected_at for p in refractive_class.fitting_check_holdout) >= pair_worklist_desk.prescription_edition_window.fitting_check_holdout_start
    for pair in refractive_class.decentration_estimate_training:
        assert pair.fitting_inspection.technician_received <= pair_worklist_desk.prescription_edition_window.decentration_estimate_fit_end
        assert pair.fitting_inspection.fitting_inspection_confirmed_at > pair.lens_envelope.inspected_at


def test_trap_23_embargo_membership_is_half_open(pair_worklist_desk, visible):
    # TRAP-23
    embargo = pair_worklist_desk.prescription_edition_window.decentration_estimate_fit_end
    historical = replace(visible, bench_period='history', inspected_at=embargo, technician_received=embargo)
    result = reconstruct_lens_envelope_history([historical], [], pair_worklist_desk.prescription_edition_window)
    assert result.excluded == {'embargo': 1}
    next_phase = replace(historical, inspected_at=pair_worklist_desk.prescription_edition_window.fitting_check_holdout_start,
                         technician_received=pair_worklist_desk.prescription_edition_window.fitting_check_holdout_start)
    assert reconstruct_lens_envelope_history([next_phase], [], pair_worklist_desk.prescription_edition_window).excluded == {'no_receipt': 1}


def test_conflicting_outcomes_not_picked_by_input_order(pair_worklist_desk):
    pair = pair_worklist_desk.lens_envelope_population.decentration_estimate_training[4]
    a, b = pair.fitting_inspection, replace(pair.fitting_inspection, value=pair.fitting_inspection.value + 1)
    x = reconstruct_lens_envelope_history([pair.lens_envelope], [a, b], pair_worklist_desk.prescription_edition_window)
    y = reconstruct_lens_envelope_history([pair.lens_envelope], [b, a], pair_worklist_desk.prescription_edition_window)
    assert not x.decentration_estimate_training and not y.decentration_estimate_training
    assert x.excluded == y.excluded == {'conflicting_receipts': 1}


def test_no_cross_phase_revision_can_promote_a_work_order(pair_worklist_desk, visible):
    wrong_phase = replace(visible, edging_revision=2, bench_period='history')
    result = reconstruct_lens_envelope_history([visible, wrong_phase], [], pair_worklist_desk.prescription_edition_window)
    assert not result.active_lens_envelopes
    assert result.excluded == {'mixed_phase_revision': 1}


def test_point_in_time_evidence_does_not_read_the_reinspection(pair_worklist_desk):
    lens_envelope_intake, fitting_inspections, _ = load_lens_envelope_packet(ROOT / 'sample_data')
    pair = next(row for row in pair_worklist_desk.lens_envelope_population.decentration_estimate_training if any(r.key == row.lens_envelope.key and r.edging_revision == 2 for r in lens_envelope_intake.records))
    active_lens_envelopes = pair_worklist_desk.detail(pair.lens_envelope.key)['evidence']
    assert active_lens_envelopes['revision'] == 1
    assert active_lens_envelopes['known_target'] == pair.fitting_inspection.value
    assert active_lens_envelopes['role'] == 'training'


def test_naive_or_inverted_window_refused(pair_worklist_desk):
    prescription_edition_window = pair_worklist_desk.prescription_edition_window
    with pytest.raises(ValueError, match='window_order'):
        PrescriptionEditionWindow(prescription_edition_window.fitting_check_holdout_end, prescription_edition_window.fitting_check_holdout_start, prescription_edition_window.prescription_edition_frozen_at, 5)
    with pytest.raises(ValueError, match='window_timezone_required'):
        replace(prescription_edition_window, prescription_edition_frozen_at=prescription_edition_window.prescription_edition_frozen_at.replace(tzinfo=None))


def test_area_history_excludes_future_and_unlabelled_orders(pair_worklist_desk):
    from lensbench.prescription_locks.service import lens_envelope_dispatch_history
    bench_section = next(iter(sorted({row.bench_section for row in pair_worklist_desk.active_lens_envelopes.values()})))
    before = lens_envelope_dispatch_history(pair_worklist_desk.lens_envelope_population, pair_worklist_desk.lens_envelope_intake.records, bench_section)
    assert before['area'] == bench_section
    assert before['rows']
    for row in before['rows']:
        assert row['observed_at'] < pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at.isoformat()
        assert row['status'] in {'matured', 'waiting_evidence'}
    with pytest.raises(ValueError, match='invalid_history_limit'):
        lens_envelope_dispatch_history(pair_worklist_desk.lens_envelope_population, pair_worklist_desk.lens_envelope_intake.records, bench_section, 0)


def test_revision_diff_does_not_invent_an_unseen_revision(pair_worklist_desk):
    from lensbench.prescription_locks.service import compare_prescription_editions
    second = next(row for row in pair_worklist_desk.lens_envelope_intake.records if row.edging_revision>1)
    first = next(row for row in pair_worklist_desk.lens_envelope_intake.records if row.key==second.key and row.edging_revision==1)
    result = compare_prescription_editions(first, second)
    assert result['key'] == first.key
    assert result['to'] > result['from']
    assert any(item['field']=='impact' for item in result['changes'])
    assert result['received_gap_hours'] == pytest.approx((second.technician_received-first.technician_received).total_seconds()/3600)
    with pytest.raises(ValueError, match='revision_not_forward'):
        compare_prescription_editions(second, first)
    with pytest.raises(ValueError, match='different_work_orders'):
        other = next(row for row in pair_worklist_desk.lens_envelope_intake.records if row.key!=first.key and row.edging_revision==1)
        compare_prescription_editions(first, replace(other, edging_revision=2))
