from collections import defaultdict
import csv
from io import StringIO
from itertools import groupby
from operator import attrgetter
from pathlib import Path

from .contracts import LensEnvelopeIntake, LensEnvelopeRejection
from .csvio import READING_FIELDS, RECEIPT_FIELDS, lens_envelope_csv_stream, inbound_key, parse_fitting_inspection, parse_lens_envelope, lens_envelope_layout_matches


def _decode(text, lens_envelope_columns, decode, receipt_book=False):
    table = lens_envelope_csv_stream(StringIO(text), lens_envelope_columns)
    good, invalid = [], []
    try:
        for cells in table:
            record_id = inbound_key(cells)
            if not lens_envelope_layout_matches(cells):
                invalid.append(LensEnvelopeRejection(table.line_num, record_id, 'invalid_columns'))
                continue
            try:
                good.append((table.line_num, decode(cells)))
            except ValueError as failure:
                invalid.append(LensEnvelopeRejection(table.line_num, record_id, str(failure)))
    except csv.Error as failure:
        kind = 'malformed_receipts' if receipt_book else 'malformed_csv'
        raise ValueError(f'{kind} at line {table.line_num}') from failure
    return good, invalid


def _resolve_release(revisions):
    approved, inconsistent = [], []
    retry_count = 0
    for _, lines in groupby(revisions, key=lambda pair: pair[1].edging_revision):
        first_line, claimed = next(lines)
        dissent_found = False
        for line, contender in lines:
            if dissent_found or contender != claimed:
                if not dissent_found:
                    inconsistent.append(LensEnvelopeRejection(first_line, claimed.key, 'conflicting_revision'))
                dissent_found = True
                inconsistent.append(LensEnvelopeRejection(line, contender.key, 'conflicting_revision'))
            else:
                retry_count += 1
        if not dissent_found:
            approved.append(claimed)
    return approved if not inconsistent else [], inconsistent, retry_count


def import_lens_envelopes(text):
    entries, invalid = _decode(text, READING_FIELDS, parse_lens_envelope)
    ledgers = defaultdict(list)
    for ticket_line, lens_envelope in entries:
        ledgers[lens_envelope.key].append((ticket_line, lens_envelope))
    verified = []
    repeated = 0
    for key in sorted(ledgers):
        ordered = sorted(ledgers[key], key=lambda pair: pair[1].edging_revision)
        accepted, lens_envelope_rejections, lens_envelope_retries = _resolve_release(ordered)
        verified.extend(accepted)
        invalid.extend(lens_envelope_rejections)
        repeated += lens_envelope_retries
    return LensEnvelopeIntake(tuple(verified), tuple(sorted(invalid, key=attrgetter('line'))), repeated)


def import_fitting_inspections(text):
    valid, lens_envelope_rejections = _decode(text, RECEIPT_FIELDS, parse_fitting_inspection, receipt_book=True)
    return tuple(result for _, result in valid), tuple(lens_envelope_rejections)


def load_lens_envelope_packet(directory: Path):
    release_book = directory.joinpath('lens_envelopes.csv').read_text(encoding='utf-8')
    result_book = directory.joinpath('prescription_locks_receipts.csv').read_text(encoding='utf-8')
    confirmed, failures = import_fitting_inspections(result_book)
    return import_lens_envelopes(release_book), confirmed, failures
