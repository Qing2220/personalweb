/* 门诊协同知识中枢前端交互层。
   职责：登录、视图切换、调用后端接口、按角色显隐按钮。权限的最终判定在后端，本文件的显隐只是体验。 */

const state = { token: sessionStorage.getItem('zw_token'), user: null, llmStatus: null };
const $ = (id) => document.getElementById(id);
const titles = { overview: '门诊总览', orders: '号源协同事件', wiki: '制度知识库', rag: '有依据的 RAG 问答', admin: '权限与审计' };
let toastTimer;

/* 轻提示。入参 message 文本；出参无；失败行为：无。 */
function toast(message) {
  $('toast').textContent = message;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3500);
}

/* 按参考站的信息架构统一门诊场景文案。入参无；出参无；静态节点不存在时静默跳过。 */
function polishWorkbenchCopy() {
  const setText = (selector, text) => {
    const node = document.querySelector(selector);
    if (node) node.textContent = text;
  };
  setText('.brand-light span:last-child', 'OUTPATIENT / TRIAGE OPERATIONS');

  const flow = document.querySelector('.story-flow');
  if (flow) {
    flow.innerHTML = ['号源核对', '制度检索', '双人确认'].map((label, i) => (i ? '<i></i>' : '') + '<span>' + label + '</span>').join('');
  }
  setText('.breadcrumb', '门诊协同 / 号源与分诊授权');
  setText('.sidebar-note b', '人工确认模式');
  setText('.sidebar-note p', '系统不自动改号源，不替代医疗分诊判断。');
  const note = document.querySelector('.sidebar-note');
  if (note && !note.querySelector('.status-dot')) note.insertAdjacentHTML('afterbegin', '<span class="status-dot"></span>');

  const heroTitle = document.querySelector('.hero-card h3');
  if (heroTitle) heroTitle.innerHTML = '先核对，再协作。<br>让每个号源判断都能回到制度依据。';
  setText('.orbit-core', '分诊');
  document.querySelectorAll('.hero-orbit > span').forEach((node, i) => {
    const labels = ['号源', '制度', '交接'];
    if (labels[i]) node.textContent = labels[i];
  });

  const process = document.querySelector('.process-list');
  if (process) {
    process.innerHTML = [
      ['01', '识别号源冲突', '比对预约平台、叫号系统与 HIS 的号源口径'],
      ['02', '检索授权制度', '返回制度编号、版本与原文依据'],
      ['03', '双人确认留痕', '科室与窗口分别确认，全程写入审计'],
    ].map(([num, title, desc]) => '<div><b>' + num + '</b><span><strong>' + title + '</strong><small>' + desc + '</small></span></div>').join('');
  }
  const rules = document.querySelector('.rule-list');
  if (rules) {
    rules.innerHTML = [
      '患者标识不得进入模型上下文与日志',
      '号源口径冲突时以 HIS 为准，禁止取平均值',
      '急诊信号直接引导急诊，模型不构成诊断',
      '无引用、低置信或越界问题时明确拒答',
    ].map((text) => '<li>' + text + '</li>').join('');
  }
  document.querySelectorAll('[data-go="wiki"]').forEach((button) => { button.textContent = '查看全部制度规范 →'; });

  const suggestions = document.querySelectorAll('.suggestions button');
  const questions = [
    '号源已取消但平台未通知，怎么办？',
    '跨院区预约能否直接重新挂号？',
    '过号患者返回还能补原号吗？',
    '加号只有医生口头同意，能否生效？',
  ];
  suggestions.forEach((button, i) => { if (questions[i]) button.textContent = questions[i]; });
}

/* 统一请求封装。入参 path 路径与 options 配置；出参 JSON 数据；失败抛错并在 401 时退回登录。
   令牌必须放 query：线上反向代理会剥掉自定义请求头 X-Access-Token，只传 header 会 401。 */
async function api(path, options = {}) {
  let url = path;
  if (state.token) {
    url += (path.includes('?') ? '&' : '?') + 'access_token=' + encodeURIComponent(state.token);
  }
  const response = await fetch(url, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(state.token ? { 'X-Access-Token': state.token } : {}), ...(options.headers || {}) },
  });
  if (response.status === 401) { logout(); throw new Error('登录状态已失效，请重新登录'); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || '请求失败，请稍后重试');
  return data;
}

/* HTML 转义，防止知识库内容注入。入参任意值；出参转义后的字符串。 */
function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/* 登录。入参 username/password；出参无；失败在页面显示错误。 */
async function login(username, password) {
  try {
    const data = await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ username, password }) });
    state.token = data.access_token;
    state.user = data.user;
    sessionStorage.setItem('zw_token', state.token);
    $('login-view').hidden = true;
    $('app-view').hidden = false;
    $('user-name').textContent = data.user.name;
    $('user-role').textContent = data.user.organization + ' · ' + data.user.role_label;
    polishWorkbenchCopy();
    applyPermissions(data.user.role);
    await loadOverview();
    showView('overview');
  } catch (error) { $('login-error').textContent = error.message; }
}

/* 按角色显隐按钮——体验层，后端仍会再次校验。入参 role 字符串；出参无。 */
function applyPermissions(role) {
  const canWiki = ['admin', 'manager', 'dispatcher'].includes(role);
  $('new-wiki').hidden = !canWiki;
}

/* 退出登录。入参无；出参无；失败行为：本地令牌清除即退回。 */
function logout() {
  if (state.token) api('/api/auth/logout', { method: 'POST' }).catch(() => {});
  sessionStorage.removeItem('zw_token');
  state.token = null;
  state.user = null;
  $('app-view').hidden = true;
  $('login-view').hidden = false;
  $('login-error').textContent = '';
}

/* 切换视图。入参 name 视图名；出参无；失败行为：未知名称不切换。 */
function showView(name) {
  if (!titles[name]) return;
  document.querySelectorAll('.view').forEach((v) => { v.hidden = v.id !== 'view-' + name; });
  document.querySelectorAll('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.view === name));
  $('page-title').textContent = titles[name];
  if (name === 'overview') loadOverview();
  if (name === 'orders') loadOrders();
  if (name === 'wiki') loadWiki();
  if (name === 'admin') loadAdmin();
}

/* 加载总览。入参无；出参无；失败提示 toast。 */
async function loadOverview() {
  try {
    const data = await api('/api/dashboard');
    $('overview-notice').textContent = data.notice;
    const metrics = [
      ['号源协同事件', data.metrics.orders, '合成场景，仅用于演练'],
      ['待核对 / 待确认', data.metrics.pending, '需要岗位人员跟进'],
      ['授权制度条目', data.metrics.wiki, '带编号的可追溯依据'],
      ['累计审计记录', data.metrics.audit, '登录、检索与人工动作'],
    ];
    $('metrics').innerHTML = metrics.map(([label, value, note]) => `<article class="metric-card"><small>${label}</small><strong>${value}</strong><span>${note}</span></article>`).join('');
    state.llmStatus = data.llm || null;
    const llm = data.llm || {};
    $('llm-mode').textContent = llm.configured
      ? '本地模型已就绪 · ' + (llm.model || '')
      : (llm.enabled ? '本地模型未就绪 · 已回退草稿' : '草稿模式 · 本地模型未启用');
    const llmNote = $('llm-note');
    if (llmNote) llmNote.textContent = llm.message || '';
  } catch (error) { toast(error.message); }
}

/* 加载协作事件表格。入参无；出参无；失败提示 toast。 */
async function loadOrders() {
  try {
    const orders = await api('/api/orders');
    const role = state.user.role;
    const canDepartment = ['admin', 'manager', 'dispatcher', 'doctor'].includes(role);
    const canFront = ['admin', 'manager', 'dispatcher', 'guide'].includes(role);
    $('orders-body').innerHTML = orders.map((o) => `<tr>
      <td><strong>${escapeHtml(o.id)}</strong><small>${escapeHtml(o.campus)} · ${escapeHtml(o.clinic)}<br>患者 ${escapeHtml(o.patient)} · 已脱敏</small></td>
      <td><strong>${escapeHtml(o.slot_state)}</strong><small>${escapeHtml(o.source)}<br>${escapeHtml(o.note)}</small></td>
      <td class="${o.risk ? 'risk-text' : ''}">${escapeHtml(o.risk)}</td>
      <td><span class="order-status ${o.status === '已交接' ? 'done' : ''}">${escapeHtml(o.status)}</span><small>科室 ${o.department_confirmed ? '已确认' : '未确认'} / 窗口 ${o.front_confirmed ? '已确认' : '未确认'}</small></td>
      <td><div class="confirm-actions">${canDepartment ? `<button data-confirm="${o.id}" data-side="department" ${o.department_confirmed ? 'disabled' : ''}>科室确认</button>` : ''}${canFront ? `<button data-confirm="${o.id}" data-side="front" ${o.front_confirmed ? 'disabled' : ''}>窗口确认</button>` : ''}</div></td>
    </tr>`).join('');
  } catch (error) { toast(error.message); }
}

/* 提交人工确认。入参 eventId 事件号与 side 确认方；出参无；失败提示。 */
async function confirmOrder(eventId, side) {
  try {
    const label = side === 'department' ? '科室' : '窗口';
    const result = await api('/api/orders/' + encodeURIComponent(eventId) + '/confirm', {
      method: 'POST', body: JSON.stringify({ side, note: label + '已在演示中完成人工核对' }),
    });
    toast(result.message);
    loadOrders();
  } catch (error) { toast(error.message); }
}

/* 加载知识库。入参无；出参无；失败提示。 */
async function loadWiki() {
  try {
    const query = encodeURIComponent($('wiki-search').value.trim());
    const items = await api('/api/wiki' + (query ? '?q=' + query : ''));
    $('wiki-grid').innerHTML = items.map((doc) => `<article class="wiki-card">
      <div class="wiki-meta"><span>${escapeHtml(doc.category)}</span><small>${escapeHtml(doc.version)}</small></div>
      <h3>${escapeHtml(doc.title)}</h3><p>${escapeHtml(doc.content)}</p>
      <div class="wiki-footer"><span>${escapeHtml(doc.id)} · ${doc.visibility === 'management' ? '管理层' : '组织全员'} · ${escapeHtml(doc.updated_by)}</span><button class="text-button ask-from-wiki" data-ask="${escapeHtml(doc.title)}">据此提问 →</button></div>
    </article>`).join('') || '<div class="panel empty-state"><h3>未找到匹配知识</h3><p>请更换关键词，或由知识负责人补充材料。</p></div>';
  } catch (error) { toast(error.message); }
}

/* 打开新建知识弹窗。入参无；出参无；失败行为无。 */
function openWikiDialog() {
  $('wiki-form').reset();
  $('wiki-id').value = '';
  $('wiki-category').value = '协作规则';
  $('wiki-version').value = 'v1.0';
  $('dialog-title').textContent = '新建知识条目';
  $('wiki-dialog').showModal();
}

/* 保存知识条目。入参 event 表单事件；出参无；失败提示。 */
async function saveWiki(event) {
  event.preventDefault();
  const payload = {
    title: $('wiki-title').value, category: $('wiki-category').value,
    version: $('wiki-version').value, visibility: $('wiki-visibility').value,
    content: $('wiki-content').value,
  };
  try {
    const id = $('wiki-id').value;
    const result = await api(id ? '/api/wiki/' + encodeURIComponent(id) : '/api/wiki', {
      method: id ? 'PUT' : 'POST', body: JSON.stringify(payload),
    });
    $('wiki-dialog').close();
    toast(result.message);
    loadWiki();
  } catch (error) { toast(error.message); }
}

/* 发起 RAG 问答。入参无；出参无；回答由后端实时生成，非预设问答。 */
async function ask() {
  const question = $('rag-question').value.trim();
  if (question.length < 2) return toast('请先输入要核对的问题');
  $('ask-btn').disabled = true;
  $('ask-btn').textContent = '正在检索与生成…';
  $('answer-mode').textContent = '正在读取授权知识';
  try {
    const data = await api('/api/rag/query', { method: 'POST', body: JSON.stringify({ question, top_k: 3 }) });
    $('rag-answer').className = 'answer-content';
    $('rag-answer').textContent = data.answer;
    const modelName = (state.llmStatus && state.llmStatus.model) ? ' · ' + state.llmStatus.model : '';
    $('answer-mode').textContent = data.mode === 'external_llm'
      ? '本地模型' + modelName + ' · 基于引用生成'
      : '检索增强草稿 · 未调用外部模型';
    const boundary = data.boundary ? `<p class="answer-boundary">${escapeHtml(data.boundary)}</p>` : '';
    $('citations').innerHTML = (data.warning ? `<p class="answer-warning">${escapeHtml(data.warning)}</p>` : '') + boundary +
      '<div class="citation-list"><p>CITATIONS / 引用来源</p>' +
      (data.citations.map((c) => `<div class="citation"><b>[${escapeHtml(c.id)}] ${escapeHtml(c.title)}</b> · ${escapeHtml(c.version)} · 相关度 ${c.score}<small>${escapeHtml(c.excerpt)}</small></div>`).join('') || '<div class="citation">无可用引用，已明确拒答。</div>') +
      '</div>';
  } catch (error) { toast(error.message); }
  finally { $('ask-btn').disabled = false; $('ask-btn').textContent = '生成有引用的回答'; }
}

/* 加载权限与审计。入参无；出参无；越权时显示提示，不渲染数据表。 */
async function loadAdmin() {
  const role = state.user.role;
  const allowed = ['admin', 'manager', 'compliance'].includes(role);
  $('access-denied').hidden = allowed;
  $('audit-section').hidden = !allowed;
  $('users-section').hidden = role !== 'admin';
  if (!allowed) return;
  try {
    const audits = await api('/api/audit');
    $('audit-body').innerHTML = audits.map((row) => `<tr><td>${escapeHtml(String(row.created_at).replace('T', ' ').slice(0, 19))}</td><td>${escapeHtml(row.actor)}</td><td>${escapeHtml(row.action)}</td><td>${escapeHtml(row.target)}</td><td>${escapeHtml(row.detail)}</td></tr>`).join('') || '<tr><td colspan="5">暂无审计记录</td></tr>';
    if (role === 'admin') {
      const users = await api('/api/admin/users');
      $('users-body').innerHTML = users.map((u) => `<tr><td><strong>${escapeHtml(u.name)}</strong></td><td>${escapeHtml(u.username)}</td><td>${escapeHtml(u.role_label || u.role)}</td><td>${escapeHtml(u.organization)}</td><td>${u.active ? '启用' : '停用'}</td></tr>`).join('') || '<tr><td colspan="5">暂无用户记录</td></tr>';
    }
  } catch (error) { toast(error.message); }
}

/* 事件绑定。入口：登录表单、演示账号、导航、刷新、确认、知识库、问答。 */
$('login-form').addEventListener('submit', (e) => { e.preventDefault(); login($('username').value.trim(), $('password').value); });
document.querySelectorAll('[data-account]').forEach((b) => b.addEventListener('click', () => { $('username').value = b.dataset.account; $('password').value = b.dataset.password; login(b.dataset.account, b.dataset.password); }));
document.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => showView(b.dataset.view)));
document.querySelectorAll('[data-go]').forEach((b) => b.addEventListener('click', () => showView(b.dataset.go)));
document.querySelectorAll('[data-refresh]').forEach((b) => b.addEventListener('click', () => b.dataset.refresh === 'orders' ? loadOrders() : loadAdmin()));
$('orders-body').addEventListener('click', (e) => { const btn = e.target.closest('[data-confirm]'); if (btn && !btn.disabled) confirmOrder(btn.dataset.confirm, btn.dataset.side); });
$('logout').addEventListener('click', logout);
$('wiki-search-btn').addEventListener('click', loadWiki);
$('wiki-search').addEventListener('keydown', (e) => { if (e.key === 'Enter') loadWiki(); });
$('wiki-grid').addEventListener('click', (e) => {
  const button = e.target.closest('[data-ask]');
  if (!button) return;
  $('rag-question').value = '请依据《' + button.dataset.ask + '》说明处理方式与边界';
  showView('rag');
  ask();
});
$('new-wiki').addEventListener('click', openWikiDialog);
$('close-dialog').addEventListener('click', () => $('wiki-dialog').close());
$('wiki-form').addEventListener('submit', saveWiki);
$('ask-btn').addEventListener('click', ask);
document.querySelectorAll('.suggestions button').forEach((b) => b.addEventListener('click', () => { $('rag-question').value = b.textContent; ask(); }));

/* 会话恢复：页面刷新后若 sessionStorage 有令牌，取用户信息并回到工作台。 */
if (state.token) {
  api('/api/auth/me').then((user) => {
    state.user = user;
    $('login-view').hidden = true;
    $('app-view').hidden = false;
    $('user-name').textContent = user.name;
    $('user-role').textContent = user.organization + ' · ' + user.role_label;
    polishWorkbenchCopy();
    applyPermissions(user.role);
    showView('overview');
  }).catch(() => logout());
}
