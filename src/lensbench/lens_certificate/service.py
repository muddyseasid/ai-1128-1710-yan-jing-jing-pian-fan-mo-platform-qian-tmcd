import json
from datetime import datetime, timezone

from .contracts import PublishError, OpticalRegisterEntry, StalePlan
from .export import canonical, digest
from .storage import OpticalRegister, version

HEAD = 'version, document, issued_at, operator, budget, item_count, kind, baseline_version'


def active_lens_envelopes(optical_register: OpticalRegister):
    with optical_register.connection() as database:
        return version(database)


def optical_register_history(optical_register: OpticalRegister, limit=30, before=None):
    if not 1 <= limit <= 100 or (before is not None and before < 1):
        raise PublishError('invalid_history_window')
    with optical_register.connection() as database:
        if before is None:
            rows = database.execute(f'SELECT {HEAD} FROM signed_entries ORDER BY version DESC LIMIT ?', (limit,)).fetchall()
        else:
            rows = database.execute(f'SELECT {HEAD} FROM signed_entries WHERE version < ? ORDER BY version DESC LIMIT ?',
                                    (before, limit)).fetchall()
    return [OpticalRegisterEntry(**dict(record)).present() for record in rows]


def read_optical_register(optical_register: OpticalRegister, requested):
    with optical_register.connection() as database:
        row = database.execute("""SELECT version, signed_entries.document, issued_at, operator,
                                 budget, item_count, signed_entries.kind, signed_entries.baseline_version,
                                 signed_documents.body FROM signed_entries
                                 JOIN signed_documents USING (document) WHERE version = ?""", (requested,)).fetchone()
    if row is None:
        return None
    metadata = dict(row)
    document = json.loads(metadata.pop('body'))
    return {'release': OpticalRegisterEntry(**metadata).present(), 'plan': document}


def sign_pair_worklist(optical_register: OpticalRegister, pair_worklist, claimed_digest, expected_version, operator,
                       kind='dispatch', baseline_version=None, review_key=None):
    operator = operator.strip()
    if not operator or len(operator) > 40 or not operator.isprintable():
        raise PublishError('invalid_operator')
    if kind not in {'dispatch', 'receipt_withdrawal_review'}:
        raise PublishError('invalid_release_kind')
    if (kind == 'receipt_withdrawal_review') != (review_key is not None):
        raise PublishError('invalid_release_kind')
    fingerprint = digest(pair_worklist)
    if claimed_digest != fingerprint:
        raise StalePlan('plan_changed')
    scheduled = sum(row['status'] == 'scheduled' for row in pair_worklist['rows'])
    if scheduled == 0:
        raise PublishError('nothing_to_publish')
    body = canonical(pair_worklist)
    with optical_register.transaction() as database:
        if review_key is not None:
            reviewed = database.execute(f'SELECT {HEAD} FROM signed_entries WHERE review_key = ?', (review_key,)).fetchone()
            if reviewed:
                if reviewed['document'] != fingerprint:
                    raise StalePlan('plan_changed')
                return OpticalRegisterEntry(**dict(reviewed), replay=True).present()
        existing = database.execute(f'SELECT {HEAD} FROM signed_entries WHERE document = ?', (fingerprint,)).fetchone()
        if existing:
            return OpticalRegisterEntry(**dict(existing), replay=True).present()
        latest = version(database)
        if latest != expected_version:
            raise StalePlan('register_changed')
        optical_register_entry = OpticalRegisterEntry(latest + 1, fingerprint, datetime.now(timezone.utc).isoformat(), operator,
                                                      pair_worklist['budget'], scheduled, kind=kind, baseline_version=baseline_version)
        database.execute('INSERT INTO signed_documents (document, body) VALUES (?, ?)', (fingerprint, body))
        database.execute(f'INSERT INTO signed_entries ({HEAD}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                         (optical_register_entry.version, fingerprint, optical_register_entry.issued_at, operator,
                          optical_register_entry.budget, scheduled, kind, baseline_version))
        if review_key is not None:
            database.execute('UPDATE signed_entries SET review_key = ? WHERE version = ?', (review_key, optical_register_entry.version))
    return optical_register_entry.present()


def compare_optical_register_entries(optical_register, left_version, right_version):
    from .export import compare_plans
    left, right = read_optical_register(optical_register, left_version), read_optical_register(optical_register, right_version)
    if left is None or right is None:
        return None
    return {'from': left['release'], 'to': right['release'], 'changed': compare_plans(left['plan'], right['plan'])}


def summarize_optical_register(optical_register, version_number):
    from .export import optical_register_signed_summary
    data = read_optical_register(optical_register, version_number)
    return None if data is None else optical_register_signed_summary(data['release'], data['plan'])
