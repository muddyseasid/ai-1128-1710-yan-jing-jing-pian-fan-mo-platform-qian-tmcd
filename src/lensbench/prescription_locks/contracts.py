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
class ReceiptWithdrawal:
    """撤回某张原单同修订的训练回执。"""

    key: str
    edging_revision: int

    def __post_init__(self):
        if not self.key or len(self.key) > 48 or any(c in self.key for c in '\r\n\t'):
            raise ValueError('invalid_withdrawal_key')
        if not 1 <= self.edging_revision <= 999:
            raise ValueError('invalid_withdrawal_revision')

    @property
    def lens_envelope_identity(self):
        return self.key, self.edging_revision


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
    withdrawn_receipts: tuple[LensEnvelopeEvidence, ...] = ()

    def counts(self):
        return {
            'training': len(self.decentration_estimate_training), 'holdout': len(self.fitting_check_holdout),
            'current': len(self.active_lens_envelopes), 'excluded': dict(sorted(self.excluded.items())),
            'withdrawn': len(self.withdrawn_receipts),
        }
