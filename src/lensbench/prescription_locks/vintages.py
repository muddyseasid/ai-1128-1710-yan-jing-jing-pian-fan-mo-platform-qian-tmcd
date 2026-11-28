from collections import defaultdict


def index_lens_envelopes(lens_envelopes):
    ledger = defaultdict(list)
    for item in lens_envelopes:
        ledger[item.key].append(item)
    for entries in ledger.values():
        entries.sort(key=lambda item: item.edging_revision, reverse=True)
    return ledger


def lens_envelope_available_at(versions, moment):
    for pair_worklist_candidate in versions:
        if pair_worklist_candidate.technician_received <= moment and pair_worklist_candidate.inspected_at <= moment:
            return pair_worklist_candidate
    return None


def lens_envelope_first_arrival(versions):
    return min(versions, key=lambda item: (item.technician_received, item.edging_revision))


def fitting_inspection_index(fitting_inspections):
    ledger = defaultdict(list)
    for result in fitting_inspections:
        ledger[result.key, result.edging_revision].append(result)
    return {key: sorted(values, key=lambda item: (item.technician_received, item.fitting_inspection_confirmed_at, item.value))
            for key, values in ledger.items()}


def match_fitting_inspection(record, results, horizon):
    pair_worklist_candidates = results.get(record.lens_envelope_identity)
    if pair_worklist_candidates is None:
        return None, 'no_receipt'
    arrived = [item for item in pair_worklist_candidates if item.technician_received <= horizon]
    if not arrived:
        return None, 'late_receipt'
    valid = [item for item in arrived if item.fitting_inspection_confirmed_at > record.inspected_at]
    if not valid:
        return None, 'premature_receipt'
    if len({item.value for item in valid}) != 1:
        return None, 'conflicting_receipts'
    return valid[-1], None
