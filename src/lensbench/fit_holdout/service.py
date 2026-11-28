from collections import defaultdict

from ..decenter_boost.service import estimate_lens_envelope_batch
from ..settings import COHORTS, TARGET_MAX, MIN_GROUP, CLASSIFIER
from .contracts import FittingCheckReport, FittingCheck
from .validation import decentration_estimate_calibration_bins, decentration_estimate_metric_name, summarize


def replay_pair_worklist(decentration_estimate_fit, fitting_check_holdout):
    estimates = estimate_lens_envelope_batch(decentration_estimate_fit, (example.lens_envelope for example in fitting_check_holdout))
    all_pairs = []
    groups = defaultdict(list)
    for example, decentration_estimate in zip(fitting_check_holdout, estimates, strict=True):
        actual_estimate = (example.target, decentration_estimate)
        all_pairs.append(actual_estimate)
        groups[example.lens_envelope.refractive_class].append(actual_estimate)
    combined = summarize(all_pairs)
    acceptable = combined.count >= 16 and combined.decentration_estimate_error <= combined.decentration_estimate_baseline_error * 1.05
    reason = ('backcheck_ok' if acceptable else 'holdout_too_small' if combined.count < 16
              else 'baseline_better')
    if acceptable and CLASSIFIER and len({actual for actual, _ in all_pairs}) < 2:
        acceptable, reason = False, 'holdout_single_class'
    return FittingCheckReport(combined, {group: summarize(groups[group]) for group in COHORTS},
                     decentration_estimate_calibration_bins(all_pairs), acceptable, reason, decentration_estimate_metric_name())


def review_decentration_estimate(lens_envelope, decentration_estimate, fitting_check_report):
    evidence = decentration_estimate.feature_evidence
    group = fitting_check_report.groups.get(lens_envelope.refractive_class)
    reason = None
    requires_review = False
    if not evidence.decentration_estimate_known_group or evidence.decentration_estimate_group_support < MIN_GROUP:
        reason, requires_review = 'unknown_or_sparse_cohort', True
    elif len(evidence.missing) >= 2:
        reason, requires_review = 'insufficient_readings', True
    elif len(evidence.decentration_estimate_out_of_reference) >= 2:
        reason, requires_review = 'outlying_signals', True
    elif not fitting_check_report.usable:
        reason = fitting_check_report.reason
    elif group.count >= MIN_GROUP and group.decentration_estimate_error > group.decentration_estimate_baseline_error * 1.25:
        reason = 'local_baseline_better'
    chosen = decentration_estimate.decentration_estimate_baseline if reason else decentration_estimate.value
    band = group.decentration_estimate_error_width if group and group.count >= MIN_GROUP else fitting_check_report.overall.decentration_estimate_error_width
    width = band if band is not None else TARGET_MAX
    lower, upper = max(0.0, chosen - width), min(TARGET_MAX, chosen + width)
    # Blend expected severity with the holdout-based upper scenario.
    decentration_estimate_exposure = .70 * chosen + .30 * upper if reason is None else upper
    return FittingCheck(chosen, lower, upper, reason, requires_review, decentration_estimate_exposure)


def fitting_check_register(lens_envelopes, decentration_estimates, fitting_check_report):
    result = defaultdict(lambda: {'tickets': 0, 'manual': 0, 'fallback': 0, 'flags': {}})
    for row in lens_envelopes:
        decision = review_decentration_estimate(row, decentration_estimates[row.key], fitting_check_report)
        group = result[row.refractive_class]
        group['tickets'] += 1
        if decision.requires_review:
            group['manual'] += 1
        if decision.fallback is not None:
            group['fallback'] += 1
            group['flags'][decision.fallback] = group['flags'].get(decision.fallback, 0) + 1
    return dict(result)


def optical_register_eligibility(fitting_check_report):
    reasons = []
    if not fitting_check_report.usable:
        reasons.append(fitting_check_report.reason)
    if fitting_check_report.overall.count < 16:
        reasons.append('holdout_under_sixteen')
    if fitting_check_report.overall.decentration_estimate_error > fitting_check_report.overall.decentration_estimate_baseline_error:
        reasons.append('model_worse_than_historical_baseline')
    if any(group.count < MIN_GROUP for group in fitting_check_report.groups.values()):
        reasons.append('cohort_support_incomplete')
    return {'blocked': bool(reasons), 'reasons': reasons, 'metric': fitting_check_report.metric,
            'count': fitting_check_report.overall.count, 'model_loss': fitting_check_report.overall.decentration_estimate_error,
            'baseline_loss': fitting_check_report.overall.decentration_estimate_baseline_error}
