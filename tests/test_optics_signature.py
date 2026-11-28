from dataclasses import replace

import pytest

from lensbench.optics_signature.scaling import lens_envelope_percentile, lens_envelope_scale_for
from lensbench.optics_signature.service import describe_decentration_estimate_inputs, encode_lens_envelope, fit_lens_envelope_reference
from lensbench.settings import COHORTS, SIGNALS


def test_trap_32_constant_signal_keeps_nonzero_scale():
    # TRAP-32
    name, _, minimum, maximum = SIGNALS[1]
    estimate_lens_envelope = lens_envelope_scale_for([minimum] * 10, SIGNALS[1])
    assert estimate_lens_envelope.span > 0
    assert estimate_lens_envelope.position(minimum) == 0
    assert estimate_lens_envelope.position(maximum) > 0
    assert estimate_lens_envelope.lower == minimum == estimate_lens_envelope.upper


def test_trap_37_missing_flag_has_its_own_feature(pair_worklist_desk, visible):
    # TRAP-37
    ref = pair_worklist_desk.decentration_estimate_model.lens_envelope_reference
    blank = replace(visible, values=(None, *visible.values[1:]))
    refilled = replace(visible, values=(ref.lens_envelope_scales[0].center, *visible.values[1:]))
    a, b = encode_lens_envelope(ref, blank), encode_lens_envelope(ref, refilled)
    assert a.vector[0] == b.vector[0] == 0
    assert a.vector[3] == 1 and b.vector[3] == 0
    assert SIGNALS[0][0] in a.missing
    assert SIGNALS[0][0] not in b.missing


def test_unknown_group_has_all_zero_one_hot(pair_worklist_desk, visible):
    ref = pair_worklist_desk.decentration_estimate_model.lens_envelope_reference
    row = replace(visible, refractive_class='新工业区')
    lens_envelope_vector = encode_lens_envelope(ref, row)
    assert not lens_envelope_vector.decentration_estimate_known_group
    assert lens_envelope_vector.decentration_estimate_group_support == 0
    assert sum(lens_envelope_vector.vector[-len(COHORTS):]) == 0
    assert len(lens_envelope_vector.vector) == len(ref.names)


def test_fit_requires_training_data_only_and_minimum_size(pair_worklist_desk):
    with pytest.raises(ValueError, match='too_few_training_tickets'):
        fit_lens_envelope_reference([pair_worklist_desk.lens_envelope_population.decentration_estimate_training[0].lens_envelope])
    for field in describe_decentration_estimate_inputs(pair_worklist_desk.decentration_estimate_model.lens_envelope_reference)['training_bounds'].values():
        assert field['nonmissing'] <= len(pair_worklist_desk.lens_envelope_population.decentration_estimate_training)
        assert field['p05'] <= field['center'] <= field['p95']


def test_scale_detects_all_missing_training_column():
    field = SIGNALS[2]
    with pytest.raises(ValueError, match=f'training_signal_empty:{field[0]}'):
        lens_envelope_scale_for([None, None, None], field)


@pytest.mark.parametrize(('cut', 'expected'), [(0, 2), (.25, 5), (.5, 8), (.75, 10), (1, 12)])
def test_percentile_linear_interpolation(cut, expected):
    assert lens_envelope_percentile([8, 12, 2], cut) == expected


def test_counterfactual_preserves_other_feature_coordinates(pair_worklist_desk, visible):
    lens_envelope_reference = pair_worklist_desk.decentration_estimate_model.lens_envelope_reference
    original = encode_lens_envelope(lens_envelope_reference, visible)
    changed = encode_lens_envelope(lens_envelope_reference, visible, (0, lens_envelope_reference.lens_envelope_scales[0].center))
    assert changed.vector[0] == 0.0
    assert changed.vector[1:3] == original.vector[1:3]
    assert changed.vector[-3:] == original.vector[-3:]


def test_outside_reference_is_recorded_before_clipping(pair_worklist_desk, visible):
    lens_envelope_reference = pair_worklist_desk.decentration_estimate_model.lens_envelope_reference
    row = replace(visible, values=(1e9, visible.values[1], visible.values[2]))
    result = encode_lens_envelope(lens_envelope_reference, row)
    assert result.vector[0] == 5
    assert SIGNALS[0][0] in result.decentration_estimate_out_of_reference


def test_population_counts_reconcile_to_training_and_live(pair_worklist_desk):
    fitting_check_report = pair_worklist_desk.fitting_check_signal_summary()
    populations = fitting_check_report['population']
    assert {row['signal'] for row in populations} == {field[0] for field in SIGNALS}
    for row in populations:
        assert sum(row['reference']) == len(pair_worklist_desk.lens_envelope_population.decentration_estimate_training)
        assert sum(row['current']) == len(pair_worklist_desk.active_lens_envelopes)
        assert row['missing_now'] == row['current'][-1]
        assert row['psi'] >= 0
        assert row['missing_then'] == row['reference'][-1]
    groups = fitting_check_report['cohorts']
    assert sum(row['tickets'] for row in groups.values()) == len(pair_worklist_desk.active_lens_envelopes)
    assert any(row['manual'] for row in groups.values())


def test_population_index_uses_one_frozen_bin_definition():
    from lensbench.optics_signature.drift import lens_envelope_cutpoints, lens_envelope_histogram, lens_envelope_population_distance
    decentration_estimate_training = [0, 0, 1, 2, None, 1, 3]
    bins = lens_envelope_cutpoints(decentration_estimate_training)
    clean = lens_envelope_histogram(bins, decentration_estimate_training)
    drifted = lens_envelope_histogram(bins, [None] * len(decentration_estimate_training))
    assert len(clean) == len(drifted)
    assert clean[-1] == 1
    assert drifted[-1] == len(decentration_estimate_training)
    assert lens_envelope_population_distance(clean, clean) == 0
    assert lens_envelope_population_distance(clean, drifted) > .25
    assert lens_envelope_population_distance(clean, [0] * len(clean)) is None
    with pytest.raises(ValueError, match='incompatible'):
        lens_envelope_population_distance(clean, [1])


def test_group_dispersion_uses_shrinkage_and_names_supported_groups(pair_worklist_desk):
    fitting_check_report = pair_worklist_desk.fitting_check_signal_summary()
    spread = fitting_check_report['cohorts']
    dispersion = __import__(f'lensbench.optics_signature.service', fromlist=['dispersion_report']).dispersion_report(pair_worklist_desk.lens_envelope_population)
    assert dispersion['support'] == len(pair_worklist_desk.lens_envelope_population.decentration_estimate_training)
    assert set(dispersion['groups']) == set(pair_worklist_desk.decentration_estimate_model.lens_envelope_reference.support)
    assert all(0 <= value['value'] < 4 for value in dispersion['groups'].values())
    assert all(value['supported'] for value in dispersion['groups'].values())
    assert dispersion['total_groups'] == len({pair.lens_envelope.refractive_class for pair in pair_worklist_desk.lens_envelope_population.decentration_estimate_training})


def test_dispersion_refuses_single_row_or_negative_support(pair_worklist_desk):
    from lensbench.optics_signature.dispersion import target_spread
    with pytest.raises(ValueError, match='invalid_spread_support'):
        target_spread(pair_worklist_desk.lens_envelope_population.decentration_estimate_training, 0)
    with pytest.raises(ValueError, match='insufficient_target_rows'):
        target_spread(pair_worklist_desk.lens_envelope_population.decentration_estimate_training[:1])


def test_group_effect_reports_counts_and_requires_live_rows(pair_worklist_desk):
    from lensbench.decenter_boost.service import spot_effect
    chosen = next(iter(pair_worklist_desk.active_lens_envelopes.values())).refractive_class
    fitting_check_report = spot_effect(pair_worklist_desk.decentration_estimate_model, pair_worklist_desk.active_lens_envelopes.values(), chosen)
    assert fitting_check_report['chosen'] == chosen
    assert sum(item['rows'] for item in fitting_check_report['groups']) == len(pair_worklist_desk.active_lens_envelopes)
    assert all(item['rows'] > 0 for item in fitting_check_report['groups'])
    with pytest.raises(ValueError, match='too_few_spot_rows'):
        spot_effect(pair_worklist_desk.decentration_estimate_model, list(pair_worklist_desk.active_lens_envelopes.values())[:2], chosen)
