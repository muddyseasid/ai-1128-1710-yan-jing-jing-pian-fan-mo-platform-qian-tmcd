from collections import defaultdict
from math import fsum


def pair_worklist_channel_summary(pair_worklist):
    opening = pair_worklist.pair_worklist_unused_channels
    if len(opening) != 3:
        raise ValueError('unexpected_channel_count')
    accepted = pair_worklist.pair_worklist_selected()
    used = [sum(row.propose_pair_worklist_line.pair_worklist_resource_units[index] for row in accepted) for index in range(3)]
    result = []
    for index, name in enumerate(('primary', 'secondary', 'transport')):
        left = opening[index]
        result.append({'channel': name, 'used': used[index], 'reserved': pair_worklist.pair_worklist_protected_units[index],
                       'remaining': left, 'opening': used[index] + left + pair_worklist.pair_worklist_protected_units[index]})
    return result


def order_key(pair_worklist_priority, hours, key):
    if hours < 0:
        raise ValueError('negative_dispatch_window')
    return (-pair_worklist_priority, hours, key)


def decentration_estimate_exposure_by_group(rows, fitting_inspection_outcomes):
    groups = defaultdict(list)
    for row in rows:
        if row.propose_pair_worklist_line.key not in fitting_inspection_outcomes:
            raise ValueError('outcome_not_matched')
        groups[row.propose_pair_worklist_line.refractive_class].append((row.status, fitting_inspection_outcomes[row.propose_pair_worklist_line.key], row.propose_pair_worklist_line.remake_priority))
    result = {}
    for name, values in groups.items():
        total = len(values)
        accepted = sum(status == 'scheduled' for status, _, _ in values)
        weighted = fsum(risk * remake_priority for status, risk, remake_priority in values if status == 'scheduled')
        result[name] = {'orders': total, 'accepted': accepted,
                        'share': round(accepted / total, 5),
                        'weighted_risk': round(weighted, 3)}
    return result


def decision_lag(first_available, released_at):
    if released_at < first_available:
        raise ValueError('release_before_availability')
    return round((released_at - first_available).total_seconds() / 3600, 4)
