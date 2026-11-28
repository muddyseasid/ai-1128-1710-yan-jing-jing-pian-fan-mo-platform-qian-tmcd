from collections import defaultdict
from math import fsum

from .service import estimate_lens_envelope_batch


def group_effect(decentration_estimate_fit, lens_envelopes, chosen):
    rows = tuple(lens_envelopes)
    if len(rows) < 4:
        raise ValueError('too_few_spot_rows')
    estimates = estimate_lens_envelope_batch(decentration_estimate_fit, (row for row in rows))
    buckets = defaultdict(list)
    for row, estimate in zip(rows, estimates, strict=True):
        buckets[row.refractive_class].append(estimate.value - estimate.decentration_estimate_baseline)
    result = []
    for refractive_class in sorted(buckets):
        values = buckets[refractive_class]
        result.append({'cohort': refractive_class, 'rows': len(values), 'mean_shift': round(fsum(values) / len(values), 5)})
    ordered = {entry['cohort']: entry for entry in result}
    if chosen not in ordered:
        raise ValueError('unknown_spot_group')
    return {'chosen': chosen, 'groups': result, 'completed': ordered[chosen]['rows'] >= 2}
