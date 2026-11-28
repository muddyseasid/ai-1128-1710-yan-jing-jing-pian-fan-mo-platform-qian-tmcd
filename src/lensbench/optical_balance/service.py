from itertools import groupby
from collections import defaultdict
from datetime import timedelta

from ..reground_pairs.contracts import PairWorklistCapacity
from ..reground_pairs.service import prepare_pair_worklist, propose_pair_worklist_line
from ..fit_holdout.service import review_decentration_estimate as make_decision
from ..decenter_boost.service import estimate_lens_envelope_batch
from .accounting import decentration_estimate_observed_risk, balance_pair_worklist, settle_pair_worklist
from .contracts import Comparison, Readout


def pair_worklist_replay_shift(lens_envelope_observed):
    """同工位视光复核批。"""
    prescription_edition_stamp = lens_envelope_observed.inspected_at
    return (prescription_edition_stamp.date(), lens_envelope_observed.refractive_class.endswith('高折射'))


def pair_worklist_replay_batches(decentration_estimate_fit, fitting_check_report, lens_envelope_history, pair_worklist_capacity):
    optical_register_history = sorted(lens_envelope_history, key=lambda item: (pair_worklist_replay_shift(item.lens_envelope), item.lens_envelope.key))
    for _, segment in groupby(optical_register_history, key=lambda item: pair_worklist_replay_shift(item.lens_envelope)):
        rows = list(segment)
        tickets = [sample.lens_envelope for sample in rows]
        forecasts = estimate_lens_envelope_batch(decentration_estimate_fit, tickets)
        optical_register_signed_at = max(ticket.technician_received for ticket in tickets) + timedelta(minutes=2)
        first_pass, traditional = [], []
        fitting_inspection_outcomes = {}
        for index, slot in enumerate(tickets):
            decentration_estimate = forecasts[index]
            approved = make_decision(slot, decentration_estimate, fitting_check_report)
            first_pass.append(propose_pair_worklist_line(slot, approved, optical_register_signed_at))
            traditional.append(propose_pair_worklist_line(slot, approved, optical_register_signed_at, decentration_estimate_observed_risk(decentration_estimate.decentration_estimate_baseline)))
            fitting_inspection_outcomes[slot.key] = rows[index].target
        trial, incumbent = [prepare_pair_worklist(plan_set, pair_worklist_capacity) for plan_set in (first_pass, traditional)]
        balance_pair_worklist(trial, pair_worklist_capacity)
        balance_pair_worklist(incumbent, pair_worklist_capacity)
        yield trial, incumbent, fitting_inspection_outcomes


def _aggregate(readouts):
    lens_envelope_population = defaultdict(lambda: defaultdict(int))
    for sheet in readouts:
        for group, counters in sheet.per_group.items():
            for name, delta in counters.items():
                lens_envelope_population[group][name] += delta
    return Readout(sum(sheet.pair_worklist_selected for sheet in readouts), sum(sheet.exposed for sheet in readouts),
                   sum(sheet.missed for sheet in readouts), sum(sheet.held_exposure for sheet in readouts),
                   round(sum(sheet.value for sheet in readouts), 4), {key: dict(value) for key, value in lens_envelope_population.items()})


def compare(decentration_estimate_fit, fitting_check_report, lens_envelope_history, pair_worklist_capacity):
    decentration_estimate_model, decentration_estimate_baseline, gained, lost = [], [], set(), set()
    for decentration_estimate, prior, outcome in pair_worklist_replay_batches(decentration_estimate_fit, fitting_check_report, lens_envelope_history, pair_worklist_capacity):
        decentration_estimate_model.append(settle_pair_worklist(decentration_estimate, outcome))
        decentration_estimate_baseline.append(settle_pair_worklist(prior, outcome))
        a = {row.propose_pair_worklist_line.key for row in decentration_estimate.pair_worklist_selected()}
        b = {row.propose_pair_worklist_line.key for row in prior.pair_worklist_selected()}
        gained.update(a - b)
        lost.update(b - a)
    return Comparison(_aggregate(decentration_estimate_model), _aggregate(decentration_estimate_baseline), tuple(sorted(lost)), tuple(sorted(gained)))


def districts(pair_worklist):
    from .accounting import pair_worklist_totals
    return pair_worklist_totals(pair_worklist)


def pair_worklist_budget_curve(decentration_estimate_fit, fitting_check_report, lens_envelope_history, maximum=30, step=5):
    if not 0 < maximum <= 150 or step < 1:
        raise ValueError('invalid_curve_range')
    curve = []
    for amount in range(0, maximum + 1, step):
        result = compare(decentration_estimate_fit, fitting_check_report, lens_envelope_history, PairWorklistCapacity(amount, tuple([amount * 3] * 3), 6)).json()
        curve.append({'budget': amount, 'selected': result['model']['selected'], 'exposed': result['model']['exposed'],
                      'missed': result['model']['missed'], 'value': result['model']['value'],
                      'delta': result['delta']})
    return curve


def operations_readout(pair_worklist, fitting_inspection_outcomes):
    from .audit import pair_worklist_channel_summary, decentration_estimate_exposure_by_group, order_key
    accepted = pair_worklist.pair_worklist_selected()
    ordered = sorted(
        (order_key(row.propose_pair_worklist_line.pair_worklist_priority, row.propose_pair_worklist_line.pair_worklist_hours_left, row.propose_pair_worklist_line.key) for row in accepted)
    )
    return {'channels': pair_worklist_channel_summary(pair_worklist), 'groups': decentration_estimate_exposure_by_group(pair_worklist.rows, fitting_inspection_outcomes),
            'first_scheduled': ordered[0][2] if ordered else None,
            'last_scheduled': ordered[-1][2] if ordered else None}


def pair_worklist_physical_readout(lens_envelope, estimate, assignment, lens_envelope_reference):
    from .physical_cost import pair_worklist_dispatch_evidence
    centers = tuple(scale.center for scale in lens_envelope_reference.lens_envelope_scales)
    return pair_worklist_dispatch_evidence(lens_envelope, estimate, assignment.propose_pair_worklist_line.pair_worklist_resource_units, centers, assignment.status not in ('held', 'retired'))
