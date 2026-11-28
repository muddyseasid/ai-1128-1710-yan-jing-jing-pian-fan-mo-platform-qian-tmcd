from ..settings import COHORTS



def pair_worklist_protected_units(pair_worklist_capacity):
    """保留位与调度可用位分别记账。"""
    protected = (0, 1, 0)
    return tuple(min(available, amount) for available, amount in zip(pair_worklist_capacity.pair_worklist_channels, protected, strict=True))


def pair_worklist_eligibility(lens_envelope, hours):
    """高折射片须成对占用夹位，边厚余量不足时整副留置。"""
    decenter, rim, diopters = lens_envelope.values
    hard_pair = lens_envelope.refractive_class == COHORTS[2]
    if rim is not None and decenter is not None and rim - decenter / 2 < .65:
        return (1, 2 if hard_pair else 1, 1), 'rim_margin_shortage', '偏心修正后边厚余量不足', 1.0
    pair = 2 if hard_pair else 1
    return (pair, pair, 2 if (diopters or 0) > 7 else 1), None, '左右片全副预留' if hard_pair else '核对镜架与边厚', 1.1 if hard_pair else 1.0


def prioritize(lens_envelope, remaining, pair_worklist_resource_units, estimated_adverse, multiplier):
    """边厚越紧且预计偏心越高越优先，同副夹具占用记入权重。"""
    risk = estimated_adverse / 5
    if not any(pair_worklist_resource_units):
        return .1 * lens_envelope.remake_priority
    eccentricity, thickness, sphere = (value if value is not None else 0 for value in lens_envelope.values)
    lab_margin = max(0, thickness - eccentricity / 2)
    precision_weight = 1 + sphere / 22 + .4 / (.65 + lab_margin)
    return (.1 + risk) * lens_envelope.remake_priority * precision_weight * multiplier / (1 + .35 * pair_worklist_resource_units[0] + max(0, remaining) / 84)
