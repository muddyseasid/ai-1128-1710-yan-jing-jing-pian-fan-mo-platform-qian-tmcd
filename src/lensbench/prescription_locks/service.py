from collections import Counter
from datetime import timedelta

from .contracts import LensEnvelopeWindowedPopulation, LensEnvelopeEvidence, PrescriptionEditionWindow, ReceiptWithdrawal
from .vintages import index_lens_envelopes, lens_envelope_first_arrival, match_fitting_inspection, fitting_inspection_index, lens_envelope_available_at
from ..settings import HISTORIC_SNAPSHOT_HOURS


def _apply_withdrawals(training, verification, withdrawals):
    """撤回只认原单同修订；回验样本不可撤回，避免泄漏到训练。"""
    requested = tuple(dict.fromkeys(withdrawals))
    if not requested:
        return training, ()
    training_identities = {sample.lens_envelope.lens_envelope_identity: sample for sample in training}
    verification_identities = {sample.lens_envelope.lens_envelope_identity for sample in verification}
    training_keys = {key for key, _ in training_identities}
    verification_keys = {key for key, _ in verification_identities}
    removed, withdrawn = set(), []
    for item in requested:
        identity = item.lens_envelope_identity
        if identity in training_identities:
            if item.lens_envelope_identity not in removed:
                removed.add(identity)
                withdrawn.append(training_identities[identity])
            continue
        if identity in verification_identities:
            raise ValueError('withdrawal_targets_holdout')
        if item.key in training_keys or item.key in verification_keys:
            raise ValueError('withdrawal_revision_mismatch')
        raise ValueError('withdrawal_not_in_training')
    kept = tuple(sample for sample in training if sample.lens_envelope.lens_envelope_identity not in removed)
    return kept, tuple(withdrawn)


def reconstruct_lens_envelope_history(lens_envelopes, fitting_inspections, prescription_edition_window: PrescriptionEditionWindow, withdrawals=()):
    ticket_history = index_lens_envelopes(lens_envelopes)
    calendar = {key: lens_envelope_first_arrival(stream) for key, stream in ticket_history.items()}
    receipt_index = fitting_inspection_index(fitting_inspections)
    pair_worklist_eligible = {'training': [], 'holdout': [], 'current': []}
    exclusions = Counter()
    for key in sorted(calendar):
        origin = calendar[key]
        versions = ticket_history[key]
        if any(packet.bench_period != origin.bench_period for packet in versions):
            exclusions['mixed_phase_revision'] += 1
            continue
        if origin.bench_period == 'current':
            last_available = lens_envelope_available_at(versions, prescription_edition_window.prescription_edition_frozen_at)
            if last_available is not None:
                pair_worklist_eligible['current'].append(last_available)
            else:
                exclusions['future_ticket'] += 1
            continue
        time = origin.inspected_at
        if time < prescription_edition_window.decentration_estimate_fit_end:
            bucket, stop = 'training', prescription_edition_window.decentration_estimate_fit_end
        elif prescription_edition_window.fitting_check_holdout_start <= time < prescription_edition_window.fitting_check_holdout_end:
            bucket, stop = 'holdout', prescription_edition_window.fitting_check_holdout_end
        else:
            exclusions['embargo' if time < prescription_edition_window.fitting_check_holdout_start else 'outside_backcheck'] += 1
            continue
        dispatch_point = origin.inspected_at + timedelta(hours=HISTORIC_SNAPSHOT_HOURS)
        closed_copy = lens_envelope_available_at(versions, min(dispatch_point, stop))
        if closed_copy is None:
            exclusions['snapshot_absent'] += 1
            continue
        response, problem = match_fitting_inspection(closed_copy, receipt_index, stop)
        if problem:
            exclusions[problem] += 1
            continue
        pair_worklist_eligible[bucket].append(LensEnvelopeEvidence(closed_copy, response))
    order = lambda example: (example.lens_envelope.inspected_at, example.lens_envelope.key)
    decentration_estimate_training = tuple(sorted(pair_worklist_eligible['training'], key=order))
    verification = tuple(sorted(pair_worklist_eligible['holdout'], key=order))
    decentration_estimate_training, withdrawn = _apply_withdrawals(decentration_estimate_training, verification, withdrawals)
    if withdrawn:
        exclusions['receipt_withdrawn'] = len(withdrawn)
    return LensEnvelopeWindowedPopulation(decentration_estimate_training, verification, tuple(pair_worklist_eligible['current']), dict(exclusions), prescription_edition_window, withdrawn)


def trace_prescription_edition(lens_envelope_population: LensEnvelopeWindowedPopulation, key: str):
    for role, items in [('training', lens_envelope_population.decentration_estimate_training), ('holdout', lens_envelope_population.fitting_check_holdout)]:
        for pair in items:
            if pair.lens_envelope.key == key:
                return {
                    'role': role, 'revision': pair.lens_envelope.edging_revision,
                    'snapshot_received': pair.lens_envelope.technician_received.isoformat(),
                    'receipt_received': pair.fitting_inspection.technician_received.isoformat(),
                    'known_target': pair.target,
                }
    for item in lens_envelope_population.active_lens_envelopes:
        if item.key == key:
            return {'role': 'current', 'revision': item.edging_revision, 'snapshot_received': item.technician_received.isoformat()}
    return None


def lens_envelope_offered_versions(lens_envelope_population, lens_envelopes, key):
    pair_worklist_selected = trace_prescription_edition(lens_envelope_population, key)
    events = []
    for row in sorted((r for r in lens_envelopes if r.key == key), key=lambda item: (item.technician_received, item.edging_revision)):
        if row.technician_received > lens_envelope_population.prescription_edition_window.prescription_edition_frozen_at:
            continue
        events.append({'revision': row.edging_revision, 'received_at': row.technician_received.isoformat(),
                       'observed_at': row.inspected_at.isoformat(), 'locked': row.prescription_pending,
                       'selected': pair_worklist_selected is not None and pair_worklist_selected['revision'] == row.edging_revision})
    return events


def lens_envelope_dispatch_history(lens_envelope_population, lens_envelopes, bench_section, limit=18):
    if limit < 1 or limit > 50:
        raise ValueError('invalid_history_limit')
    candidates = sorted((row for row in lens_envelopes if row.bench_period == 'history' and row.bench_section == bench_section),
                        key=lambda row: row.inspected_at, reverse=True)
    rows = []
    for row in candidates[:limit]:
        known = next((pair for pair in (*lens_envelope_population.decentration_estimate_training, *lens_envelope_population.fitting_check_holdout) if pair.lens_envelope.key == row.key), None)
        rows.append({'key': row.key, 'observed_at': row.inspected_at.isoformat(),
                     'revision': row.edging_revision, 'status': 'matured' if known else 'waiting_evidence',
                     'cohort': row.refractive_class, 'impact': row.remake_priority})
    return {'area': bench_section, 'rows': rows}


def compare_prescription_editions(first, second):
    if first.key != second.key:
        raise ValueError('different_work_orders')
    if second.edging_revision <= first.edging_revision:
        raise ValueError('revision_not_forward')
    def tracked(ticket):
        return {'area': ticket.bench_section, 'cohort': ticket.refractive_class, 'demand': ticket.clamp_units, 'impact': ticket.remake_priority,
                'locked': ticket.prescription_pending, 'clearance': ticket.pairing_verified, 'phase': ticket.bench_period}
    prior, later = tracked(first), tracked(second)
    differences = [{'field': field, 'before': initial, 'after': later[field]}
                   for field, initial in prior.items() if initial != later[field]]
    if first.values != second.values:
        differences.append({'field': 'readings', 'before': len(first.values), 'after': len(second.values)})
    created, lens_envelope_received = second.inspected_at - first.inspected_at, second.technician_received - first.technician_received
    return {'key': first.key, 'from': first.edging_revision, 'to': second.edging_revision, 'changes': differences,
            'observed_gap_hours': round(created.total_seconds() / 3600, 6),
            'received_gap_hours': round(lens_envelope_received.total_seconds() / 3600, 6),
            'corrects_after_entry': lens_envelope_received > created}
