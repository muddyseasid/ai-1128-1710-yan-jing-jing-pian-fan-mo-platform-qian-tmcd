from dataclasses import dataclass
from datetime import datetime, timedelta

from ..lens_envelopes.contracts import LensEnvelope, FittingInspection


@dataclass(frozen=True, slots=True)
class PrescriptionEditionWindow:
    fitting_check_holdout_start: datetime
    fitting_check_holdout_end: datetime
    prescription_edition_frozen_at: datetime
    embargo_hours: int

    def __post_init__(self):
        dates = (self.fitting_check_holdout_start, self.fitting_check_holdout_end, self.prescription_edition_frozen_at)
        if any(point.utcoffset() is None for point in dates):
            raise ValueError('window_timezone_required')
        if not self.fitting_check_holdout_start < self.fitting_check_holdout_end <= self.prescription_edition_frozen_at or self.embargo_hours < 0:
            raise ValueError('window_order')

    @property
    def decentration_estimate_fit_end(self):
        return self.fitting_check_holdout_start - timedelta(hours=self.embargo_hours)


@dataclass(frozen=True, slots=True)
class LensEnvelopeEvidence:
    lens_envelope: LensEnvelope
    fitting_inspection: FittingInspection

    @property
    def target(self):
        return self.fitting_inspection.value


@dataclass(frozen=True, slots=True)
class LensEnvelopeWindowedPopulation:
    decentration_estimate_training: tuple[LensEnvelopeEvidence, ...]
    fitting_check_holdout: tuple[LensEnvelopeEvidence, ...]
    active_lens_envelopes: tuple[LensEnvelope, ...]
    excluded: dict[str, int]
    prescription_edition_window: PrescriptionEditionWindow

    def counts(self):
        return {
            'training': len(self.decentration_estimate_training), 'holdout': len(self.fitting_check_holdout),
            'current': len(self.active_lens_envelopes), 'excluded': dict(sorted(self.excluded.items())),
        }
