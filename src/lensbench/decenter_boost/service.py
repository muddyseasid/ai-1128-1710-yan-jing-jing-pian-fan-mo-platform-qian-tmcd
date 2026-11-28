from collections import defaultdict
from math import isfinite
from statistics import fmean, median

import numpy as np

from ..optics_signature.service import encode_lens_envelope, fit_lens_envelope_reference
from ..settings import CLASSIFIER, SIGNALS, TARGET_MAX
from .contracts import DecentrationEstimateFit, DecentrationEstimate
from .estimator import fit_decentration_estimate_estimator


def historical_reference(fitting_inspection_outcomes):
    return median(fitting_inspection_outcomes)


def fit(lens_envelope_history):
    pairs = tuple(lens_envelope_history)
    if len(pairs) < 24:
        raise ValueError('insufficient_fit_history')
    lens_envelope_reference = fit_lens_envelope_reference(pair.lens_envelope for pair in pairs)
    fitting_inspection_outcomes = [pair.target for pair in pairs]
    if CLASSIFIER and len(set(fitting_inspection_outcomes)) < 2:
        raise ValueError('single_class_history')
    if not all(isfinite(value) and 0 <= value <= TARGET_MAX for value in fitting_inspection_outcomes):
        raise ValueError('outcome_outside_target')
    pooled = historical_reference(fitting_inspection_outcomes)
    grouped = defaultdict(list)
    for pair in pairs:
        grouped[pair.lens_envelope.refractive_class].append(pair.target)
    baselines = {group: (historical_reference(values) * len(values) + 6 * pooled) / (len(values) + 6)
                 for group, values in grouped.items()}
    matrix = np.asarray([encode_lens_envelope(lens_envelope_reference, pair.lens_envelope).vector for pair in pairs], dtype=float)
    decentration_estimate_model = fit_decentration_estimate_estimator(matrix, np.asarray(fitting_inspection_outcomes))
    return DecentrationEstimateFit(decentration_estimate_model, lens_envelope_reference, pooled, baselines, len(pairs))


def bulk(decentration_estimate_fit, entries):
    array = np.asarray(entries, dtype=float)
    decentration_estimate = decentration_estimate_fit.decentration_estimate_estimator.predict_proba(array)[:, 1] if CLASSIFIER else decentration_estimate_fit.decentration_estimate_estimator.predict(array)
    return np.clip(decentration_estimate, 0, TARGET_MAX).tolist()


def estimate_lens_envelope(decentration_estimate_fit, lens_envelope, attribution=False):
    actual = encode_lens_envelope(decentration_estimate_fit.lens_envelope_reference, lens_envelope)
    variants = [actual.vector]
    if attribution:
        for index, scale in enumerate(decentration_estimate_fit.lens_envelope_reference.lens_envelope_scales):
            variants.append(encode_lens_envelope(decentration_estimate_fit.lens_envelope_reference, lens_envelope, (index, scale.center)).vector)
    predicted, *counterfactual = bulk(decentration_estimate_fit, variants)
    if not isfinite(predicted):
        raise ValueError('nonfinite_prediction')
    differences = [(signal[1], predicted - result) for signal, result in zip(SIGNALS, counterfactual)]
    ordered = tuple(sorted(differences, key=lambda item: (-abs(item[1]), item[0])))
    return DecentrationEstimate(lens_envelope.key, predicted, decentration_estimate_fit.baseline_for(lens_envelope.refractive_class), actual, ordered)


def estimate_lens_envelope_batch(decentration_estimate_fit, lens_envelopes):
    rows = tuple(lens_envelopes)
    if not rows:
        return ()
    encodings = [encode_lens_envelope(decentration_estimate_fit.lens_envelope_reference, lens_envelope) for lens_envelope in rows]
    values = bulk(decentration_estimate_fit, [item.vector for item in encodings])
    return tuple(DecentrationEstimate(row.key, value, decentration_estimate_fit.baseline_for(row.refractive_class), lens_envelope_vector, ())
                 for row, value, lens_envelope_vector in zip(rows, values, encodings, strict=True))


def decentration_estimate_sensitivity(decentration_estimate_fit, lens_envelope, fractions=(.1, .25)):
    from .sensitivity import signed_perturbations, summarize_perturbation
    base = estimate_lens_envelope(decentration_estimate_fit, lens_envelope).value
    result = []
    for field, lens_envelope_observed, raw_probes, probes in signed_perturbations(lens_envelope, decentration_estimate_fit.lens_envelope_reference, fractions):
        variations = estimate_lens_envelope_batch(decentration_estimate_fit, probes)
        result.append({'signal': field, **summarize_perturbation(base, variations, raw_probes, fractions, lens_envelope_observed)})
    return {'key': lens_envelope.key, 'base': base, 'signals': result}


def spot_effect(decentration_estimate_fit, lens_envelopes, chosen):
    from .spotcheck import group_effect
    return group_effect(decentration_estimate_fit, lens_envelopes, chosen)


def worst_cases(decentration_estimate_fit, fitting_check_holdout, limit=6):
    if not 1 <= limit <= 20:
        raise ValueError('invalid_failure_limit')
    rows = []
    for pair in fitting_check_holdout:
        result = estimate_lens_envelope(decentration_estimate_fit, pair.lens_envelope)
        error = abs(result.value - pair.target)
        decentration_estimate_baseline = abs(result.decentration_estimate_baseline - pair.target)
        if error > decentration_estimate_baseline:
            rows.append({'key': pair.lens_envelope.key, 'cohort': pair.lens_envelope.refractive_class,
                         'estimate': round(result.value, 3), 'baseline': round(result.decentration_estimate_baseline, 3),
                         'residual': round(result.value - pair.target, 3), 'miss': round(error, 3)})
    return sorted(rows, key=lambda row: (-row['miss'], row['key']))[:limit]
