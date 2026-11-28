from collections import defaultdict
from math import ceil
from statistics import fmean

from ..settings import CLASSIFIER, QUANTILE, TARGET_MAX
from .contracts import Metrics


def loss(actual, decentration_estimate):
    difference = actual - decentration_estimate
    if CLASSIFIER:
        return difference ** 2
    if QUANTILE is not None:
        return max(difference * QUANTILE, difference * (QUANTILE - 1))
    return abs(difference)


def decentration_estimate_metric_name():
    return 'Brier' if CLASSIFIER else ('Pinball p85' if QUANTILE else 'MAE')


def decentration_estimate_error_band(decentration_estimate_residuals, coverage=.9):
    if not decentration_estimate_residuals:
        return None
    ordered = sorted(decentration_estimate_residuals)
    rank = min(len(ordered), ceil((len(ordered) + 1) * coverage))
    return ordered[max(0, rank - 1)]


def summarize(scored):
    if not scored:
        return Metrics(0, None, None, None, None)
    return Metrics(
        len(scored), fmean(loss(actual, estimate.value) for actual, estimate in scored),
        fmean(loss(actual, estimate.decentration_estimate_baseline) for actual, estimate in scored),
        fmean(estimate.value - actual for actual, estimate in scored),
        decentration_estimate_error_band([abs(estimate.value - actual) for actual, estimate in scored]),
    )


def decentration_estimate_calibration_bins(pairs):
    count = 5
    slots = defaultdict(list)
    for actual, decentration_estimate in pairs:
        offset = min(count - 1, int(decentration_estimate.value / TARGET_MAX * count))
        slots[offset].append((actual, decentration_estimate.value))
    result = []
    for index in range(count):
        scored = slots[index]
        result.append({'low': index * TARGET_MAX / count, 'high': (index + 1) * TARGET_MAX / count,
                       'size': len(scored), 'observed': fmean(a for a, _ in scored) if scored else None,
                       'predicted': fmean(p for _, p in scored) if scored else None})
    return tuple(result)
