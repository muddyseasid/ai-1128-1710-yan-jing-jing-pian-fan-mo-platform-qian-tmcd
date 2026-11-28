import argparse
import json
import os
from pathlib import Path

from .lens_envelopes.service import import_lens_envelopes
from .lens_certificate.export import export_pair_worklist_csv
from .lens_certificate.service import optical_register_history, sign_pair_worklist
from .lens_certificate.storage import OpticalRegister
from .settings import DEFAULT_BUDGET, TITLE
from .workflow import PairWorklistDesk


def build_parser():
    parser = argparse.ArgumentParser(prog='lensbench', description=TITLE)
    parser.add_argument('--data', type=Path, help='带原始记录与回执的输入目录')
    parser.add_argument('--state', type=Path, default=Path(os.environ.get('APP_STATE', '.state')) / 'registrar.sqlite3')
    commands = parser.add_subparsers(dest='task', required=True)
    commands.add_parser('inbox', help='接收和隔离统计')
    commands.add_parser('backcheck', help='按时间窗口对比历史基线')
    commands.add_parser('history', help='查看签发历史')
    detail = commands.add_parser('ticket', help='查看单据的模型和复核证据')
    detail.add_argument('key')
    lens_envelope_intake = commands.add_parser('check-csv', help='校验外部数据并列出故障行')
    lens_envelope_intake.add_argument('file', type=Path)
    draw = commands.add_parser('plan', help='生成待签发计划')
    draw.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    draw.add_argument('--export', type=Path)
    draw.add_argument('--summary', dest='compact', action='store_true')
    issue = commands.add_parser('publish', help='用已审计划摘要和台账版本签发')
    issue.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    issue.add_argument('--expect', type=int, required=True)
    issue.add_argument('--document', required=True)
    issue.add_argument('--operator', required=True)
    commands.add_parser('receipts', help='列出可撤回的训练回执（原单 + 修订）')
    review = commands.add_parser('continuation', help='撤回训练回执后的台签续用清单')
    review.add_argument('--baseline', type=int, required=True, help='原签发版本号')
    review.add_argument('--withdraw', action='append', default=[], metavar='单号:修订', help='撤回的原单同修订，可重复')
    review.add_argument('--budget', type=int)
    review.add_argument('--export', type=Path)
    review.add_argument('--publish', action='store_true', help='按预览摘要登记续用复核版')
    review.add_argument('--expect', type=int, help='签发时的台账版本')
    review.add_argument('--document', help='预览返回的计划摘要')
    review.add_argument('--operator', help='当班签发人')
    return parser


def _withdrawals(tokens):
    parsed = []
    for token in tokens:
        key, _, revision = token.rpartition(':')
        if not key or not revision.isdigit():
            raise ValueError(f'invalid_withdraw_argument:{token}')
        parsed.append({'key': key, 'revision': int(revision)})
    return parsed


def present_plan(pair_worklist_desk, args):
    data = pair_worklist_desk.preview_pair_worklist(args.budget)
    if args.export:
        args.export.write_text(export_pair_worklist_csv(data['plan']), encoding='utf-8')
    if args.compact:
        return {'document': data['document'], 'model': data['model'], 'audit': data['plan']['audit'],
                'backcheck': data['backcheck']['overall'], 'metric': data['backcheck']['metric']}
    return data


def run(args):
    if args.task == 'check-csv':
        result = import_lens_envelopes(args.file.read_text(encoding='utf-8-sig'))
        return {'accepted': len(result.records), 'retries': result.lens_envelope_retries,
                'rejected': [{'line': row.line, 'key': row.key, 'reason': row.reason} for row in result.lens_envelope_rejections]}
    if args.task == 'history':
        return optical_register_history(OpticalRegister(args.state))
    if args.task == 'receipts':
        from .lens_certificate.continuation import training_receipts
        return {'rows': training_receipts(PairWorklistDesk(args.data) if args.data else PairWorklistDesk())}
    if args.task == 'continuation':
        from .lens_certificate.continuation import prepare_continuation, sign_continuation
        withdrawals = _withdrawals(args.withdraw)
        desk = PairWorklistDesk(args.data) if args.data else PairWorklistDesk()
        if args.publish:
            if args.expect is None or not args.document or not args.operator:
                raise ValueError('publish_requires_expect_document_operator')
            return sign_continuation(desk, OpticalRegister(args.state), args.baseline, withdrawals,
                                     args.budget, args.document, args.expect, args.operator)
        result = prepare_continuation(desk, OpticalRegister(args.state), args.baseline, withdrawals, args.budget)
        if args.export:
            from .lens_certificate.export import export_pair_worklist_csv
            args.export.write_text(export_pair_worklist_csv(result['plan']), encoding='utf-8')
        return result
    pair_worklist_desk = PairWorklistDesk(args.data) if args.data else PairWorklistDesk()
    if args.task == 'inbox':
        return pair_worklist_desk.survey()
    if args.task == 'backcheck':
        return pair_worklist_desk.fitting_check_report.serialize()
    if args.task == 'ticket':
        result = pair_worklist_desk.detail(args.key)
        if result is None:
            raise ValueError('unknown_ticket')
        return result
    if args.task == 'plan':
        return present_plan(pair_worklist_desk, args)
    return sign_pair_worklist(OpticalRegister(args.state), pair_worklist_desk.pair_worklist(args.budget), args.document, args.expect, args.operator)


def main():
    parser = build_parser()
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.exit(2, f'{exc}\n')


if __name__ == '__main__':
    main()
