import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, StrictInt

from .lens_envelopes.service import import_lens_envelopes
from .lens_certificate.contracts import PublishError, StalePlan
from .lens_certificate.export import export_pair_worklist_csv
from .lens_certificate.service import compare_optical_register_entries, active_lens_envelopes, summarize_optical_register, optical_register_history, sign_pair_worklist, read_optical_register
from .lens_certificate.storage import OpticalRegister
from .settings import DEFAULT_BUDGET, TITLE
from .workflow import PairWorklistDesk


def _versions(pair_worklist_desk):
    from .prescription_locks.vintages import index_lens_envelopes
    return [rows for key, rows in sorted(index_lens_envelopes(pair_worklist_desk.lens_envelope_intake.records).items()) if key in pair_worklist_desk.active_lens_envelopes]
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

class PublishRequest(BaseModel):
    budget: StrictInt = Field(ge=0, le=150)
    expected_version: StrictInt = Field(ge=0)
    document: str = Field(pattern=r'^[0-9a-f]{64}$')
    operator: str = Field(min_length=1, max_length=40)


class WithdrawalItem(BaseModel):
    key: str = Field(min_length=1, max_length=48)
    revision: StrictInt = Field(ge=1, le=999)


class ContinuationPreviewRequest(BaseModel):
    baseline_version: StrictInt = Field(ge=1)
    withdrawals: list[WithdrawalItem] = Field(min_length=1, max_length=50)
    budget: StrictInt | None = Field(default=None, ge=0, le=150)


class ContinuationPublishRequest(ContinuationPreviewRequest):
    expected_version: StrictInt = Field(ge=0)
    document: str = Field(pattern=r'^[0-9a-f]{64}$')
    operator: str = Field(min_length=1, max_length=40)


def create_app(pair_worklist_desk=None, optical_register=None):
    pair_worklist_desk = pair_worklist_desk if pair_worklist_desk is not None else PairWorklistDesk()
    optical_register = optical_register if optical_register is not None else OpticalRegister(Path(os.environ.get('APP_STATE', '.state')) / 'registrar.sqlite3')
    app = FastAPI(title=TITLE, version='1.0.0', description='样例训练、业务裁决与签发登记')
    static = Path(__file__).resolve().parents[2] / 'frontend'
    app.mount('/assets', StaticFiles(directory=static), name='assets')

    @app.get('/', include_in_schema=False)
    def index():
        return FileResponse(static / 'index.html')


    @app.get('/healthz')
    def health():
        return {'status': 'ok', 'service': TITLE, 'live': len(pair_worklist_desk.active_lens_envelopes), 'version': active_lens_envelopes(optical_register)}

    @app.get('/api/plan')
    def pair_worklist(budget: int = Query(DEFAULT_BUDGET, ge=0, le=150)):
        return {**pair_worklist_desk.preview_pair_worklist(budget), 'version': active_lens_envelopes(optical_register)}

    @app.get('/api/inbox')
    def inbox():
        return pair_worklist_desk.survey()

    @app.post('/api/inbox/check')
    async def check_csv(request: Request):
        content = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > 256 * 1024:
                raise HTTPException(413, '本次校验最多接收 256 KiB 文本')
        try:
            fitting_check_report = import_lens_envelopes(content.decode('utf-8-sig'))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return {'accepted': len(fitting_check_report.records), 'rejected': fitting_check_report.lens_envelope_rejections, 'retries': fitting_check_report.lens_envelope_retries}

    @app.get('/api/tickets/{key}')
    def detail(key: str):
        item = pair_worklist_desk.detail(key)
        if item is None:
            raise HTTPException(404, '未找到可见单据')
        return item

    @app.get('/api/tickets/{key}/observations')
    def timestamps(key: str):
        if pair_worklist_desk.detail(key) is None:
            raise HTTPException(404, '未找到可见单据')
        return {'key': key, 'events': pair_worklist_desk.stamps(key)}

    @app.get('/api/tickets/{key}/sensitivity')
    def decentration_estimate_sensitivity(key: str):
        item = pair_worklist_desk.decentration_estimate_stability(key)
        if item is None:
            raise HTTPException(404, '未找到当前单据')
        return item

    @app.get('/api/model/population')
    def population():
        return pair_worklist_desk.fitting_check_signal_summary()

    @app.get('/api/plan/compare')
    def budget_replay(before: int = Query(DEFAULT_BUDGET, ge=0, le=150), after: int = Query(0, ge=0, le=150)):
        return pair_worklist_desk.alternatives(before, after)

    @app.get('/api/release-compare')
    def release_replay(before: int = Query(ge=1), after: int = Query(ge=1)):
        changes = compare_optical_register_entries(optical_register, before, after)
        if changes is None:
            raise HTTPException(404, '至少一份签发版本不存在')
        return changes

    @app.get('/api/dispatch-history')
    def lens_envelope_dispatch_history(bench_section: str = Query(min_length=1, max_length=32, alias='area')):
        from .prescription_locks.service import lens_envelope_dispatch_history as history_of_area
        return history_of_area(pair_worklist_desk.lens_envelope_population, pair_worklist_desk.lens_envelope_intake.records, bench_section)

    @app.get('/api/model/dispersion')
    def dispersion():
        from .optics_signature.service import dispersion_report
        return dispersion_report(pair_worklist_desk.lens_envelope_population)

    @app.get('/api/model/worst-cases')
    def decentration_estimate_residuals(limit: int = Query(6, ge=1, le=20)):
        from .decenter_boost.service import worst_cases
        return {'rows': worst_cases(pair_worklist_desk.decentration_estimate_model, pair_worklist_desk.lens_envelope_population.fitting_check_holdout, limit)}

    @app.get('/api/model/release-gate')
    def release_gate_gate():
        from .fit_holdout.service import optical_register_eligibility
        return optical_register_eligibility(pair_worklist_desk.fitting_check_report)

    @app.get('/api/plan/unmet')
    def unmet_review():
        from .reground_pairs.service import pair_worklist_unmet
        from .reground_pairs.service import prepare_pair_worklist, propose_pair_worklist_line
        candidates = [propose_pair_worklist_line(row, pair_worklist_desk.forecasts[key], pair_worklist_desk.prescription_edition_window.prescription_edition_frozen_at) for key, row in pair_worklist_desk.active_lens_envelopes.items()]
        return {'rows': pair_worklist_unmet(candidates, prepare_pair_worklist(candidates, pair_worklist_desk.pair_worklist_capacity(DEFAULT_BUDGET)))}

    @app.get('/api/budget-curve')
    def curve(maximum: int = Query(30, ge=5, le=80), step: int = Query(5, ge=1, le=15)):
        from .optical_balance.service import pair_worklist_budget_curve
        return {'rows': pair_worklist_budget_curve(pair_worklist_desk.decentration_estimate_model, pair_worklist_desk.fitting_check_report, pair_worklist_desk.lens_envelope_population.fitting_check_holdout, maximum, step)}

    @app.get('/api/releases/{version}/summary')
    def release_summary(version: int):
        result = summarize_optical_register(optical_register, version)
        if result is None:
            raise HTTPException(404, '未找到签发版本')
        return result

    @app.get('/api/vintages')
    def vintage_overview():
        from .prescription_locks.service import compare_prescription_editions
        found = next((rows for rows in _versions(pair_worklist_desk) if len(rows) > 1), None)
        if not found:
            raise HTTPException(404, '没有可供比较的修订')
        return compare_prescription_editions(*sorted(found, key=lambda row: row.edging_revision))

    @app.get('/api/plan/channels')
    def pair_worklist_channels():
        return pair_worklist_desk.pair_worklist_channel_audit()

    @app.get('/api/ledger/rule')
    def ledger_rule():
        from .lens_certificate.tax_rule import pairing_share
        candidates = tuple(pair_worklist_desk.active_lens_envelopes.values())
        scheduled = {item['key'] for item in pair_worklist_desk.pair_worklist()['rows'] if item['status'] == 'scheduled'}
        return {'rule': '成对余量',
                'rows': [{'key': row.key, 'share': pairing_share(row, row.key in scheduled)} for row in candidates]}

    @app.get('/api/model/reference')
    def lens_envelope_reference():
        return pair_worklist_desk.features()

    @app.get('/api/model/backcheck')
    def validation():
        return pair_worklist_desk.fitting_check_report.serialize()

    @app.get('/api/plan.csv')
    def csv_plan(budget: int = Query(DEFAULT_BUDGET, ge=0, le=150)):
        body = export_pair_worklist_csv(pair_worklist_desk.pair_worklist(budget))
        return Response(body, media_type='text/csv; charset=utf-8', headers={
            'Content-Disposition': 'attachment; filename="lensbench-plan.csv"', 'Cache-Control': 'no-store',
        })

    @app.get('/api/releases')
    def releases(limit: int = Query(30, ge=1, le=100), before: int | None = Query(None, ge=1)):
        return {'version': active_lens_envelopes(optical_register), 'items': optical_register_history(optical_register, limit, before)}

    @app.get('/api/releases/{version}')
    def released(version: int):
        data = read_optical_register(optical_register, version)
        if data is None:
            raise HTTPException(404, '未找到签发版本')
        return data

    @app.post('/api/releases')
    def issue(request: PublishRequest):
        try:
            return sign_pair_worklist(optical_register, pair_worklist_desk.pair_worklist(request.budget), request.document, request.expected_version, request.operator)
        except StalePlan as exc:
            raise HTTPException(409, str(exc)) from exc
        except PublishError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get('/api/training-receipts')
    def receipts():
        from .lens_certificate.continuation import training_receipts
        return {'rows': training_receipts(pair_worklist_desk)}

    @app.post('/api/continuations/preview')
    def continuation_preview(request: ContinuationPreviewRequest):
        from .lens_certificate.continuation import prepare_continuation
        try:
            return prepare_continuation(pair_worklist_desk, optical_register, request.baseline_version,
                                        [item.model_dump() for item in request.withdrawals], request.budget)
        except PublishError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post('/api/continuations')
    def continuation_issue(request: ContinuationPublishRequest):
        from .lens_certificate.continuation import sign_continuation
        try:
            return sign_continuation(pair_worklist_desk, optical_register, request.baseline_version,
                                     [item.model_dump() for item in request.withdrawals], request.budget,
                                     request.document, request.expected_version, request.operator)
        except StalePlan as exc:
            raise HTTPException(409, str(exc)) from exc
        except PublishError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get('/api/continuations/{version}')
    def continuation_read(version: int):
        from .lens_certificate.continuation import read_continuation
        data = read_continuation(optical_register, version)
        if data is None:
            raise HTTPException(404, '未找到续用复核版本')
        return data

    return app
