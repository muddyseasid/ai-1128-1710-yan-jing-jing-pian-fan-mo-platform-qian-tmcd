from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class LensEnvelope:
    key: str
    edging_revision: int
    bench_section: str
    refractive_class: str
    inspected_at: datetime
    technician_received: datetime
    rack_deadline: datetime
    values: tuple[float | None, ...]
    clamp_units: int
    remake_priority: int
    prescription_pending: bool
    pairing_verified: bool
    bench_period: str

    @property
    def lens_envelope_identity(self) -> tuple[str, int]:
        return self.key, self.edging_revision


@dataclass(frozen=True, slots=True)
class FittingInspection:
    key: str
    edging_revision: int
    fitting_inspection_confirmed_at: datetime
    technician_received: datetime
    value: float


@dataclass(frozen=True, slots=True)
class LensEnvelopeRejection:
    line: int
    key: str
    reason: str


@dataclass(frozen=True, slots=True)
class LensEnvelopeIntake:
    records: tuple[LensEnvelope, ...]
    lens_envelope_rejections: tuple[LensEnvelopeRejection, ...]
    lens_envelope_retries: int = 0
