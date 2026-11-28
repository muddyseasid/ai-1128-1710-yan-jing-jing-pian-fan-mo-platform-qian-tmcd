"""训练回执撤回后的台签续用清单。

撤回只认原单同修订；回验样本不可撤回，避免标签泄漏到训练。撤回后偏心回归
连同补值中心与缩放一起重训，再按新预测重排去向：

* 原签已排的急单锁定保留，不被新抬高的候补急单挤掉；
* 两个急单争同一夹位时由本模块按锁定 → 优先级 → 时窗 → 单号裁决，单一占位；
* 新估偏心折算后边厚不足的整副停用，不占额度；
* 原签版本保持只读，复核版按撤回集合去重，重复执行不新增版本。
"""

from ..optical_balance.accounting import balance_pair_worklist
from ..optical_balance.service import districts
from ..reground_pairs.service import pair_worklist_unmet, prepare_pair_worklist, propose_pair_worklist_line
from ..settings import CHANNELS, EDGE_MARGIN_FLOOR, SIGNALS, URGENT_PRIORITY
from .contracts import PublishError
from .export import digest
from .service import read_optical_register, sign_pair_worklist

KIND = 'receipt_withdrawal_review'
BASIS_ORDER = '锁定保留 → 优先级 → 剩余时窗 → 单号'


def normalize_withdrawals(entries):
    """撤回只认原单同修订，重复项只保留一次。"""
    if not isinstance(entries, (list, tuple)) or not entries:
        raise PublishError('withdrawal_required')
    normalized, seen = [], set()
    for entry in entries:
        key, revision = (entry.get('key'), entry.get('revision')) if isinstance(entry, dict) else (None, None)
        if not isinstance(key, str) or not key.strip() or len(key) > 48 or any(c in key for c in '\r\n\t'):
            raise PublishError('invalid_withdrawal_key')
        if not isinstance(revision, int) or isinstance(revision, bool) or not 1 <= revision <= 999:
            raise PublishError('invalid_withdrawal_revision')
        identity = (key.strip(), revision)
        if identity in seen:
            continue
        seen.add(identity)
        normalized.append(identity)
    return tuple(normalized)


def review_key(base_version, budget, identities):
    joined = ','.join(f'{key}:{revision}' for key, revision in identities)
    return f'{KIND}:{base_version}:{budget}:{joined}'


def _receipt_objects(identities):
    from ..prescription_locks.contracts import ReceiptWithdrawal
    return tuple(ReceiptWithdrawal(key, revision) for key, revision in identities)


def _edge_margin(row, chosen):
    if row.values[1] is None or chosen is None:
        return None
    return round(row.values[1] - chosen / 2, 4)


def _retire(candidate, row, chosen):
    """新估偏心折算后边厚不足的整副停用；已有 custody/签认等保护性留置不被覆盖。"""
    if candidate.pair_worklist_hold_reason not in (None, 'rim_margin_shortage'):
        return False
    margin = _edge_margin(row, chosen)
    return margin is not None and margin < EDGE_MARGIN_FLOOR


def _worth_keeping_urgent(previous, impact, candidate, retire):
    """原签已排急单只要仍然合规就锁定，不经受临时让位。"""
    return (previous.get('status') == 'scheduled' and impact >= URGENT_PRIORITY
            and not candidate.pair_worklist_hold_reason and not retire)


def _basis(entry, previous, margin):
    if entry['retired']:
        prefix = '原签已排急单，' if previous.get('status') == 'scheduled' else ''
        if margin is None:
            return prefix + '新估偏心缺少边厚读数，整副停用待补'
        return prefix + f'新估偏心折算后边厚 {margin:.3f} mm 低于 {EDGE_MARGIN_FLOOR:.2f} mm，整副停用'
    if entry['status'] == 'scheduled' and entry['pinned']:
        return '原签已排急单保留，不作临时让位'
    if entry['status'] == 'scheduled' and previous.get('status') != 'scheduled':
        prior = previous.get('priority')
        if prior is not None and entry['priority'] > prior:
            return '重训后优先级上升，补位排入'
        return '重训后候补补位排入'
    if entry['status'] == 'queued' and previous.get('status') == 'scheduled':
        return '让位于锁定保留的已排急单'
    return entry['reason']


def _contenders(sheet, desk, pinned):
    """急单争用同一夹位时记录系统裁决：锁定优先，再按优先级、时窗、单号排定。

    每个渠道只按一行一借记记账，`awarded` 与 `waiting` 不重叠，杜绝重复占位。
    """
    decisions = []
    def urgent(line):
        return desk.active_lens_envelopes[line.propose_pair_worklist_line.key].remake_priority >= URGENT_PRIORITY
    placed = [row for row in sheet.pair_worklist_selected() if urgent(row)]
    queued = [row for row in sheet.rows if row.status == 'queued' and urgent(row)]
    for index, slot in enumerate(CHANNELS):
        holders = [row.propose_pair_worklist_line for row in placed if row.propose_pair_worklist_line.pair_worklist_resource_units[index] > 0]
        waiting = [row.propose_pair_worklist_line for row in queued if row.reason == f'channel_exhausted:{index}'
                   and row.propose_pair_worklist_line.pair_worklist_resource_units[index] > 0]
        if not waiting or not holders:
            continue
        order = lambda item: (0 if item.key in pinned else 1, -item.pair_worklist_priority,
                              item.pair_worklist_hours_left, item.key)
        ranked = sorted((*holders, *waiting), key=order)
        awarded = [item.key for item in holders]
        blocked = [item.key for item in waiting]
        if set(awarded) & set(blocked):
            raise ValueError('double_booked_slot')
        decisions.append({
            'slot': slot, 'channel': index, 'basis': BASIS_ORDER,
            'contenders': [item.key for item in sorted((*holders, *waiting), key=lambda item: item.key)],
            'awarded': awarded, 'waiting': blocked,
            'ranked': [{'key': item.key, 'priority': round(item.pair_worklist_priority, 4),
                        'remaining_hours': item.pair_worklist_hours_left,
                        'pinned': item.key in pinned} for item in ranked],
            'channel_exhausted': True,
        })
    return decisions


def _training_receipts(desk):
    return [{'key': sample.lens_envelope.key, 'revision': sample.lens_envelope.edging_revision,
             'cohort': sample.lens_envelope.refractive_class, 'observed_at': sample.lens_envelope.inspected_at.isoformat(),
             'receipt_value': sample.target} for sample in desk.lens_envelope_population.decentration_estimate_training]


def _scale_snapshot(fit):
    return {name: {'center': scale.center, 'span': scale.span, 'lower': scale.lower, 'upper': scale.upper}
            for (name, *_), scale in zip(SIGNALS, fit.lens_envelope_reference.lens_envelope_scales, strict=True)}


def _leakage_guard(desk):
    training = {sample.lens_envelope.lens_envelope_identity for sample in desk.lens_envelope_population.decentration_estimate_training}
    holdout = {sample.lens_envelope.lens_envelope_identity for sample in desk.lens_envelope_population.fitting_check_holdout}
    withdrawn = desk.lens_envelope_population.withdrawn_receipts
    return {'training_holdout_disjoint': not (training & holdout),
            'withdrawn_out_of_holdout': all(sample.lens_envelope.lens_envelope_identity not in holdout for sample in withdrawn),
            'training_count': len(training), 'holdout_count': len(holdout), 'withdrawn_count': len(withdrawn)}


def _evidence(desk, key, line):
    from ..optical_balance.service import pair_worklist_physical_readout
    return pair_worklist_physical_readout(desk.active_lens_envelopes[key], desk.forecasts[key].chosen, line,
                                          desk.decentration_estimate_model.lens_envelope_reference)


def build_continuation(retrained, previous, base_release, identities, budget=None):
    """在重训后的台签上生成续用清单；base_release 是只读的原签发版本。"""
    base_plan, base_version = base_release['plan'], base_release['release']['version']
    budget = base_plan['budget'] if budget is None else budget
    capacity = retrained.pair_worklist_capacity(budget)
    frozen = retrained.prescription_edition_window.prescription_edition_frozen_at
    base_rows = {row['key']: row for row in base_plan['rows']}
    pinned, retired_keys, candidates, details = set(), set(), [], {}
    for key, row in retrained.active_lens_envelopes.items():
        candidate = propose_pair_worklist_line(row, retrained.forecasts[key], frozen)
        chosen, margin = retrained.forecasts[key].chosen, _edge_margin(row, retrained.forecasts[key].chosen)
        retire = _retire(candidate, row, chosen)
        previous_row = base_rows.get(key, {})
        if retire:
            retired_keys.add(key)
        elif _worth_keeping_urgent(previous_row, row.remake_priority, candidate, retire):
            pinned.add(key)
        candidates.append(candidate)
        details[key] = {'previous': previous_row, 'margin': margin, 'retired': retire}
    sheet = prepare_pair_worklist(candidates, capacity, pinned=pinned, retired=retired_keys)
    audit = balance_pair_worklist(sheet, capacity)
    rows = []
    for line in sheet.rows:
        key = line.propose_pair_worklist_line.key
        detail = details[key]
        previous_row = detail['previous']
        entry = {**line.lens_envelope_reference(), **retrained.forecasts[key].serialize(),
                 'revision': retrained.active_lens_envelopes[key].edging_revision,
                 'impact': retrained.active_lens_envelopes[key].remake_priority,
                 'previous_status': previous_row.get('status'), 'previous_reason': previous_row.get('reason'),
                 'previous_priority': previous_row.get('priority'), 'previous_forecast': previous_row.get('forecast'),
                 'edge_margin_mm': detail['margin'], 'pinned': key in pinned, 'retired': detail['retired'],
                 'operational_evidence': _evidence(retrained, key, line)}
        entry['basis'] = _basis(entry, previous_row, detail['margin'])
        rows.append(entry)
    withdrawn = retrained.lens_envelope_population.withdrawn_receipts
    plan = {
        'kind': KIND, 'baseline_version': base_version, 'baseline_document': base_release['release']['document'],
        'budget': budget, 'freeze': frozen.isoformat(),
        'withdrawals': [{'key': sample.lens_envelope.key, 'revision': sample.lens_envelope.edging_revision,
                         'role': 'training', 'receipt_value': sample.target,
                         'removed_from_training': True} for sample in withdrawn],
        'withdrawn': len(withdrawn),
        'retrained': {
            'training_before': previous.decentration_estimate_model.decentration_estimate_training_size,
            'training_after': retrained.decentration_estimate_model.decentration_estimate_training_size,
            'holdout': len(retrained.lens_envelope_population.fitting_check_holdout),
            'imputation_retrained': True, 'scaling_retrained': True,
            'scales_before': _scale_snapshot(previous.decentration_estimate_model),
            'scales_after': _scale_snapshot(retrained.decentration_estimate_model),
        },
        'leakage_guard': _leakage_guard(retrained),
        'adjudications': _contenders(sheet, retrained, pinned), 'audit': audit, 'rows': rows,
        'districts': districts(sheet),
        'unmet': pair_worklist_unmet([item for item in candidates if item.key not in retired_keys], sheet),
    }
    return plan


def training_receipts(desk):
    return _training_receipts(desk)


def prepare_continuation(desk, optical_register, base_version, withdrawals, budget=None):
    """只读预览：撤回、重训、重排，不写台账。"""
    base_release = _base_release(optical_register, base_version)
    identities = normalize_withdrawals(withdrawals)
    retrained = desk.with_withdrawals(_receipt_objects(identities))
    plan = build_continuation(retrained, desk, base_release, identities, budget)
    return {'plan': plan, 'document': digest(plan), 'baseline_version': base_version,
            'version': _current_version(optical_register),
            'review_key': review_key(base_version, plan['budget'], identities)}


def sign_continuation(desk, optical_register, base_version, withdrawals, budget, claimed_digest, expected_version, operator):
    preview = prepare_continuation(desk, optical_register, base_version, withdrawals, budget)
    if not any(row['status'] == 'scheduled' for row in preview['plan']['rows']):
        raise PublishError('nothing_to_publish')
    return sign_pair_worklist(optical_register, preview['plan'], claimed_digest, expected_version, operator,
                              kind=KIND, baseline_version=base_version, review_key=preview['review_key'])


def read_continuation(optical_register, version):
    data = read_optical_register(optical_register, version)
    if data is None or data['release']['kind'] != KIND:
        return None
    return data


def _base_release(optical_register, base_version):
    base_release = read_optical_register(optical_register, base_version)
    if base_release is None:
        raise PublishError('baseline_not_found')
    if base_release['release']['kind'] != 'dispatch':
        raise PublishError('baseline_not_dispatch')
    return base_release


def _current_version(optical_register):
    from .storage import version
    with optical_register.connection() as database:
        return version(database)
