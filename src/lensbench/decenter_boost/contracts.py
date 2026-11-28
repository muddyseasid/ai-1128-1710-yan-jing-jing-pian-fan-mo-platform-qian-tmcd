from dataclasses import dataclass

from ..optics_signature.contracts import LensEnvelopeFeatureVector, LensEnvelopeFeatureReference


@dataclass(frozen=True, slots=True)
class DecentrationEstimate:
    key: str
    value: float
    decentration_estimate_baseline: float
    feature_evidence: LensEnvelopeFeatureVector
    effects: tuple[tuple[str, float], ...]

    def display(self):
        return {
            'estimate': round(self.value, 4), 'baseline': round(self.decentration_estimate_baseline, 4),
            'effects': [{'signal': name, 'delta': round(value, 4)} for name, value in self.effects],
            **self.feature_evidence.evidence(),
        }


@dataclass(frozen=True, slots=True)
class DecentrationEstimateFit:
    decentration_estimate_estimator: object
    lens_envelope_reference: LensEnvelopeFeatureReference
    pooled: float
    decentration_estimate_group_reference: dict[str, float]
    decentration_estimate_training_size: int

    def baseline_for(self, refractive_class):
        return self.decentration_estimate_group_reference.get(refractive_class, self.pooled)


def names(lens_envelopes):
    return tuple(signal[0] for signal in SIGNALS)
