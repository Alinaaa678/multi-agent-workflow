import { randomUUID } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const evaluate = (page, fn, ...args) => page.evaluate(`(${fn})(${args.map((arg) => JSON.stringify(arg)).join(',')})`);

async function waitFor(page, expression) {
  for (let attempt = 0; attempt < 70; attempt += 1) {
    const value = await page.evaluate(expression);
    if (value) return value;
    await sleep(100);
  }
  throw new Error(`浏览器等待超时：${expression}`);
}

const contains = (selector, text) => `document.querySelector(${JSON.stringify(selector)})?.textContent.includes(${JSON.stringify(text)})`;

async function click(page, selector, text) {
  const expression = `[...document.querySelectorAll(${JSON.stringify(selector)})].find(el => !el.disabled && el.textContent.trim() === ${JSON.stringify(text)})`;
  await waitFor(page, `Boolean(${expression})`);
  await page.evaluate(`${expression}.click()`);
}

async function fill(page, selector, value) {
  await evaluate(page, (sel, text) => {
    const element = document.querySelector(sel);
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), 'value').set.call(element, text);
    element.dispatchEvent(new Event(element instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }));
  }, selector, value);
}

function mockDiscussion() {
  const fetchReal = window.fetch;
  const discussions = new Map();
  window.fetch = async (input, options) => {
    const { pathname } = new URL(input, location.href);
    const method = options?.method ?? 'GET';
    if (pathname === '/api/runs' && method === 'POST') {
      const run = {
        run_id: `RUN-F-MOCK-${discussions.size + 1}`, stage: 'INTAKE', status: 'READY', round: 1,
        blackboard: { claims: [], objections: [], stances: [], open_questions: [] }, events: [],
      };
      discussions.set(run.run_id, { run, messages: [] });
      return Response.json({ run }, { status: 201 });
    }
    const item = discussions.get(pathname.split('/')[3]);
    if (!item) return fetchReal(input, options);
    const { run, messages } = item;
    if (pathname.endsWith('/messages')) return Response.json({ messages: [...messages].reverse() });
    if (pathname.endsWith('/roundtable')) {
      const { text, action, target_role, opponent_role, ref_id } = JSON.parse(options.body);
      const id = `MSG-${run.run_id}-${messages.length + 1}`;
      const message = { run_id: run.run_id, message_id: id, role: 'user', content: text, action, target_role, opponent_role, ref_id };
      messages.push(message);
      return Response.json({ queued: true, message_id: id, pending_count: messages.filter((item) => !item.consumed_at).length, message }, { status: 202 });
    }
    if (pathname.endsWith('/step')) {
      item.messages = messages.map((message) => {
        if (message.consumed_at) return message;
        run.events.push({ payload: { message_id: message.message_id, responses: [message.target_role ?? '质疑者', message.opponent_role]
          .filter(Boolean).map((role) => ({ role, reply: '圆桌测试回应' })) } });
        return { ...message, consumed_at: '2026-12-01T00:00:00Z', applied_to: 'BL-F' };
      });
      run.blackboard.claims = [{ claim_id: 'C001', role: '产品经理', content: '圆桌测试观点' }];
      run.stage = 'DIVERGE';
    }
    return Response.json({ run });
  };
}

function rejectFirstRoundtable() {
  const fetchReal = window.fetch;
  let reject = true;
  window.fetch = (input, options) => {
    if (reject && new URL(input, location.href).pathname.endsWith('/roundtable')) {
      reject = false;
      return Promise.resolve(Response.json({ error: '圆桌测试：暂时无法发送' }, { status: 422 }));
    }
    return fetchReal(input, options);
  };
}

function delayRoundtableReceipt() {
  const fetchReal = window.fetch;
  window.fetch = async (input, options) => {
    const response = await fetchReal(input, options);
    if (new URL(input, location.href).pathname.endsWith('/roundtable')
      && JSON.parse(options.body).text === '上一场讨论的迟到回执') {
      await new Promise((resolve) => { window.releaseRoundtableReceipt = resolve; });
    }
    return response;
  };
}

async function verifyRoundtable({ cdp, base, openPage, openStage, check, integration }) {
  console.log('\n[F-1 圆桌]');
  const scripts = integration ? [] : [mockDiscussion];
  scripts.push(rejectFirstRoundtable, delayRoundtableReceipt);
  const page = await openPage(cdp, base, scripts.map((fn) => `(${fn})();`).join('\n'));
  await click(page, '.source-switch button', '真实接口');
  await openStage(page, '项目总览');
  await fill(page, '#project-idea', '为学校设计失物招领工具，支持认领审核');
  await click(page, '.project-create-card button', '提交想法，创建项目');
  const input = 'textarea[aria-label="圆桌插话"]';
  await waitFor(page, `Boolean(document.querySelector('${input}'))`);
  await fill(page, input, '插话测试：请纳入隐私限制');
  await click(page, '.roundtable-composer button', '发送');
  await waitFor(page, contains('.roundtable-composer [role="alert"]', '暂时无法发送'));
  check(await page.evaluate(`document.querySelector('${input}').value.includes('隐私限制')`), '发送失败保留输入');
  await click(page, '.roundtable-composer button', '发送');
  await waitFor(page, contains('.roundtable-receipt', '下一阶段边界应用'));
  check(await page.evaluate(contains('.chat-log', '待应用')), '插话收到回执且立即显示待应用');

  await click(page, '.page-head-actions button', '推进一阶段');
  await waitFor(page, contains('.chat-log', '已应用'));
  if (integration) {
    await click(page, '.page-head-actions button', '推进一阶段');
    await waitFor(page, `Boolean(document.querySelectorAll('.chat-log .chat-msg').length > 3)`);
  }
  const actions = [
    ['点名发言', '技术架构师'], ['追问观点', '产品经理'],
    ['要求举证', '产品经理'], ['让两位 Agent 辩论', '技术架构师'],
  ];
  for (const [label, role] of actions) {
    await click(page, '.chat-tools button', label);
    await waitFor(page, `Boolean(document.querySelector('.roundtable-targets select'))`);
    await fill(page, '.roundtable-targets select', role);
    if (label === '让两位 Agent 辩论') await fill(page, '.roundtable-targets label:nth-child(2) select', '质疑者');
    if (label === '要求举证') {
      const refSelector = '.roundtable-targets label:nth-child(2) select';
      const ref = await waitFor(page, `document.querySelector('${refSelector}')?.options[1]?.value`);
      await fill(page, refSelector, ref);
    }
    await fill(page, input, `圆桌测试 ${label}`);
    await click(page, '.roundtable-composer button', '发送');
    await waitFor(page, contains('.chat-log', `圆桌测试 ${label}`));
  }
  await click(page, '.page-head-actions button', '推进一阶段');
  await waitFor(page, `!document.querySelector('.chat-log')?.textContent.includes('待应用')`);
  const debate = await evaluate(page, () => {
    const context = [...document.querySelectorAll('.chat-log > div')].find((item) => item.textContent.includes('圆桌测试 让两位 Agent 辩论'));
    return [...context.querySelectorAll(':scope > .chat-msg b')].map((name) => name.textContent);
  });
  check(debate.length === 3 && debate[1].includes('技术架构师') && debate[2].includes('质疑者'), '四项指令在阶段边界应用，辩论双方回复');

  await click(page, '.chat-tools button', '插话');
  await fill(page, input, '上一场讨论的迟到回执');
  await click(page, '.roundtable-composer button', '发送');
  await waitFor(page, 'Boolean(window.releaseRoundtableReceipt)');
  await openStage(page, '项目总览');
  await fill(page, '#project-idea', '创建第二场讨论以验证草稿隔离');
  await click(page, '.project-create-card button', '提交想法，创建项目');
  await waitFor(page, `document.querySelector('${input}')?.disabled === false`);
  await fill(page, input, '第二场讨论的新草稿');
  await page.evaluate('window.releaseRoundtableReceipt()');
  await sleep(200);
  check(await page.evaluate(`document.querySelector('${input}').value === '第二场讨论的新草稿'`), '上一场讨论的迟到回执保留当前草稿');
}

function mockPlan() {
  const fetchReal = window.fetch;
  const runId = 'TASK-F-MOCK';
  const tasks = ['T01', 'T02'].map((task_id) => ({ task_id, goal: task_id, depends_on: [], state: 'PENDING' }));
  const current = {
    run_id: runId, plan_id: 'PLAN-F-MOCK', plan_version: 'PLAN-F-v1', tasks, total: 2, completed: 0, status: 'READY',
    project_id: 'F', input_snapshot: 'sha256:mock', spec_version: 'v1', contract_version: 'v1',
  };
  window.fetch = (input, options) => {
    const { pathname } = new URL(input, location.href);
    if (pathname === `/api/task-runs/${runId}`) return Promise.resolve(Response.json({
      run: { ...current, deliverable_url: window.__showMockPreview ? `/preview/${runId}/` : undefined },
    }));
    if (pathname.endsWith(`/${runId}/dag`)) return Promise.resolve(Response.json({ dag: { nodes: [], edges: [] } }));
    if (pathname.endsWith(`/${runId}/events`)) return Promise.resolve(Response.json({ events: [] }));
    if (pathname === '/api/task-plans/PLAN-F-MOCK') {
      if (options?.method === 'PATCH') return Promise.resolve(Response.json({
        error: { code: 'REVISION_CONFLICT', message: '计划已更新到 v4', current_revision: 4 },
      }, { status: 409 }));
      return Promise.resolve(Response.json({ plan: { plan_id: current.plan_id, document: { revision: 1, tasks } } }));
    }
    return fetchReal(input, options);
  };
}

async function verifyPlan({ cdp, base, openPage, openStage, dragPointer, check, integration }) {
  console.log('\n[F-2 版本冲突与 F-5 交付预览]');
  const request = async (path, body) => {
    const response = await fetch(base + path, body && {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(JSON.stringify(result));
    return result;
  };
  let seed = null;
  if (integration) {
    const fixture = new URL('../../b01-spec-planner/docs/fixtures/lab-equipment-loan.spec.md', import.meta.url);
    const spec = (await readFile(fixture, 'utf8')).replace(
      'project_id: lab-equipment-loan', `project_id: task-f-${randomUUID().slice(0, 8)}`,
    );
    seed = await request('/api/task-runs/from-spec', { spec_text: spec });
  }
  const runId = seed?.run.run_id ?? 'TASK-F-MOCK';
  const planRoute = seed && '/api/task-plans/' + encodeURIComponent(seed.plan.plan_id);
  const roots = seed ? (await request(planRoute)).plan.document.tasks.filter((task) => task.depends_on.length === 0) : [];
  const [source = 'T01', target = 'T02', alternate = target] = roots.map((task) => task.task_id);
  const save = (page) => click(page, '.plan-view-switch button', '保存为新版本');
  const draft = async (destination, upstream = source) => {
    const page = await openPage(cdp, base, integration ? undefined : `(${mockPlan})();`);
    await page.send('Emulation.setDeviceMetricsOverride', { width: 3000, height: 3600, deviceScaleFactor: 1, mobile: false });
    await click(page, '.source-switch button', '真实接口');
    await fill(page, 'input[aria-label="任务运行编号"]', runId);
    await click(page, '.header-inputs button', '加载运行');
    await waitFor(page, `Boolean(document.querySelector('.react-flow__node[data-id="${destination}"]'))`);
    if (!integration) {
      await click(page, '.plan-edit-toolbar button', '新增任务');
      await fill(page, 'input[aria-label="新任务目标"]', '模拟未保存任务');
      await click(page, '.plan-edit-toolbar button', '确认新增');
      await waitFor(page, contains('.draft-badge', '未保存'));
      return page;
    }
    await sleep(600);
    const [from, to] = await evaluate(page, (parent, child) => [parent, child].map((id, index) => {
      const handle = document.querySelector(`.react-flow__node[data-id="${id}"] .react-flow__handle-${index ? 'left' : 'right'}`);
      const box = handle.getBoundingClientRect();
      return { x: box.left + box.width / 2, y: box.top + box.height / 2 };
    }), upstream, destination);
    await dragPointer(page, from, to);
    await waitFor(page, contains('.draft-badge', '未保存'));
    return page;
  };

  if (!integration) {
    const page = await draft(target);
    await save(page);
    await waitFor(page, contains('dialog[open]', '计划已更新到 v4，你的编辑基于 v1'));
    check(await page.evaluate('document.querySelector("dialog")?.contains(document.activeElement)'), 'v4 冲突弹窗接管键盘焦点');
    await click(page, 'dialog button', '放弃我的修改');
    await waitFor(page, '!document.querySelector(".draft-badge, dialog[open]")');
    await openStage(page, '成果交付');
    check(!await page.evaluate('Boolean(document.querySelector(".page-head-actions a"))'), '没有交付 URL 时隐藏入口');
    await page.evaluate('window.__showMockPreview = true');
    const url = await waitFor(page, 'document.querySelector(\'.page-head-actions a[target="_blank"]\')?.href');
    check(url === `${base}/preview/${runId}/`, '有交付 URL 时显示打开预览');
    return;
  }

  const first = await draft(target);
  const second = await draft(alternate, alternate === target ? target : source);
  await save(first);
  await waitFor(first, contains('.plan-view-switch', '已保存为 v2'));
  await save(second);
  await waitFor(second, contains('dialog[open]', '计划已更新到 v2，你的编辑基于 v1'));
  check(await second.evaluate(contains('.draft-badge', '未保存')), '真实双标签页冲突时保留草稿');
  if (alternate === target) throw new Error('真实测试规格需要三个独立任务');
  await click(second, 'dialog button', '基于最新版本重做');
  await waitFor(second, contains('.plan-view-switch', '已切换到 v2'));
  const edge = (destination) => `Boolean(document.querySelector('.react-flow__edge[data-id="${source}-${destination}"]'))`;
  await waitFor(second, `${edge(target)} && ${edge(alternate)}`);
  await save(second);
  await waitFor(second, contains('.plan-view-switch', '已保存为 v3'));
  const latest = (await request(`${planRoute}?latest=true`)).plan.document;
  check([target, alternate].every((id) => latest.tasks.find((task) => task.task_id === id).depends_on.includes(source)),
    '重新应用保留两次独立编辑并成功保存 v3');
  check((await request('/api/task-runs/' + runId)).run.plan_id === seed.plan.plan_id, '原运行仍关联旧计划');

  const previewRoot = process.env.B05_PREVIEW_TEST_ROOT;
  if (!previewRoot) throw new Error('请设置 B05_PREVIEW_TEST_ROOT 指向隔离的 B02 交付目录');
  const previewPath = join(previewRoot, runId);
  await mkdir(previewPath, { recursive: true });
  await writeFile(join(previewPath, 'index.html'), '<html lang="zh"><body>F5 preview test</body></html>');
  await waitFor(first, `fetch('/api/task-runs/${runId}').then(r => r.json()).then(({ run }) => Boolean(run.deliverable_url))`);
  await openStage(first, '成果交付');
  const href = await waitFor(first, 'document.querySelector(\'.page-head-actions a[target="_blank"]\')?.href');
  check(href === `${base}/preview/${runId}/`, '预览链接指向 B02 并在新标签打开');
  await first.send('Page.bringToFront');
  const { x, y } = await evaluate(first, () => {
    const box = document.querySelector('.page-head-actions a[target="_blank"]').getBoundingClientRect();
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  });
  await first.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
  await first.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
  for (let attempt = 0; attempt < 40; attempt += 1) {
    const { targetInfos: tabs } = await cdp.send('Target.getTargets');
    const target = tabs.find((tab) => tab.url === href);
    if (target) {
      const { sessionId } = await cdp.send('Target.attachToTarget', { targetId: target.targetId, flatten: true });
      await waitFor({ evaluate: (expression) => cdp.evaluate(expression, sessionId) }, contains('body', 'F5 preview test'));
      check(true, '实际点击新标签载入交付网页');
      return;
    }
    await sleep(100);
  }
  throw new Error('预览链接未打开新标签');
}

export async function verifyTaskF(options) {
  await verifyRoundtable(options);
  await verifyPlan(options);
}
