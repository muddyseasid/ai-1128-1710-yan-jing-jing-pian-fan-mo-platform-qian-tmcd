from ..settings import SIGNALS


def physical_projection(lens_envelope, decentration_estimate, pair_worklist_channels, centers=(2.5, 3.25, 5.5)):
    lens_envelopes = tuple(value if value is not None else fallback for value, fallback in zip(lens_envelope.values, centers, strict=True))
    decenter, edge, diopters = lens_envelopes
    expected_inset = max(decenter / 2, decentration_estimate / 2)
    retained_rim = max(0, edge - expected_inset)
    finish_risk = (diopters / 11) * max(0, .9 - retained_rim)
    return {'rim_after_grind_mm': retained_rim, 'used_edge_allowance_mm': expected_inset,
            'optical_finish_risk': finish_risk, 'left_right_rack_units': pair_worklist_channels[1]}


def pair_worklist_dispatch_evidence(lens_envelope, decentration_estimate, assigned, centers, enabled=True):
    """Return the native proof attached to a decision and its immutable release."""
    substituted = tuple(spec[1] for value, spec in zip(lens_envelope.values, SIGNALS, strict=True) if value is None)
    if not enabled:
        physical = {}
    else:
        physical = physical_projection(lens_envelope, decentration_estimate, assigned, centers)
    return {'name': '返磨镜片有效余量', 'unit': '毫米', 'missing_inputs': substituted,
             'quantities': {metric: round(quantity, 4) for metric, quantity in physical.items()}}
