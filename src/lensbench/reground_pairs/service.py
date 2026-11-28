from collections import Counter
from itertools import zip_longest

from .contracts import PairWorklist, PairWorklistCapacity, PairWorklistLine, PairWorklistCandidate
from .domain import pair_worklist_eligibility, prioritize, pair_worklist_protected_units
from ..settings import COHORTS, MAX_AREA_SHARES


def propose_pair_worklist_line(lens_envelope, fitting_check, prescription_edition_frozen_at, decentration_estimate_baseline=None):
    remaining = (lens_envelope.rack_deadline - prescription_edition_frozen_at).total_seconds() / 3600
    pair_worklist_resource_units, local_hold, rule, multiplier = pair_worklist_eligibility(lens_envelope, remaining)
    pair_worklist_protective_hold = ('custody_locked' if lens_envelope.prescription_pending else 'missing_clearance' if not lens_envelope.pairing_verified
                       else 'missed_window' if remaining <= 0 else 'requires_evidence' if fitting_check.requires_review
                       else local_hold)
    effect = fitting_check.action_risk if decentration_estimate_baseline is None else decentration_estimate_baseline
    pair_worklist_priority = prioritize(lens_envelope, remaining, pair_worklist_resource_units, effect, multiplier)
    return PairWorklistCandidate(lens_envelope.key, lens_envelope.bench_section, lens_envelope.refractive_class, pair_worklist_resource_units, lens_envelope.clamp_units, pair_worklist_priority,
                  pair_worklist_protective_hold, rule, round(remaining, 2), lens_envelope.remake_priority)


def prepare_pair_worklist(pair_worklist_candidates, pair_worklist_capacity: PairWorklistCapacity, pinned=(), retired=()):
    available = list(pair_worklist_capacity.pair_worklist_channels)
    reserve = tuple(pair_worklist_protected_units(pair_worklist_capacity))
    if len(reserve) != len(available) or any(amount > balance for balance, amount in zip(available, reserve)):
        raise ValueError('invalid_reservation')
    available = [balance - amount for balance, amount in zip(available, reserve, strict=True)]
    remaining = pair_worklist_capacity.total
    area_used = Counter()
    cohort_used = Counter()
    output = []
    seen = set()
    locked = frozenset(pinned)
    retired_set = frozenset(retired)
    ordered = sorted(pair_worklist_candidates,
                     key=lambda item: (0 if item.key in locked else 1, -item.pair_worklist_priority, item.pair_worklist_hours_left, item.key))
    for item in ordered:
        if item.key in seen:
            raise ValueError('duplicate_dispatch_key')
        seen.add(item.key)
        group_limit = len(ordered) if item.refractive_class not in COHORTS else MAX_AREA_SHARES.get(item.refractive_class, len(ordered))
        if item.key in retired_set:
            row = PairWorklistLine(item, 'retired', 'edge_margin_after_refit')
        elif item.pair_worklist_hold_reason:
            row = PairWorklistLine(item, 'held', item.pair_worklist_hold_reason)
        elif item.clamp_units > remaining:
            row = PairWorklistLine(item, 'queued', 'budget_exhausted')
        elif cohort_used[item.refractive_class] >= group_limit:
            row = PairWorklistLine(item, 'queued', 'cohort_limit')
        elif area_used[item.bench_section] >= pair_worklist_capacity.area_limit:
            row = PairWorklistLine(item, 'queued', 'area_limit')
        else:
            conflict = next((i for i, (cost, balance) in enumerate(zip_longest(item.pair_worklist_resource_units, available, fillvalue=-1)) if cost > balance), None)
            if conflict is not None:
                row = PairWorklistLine(item, 'queued', f'channel_exhausted:{conflict}')
            else:
                remaining -= item.clamp_units
                available = [balance - cost for balance, cost in zip(available, item.pair_worklist_resource_units, strict=True)]
                cohort_used[item.refractive_class] += 1
                area_used[item.bench_section] += 1
                row = PairWorklistLine(item, 'scheduled', 'assigned')
        output.append(row)
    return PairWorklist(tuple(output), remaining, tuple(available), reserve)


def scenario(pair_worklist_candidates, regular: PairWorklistCapacity, amended: PairWorklistCapacity):
    original, proposed = prepare_pair_worklist(pair_worklist_candidates, regular), prepare_pair_worklist(pair_worklist_candidates, amended)
    decentration_estimate_baseline = {row.propose_pair_worklist_line.key: row for row in original.rows}
    moved = []
    for row in proposed.rows:
        before = decentration_estimate_baseline[row.propose_pair_worklist_line.key]
        if (before.status, before.reason) == (row.status, row.reason):
            continue
        moved.append({'key': row.propose_pair_worklist_line.key, 'area': row.propose_pair_worklist_line.bench_section,
                      'was': before.status, 'now': row.status, 'before_reason': before.reason,
                      'new_reason': row.reason, 'demand': row.propose_pair_worklist_line.clamp_units})
    return {
        'initial': regular.total, 'proposed': amended.total, 'changes': moved,
        'before_scheduled': len(original.pair_worklist_selected()), 'after_scheduled': len(proposed.pair_worklist_selected()),
        'in': [row['key'] for row in moved if row['now'] == 'scheduled' and row['was'] != 'scheduled'],
        'out': [row['key'] for row in moved if row['now'] != 'scheduled' and row['was'] == 'scheduled'],
    }


def pair_worklist_unmet(pair_worklist_candidates, pair_worklist):
    accepted = {row.propose_pair_worklist_line.key: row for row in pair_worklist.rows}
    findings = []
    for item in sorted(pair_worklist_candidates, key=lambda ticket: (-ticket.pair_worklist_priority, ticket.key)):
        if accepted[item.key].status == 'scheduled':
            continue
        for nearby in pair_worklist_candidates:
            if nearby.key == item.key or nearby.bench_section != item.bench_section or accepted[nearby.key].status != 'scheduled':
                continue
            if nearby.pair_worklist_priority > item.pair_worklist_priority and item.pair_worklist_resource_units[2] < nearby.pair_worklist_resource_units[2]:
                findings.append({'blocked': item.key, 'used': nearby.key, 'area': nearby.bench_section,
                                 'priority_gap': round(nearby.pair_worklist_priority - item.pair_worklist_priority, 4),
                                 'channel_gap': [used - blocked for used, blocked in zip(nearby.pair_worklist_resource_units, item.pair_worklist_resource_units)]})
                break
    return findings[:20]
