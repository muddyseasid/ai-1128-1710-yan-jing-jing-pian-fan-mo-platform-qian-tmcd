from math import isfinite

from .scaling import lens_envelope_clip_scaled

DERIVED_SIGNALS = (('remaining_grind_margin', '抵扣偏心后可用边厚', (0, 1)), ('optical_shift', '镜度加权初检偏心', (0, 2)))


def _indicators(values):
    decenter, edge_mm, sphere_abs = values
    remaining_grind_margin = edge_mm - decenter / 2
    optical_shift = decenter * sphere_abs / 11
    return remaining_grind_margin, optical_shift


def derived_profile(lens_envelope_scales, values):
    centers = tuple(scale.center for scale in lens_envelope_scales)
    filled = tuple(center if raw is None else raw for raw, center in zip(values, centers, strict=True))
    raw_indicators = _indicators(filled)
    reference_indicators = _indicators(centers)
    width = 8
    return tuple({'signal': name, 'label': label, 'value': round(value, 5),
                   'uses_imputation': any(values[index] is None for index in indices),
                   'feature': lens_envelope_clip_scaled((value - center) / max(minimum_width, abs(center)))}
                 for (name, label, indices), value, center, minimum_width in zip(
                     DERIVED_SIGNALS, raw_indicators, reference_indicators, (width / 6, .5), strict=True)
                 if isfinite(value))
