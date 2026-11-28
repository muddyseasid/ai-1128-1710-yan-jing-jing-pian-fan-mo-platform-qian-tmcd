from math import floor
from statistics import median

from .contracts import Scale
from ..settings import SIGNALS


def lens_envelope_percentile(items, rank):
    if not items:
        raise ValueError('quantile_of_empty_signal')
    if not 0 <= rank <= 1:
        raise ValueError('invalid_quantile')
    ordered = sorted(items)
    offset = (len(ordered) - 1) * rank
    left = floor(offset)
    right = min(left + 1, len(ordered) - 1)
    return ordered[left] + (ordered[right] - ordered[left]) * (offset - left)


def lens_envelope_scale_for(values, field):
    name, _, low, high = field
    finite = [v for v in values if v is not None]
    if not finite:
        raise ValueError(f'training_signal_empty:{name}')
    mid = median(finite)
    left_tail = abs(mid - lens_envelope_percentile(finite, .15))
    right_tail = abs(lens_envelope_percentile(finite, .85) - mid)
    spread = (left_tail + right_tail) / 1.6
    spread = max(spread, (high - low) / 120)
    return Scale(mid, spread, lens_envelope_percentile(finite, 0.05), lens_envelope_percentile(finite, 0.95), len(finite))


def fit_lens_envelope_scales(lens_envelopes):
    result = []
    for i, field in enumerate(SIGNALS):
        result.append(lens_envelope_scale_for((row.values[i] for row in lens_envelopes), field))
    return tuple(result)


def lens_envelope_clip_scaled(normalized, high=5.0):
    return max(-high, min(high, normalized))
