import csv
import io
from concurrent.futures import ThreadPoolExecutor

import pytest

from lensbench.lens_certificate.contracts import PublishError, StalePlan
from lensbench.lens_certificate.export import digest, export_pair_worklist_csv, spreadsheet
from lensbench.lens_certificate.service import active_lens_envelopes, optical_register_history, sign_pair_worklist, read_optical_register
from lensbench.lens_certificate.storage import OpticalRegister
from lensbench.settings import DEFAULT_BUDGET


@pytest.fixture
def archive(tmp_path):
    return OpticalRegister(tmp_path / 'work' / 'register.sqlite3')


def test_trap_26_stale_version_preserves_signed_document(archive, pair_worklist_desk):
    # TRAP-26
    before = pair_worklist_desk.pair_worklist(DEFAULT_BUDGET)
    after = pair_worklist_desk.pair_worklist(DEFAULT_BUDGET + 3)
    issued = sign_pair_worklist(archive, before, digest(before), 0, '样例值班员')
    assert issued['version'] == 1
    with pytest.raises(StalePlan, match='register_changed'):
        sign_pair_worklist(archive, after, digest(after), 0, '第二位值班员')
    assert optical_register_history(archive)[0]['document'] == digest(before)
    assert digest(read_optical_register(archive, 1)['plan']) == digest(before)


def test_retry_same_document_reuses_existing_version(archive, pair_worklist_desk):
    data = pair_worklist_desk.pair_worklist()
    first = sign_pair_worklist(archive, data, digest(data), 0, '第一堂班')
    retry = sign_pair_worklist(archive, data, digest(data), 0, '第二堂班')
    assert retry == first | {'replay': True}
    assert len(optical_register_history(archive)) == 1


def test_two_different_submissions_cannot_both_win(archive, pair_worklist_desk):
    sheets = [pair_worklist_desk.pair_worklist(), pair_worklist_desk.pair_worklist(DEFAULT_BUDGET + 1)]
    def submit(sheet):
        try:
            return sign_pair_worklist(archive, sheet, digest(sheet), 0, '当班复核员')['version']
        except StalePlan:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, sheets))
    assert sorted(x for x in results if x is not None) == [1]
    assert len(optical_register_history(archive)) == 1
    assert active_lens_envelopes(archive) == 1


def test_content_digest_checks_budget_and_decisions(archive, pair_worklist_desk):
    original = pair_worklist_desk.pair_worklist()
    wrong = original | {'budget': 150}
    assert digest(original) != digest(wrong)
    with pytest.raises(StalePlan, match='plan_changed'):
        sign_pair_worklist(archive, wrong, digest(original), 0, '调度员')
    assert active_lens_envelopes(archive) == 0


def test_empty_plan_and_blank_operator_cannot_be_signed(archive, pair_worklist_desk):
    pair_worklist = pair_worklist_desk.pair_worklist(0)
    with pytest.raises(PublishError, match='nothing_to_publish'):
        sign_pair_worklist(archive, pair_worklist, digest(pair_worklist), 0, '试验席')
    with pytest.raises(PublishError, match='invalid_operator'):
        sign_pair_worklist(archive, pair_worklist, digest(pair_worklist), 0, '   ')
    assert not optical_register_history(archive)


def test_export_does_not_lose_held_and_queued_records(pair_worklist_desk):
    pair_worklist = pair_worklist_desk.pair_worklist()
    output = csv.DictReader(io.StringIO(export_pair_worklist_csv(pair_worklist).lstrip('\ufeff')))
    result = {row['单据']: row for row in output}
    assert len(result) == len(pair_worklist['rows'])
    for item in pair_worklist['rows']:
        assert result[item['key']]['状态'] == item['status']
        assert result[item['key']]['原因'] == item['reason']


@pytest.mark.parametrize('content', ['=3+2', '+1+2', '-1+2', ' @SUM(A1:B1)'])
def test_spreadsheet_cells_with_formulas_are_neutralized(content):
    assert spreadsheet(content).startswith("'")
    assert spreadsheet(13) == 13


def test_history_paginates_newest_first_and_reads_exact_version(archive, pair_worklist_desk):
    v1, v2 = pair_worklist_desk.pair_worklist(), pair_worklist_desk.pair_worklist(DEFAULT_BUDGET + 1)
    sign_pair_worklist(archive, v1, digest(v1), 0, '第一班')
    sign_pair_worklist(archive, v2, digest(v2), 1, '第二班')
    assert optical_register_history(archive, limit=1)[0]['version'] == 2
    assert optical_register_history(archive, before=2)[0]['version'] == 1
    assert read_optical_register(archive, 3) is None


def test_release_summary_is_a_read_only_view_of_the_immutable_plan(pair_worklist_desk):
    from pathlib import Path
    from lensbench.lens_certificate.export import optical_register_signed_summary
    data = pair_worklist_desk.pair_worklist()
    optical_register_entry = {'version':1,'document':digest(data),'operator':'值班员','issued_at':'2026-11-28T00:00:00Z','budget':data['budget'],'replay':False}
    summarize_optical_register = optical_register_signed_summary(optical_register_entry, data)
    assert summarize_optical_register['version'] == 1
    assert summarize_optical_register['document'] == digest(data)
    assert sum(summarize_optical_register['status_counts'].values()) == len(data['rows'])
    assert summarize_optical_register['areas'] == len(data['districts'])
    assert not summarize_optical_register['replayed']


def test_signed_summary_does_not_reopen_the_register_on_a_missing_version(archive):
    assert optical_register_history(archive, limit=10) == []
    assert active_lens_envelopes(archive) == 0
