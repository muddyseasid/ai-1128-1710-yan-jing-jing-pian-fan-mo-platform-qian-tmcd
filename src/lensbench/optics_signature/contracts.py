"""Stable data objects shared by ingestion, prediction and rehearsal."""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Scale:
    center: float
    span: float
    lower: float
    upper: float
    nonmissing: int

    def position(self, raw: float) -> float:
        return (raw - self.center) / self.span

    def covers(self, raw: float) -> bool:
        return self.lower <= raw <= self.upper


@dataclass(frozen=True, slots=True)
class LensEnvelopeFeatureVector:
    vector: tuple[float, ...]
    missing: tuple[str, ...]
    decentration_estimate_out_of_reference: tuple[str, ...]
    decentration_estimate_known_group: bool
    decentration_estimate_group_support: int

    def evidence(self):
        return {'missing': list(self.missing), 'extrapolated': list(self.decentration_estimate_out_of_reference),
                'cohort_known': self.decentration_estimate_known_group, 'group_support': self.decentration_estimate_group_support}


@dataclass(frozen=True, slots=True)
class LensEnvelopeFeatureReference:
    lens_envelope_scales: tuple[Scale, ...]
    support: dict[str, int]
    names: tuple[str, ...]
