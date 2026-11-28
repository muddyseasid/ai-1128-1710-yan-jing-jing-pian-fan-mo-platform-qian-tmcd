from dataclasses import replace

import pytest

from lensbench.decenter_boost.service import estimate_lens_envelope
from lensbench.fit_holdout.service import replay_pair_worklist, review_decentration_estimate
from lensbench.fit_holdout.validation import decentration_estimate_calibration_bins, decentration_estimate_error_band, loss
from lensbench.settings import CLASSIFIER, QUANTILE, TARGET_MAX


def test_trap_44_empty_reliability_bins_have_no_fake_zero(pair_worklist_desk):
    # TRAP-44
    calibration = decentration_estimate_calibration_bins([])
    assert len(calibration) == 5
    assert all(item['size'] == 0 for item in calibration)
    assert all(item['predicted'] is None and item['observed'] is None for item in calibration)
    assert sum(item['size'] for item in pair_worklist_desk.fitting_check_report.reliability) == len(pair_worklist_desk.lens_envelope_population.fitting_check_holdout)


def test_sample_too_small_for_release_quality(pair_worklist_desk, visible):
    tiny = replay_pair_worklist(pair_worklist_desk.decentration_estimate_model, pair_worklist_desk.lens_envelope_population.fitting_check_holdout[:2])
    assert not tiny.usable
    assert tiny.reason == 'holdout_too_small'
    assert tiny.overall.count == 2
    fitting_check = review_decentration_estimate(visible, estimate_lens_envelope(pair_worklist_desk.decentration_estimate_model, visible), tiny)
    assert fitting_check.fallback
    assert 0 <= fitting_check.lower <= fitting_check.chosen <= fitting_check.upper <= TARGET_MAX


def test_trap_43_unknown_cohort_cannot_be_automatically_dispatched(pair_worklist_desk, visible):
    # TRAP-43
    unknown = replace(visible, refractive_class='迁入待验')
    decentration_estimate = estimate_lens_envelope(pair_worklist_desk.decentration_estimate_model, unknown)
    result = review_decentration_estimate(unknown, decentration_estimate, pair_worklist_desk.fitting_check_report)
    assert result.requires_review
    assert result.fallback == 'unknown_or_sparse_cohort'
    assert result.chosen == decentration_estimate.decentration_estimate_baseline


def test_two_missing_signals_route_to_manual_review(pair_worklist_desk, pair_worklist_eligible):
    lens_envelope = replace(pair_worklist_eligible, values=(None, None, pair_worklist_eligible.values[-1]))
    decentration_estimate = estimate_lens_envelope(pair_worklist_desk.decentration_estimate_model, lens_envelope)
    evidence = review_decentration_estimate(lens_envelope, decentration_estimate, pair_worklist_desk.fitting_check_report)
    assert evidence.fallback == 'insufficient_readings'
    assert evidence.requires_review is True


def test_report_compares_against_the_same_holdout(pair_worklist_desk):
    backtest = pair_worklist_desk.fitting_check_report
    assert sum(group.count for group in backtest.groups.values()) == backtest.overall.count
    assert backtest.overall.decentration_estimate_error >= 0
    assert backtest.overall.decentration_estimate_baseline_error > 0
    assert backtest.usable
    assert backtest.overall.decentration_estimate_error < backtest.overall.decentration_estimate_baseline_error


def test_non_symmetric_quantile_loss_or_symmetric_baseline():
    under, over = loss(1.0, .5), loss(.5, 1.0)
    if QUANTILE is None:
        assert under == over == (.25 if CLASSIFIER else .5)
    else:
        assert under == pytest.approx(.425)
        assert over == pytest.approx(.075)


def test_uncertainty_band_uses_order_statistic():
    assert decentration_estimate_error_band([]) is None
    assert decentration_estimate_error_band([7, 1, 4, 2], .5) == 4
    assert decentration_estimate_error_band([.2], .9) == .2


def test_extreme_probabilities_land_in_last_bin(pair_worklist_desk, visible):
    predicted = replace(estimate_lens_envelope(pair_worklist_desk.decentration_estimate_model, visible), value=TARGET_MAX)
    bins = decentration_estimate_calibration_bins([(TARGET_MAX, predicted)])
    assert bins[-1]['size'] == 1
    assert bins[-1]['observed'] == TARGET_MAX
    assert bins[-1]['predicted'] == TARGET_MAX


def test_replace_gate_names_each_blocker_instead_of_boole(pair_worklist_desk):
    from lensbench.fit_holdout.service import optical_register_eligibility
    assert not optical_register_eligibility(pair_worklist_desk.fitting_check_report)['blocked']
    weak = replace(pair_worklist_desk.fitting_check_report, overall=replace(pair_worklist_desk.fitting_check_report.overall, decentration_estimate_error=pair_worklist_desk.fitting_check_report.overall.decentration_estimate_baseline_error + 1))
    gate = optical_register_eligibility(weak)
    assert gate['blocked'] and 'model_worse_than_historical_baseline' in gate['reasons']
    assert gate['count'] == weak.overall.count
    assert gate['model_loss'] == weak.overall.decentration_estimate_error
    assert gate['baseline_loss'] == weak.overall.decentration_estimate_baseline_error
