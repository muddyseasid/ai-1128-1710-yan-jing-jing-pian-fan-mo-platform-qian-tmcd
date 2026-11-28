from collections import Counter

from .contracts import LensEnvelopeFeatureVector, LensEnvelopeFeatureReference
from .scaling import fit_lens_envelope_scales, lens_envelope_clip_scaled
from .indicators import DERIVED_SIGNALS, derived_profile
from ..settings import SIGNALS, COHORTS


def fit_lens_envelope_reference(lens_envelopes) -> LensEnvelopeFeatureReference:
    rows = tuple(lens_envelopes)
    if len(rows) < 12:
        raise ValueError('too_few_training_tickets')
    names = tuple(signal[0] for signal in SIGNALS)
    out = (*names, *(f'missing:{name}' for name in names),
           *(item[0] for item in DERIVED_SIGNALS),
           *(f'cohort:{name}' for name in COHORTS))
    return LensEnvelopeFeatureReference(fit_lens_envelope_scales(rows), dict(Counter(r.refractive_class for r in rows)), out)


def describe_decentration_estimate_inputs(lens_envelope_reference: LensEnvelopeFeatureReference):
    return {
        'cohort_support': lens_envelope_reference.support,
        'feature_order': lens_envelope_reference.names,
        'training_bounds': {
            name: {'center': stats.center, 'scale': stats.span, 'p05': stats.lower,
                   'p95': stats.upper, 'nonmissing': stats.nonmissing}
            for (name, *_), stats in zip(SIGNALS, lens_envelope_reference.lens_envelope_scales, strict=True)
        },
    }


def encode_lens_envelope(lens_envelope_reference: LensEnvelopeFeatureReference, lens_envelope, replacement=None):
    values = list(lens_envelope.values)
    if replacement is not None:
        index, value = replacement
        values[index] = value
    normalized = []
    missing = []
    beyond = []
    lens_envelope_missing_flags = []
    for item, scale, (name, *_) in zip(values, lens_envelope_reference.lens_envelope_scales, SIGNALS, strict=True):
        if item is None:
            missing.append(name)
            normalized.append(0.0)
            lens_envelope_missing_flags.append(1.0)
        else:
            normalized.append(lens_envelope_clip_scaled(scale.position(item)))
            lens_envelope_missing_flags.append(0.0)
            if not scale.covers(item):
                beyond.append(name)
    interactions = [trace['feature'] for trace in derived_profile(lens_envelope_reference.lens_envelope_scales, values)]
    known = lens_envelope.refractive_class in lens_envelope_reference.support
    cohort_encoding = [float(known and lens_envelope.refractive_class == name) for name in COHORTS]
    return LensEnvelopeFeatureVector(tuple([*normalized, *lens_envelope_missing_flags, *interactions, *cohort_encoding]), tuple(missing), tuple(beyond), known,
                    lens_envelope_reference.support.get(lens_envelope.refractive_class, 0))


def drift_report(decentration_estimate_training, active_lens_envelopes):
    from .drift import population
    return population((pair.lens_envelope for pair in decentration_estimate_training), active_lens_envelopes)


def dispersion_report(lens_envelope_population):
    from .dispersion import target_spread
    labels = {pair.lens_envelope.refractive_class for pair in lens_envelope_population.decentration_estimate_training}
    spread = target_spread(lens_envelope_population.decentration_estimate_training)
    return {'support': len(lens_envelope_population.decentration_estimate_training), 'total_groups': len(labels),
            'groups': {name: {'value': value, 'supported': name in labels} for name, value in sorted(spread.items())}}


def explain_indicators(lens_envelope_reference, lens_envelope):
    return derived_profile(lens_envelope_reference.lens_envelope_scales, lens_envelope.values)
