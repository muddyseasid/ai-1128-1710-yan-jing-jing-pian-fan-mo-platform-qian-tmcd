import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lensbench.api import create_app
from lensbench.lens_certificate.storage import OpticalRegister
from lensbench.settings import DEFAULT_BUDGET


@pytest.fixture
def client(pair_worklist_desk, tmp_path):
    return TestClient(create_app(pair_worklist_desk, OpticalRegister(tmp_path / 'integration.sqlite3')))


def test_health_and_model_backcheck(client, pair_worklist_desk):
    health = client.get('/healthz').json()
    assert health['status'] == 'ok' and health['live'] == len(pair_worklist_desk.active_lens_envelopes)
    validation = client.get('/api/model/backcheck').json()
    assert validation['usable']
    assert validation['overall']['count'] == len(pair_worklist_desk.lens_envelope_population.fitting_check_holdout)
    assert client.get('/docs').status_code == 200


def test_http_publish_replay_and_csv_readback(client):
    result = client.get('/api/plan').json()
    payload = {'document': result['document'], 'expected_version': result['version'],
               'budget': result['plan']['budget'], 'operator': '接口回归验证'}
    published = client.post('/api/releases', json=payload)
    assert published.status_code == 200
    retry = client.post('/api/releases', json=payload)
    assert retry.json()['replay']
    frozen = client.get('/api/releases/1').json()
    assert frozen['plan'] == result['plan']
    sheet = client.get('/api/plan.csv')
    assert sheet.status_code == 200
    assert 'attachment' in sheet.headers['content-disposition']
    records = list(csv.reader(io.StringIO(sheet.text.lstrip('\ufeff'))))
    assert len(records) == len(frozen['plan']['rows']) + 1


def test_conflict_and_not_found_have_explicit_codes(client):
    result = client.get('/api/plan').json()
    payload = {'document': result['document'], 'expected_version': 2,
               'budget': result['plan']['budget'], 'operator': '未刷新台账'}
    assert client.post('/api/releases', json=payload).status_code == 409
    assert client.get('/api/releases/99').status_code == 404
    assert client.get('/api/tickets/missing').status_code == 404


def test_http_rejects_invalid_capacity_and_streams_sample_intake(client):
    assert client.get('/api/plan?budget=151').status_code == 422
    assert client.post('/api/inbox/check', content=b'wrong').status_code == 422
    assert client.post('/api/inbox/check', content=b'ab' * (128*1024 + 1)).status_code == 413
    count = client.get('/api/inbox').json()['counts']['training']
    assert count > 200


def test_root_ui_public_surface_matches_delivery(client):
    has_page = (Path(__file__).resolve().parents[1] / 'frontend' / 'index.html').is_file()
    root = client.get('/')
    assert root.status_code == (200 if has_page else 404)
    if has_page:
        assert '<html lang="zh-CN">' in root.text
        assert client.get('/assets/workbench.js').status_code == 200


def test_secondary_workflow_routes_read_actual_observations(client, pair_worklist_eligible, pair_worklist_desk):
    edging_revision = client.get(f'/api/tickets/{pair_worklist_eligible.key}/observations').json()
    assert edging_revision['key'] == pair_worklist_eligible.key
    assert any(event['selected'] for event in edging_revision['events'])
    decentration_estimate_sensitivity = client.get(f'/api/tickets/{pair_worklist_eligible.key}/sensitivity').json()
    assert len(decentration_estimate_sensitivity['signals']) == 3
    population = client.get('/api/model/population').json()
    assert all(sum(row['current']) == len(pair_worklist_desk.active_lens_envelopes) for row in population['population'])
    delta = client.get('/api/plan/compare?before=0&after=30').json()
    assert delta['after_scheduled'] >= len(delta['in']) and delta['after_scheduled'] > delta['before_scheduled']
    assert client.get('/api/release-compare?before=1&after=2').status_code == 404


def test_release_comparison_only_reads_immutable_issued_versions(client):
    for number, budget in enumerate((DEFAULT_BUDGET, DEFAULT_BUDGET + 1)):
        prescription_edition_snapshot = client.get('/api/plan', params={'budget': budget}).json()
        payload = {'document': prescription_edition_snapshot['document'], 'expected_version': number,
                   'budget': budget, 'operator': '当班登记人'}
        assert client.post('/api/releases', json=payload).json()['version'] == number + 1
    over = client.get('/api/release-compare?before=1&after=2').json()
    assert over['from']['version'] == 1
    assert over['to']['version'] == 2
    assert all(item['fields'] for item in over['changed'])
    same = client.get('/api/release-compare?before=1&after=1').json()
    assert same['from'] == same['to']
    assert not same['changed']


def test_audit_endpoints_read_existing_plan_and_model_reports(client):
    from lensbench.settings import DEFAULT_BUDGET
    optical_register_history = client.get('/api/dispatch-history',params={'area':'东区-1'})
    assert optical_register_history.status_code == 200 and 'rows' in optical_register_history.json()
    for path in ['/api/model/dispersion','/api/model/worst-cases?limit=3','/api/model/release-gate','/api/budget-curve?maximum=15&step=5']:
        response = client.get(path)
        assert response.status_code == 200, (path,response.text)
    pair_worklist_unmet = client.get('/api/plan/unmet').json()
    assert isinstance(pair_worklist_unmet['rows'],list)
    assert client.get('/api/dispatch-history?area=',).status_code == 422
    assert client.get('/api/model/worst-cases?limit=21').status_code == 422
    prescription_edition_snapshot = client.get('/api/plan').json()
    client.post('/api/releases',json={'document':prescription_edition_snapshot['document'],'expected_version':0,'budget':DEFAULT_BUDGET,'operator':'核验员'})
    summarize_optical_register = client.get('/api/releases/1/summary')
    assert summarize_optical_register.status_code == 200
    assert summarize_optical_register.json()['issued_at'] and summarize_optical_register.json()['document'] == prescription_edition_snapshot['document']
    assert client.get('/api/releases/0/summary').status_code == 404


def test_operations_audit_routes_have_real_payloads(client, pair_worklist_desk):
    pair_worklist_channels = client.get('/api/plan/channels')
    assert pair_worklist_channels.status_code == 200
    assert [item['opening'] for item in pair_worklist_channels.json()['channels']] == list(pair_worklist_desk.pair_worklist_capacity(pair_worklist_desk.pair_worklist()['budget']).pair_worklist_channels)
    edging_revision = client.get('/api/vintages')
    assert edging_revision.status_code == 200
    assert edging_revision.json()['to'] > edging_revision.json()['from']
    assert len(edging_revision.json()['changes']) >= 1


def test_native_evidence_survives_export_and_immutable_release(client):
    pair_worklist = client.get('/api/plan').json()
    rows = pair_worklist['plan']['rows']
    scheduled = next(row for row in rows if row['status'] == 'scheduled')
    prescription_pending = next(row for row in rows if row['status'] == 'held')
    proof = scheduled['operational_evidence']
    assert len(proof['quantities']) == 4
    assert all(isinstance(amount, (int, float)) and amount >= 0 for amount in proof['quantities'].values())
    assert not prescription_pending['operational_evidence']['quantities']
    details = client.get('/api/tickets/' + scheduled['key']).json()
    assert len(details['indicators']) == 2
    assert all({'signal', 'label', 'value', 'uses_imputation'} <= item.keys() for item in details['indicators'])
    lens_envelope_columns = next(csv.reader(io.StringIO(client.get('/api/plan.csv').text.lstrip('\ufeff'))))
    assert proof['name'] == lens_envelope_columns[-1]
    request = {'budget': pair_worklist['plan']['budget'], 'document': pair_worklist['document'],
               'expected_version': pair_worklist['version'], 'operator': '原始表字段验收'}
    assert client.post('/api/releases', json=request).status_code == 200
    issued = client.get('/api/releases/1').json()['plan']['rows']
    assert next(row for row in issued if row['key'] == scheduled['key'])['operational_evidence'] == proof


def test_continuation_http_flow_keeps_baseline_and_dedupes_review(client):
    plan = client.get('/api/plan').json()
    assert client.post('/api/releases', json={'budget': plan['plan']['budget'], 'document': plan['document'],
                                              'expected_version': 0, 'operator': '班长'}).json()['version'] == 1
    receipts = client.get('/api/training-receipts').json()['rows']
    assert receipts and len(receipts) > 200
    withdrawal = [{'key': receipts[0]['key'], 'revision': receipts[0]['revision']}]
    preview = client.post('/api/continuations/preview', json={'baseline_version': 1, 'withdrawals': withdrawal})
    assert preview.status_code == 200
    body = preview.json()
    assert body['plan']['baseline_version'] == 1 and body['plan']['withdrawals']
    request = {'baseline_version': 1, 'withdrawals': withdrawal, 'document': body['document'],
               'expected_version': body['version'], 'operator': '班长'}
    issued = client.post('/api/continuations', json=request).json()
    assert issued['version'] == 2 and issued['kind'] == 'receipt_withdrawal_review'
    assert client.post('/api/continuations', json=request | {'expected_version': 0}).json()['replay'] is True
    reviewed = client.get('/api/continuations/2').json()
    assert reviewed['plan']['kind'] == 'receipt_withdrawal_review'
    assert client.get('/api/continuations/1').status_code == 404
    assert client.get('/api/releases/1').json()['release']['kind'] == 'dispatch'
    assert client.get('/api/releases').json()['items'][1]['version'] == 1
    assert client.post('/api/continuations/preview', json={'baseline_version': 1,
                       'withdrawals': [{'key': 'missing', 'revision': 1}]}).status_code == 422
    assert client.post('/api/continuations/preview', json={'baseline_version': 1, 'withdrawals': []}).status_code == 422
