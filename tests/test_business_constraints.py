from dataclasses import replace
from datetime import timedelta

import pytest

from lensbench.reground_pairs.domain import pair_worklist_eligibility
from lensbench.reground_pairs.service import propose_pair_worklist_line
from lensbench.settings import COHORTS


@pytest.mark.parametrize('case', ((2, (3, 1.8, 7.5), 8, 'rim_margin_shortage', (1, 2, 1)), (2, (3, 2.2, 7.5), 8, None, (2, 2, 2))))
def test_specific_domain_transition(case, pair_worklist_desk, pair_worklist_eligible):
    group, values, remaining, expected_hold, expected_channels = case
    due = pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at + timedelta(hours=remaining)
    row = replace(pair_worklist_eligible, refractive_class=COHORTS[group], values=values, clamp_units=3,
                  prescription_pending=False, pairing_verified=True, rack_deadline=due)
    pair_worklist_channels, hold, rule, multiplier = pair_worklist_eligibility(row, remaining)
    assert pair_worklist_channels == expected_channels
    assert hold == expected_hold
    assert rule.strip()
    assert multiplier > 0
    dispatched = propose_pair_worklist_line(row, pair_worklist_desk.forecasts[pair_worklist_eligible.key], pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at)
    assert dispatched.pair_worklist_resource_units == expected_channels
    assert dispatched.pair_worklist_hold_reason == expected_hold
    assert dispatched.rule == rule
    assert dispatched.pair_worklist_hours_left == remaining


def test_domain_hold_cannot_consume_capacity(pair_worklist_desk, pair_worklist_eligible):
    from lensbench.reground_pairs.service import prepare_pair_worklist
    config = pair_worklist_desk.pair_worklist_capacity(80)
    group, values, hours, hold, _ = (2, (3, 1.8, 7.5), 8, 'rim_margin_shortage', (1, 2, 1))
    lens_envelope = replace(pair_worklist_eligible, refractive_class=COHORTS[group], values=values, clamp_units=3,
                      prescription_pending=False, pairing_verified=True,
                      rack_deadline=pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at + timedelta(hours=hours))
    fitting_check = pair_worklist_desk.forecasts[pair_worklist_eligible.key]
    job = propose_pair_worklist_line(lens_envelope, fitting_check, pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at)
    decision = prepare_pair_worklist([job], config)
    assert decision.rows[0].reason == hold
    assert decision.rows[0].status == 'held'
    assert decision.remaining == config.total
    assert tuple(a+b for a,b in zip(decision.pair_worklist_unused_channels,decision.pair_worklist_protected_units)) == config.pair_worklist_channels
