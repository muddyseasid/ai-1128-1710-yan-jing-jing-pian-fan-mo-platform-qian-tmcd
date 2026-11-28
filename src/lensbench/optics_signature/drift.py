from bisect import bisect_right
from math import log

from .scaling import lens_envelope_percentile
from ..settings import SIGNALS


def lens_envelope_cutpoints(values):
    valid = [item for item in values if item is not None]
    if not valid:
        return ()
    return tuple(sorted({lens_envelope_percentile(valid, mark) for mark in (.1, .25, .5, .75, .9)}))


def lens_envelope_histogram(points, data):
    cells = [0] * (2 + len(points))
    for value in data:
        index = len(cells) - 1 if value is None else bisect_right(points, value)
        cells[index] += 1
    return cells


def lens_envelope_population_distance(lens_envelope_reference, active_lens_envelopes):
    if len(lens_envelope_reference) != len(active_lens_envelopes) or not lens_envelope_reference:
        raise ValueError('incompatible_distribution_buckets')
    if min(lens_envelope_reference) < 0 or min(active_lens_envelopes) < 0:
        raise ValueError('negative_bucket_count')
    if not sum(active_lens_envelopes) or not sum(lens_envelope_reference):
        return None
    before = sum(lens_envelope_reference) + .5 * len(lens_envelope_reference)
    after = sum(active_lens_envelopes) + .5 * len(active_lens_envelopes)
    total = 0.0
    for expected, result in zip(lens_envelope_reference, active_lens_envelopes, strict=True):
        old_share, new_share = (expected + .5) / before, (result + .5) / after
        total += (new_share - old_share) * log(new_share / old_share)
    return total


def population(decentration_estimate_training, active_lens_envelopes):
    earlier, now = tuple(decentration_estimate_training), tuple(active_lens_envelopes)
    result = []
    for column, descriptor in enumerate(SIGNALS):
        before = [item.values[column] for item in earlier]
        after = [item.values[column] for item in now]
        points = lens_envelope_cutpoints(before)
        expected = lens_envelope_histogram(points, before)
        lens_envelope_observed = lens_envelope_histogram(points, after)
        psi = lens_envelope_population_distance(expected, lens_envelope_observed)
        stable = len(earlier) >= 24 and len(now) >= 12
        result.append({'signal': descriptor[0], 'label': descriptor[1], 'breakpoints': points,
                       'reference': expected, 'current': lens_envelope_observed, 'psi': round(psi, 5) if psi is not None else None,
                       'state': 'low_support' if not stable else ('review' if psi is not None and psi >= .25 else 'ok'),
                       'missing_then': expected[-1], 'missing_now': lens_envelope_observed[-1]})
    return result
