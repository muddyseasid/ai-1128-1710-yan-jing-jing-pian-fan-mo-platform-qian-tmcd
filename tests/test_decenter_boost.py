from dataclasses import replace
from math import isfinite

import pytest

from lensbench.decenter_boost.service import fit, estimate_lens_envelope, estimate_lens_envelope_batch
from lensbench.settings import CLASSIFIER, SIGNALS, TARGET_MAX


def test_trap_54_batch_order_does_not_change_a_forecast(pair_worklist_desk):
    # TRAP-54
    live = list(pair_worklist_desk.active_lens_envelopes.values())
    forward = estimate_lens_envelope_batch(pair_worklist_desk.decentration_estimate_model, live)
    reverse = {p.key: p.value for p in estimate_lens_envelope_batch(pair_worklist_desk.decentration_estimate_model, reversed(live))}
    for lens_envelope, result in zip(live, forward, strict=True):
        direct = estimate_lens_envelope(pair_worklist_desk.decentration_estimate_model, lens_envelope)
        assert result.key == lens_envelope.key
        assert result.value == pytest.approx(reverse[lens_envelope.key])
        assert result.value == pytest.approx(direct.value)


def test_effects_are_one_measurement_at_a_time(pair_worklist_desk, visible):
    result = estimate_lens_envelope(pair_worklist_desk.decentration_estimate_model, visible, attribution=True)
    assert set(label for label, _ in result.effects) == {row[1] for row in SIGNALS}
    magnitudes = [abs(delta) for _, delta in result.effects]
    assert magnitudes == sorted(magnitudes, reverse=True)
    assert all(isfinite(delta) for delta in magnitudes)


def test_model_outcomes_in_declared_units(pair_worklist_desk):
    outputs = estimate_lens_envelope_batch(pair_worklist_desk.decentration_estimate_model, pair_worklist_desk.active_lens_envelopes.values())
    assert all(0 <= item.value <= TARGET_MAX for item in outputs)
    assert len({round(item.value, 5) for item in outputs}) >= 3
    assert all(0 <= item.decentration_estimate_baseline <= TARGET_MAX for item in outputs)


def test_empty_inputs_do_not_pass_to_estimator(pair_worklist_desk):
    assert estimate_lens_envelope_batch(pair_worklist_desk.decentration_estimate_model, []) == ()
    with pytest.raises(ValueError, match='insufficient_fit_history'):
        fit(pair_worklist_desk.lens_envelope_population.decentration_estimate_training[:2])


def test_trap_31_nonfinite_training_target_is_rejected(pair_worklist_desk):
    # TRAP-31
    lens_envelope_history = list(pair_worklist_desk.lens_envelope_population.decentration_estimate_training[:80])
    sample = lens_envelope_history[0]
    lens_envelope_history[0] = replace(sample, fitting_inspection=replace(sample.fitting_inspection, value=float('nan')))
    with pytest.raises(ValueError, match='outcome_outside_target'):
        fit(lens_envelope_history)


def test_unknown_cohort_falls_back_to_pooled_value(pair_worklist_desk, visible):
    watch = replace(visible, refractive_class='未纳入校验类别')
    result = estimate_lens_envelope(pair_worklist_desk.decentration_estimate_model, watch)
    assert result.decentration_estimate_baseline == pair_worklist_desk.decentration_estimate_model.pooled
    assert not result.feature_evidence.decentration_estimate_known_group


def test_trap_51_retraining_same_frozen_window_is_reproducible(pair_worklist_desk, visible):
    # TRAP-51
    second = fit(pair_worklist_desk.lens_envelope_population.decentration_estimate_training)
    first_scored = estimate_lens_envelope(pair_worklist_desk.decentration_estimate_model, visible, attribution=True)
    second_scored = estimate_lens_envelope(second, visible, attribution=True)
    assert first_scored.value == pytest.approx(second_scored.value)
    assert second.decentration_estimate_training_size == pair_worklist_desk.decentration_estimate_model.decentration_estimate_training_size
    assert second.lens_envelope_reference.lens_envelope_scales == pair_worklist_desk.decentration_estimate_model.lens_envelope_reference.lens_envelope_scales


def test_probe_keeps_units_and_respects_contract(pair_worklist_desk, pair_worklist_eligible):
    from lensbench.decenter_boost.service import decentration_estimate_sensitivity
    result = decentration_estimate_sensitivity(pair_worklist_desk.decentration_estimate_model, pair_worklist_eligible)
    assert result['base'] == estimate_lens_envelope(pair_worklist_desk.decentration_estimate_model, pair_worklist_eligible).value
    assert result['key'] == pair_worklist_eligible.key
    for series, (_, name, low, high), measured in zip(result['signals'], SIGNALS, pair_worklist_eligible.values, strict=True):
        assert series['signal'] == name
        if measured is None:
            assert not series['samples']
            assert series['swing'] is None
            continue
        assert len(series['samples']) == 4
        for sample in series['samples']:
            assert low <= sample['value'] <= high
            assert 0 <= sample['forecast'] <= TARGET_MAX
            assert sample['shift'] == pytest.approx(sample['forecast'] - result['base'], abs=1e-5)


@pytest.mark.parametrize('fraction', [-1, 0, .51, float('nan')])
def test_probe_rejects_out_of_contract_perturbation(pair_worklist_desk, pair_worklist_eligible, fraction):
    from lensbench.decenter_boost.service import decentration_estimate_sensitivity
    with pytest.raises(ValueError, match='invalid_perturbation_fraction'):
        decentration_estimate_sensitivity(pair_worklist_desk.decentration_estimate_model, pair_worklist_eligible, (fraction,))


def test_worst_case_list_never_claims_cases_where_baseline_was_better(pair_worklist_desk):
    from lensbench.decenter_boost.service import worst_cases
    results = worst_cases(pair_worklist_desk.decentration_estimate_model, pair_worklist_desk.lens_envelope_population.fitting_check_holdout)
    assert len(results) <= 6
    assert all(row['miss'] > 0 for row in results)
    assert [row['miss'] for row in results] == sorted((row['miss'] for row in results), reverse=True)
    assert all(row['miss'] == round(abs(row['residual']), 3) for row in results)
    with pytest.raises(ValueError, match='invalid_failure_limit'):
        worst_cases(pair_worklist_desk.decentration_estimate_model, pair_worklist_desk.lens_envelope_population.fitting_check_holdout, 0)


def test_no_fabricated_spot_group_is_accepted(pair_worklist_desk):
    from lensbench.decenter_boost.service import spot_effect
    from lensbench.decenter_boost.spotcheck import group_effect
    with pytest.raises(ValueError, match='unknown_spot_group'):
        group_effect(pair_worklist_desk.decentration_estimate_model, pair_worklist_desk.active_lens_envelopes.values(), '不存在的分类')
    fitting_check_report = spot_effect(pair_worklist_desk.decentration_estimate_model, pair_worklist_desk.active_lens_envelopes.values(), next(iter(pair_worklist_desk.active_lens_envelopes.values())).refractive_class)
    assert all(isinstance(item['mean_shift'], float) for item in fitting_check_report['groups'])
