from ..settings import COHORTS


def pairing_share(row, scheduled):
    base = 0.60 if row.refractive_class == COHORTS[2] else 0.25
    return round(base + (0.08 if scheduled else 0) + min(0.05, row.remake_priority / 180), 5)


def optical_margin(rim, eccentricity):
    if rim is None or eccentricity is None:
        return None
    return round(rim - eccentricity / 2, 4)
