from collections import Counter, defaultdict
from math import fsum

from ..settings import HIGH_FIRST, TARGET_MAX, EXPOSURE_LIMIT
from .contracts import Readout


def decentration_estimate_observed_risk(value):
    return value if HIGH_FIRST else TARGET_MAX - value


def balance_pair_worklist(pair_worklist, pair_worklist_capacity):
    statuses = [row.status for row in pair_worklist.rows]
    admitted = tuple(row.propose_pair_worklist_line for row in pair_worklist.pair_worklist_selected())
    if any(state not in ('held', 'scheduled', 'queued', 'retired') for state in statuses):
        raise ValueError('invalid_decision_status')
    spent = pair_worklist_capacity.total - pair_worklist.remaining
    if spent != sum(job.clamp_units for job in admitted) or not 0 <= spent <= pair_worklist_capacity.total:
        raise ValueError('dispatch_capacity_mismatch')
    zone = Counter(job.bench_section for job in admitted)
    pair_worklist_consumed = []
    for index, opening in enumerate(pair_worklist_capacity.pair_worklist_channels):
        ending = pair_worklist.pair_worklist_unused_channels[index]
        expected = opening - ending - pair_worklist.pair_worklist_protected_units[index]
        debit = sum(job.pair_worklist_resource_units[index] for job in admitted)
        if ending < 0 or debit != expected:
            raise ValueError(f'channel_balance_mismatch:{index}')
        pair_worklist_consumed.append(debit)
    if zone and zone.most_common(1)[0][1] > pair_worklist_capacity.area_limit:
        raise ValueError('area_cap_mismatch')
    counts = dict(scheduled=statuses.count('scheduled'), held=statuses.count('held'), queued=statuses.count('queued'))
    if 'retired' in statuses:
        counts['retired'] = statuses.count('retired')
    return {'counts': counts,
            'capacity': pair_worklist_capacity.total, 'spent': spent, 'unused': pair_worklist.remaining,
            'channels_used': tuple(pair_worklist_consumed), 'channels_remaining': pair_worklist.pair_worklist_unused_channels,
            'reserved': pair_worklist.pair_worklist_protected_units, 'opening': pair_worklist_capacity.pair_worklist_channels}


def settle_pair_worklist(schedule, fitting_inspection_outcomes):
    by_cohort = defaultdict(list)
    for issued in schedule.rows:
        request = issued.propose_pair_worklist_line
        try:
            adverse_outcome = decentration_estimate_observed_risk(fitting_inspection_outcomes[request.key])
        except KeyError as missing:
            raise ValueError('outcome_not_matched') from missing
        by_cohort[request.refractive_class].append((issued.status, adverse_outcome, request.remake_priority))
    stats = {}
    uncovered = Counter()
    captured = []
    for category, items in by_cohort.items():
        high = [(state, value * weight) for state, value, weight in items if value >= EXPOSURE_LIMIT]
        served = [weighted for state, weighted in high if state == 'scheduled']
        uncovered.update(state for state, _ in high if state != 'scheduled')
        captured.extend(served)
        stats[category] = {'observed': len(items), 'high_risk': len(high), 'caught': len(served)}
    exposure_count = sum(rollup['high_risk'] for rollup in stats.values())
    return Readout(len(schedule.pair_worklist_selected()), exposure_count, uncovered.total(), uncovered['held'],
                   round(fsum(captured), 4), stats)


def pair_worklist_totals(pair_worklist):
    districts = {}
    for row in pair_worklist.rows:
        ticket = row.propose_pair_worklist_line
        item = districts.setdefault(ticket.bench_section, {'scheduled': 0, 'held': 0, 'queued': 0, 'retired': 0, 'unserved_priority': 0.0,
                                                 'spent': 0, 'channel_use': [0] * len(ticket.pair_worklist_resource_units)})
        item[row.status] += 1
        if row.status == 'scheduled':
            item['spent'] += ticket.clamp_units
            for index, cost in enumerate(ticket.pair_worklist_resource_units):
                item['channel_use'][index] += cost
        elif row.status == 'queued':
            item['unserved_priority'] += ticket.pair_worklist_priority
    for item in districts.values():
        item['unserved_priority'] = round(item['unserved_priority'], 4)
    return dict(sorted(districts.items()))
