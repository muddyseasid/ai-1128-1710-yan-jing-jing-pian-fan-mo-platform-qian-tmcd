import {draw} from './data-visual.js';

const $ = id => document.getElementById(id);
const statusNames = {scheduled: '已安排', queued: '候补', held: '留置', retired: '整副停用'};
const reasons = {
  assigned:'通过规则校验', custody_locked:'原单处于保护期', missing_clearance:'签认依据未齐', missed_window:'作业时窗已过',
  requires_evidence:'读数待补查', budget_exhausted:'额度已满', area_limit:'片区额度已满', cohort_limit:'分类额度已满',
  unknown_or_sparse_cohort:'分类样本不足', insufficient_readings:'关键读数缺失', outlying_signals:'多项读数超出历史范围',
  local_baseline_better:'该类使用历史基线', baseline_better:'使用历史基线', holdout_too_small:'回验样本不足',
  edge_margin_after_refit:'新估偏心折算后边厚不足', rim_margin_shortage:'偏心修正后边厚余量不足',
};
const releaseKinds = {dispatch: '原签', receipt_withdrawal_review: '续用复核'};
const getReason = value => reasons[value] || (value?.startsWith('channel_exhausted') ? '专用渠道用满' : '按单据保护规则留置');
const format = n => typeof n === 'number' ? new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 2}).format(n) : '—';
let preview, picked, requestCount = 0, detailCount = 0;
let releases = [], releasePicked = null, continuation = null, receipts = [], continuationCount = 0;

function node(tag, text, cls){
  const element = document.createElement(tag);
  if(text != null) element.textContent = text;
  if(cls) element.className = cls;
  return element;
}

async function api(path, options){
  const result = await fetch(path, options);
  const data = await result.json();
  if(!result.ok){
    const messages = {register_changed:'登记台账已有新版本，请重算后复核。', plan_changed:'计划内容已更新，请重算。', nothing_to_publish:'当前计划没有可签发的单据。', invalid_operator:'请填写有效签发人。',
      baseline_not_found:'原签发版本不存在，请先从签发历史选择。', baseline_not_dispatch:'续用复核只能以原签发版本为基线。',
      withdrawal_targets_holdout:'回验样本不可撤回，避免泄漏到训练。', withdrawal_revision_mismatch:'撤回只认原单同修订，请核对单据修订。',
      withdrawal_not_in_training:'该单据不在训练窗内，无法撤回回执。', withdrawal_required:'请至少勾选一份训练回执。'};
    throw new Error(messages[data.detail] || (typeof data.detail === 'string' ? data.detail : '服务暂时无法处理此请求。'));
  }
  return data;
}

async function refreshHistory(){
  const history = await api('/api/releases?limit=20');
  releases = history.items;
  if(!releases.length && !$('history').childElementCount){
    $('history').replaceChildren(node('li', '台账里还没有签发版本，先登记一份原签。', 'empty'));
    $('history-note').textContent = '';
    return;
  }
  $('history').replaceChildren();
  for(const release of releases){
    const line = node('li');
    const button = node('button', null, 'history-entry');
    button.type = 'button';
    button.dataset.version = release.version;
    button.setAttribute('aria-pressed', String(release.version===releasePicked));
    const tag = node('span', releaseKinds[release.kind] || release.kind, `tag ${release.kind}`);
    const meta = node('span', null, 'meta');
    meta.append(node('strong', `V${release.version} · ${release.item_count} 张`),
      node('small', `${release.operator} · 额度 ${release.budget}`),
      node('small', release.baseline_version ? `基线 V${release.baseline_version} · ${release.issued_at.slice(0, 19).replace('T', ' ')}` : release.issued_at.slice(0, 19).replace('T', ' ')));
    button.append(tag, meta, node('span', release.replay ? '回放' : '已归档', 'tag'));
    button.addEventListener('click', () => pickRelease(release));
    line.append(button);
    $('history').append(line);
  }
  $('history-note').textContent = `台账 V${history.version}`;
}

function pickRelease(release){
  releasePicked = release.version;
  continuation = null;
  for(const button of $('history').querySelectorAll('.history-entry')) button.setAttribute('aria-pressed', String(Number(button.dataset.version)===releasePicked));
  $('continuation-publish').disabled = true;
  $('continuation-issued').textContent = '';
  if(release.kind !== 'dispatch'){
    $('continuation-view').replaceChildren(node('p', '续用清单只能以原签发版本为基线，请选择原签。'));
    $('continuation-preview').disabled = true;
    return;
  }
  $('continuation-view').replaceChildren(node('p', `已选原签 V${release.version}。勾选训练回执后生成续用清单。`));
  renderReceiptPicks();
}

async function loadReceipts(){
  receipts = (await api('/api/training-receipts')).rows;
  renderReceiptPicks();
}

function renderReceiptPicks(){
  const picks = $('withdrawal-picks');
  picks.replaceChildren();
  if(!releasePicked || !receipts.length){ $('continuation-preview').disabled = true; return; }
  const used = new Set((continuation?.plan?.withdrawals || []).map(item => `${item.key}:${item.revision}`));
  for(const receipt of receipts){
    const label = node('label');
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.value = `${receipt.key}:${receipt.revision}`;
    box.checked = used.has(box.value);
    box.addEventListener('change', () => { $('continuation-preview').disabled = !picks.querySelector('input:checked'); });
    label.append(box, node('span', `${receipt.key} · R${receipt.revision} · ${receipt.cohort} · 回执 ${format(receipt.receipt_value)}`));
    picks.append(label);
  }
  $('continuation-preview').disabled = !picks.querySelector('input:checked');
}

function withdrawalSelection(){
  return [...$('withdrawal-picks').querySelectorAll('input:checked')].map(box => {
    const [key, revision] = box.value.split(':');
    return {key, revision: Number(revision)};
  });
}

function renderContinuation(){
  if(!continuation){ return; }
  const {plan, document, review_key} = continuation;
  const view = node('div');
  const summary = node('dl');
  pair(summary, '基线版本', `V${plan.baseline_version}`);
  pair(summary, '撤回回执', `${plan.withdrawn} 份（原单同修订）`);
  pair(summary, '训练 / 回验', `${plan.retrained.training_before} → ${plan.retrained.training_after} / ${plan.retrained.holdout} 单`);
  pair(summary, '重训范围', `补值中心${plan.retrained.imputation_retrained ? '已' : '未'}重拟合 · 缩放${plan.retrained.scaling_retrained ? '已' : '未'}重拟合`);
  pair(summary, '泄漏检查', plan.leakage_guard.training_holdout_disjoint && plan.leakage_guard.withdrawn_out_of_holdout ? '训练与回验不相交' : '存在泄漏，禁止签发');
  const counts = plan.audit.counts;
  pair(summary, '去向合计', `已排 ${counts.scheduled} · 候补 ${counts.queued || 0} · 留置 ${counts.held || 0} · 停用 ${counts.retired || 0}`);
  pair(summary, '计划摘要', document.slice(0, 16) + '…');
  view.append(summary);
  if(plan.adjudications.length){
    const decisions = node('div');
    decisions.append(node('h3', '夹位争用裁决'));
    for(const decision of plan.adjudications){
      decisions.append(node('p', `${decision.slot}：占位 ${decision.awarded.join('、')}；候补 ${decision.waiting.join('、')}。依据：${decision.basis}。`));
    }
    view.append(decisions);
  }
  const table = node('table', null, 'continuation-table');
  const head = node('tr');
  for(const label of ['单据', '原签', '续用', '依据']) head.append(node('th', label));
  table.append(head);
  for(const row of plan.rows){
    const line = node('tr');
    const from = row.previous_status ? `${statusNames[row.previous_status]} · ${format(row.previous_forecast)}` : '—';
    const to = `${statusNames[row.status]} · ${format(row.forecast)}`;
    line.append(node('td', row.key), node('td', from), node('td', to), node('td', row.basis));
    table.append(line);
  }
  view.append(table);
  $('continuation-view').replaceChildren(view);
  $('continuation-publish').disabled = !plan.audit.counts.scheduled;
  $('continuation-publish').dataset.reviewKey = review_key;
}

async function previewContinuation(){
  if(!preview || !releasePicked) return;
  const withdrawals = withdrawalSelection();
  if(!withdrawals.length){ $('continuation-view').replaceChildren(node('p', '请至少勾选一份训练回执。')); return; }
  $('continuation-preview').disabled = true;
  $('continuation-issued').textContent = '正在重训…';
  const serial = ++continuationCount;
  try {
    const result = await api('/api/continuations/preview', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({baseline_version: releasePicked, withdrawals, budget: preview.plan.budget})});
    if(serial!==continuationCount) return;
    continuation = result;
    $('continuation-issued').textContent = '';
    renderContinuation();
    renderReceiptPicks();
  } catch(error){
    if(serial===continuationCount){ continuation = null; $('continuation-view').replaceChildren(node('p', error.message)); $('continuation-issued').textContent = ''; }
  } finally {
    if(serial===continuationCount) $('continuation-preview').disabled = !$('withdrawal-picks').querySelector('input:checked');
  }
}

async function publishContinuation(){
  if(!continuation) return;
  $('continuation-publish').disabled = true;
  $('continuation-issued').textContent = '正在登记…';
  try {
    const reply = await api('/api/continuations', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({baseline_version: continuation.plan.baseline_version, withdrawals: withdrawalSelection(),
        budget: continuation.plan.budget, document: continuation.document,
        expected_version: continuation.version, operator: $('continuation-operator').value.trim()})});
    $('continuation-issued').textContent = `${reply.replay ? '已登记复核版' : '续用复核已签发'} V${reply.version} · 基线 V${reply.baseline_version}`;
    $('message').textContent = '续用复核版已写入签发历史';
    continuation.version = reply.version;
    await refreshHistory();
    await refresh($('budget').value);
  } catch(error){
    $('continuation-issued').textContent = error.message;
  } finally {
    $('continuation-publish').disabled = !continuation?.plan?.audit?.counts?.scheduled;
  }
}

$('continuation-preview').addEventListener('click', previewContinuation);
$('withdrawal-form').addEventListener('submit', event => event.preventDefault());
$('continuation-sign').addEventListener('submit', event => { event.preventDefault(); publishContinuation(); });

function filtered(){
  if(!preview) return [];
  return preview.plan.rows.filter(row => $('filter').value === 'all' || $('filter').value === row.status);
}

function renderList(){
  const rows = filtered();
  $('list').replaceChildren();
  if(!rows.length) $('list').append(node('li', '当前筛选下没有单据。', 'empty'));
  for(const row of rows){
    const line = node('li');
    const button = node('button', null, 'ticket');
    button.type = 'button';
    button.dataset.key = row.key;
    button.setAttribute('aria-pressed', String(row.key===picked));
    const identity = node('span', null, 'object');
    identity.append(node('strong', row.key), node('small', row.cohort));
    button.append(identity, node('span', format(row.forecast), 'reading'), node('span', statusNames[row.status], `badge ${row.status}`));
    button.addEventListener('click', () => select(row.key));
    line.append(button);
    $('list').append(line);
  }
  $('shown').textContent = `${rows.length} 张`;
  draw($('plot'), rows, preview, select);
}

function pair(parent, label, value){
  parent.append(node('dt', label), node('dd', value));
}

async function select(key){
  const ticket = preview.plan.rows.find(row => row.key===key);
  if(!ticket) return;
  const serial = ++detailCount;
  picked = key;
  $('detail-key').textContent = key;
  $('detail').setAttribute('aria-busy', 'true');
  for(const button of $('list').querySelectorAll('button')) button.setAttribute('aria-pressed', String(button.dataset.key===key));
  try {
    const data = await api(`/api/tickets/${encodeURIComponent(key)}`);
    if(serial!==detailCount) return;
    const details = node('dl');
    pair(details, '片区 / 分类', `${data.area} · ${data.cohort}`);
    pair(details, statusNames[ticket.status], getReason(ticket.reason));
    pair(details, '作业约束', ticket.rule);
    pair(details, '需求量', `${ticket.demand} · ${ticket.costs.join(' / ')}`);
    pair(details, preview.target, `${format(ticket.forecast)} (${format(ticket.lower)}–${format(ticket.upper)})`);
    pair(details, '距截止', `${format(ticket.remaining_hours)} 小时`);
    pair(details, '单据修订', `R${data.evidence.revision}`);
    if(data.review.fallback) pair(details, '预测依据', getReason(data.review.fallback));
    for(const [label,value] of Object.entries(data.measurements)) pair(details, label, format(value));
    for(const item of data.indicators) pair(details, item.label, `${format(item.value)}${item.uses_imputation ? ' · 含补值' : ''}`);
    const proof = ticket.operational_evidence;
    if(Object.keys(proof.quantities).length) pair(details, proof.name, Object.values(proof.quantities).map(format).join(' / '));
    const biggest = data.estimator.effects[0];
    if(biggest) pair(details, '主要读数影响', `${biggest.signal} ${format(biggest.delta)}`);
    $('detail').replaceChildren(details);
  } catch(error){
    if(serial===detailCount) $('detail').replaceChildren(node('p', error.message));
  } finally {
    if(serial===detailCount) $('detail').setAttribute('aria-busy', 'false');
  }
}

function stats(){
  const {audit} = preview.plan;
  const counts = audit.counts;
  $('scheduled').textContent = counts.scheduled;
  $('queued').textContent = counts.queued;
  $('held').textContent = counts.held;
  $('spent').textContent = `${audit.spent} / ${audit.capacity}`;
  $('version').textContent = `登记 V${preview.version} · 回验 ${preview.backcheck.overall.count} 单`;
  $('csv').href = `/api/plan.csv?budget=${preview.plan.budget}`;
  $('publish').disabled = counts.scheduled===0;
  const review = node('dl');
  pair(review,'误差指标',preview.backcheck.metric);
  pair(review,'模型 / 历史基线',`${format(preview.backcheck.overall.model_loss)} / ${format(preview.backcheck.overall.baseline_loss)}`);
  pair(review,'历史高风险覆盖',`${preview.replay.model.exposed-preview.replay.model.missed} / ${preview.replay.model.exposed}`);
  preview.channels.forEach((channel,index) => pair(review,channel,`${audit.channels_used[index]} 已用 · ${audit.reserved[index]} 留储 · ${audit.channels_remaining[index]} 余量`));
  $('evidence').replaceChildren(review);
}

async function refresh(budget){
  const sequence = ++requestCount;
  ++detailCount;
  $('recalc').disabled = true;
  $('publish').disabled = true;
  $('message').textContent = '正在计算…';
  try {
    const result = await api(`/api/plan?budget=${budget}`);
    if(sequence!==requestCount) return;
    preview = result;
    $('message').textContent = `已按 ${preview.plan.budget} 额度计算`;
    stats();
    renderList();
    const key = filtered().find(row => row.key===picked)?.key || filtered()[0]?.key || preview.plan.rows[0]?.key;
    if(key) await select(key);
  } catch(error){
    if(sequence===requestCount) $('message').textContent = error.message;
  } finally {
    if(sequence===requestCount) $('recalc').disabled = false;
  }
}

$('plan-form').addEventListener('submit', event => {
  event.preventDefault();
  refresh($('budget').value);
});
$('filter').addEventListener('change', () => {
  renderList();
  const rows = filtered();
  if(rows.length && !rows.some(row => row.key===picked)) select(rows[0].key);
});
$('signature').addEventListener('submit', async event => {
  event.preventDefault();
  if(!preview) return;
  const requested = preview;
  $('publish').disabled = true;
  $('recalc').disabled = true;
  $('message').textContent = '正在登记…';
  try {
    const args = {budget: requested.plan.budget, expected_version: requested.version, document: requested.document, operator: $('operator').value.trim()};
    const reply = await api('/api/releases',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)});
    const saved = await api(`/api/releases/${reply.version}`);
    const state = await api('/healthz');
    if(saved.release.document!==requested.document) throw new Error('保存结果和预览校验码不一致。');
    preview.version = state.version;
    $('issued').textContent = `${reply.replay ? '已登记版本' : '签发成功'} V${reply.version} · ${reply.item_count} 张`;
    $('message').textContent = '签发记录已核对';
    stats();
    await refreshHistory();
  } catch(error){
    $('message').textContent = error.message;
  } finally {
    $('recalc').disabled = false;
    $('publish').disabled = preview.plan.audit.counts.scheduled===0;
  }
});
refresh($('budget').value);
refreshHistory().then(loadReceipts).catch(error => { $('message').textContent = error.message; });
