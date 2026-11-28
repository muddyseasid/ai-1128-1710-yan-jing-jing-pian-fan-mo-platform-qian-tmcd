import csv
from datetime import datetime, timezone
from math import isfinite
from unicodedata import normalize

from .contracts import LensEnvelope, FittingInspection
from ..settings import SIGNALS, COHORTS, CLASSIFIER

FIELDS = tuple(field[0] for field in SIGNALS)
BASE_FIELDS = (
    'key', 'revision', 'area', 'cohort', 'observed_at', 'received_at', 'due_at',
    'demand', 'impact', 'locked', 'clearance', 'phase',
)
READING_FIELDS = (*BASE_FIELDS, *FIELDS)
RECEIPT_FIELDS = ('key', 'revision', 'confirmed_at', 'received_at', 'value')


NATIVE_READING_COLUMNS = ('order_envelope', 'edging_revision', 'bench_section', 'refractive_class', 'inspected_at', 'technician_received', 'rack_deadline', 'clamp_units', 'remake_priority', 'prescription_pending', 'pairing_verified', 'bench_period') + FIELDS
NATIVE_RECEIPT_COLUMNS = ('order_envelope', 'edging_revision', 'fitted_at', 'result_received', 'assembly_decenter_mm')


def instant(text: str) -> datetime:
    value = datetime.fromisoformat(text.strip())
    if value.utcoffset() is None:
        raise ValueError('timezone_required')
    return value.astimezone(timezone.utc)


def unsigned(text: str, low: int, high: int, label: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise ValueError(label) from exc
    if not low <= value <= high:
        raise ValueError(label)
    return value


def flag(token: str) -> bool:
    value = token.strip().lower()
    if value not in {'yes', 'no'}:
        raise ValueError('invalid_flag')
    return value == 'yes'


def number(raw: str) -> float:
    value = float(normalize('NFKC', raw.strip()))
    if not isfinite(value):
        raise ValueError('nonfinite_measurement')
    return value


def _reading_cells(row):
    mapped = {}
    for input_name, native_name in zip(READING_FIELDS, NATIVE_READING_COLUMNS, strict=True):
        mapped[native_name] = row[input_name]
    return mapped


def _result_cells(row):
    return {
        'order_envelope': row['key'],
        'edging_revision': row['revision'],
        'fitted_at': row['confirmed_at'],
        'result_received': row['received_at'],
        'assembly_decenter_mm': row['value'],
    }


def _signal(token, label, low, high):
    text = token.strip()
    if text in ('', 'NA', 'NULL'):
        return None
    measured = number(text)
    if low <= measured <= high:
        return measured
    raise ValueError(f'outside_range:{label}')


def parse_lens_envelope(row: dict[str, str]) -> LensEnvelope:
    cells = row if 'order_envelope' in row else _reading_cells(row)
    key, bench_section = cells['order_envelope'].strip(), cells['bench_section'].strip()
    if not key or not bench_section or len(key) > 48 or any(c in key for c in '\r\n\t'):
        raise ValueError('invalid_ticket_key')
    bench_period = cells['bench_period']
    if bench_period not in {'history', 'current'}:
        raise ValueError('invalid_phase')
    lens_envelope_observed, lens_envelope_received, due = (instant(cells[name]) for name in ('inspected_at', 'technician_received', 'rack_deadline'))
    if lens_envelope_received < lens_envelope_observed or due <= lens_envelope_observed:
        raise ValueError('invalid_date_order')
    decenter = _signal(row['decenter'], 'decenter', 0.0, 5.0)
    edge_mm = _signal(row['edge_mm'], 'edge_mm', 0.5, 6.0)
    sphere_abs = _signal(row['sphere_abs'], 'sphere_abs', 0.0, 11.0)
    refractive_class = cells['refractive_class'].strip()
    if not refractive_class:
        raise ValueError('missing_cohort')
    if bench_period == 'history' and refractive_class not in COHORTS:
        raise ValueError('unknown_training_cohort')
    return LensEnvelope(
        key=key, edging_revision=unsigned(cells['edging_revision'], 1, 999, 'invalid_revision'),
        bench_section=bench_section, refractive_class=refractive_class, inspected_at=lens_envelope_observed, technician_received=lens_envelope_received, rack_deadline=due,
        values=(decenter, edge_mm, sphere_abs), clamp_units=unsigned(cells['clamp_units'], 1, 24, 'invalid_demand'),
        remake_priority=unsigned(cells['remake_priority'], 1, 9, 'invalid_impact'), prescription_pending=flag(cells['prescription_pending']),
        pairing_verified=flag(cells['pairing_verified']), bench_period=bench_period,
    )


def parse_fitting_inspection(row: dict[str, str]) -> FittingInspection:
    cells = row if 'order_envelope' in row else _result_cells(row)
    key = cells['order_envelope'].strip()
    confirmed, lens_envelope_received = (instant(cells[field]) for field in ('fitted_at', 'result_received'))
    value = number(cells['assembly_decenter_mm'])
    if not key or lens_envelope_received < confirmed or value < 0 or (CLASSIFIER and value not in (0, 1)):
        raise ValueError('invalid_receipt')
    return FittingInspection(key, unsigned(cells['edging_revision'], 1, 999, 'invalid_revision'), confirmed, lens_envelope_received, value)


def lens_envelope_csv_stream(lines, lens_envelope_columns):
    reader = csv.DictReader(lines, strict=True)
    if not reader.fieldnames:
        raise ValueError('empty_file')
    reader.fieldnames[0] = reader.fieldnames[0].lstrip('\ufeff')
    fields = reader.fieldnames
    if len(fields) != len(set(fields)):
        raise ValueError('invalid_header')
    native = NATIVE_READING_COLUMNS if lens_envelope_columns == READING_FIELDS else NATIVE_RECEIPT_COLUMNS
    if set(fields) not in (set(native), set(lens_envelope_columns)):
        raise ValueError('invalid_header')
    return reader


def lens_envelope_layout_matches(row):
    return None not in row and all(value is not None for value in row.values())


def inbound_key(row):
    return row.get('order_envelope') or row.get('key') or ''
