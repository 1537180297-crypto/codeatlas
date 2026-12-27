const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');

function loadMap(extra = {}) {
  const src = fs.readFileSync('map.js', 'utf8');
  assert.equal(/\.innerHTML\b/.test(src), false, 'map.js 严禁使用 innerHTML');
  assert.equal(/\bscrollIntoView\b/.test(src), false, 'map.js 严禁调用 scrollIntoView 抢占外层页面滚动');
  const ctx = { ...extra };
  vm.runInNewContext(src, ctx);
  return ctx.CodeAtlasMap;
}

function makeFakeDom() {
  const elements = new Map();
  function makeEl(tag = 'div') {
    const el = {
      tag, textContent: '', className: '', hidden: false, disabled: false,
      dataset: {}, attrs: {}, children: [], listeners: {},
      classList: {
        set: new Set(),
        toggle(k, on) { if (on) this.set.add(k); else this.set.delete(k); },
        contains(k) { return this.set.has(k); },
      },
      setAttribute(k, v) { this.attrs[k] = String(v); },
      append(...xs) { this.children.push(...xs); },
      replaceChildren(...xs) { this.children = [...xs]; },
      addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
      click() {
        if (typeof this.onclick === 'function') this.onclick();
        for (const fn of this.listeners.click || []) fn();
      },
      querySelector() { return null; },
      scrollIntoView() {},
    };
    return el;
  }
  const ids = [
    'stage1', 'workspaceSplit', 'atlasMapPanel', 'atlasMapSvg', 'mapUpstream', 'mapModeBadge',
    'walkthroughPanel', 'walkthroughBody', 'wtStepNav', 'wtStepMeter', 'wtPrevStep', 'wtNextStep',
    'wtModeToggle', 'player', 'staticSimPanel', 'staticSimInfo', 'staticSimMeter',
    'staticSimPrev', 'staticSimNext', 'staticSimCond', 'staticSimReset', 'staticSimBranch',
    'stage4', 'stage4Back2', 'stage4Back3', 'advancedTools', 'toggleAdvanced', 'walkthroughSaved',
  ];
  for (const id of ids) elements.set(id, makeEl('div'));
  const navBtns = [1, 2, 3, 4].map((n) => {
    const b = makeEl('button');
    b.dataset.step = String(n);
    return b;
  });
  return {
    elements, navBtns, makeEl,
    document: {
      createElement: makeEl,
      createElementNS: (_ns, tag) => makeEl(tag),
      getElementById: (id) => elements.get(id) || null,
      querySelectorAll: (sel) => (sel === '.step-nav button' ? navBtns : []),
      querySelector: (sel) => {
        if (sel === '.step-nav button[data-step="3"]') return navBtns[2];
        if (sel === '#walkthroughSaved button') return elements.get('walkthroughSaved').children[0] || null;
        return null;
      },
    },
  };
}

test('buildModel：正确区分确定调用实线、跨语言桥接虚线、回调候选与实测路径高亮', () => {
  const api = loadMap();
  const graph = {
    nodes: [
      { id: 'a.py:1:1', name: 'entry', qualname: 'entry', file: 'a.py', line: 1 },
      { id: 'a.py:10:1', name: 'parse', qualname: 'parse', file: 'a.py', line: 10 },
      { id: 'b.py:20:1', name: 'show_help', qualname: 'show_help', file: 'b.py', line: 20 },
      { id: 'c.rs:30:1', name: 'translate_texts', qualname: 'translate_texts', file: 'c.rs', line: 30 },
    ],
    edges: [{ source: 'a.py:1:1', target: 'a.py:10:1', line: 3 }],
    sites: [{
      site_id: 'a.py:12:5-12:20', caller_id: 'a.py:10:1', file: 'a.py', line: 12,
      expression: 'cb(ctx)', status: 'candidate', candidates: ['b.py:20:1'],
    }],
  };
  const wt = {
    feature_name: '测试功能',
    bridges: [{ from_file: 'b.py', from_line: 25, command: 'translate_texts', to_file: 'c.rs', to_line: 30 }],
    steps: [
      { step_id: 'step-01', role: '入口', title: '命令入口', kind: 'fact', node_id: 'a.py:1:1', refs: [{ file: 'a.py', line: 1 }] },
      { step_id: 'step-02', role: '参数解析', title: '解析参数', kind: 'fact', node_id: 'a.py:10:1', refs: [{ file: 'a.py', line: 10 }] },
      { step_id: 'step-03', role: '关键判断', title: '帮助判断', kind: 'hypothesis', node_id: 'b.py:20:1',
        condition_refs: [{ file: 'b.py', line: 22 }], refs: [{ file: 'b.py', line: 20 }] },
      { step_id: 'step-04', role: '核心处理', title: 'Rust 翻译', kind: 'hypothesis', node_id: 'c.rs:30:1', refs: [{ file: 'c.rs', line: 30 }] },
    ],
  };

  const staticModel = api.buildModel(graph, wt, { events: [], cursor: -1 });
  assert.equal(staticModel.hasRuntime, false);
  assert.equal(staticModel.nodes.length, 4);
  assert.equal(staticModel.nodes[2].hasCondition, true);
  assert.deepEqual([...staticModel.edges.map((e) => e.kind)], ['direct', 'indirect', 'bridge']);
  assert.equal(staticModel.edges.every((e) => !e.observed), true);

  const events = [
    { seq: 1, node: 'a.py:1:1', file: 'a.py', line: 1, frame_id: 1, parent_frame_id: null },
    { seq: 2, node: 'a.py:10:1', file: 'a.py', line: 10, frame_id: 2, parent_frame_id: 1 },
  ];
  const liveModel = api.buildModel(graph, wt, { events, cursor: 1 });
  assert.equal(liveModel.hasRuntime, true);
  assert.equal(liveModel.nodes[0].visited, true);
  assert.equal(liveModel.nodes[1].active, true);
  assert.equal(liveModel.nodes[2].visited, false);
  assert.equal(liveModel.edges[0].observed, true);
  assert.equal(liveModel.edges[0].observedKind, 'direct_call');
  assert.equal(liveModel.edges[1].observed, false);
});

test('BUG-01：goStep 绝不自动点击已缓存讲解胶囊，避免在线首次进入打断预览序号', () => {
  const dom = makeFakeDom();
  let pillClicked = 0;
  const pill = dom.makeEl('button');
  pill.onclick = () => { pillClicked++; };
  dom.elements.get('walkthroughSaved').append(pill);

  const api = loadMap({ document: dom.document, g: { snapshot_id: 's1', nodes: [], edges: [], sites: [], sources: {} } });
  api.goStep(2);
  api.goStep(3);
  assert.equal(pillClicked, 0);
  assert.equal(api.getState().step, 3);
});

test('BUG-02（单测）：禁止同函数/±2行误标未执行分支、共享事件唯一 active、实测边须有调用帧证据', () => {
  const api = loadMap();
  const graph = {
    nodes: [{ id: 'p.py:10:1', name: 'parse', qualname: 'parse', file: 'p.py', line: 10 }],
    edges: [], sites: [],
  };
  const wt = {
    feature_name: '选项解析',
    steps: [
      {
        step_id: 'step-01', role: '调度派发', title: '正常选项分支', kind: 'fact', node_id: 'p.py:10:1',
        primary_ref: { file: 'p.py', line: 12 },
        refs: [{ file: 'p.py', line: 12, run_id: 'run-ok', scenario_id: 'run-ok/1', seq: 10 }],
      },
      {
        step_id: 'step-02', role: '结果输出', title: '未知选项报错分支', kind: 'fact', node_id: 'p.py:10:1',
        primary_ref: { file: 'p.py', line: 13, run_id: 'run-err', scenario_id: 'run-err/1', seq: 20 },
        refs: [
          { file: 'p.py', line: 12, run_id: 'run-err', scenario_id: 'run-err/1', seq: 19 },
          { file: 'p.py', line: 13, run_id: 'run-err', scenario_id: 'run-err/1', seq: 20 },
        ],
      },
      {
        step_id: 'step-03', role: '收尾', title: '共享事件节点', kind: 'fact', node_id: 'p.py:10:1',
        primary_ref: { file: 'p.py', line: 14 },
        refs: [{ file: 'p.py', line: 13, run_id: 'run-err', scenario_id: 'run-err/1', seq: 20 }],
      },
      {
        step_id: 'step-04', role: '无关帧', title: '无关调用帧节点', kind: 'fact', node_id: 'p.py:10:1',
        primary_ref: { file: 'p.py', line: 15 },
        refs: [{ file: 'p.py', line: 15, run_id: 'run-err', scenario_id: 'run-err/1', seq: 25 }],
      },
    ],
  };

  // 正常场景 run-ok：仅执行 line 12（与 line 13 差 1 行且同 node_id），绝不能误标 step-02
  const okRun = { run_id: 'run-ok', scenario_id: 'run-ok/1' };
  const okEvents = [{ seq: 10, run_id: 'run-ok', scenario_id: 'run-ok/1', node: 'p.py:10:1', file: 'p.py', line: 12, frame_id: 5, parent_frame_id: 1 }];
  const okModel = api.buildModel(graph, wt, { run: okRun, events: okEvents, cursor: 0 });
  assert.equal(okModel.nodes[0].visited, true);
  assert.equal(okModel.nodes[0].active, true);
  assert.equal(okModel.nodes[1].visited, false);
  assert.equal(okModel.nodes[1].active, false);
  assert.equal(okModel.edges[0].observed, false);

  // 报错场景 run-err：seq 20 同时被 step-02 和 step-03 引用，但只能有 1 个 active（step-02 的 primary_ref 精确命中 seq 20）
  // 且 step-03（frame 7）与 step-04（frame 99, parent 88）无调用帧证据，边不得伪造为实测调用边
  const errRun = { run_id: 'run-err', scenario_id: 'run-err/1' };
  const errEvents = [
    { seq: 19, run_id: 'run-err', scenario_id: 'run-err/1', node: 'p.py:10:1', file: 'p.py', line: 12, frame_id: 7, parent_frame_id: 1 },
    { seq: 20, run_id: 'run-err', scenario_id: 'run-err/1', node: 'p.py:10:1', file: 'p.py', line: 13, frame_id: 7, parent_frame_id: 1 },
    { seq: 25, run_id: 'run-err', scenario_id: 'run-err/1', node: 'p.py:10:1', file: 'p.py', line: 15, frame_id: 99, parent_frame_id: 88 },
  ];
  const errModelAt20 = api.buildModel(graph, wt, { run: errRun, events: errEvents, cursor: 1 });
  assert.equal(errModelAt20.nodes[0].visited, false);
  assert.equal(errModelAt20.nodes.filter((n) => n.active).length, 1);
  assert.equal(errModelAt20.nodes[1].active, true);
  assert.equal(errModelAt20.nodes[2].active, false);
  const errModelAt25 = api.buildModel(graph, wt, { run: errRun, events: errEvents, cursor: 2 });
  assert.equal(errModelAt25.nodes[2].visited, true);
  assert.equal(errModelAt25.nodes[3].visited, true);
  assert.equal(errModelAt25.edges[2].observed, false);
});

test('BUG-02（Click DeepSeek + GLM 真实缓存）：全场景零误标、任意事件最多 1 个当前执行、实测边有帧证据', () => {
  const clickPath = 'reports/web/c-greet/atlas.json';
  if (!fs.existsSync(clickPath)) return;
  const click = JSON.parse(fs.readFileSync(clickPath, 'utf8'));
  const api = loadMap();
  const wts = Object.values(click.walkthroughs || {});
  assert.ok(wts.some((w) => w.profile === 'deepseek'), '应包含 DeepSeek 缓存');
  assert.ok(wts.some((w) => w.profile === 'openkodo'), '应包含 GLM 缓存');

  for (const wt of wts) {
    for (const run of click.runs || []) {
      const evs = (click.events || []).filter((e) => e.run_id === run.run_id && e.scenario_id === run.scenario_id);
      const fullModel = api.buildModel(click, wt, { run, events: evs, cursor: evs.length - 1 });
      // 任何仅引用其他运行事件的步骤（本运行 0 条精确事件引用）绝不得误标为 visited
      for (const [i, st] of (wt.steps || []).entries()) {
        const allEvRefs = [st.primary_ref, ...(st.refs || [])].filter((r) => r && r.seq != null);
        if (!allEvRefs.length) continue;
        const hasThisRun = allEvRefs.some((r) => (!r.run_id || r.run_id === run.run_id) && (!r.scenario_id || r.scenario_id === run.scenario_id));
        if (!hasThisRun) {
          assert.equal(fullModel.nodes[i].visited, false, `${wt.profile}/${wt.feature_name} 在 ${run.example?.label} 误标了未执行步骤 ${st.step_id}`);
        }
      }
      // 任意已标 observed 的边必须具备明确帧证据类型
      for (const edge of fullModel.edges) {
        if (edge.observed) assert.ok(['direct_call', 'stack_call', 'same_frame'].includes(edge.observedKind));
      }
      // 抽样及全部事件游标下，同一时刻最多只能有 1 个 active 节点
      const stepStride = Math.max(1, Math.floor(evs.length / 40));
      const seqSet = new Set();
      for (const st of wt.steps || []) for (const r of [st.primary_ref, ...(st.refs || [])]) if (r?.seq != null) seqSet.add(r.seq);
      for (let c = 0; c < evs.length; c++) {
        if (c % stepStride !== 0 && !seqSet.has(evs[c].seq)) continue;
        const m = api.buildModel(click, wt, { run, events: evs, cursor: c });
        assert.ok(m.nodes.filter((n) => n.active).length <= 1, `${wt.profile} seq#${evs[c].seq} 出现多个 active 节点`);
      }
    }
  }
});

test('BUG-03：切换地图节点先压入旧地图状态进返回栈再更新，切入第 ③ 步立即对齐源码', () => {
  const dom = makeFakeDom();
  const trail = [];
  const jumps = [];
  let syncCalls = 0;
  let api;
  const g = {
    snapshot_id: 's1', nodes: [], edges: [], sites: [],
    sources: { 'jobs.ts': 'a\nb\nc\nd\ne\n' },
  };
  api = loadMap({
    document: dom.document,
    g,
    index: new Map(),
    sites: new Map(),
    show: (n, line) => {
      trail.push({ mapState: api.getState(), target: `${n.file}:${line}` });
      jumps.push(`${n.file}:${line}`);
    },
    __atlasPlayback: () => ({ run: null, events: [], cursor: -1, sync: () => { syncCalls++; } }),
  });

  const wt = {
    feature_name: '翻译',
    steps: [
      { step_id: 'step-01', role: '入口', title: '一', kind: 'fact', primary_ref: { snapshot_id: 's1', file: 'jobs.ts', line: 1 }, refs: [] },
      { step_id: 'step-02', role: '处理', title: '二', kind: 'fact', primary_ref: { snapshot_id: 's1', file: 'jobs.ts', line: 3 }, refs: [] },
      { step_id: 'step-03', role: '输出', title: '三', kind: 'fact', primary_ref: { snapshot_id: 's1', file: 'jobs.ts', line: 5 }, refs: [] },
    ],
  };
  api.setWalkthrough(wt, { autoJump: true, jumpFirst: true });
  api.selectStepNode(1, true);
  assert.equal(api.getState().selectedIdx, 1);
  // 从步骤 2 跳到步骤 3 时，show() 内部 remember 捕获的必须是旧的 selectedIdx === 1
  trail.length = 0;
  api.selectStepNode(2, true);
  assert.equal(trail[0].mapState.selectedIdx, 1);
  assert.equal(trail[0].target, 'jobs.ts:5');
  assert.equal(api.getState().selectedIdx, 2);

  // 切入第 ③ 步静态推演（simIdx=0），必须先同步源码到 jobs.ts:1 且在返回栈中保留旧 step=2
  trail.length = 0;
  api.goStep(3);
  assert.equal(trail[0].mapState.step, 2);
  assert.equal(jumps.at(-1), 'jobs.ts:1');
  assert.equal(api.getState().step, 3);

  // 恢复旧状态不会触发额外源码覆盖
  const before = jumps.length;
  api.restoreState(trail[0].mapState);
  assert.equal(api.getState().step, 2);
  assert.equal(api.getState().selectedIdx, 2);
  assert.equal(jumps.length, before);

  // 真实回放切入第 ③ 步时调用 playback.sync(true)
  api.setPlayback({ run_id: 'r1', scenario_id: 'r1/1' }, [{ seq: 1, file: 'jobs.ts', line: 1 }], 0);
  api.goStep(3);
  assert.equal(syncCalls, 1);
});

test('BUG-04：revealSource 切出可见源码区，离线无缓存卡片跳转 bf.anchor 且文案明确', async () => {
  const dom = makeFakeDom();
  const api = loadMap({ document: dom.document, g: { snapshot_id: 's1', nodes: [], edges: [], sites: [], sources: {} } });
  assert.equal(api.getState().step, 1);
  api.revealSource(true);
  assert.equal(api.getState().step, 2);
  assert.equal(dom.elements.get('workspaceSplit').hidden, false);
  assert.equal(dom.elements.get('advancedTools').hidden, false);

  // 同时验证 guide.js 离线无缓存卡片跳转 bf.anchor 并更新按钮文案
  const gDom = makeFakeDom();
  const extraIds = [
    'aiGuide', 'aiGuideModel', 'aiGuideGen', 'aiGuideSavePending', 'aiGuideReexport', 'aiGuideState',
    'aiGuideConfirm', 'aiGuideConfirmText', 'aiGuideApprove', 'aiGuideCancel', 'aiGuideToggleRaw', 'aiGuideRaw',
    'aiGuideContent', 'aiGuideMeta', 'aiGuidePurpose', 'aiGuideModules', 'aiGuideCards', 'aiGuideUnknowns',
    'walkthroughTitle', 'walkthroughMeta', 'walkthroughRegen', 'walkthroughClose',
    'walkthroughState', 'walkthroughConfirm', 'walkthroughConfirmText',
    'walkthroughApprove', 'walkthroughCancel', 'walkthroughToggleRaw', 'walkthroughRaw',
    'findWalkthrough', 'question', 'runChoice', 'name',
  ];
  for (const id of extraIds) gDom.elements.set(id, gDom.makeEl('div'));
  const opened = [];
  const graph = {
    snapshot_id: 's1', report_key: 'demo', sources: { 'lib.rs': 'fn add_subscription() {}\n' },
    guides: {
      deepseek: {
        status: 'complete', schema_version: 'd3a-v3', prompt_version: 'guide-v3',
        snapshot_id: 's1', report_key: 'demo', profile: 'deepseek', model: 'deepseek-v4-flash',
        purpose: { summary: '测试', refs: [] },
        modules: [{ name: '核心', path: 'src', summary: 's', files: ['lib.rs'], entry_file: 'lib.rs' }],
        business_features: [{
          feature_key: 'bf_sub', name: '订阅刷新', summary: '无缓存卡片', entry_files: ['lib.rs'],
          anchor: { snapshot_id: 's1', file: 'lib.rs', line: 1 },
        }],
        unknowns: [],
      },
    },
    walkthroughs: {},
  };
  const gCtx = {
    online: false, g: graph, $: (id) => gDom.elements.get(id), document: gDom.document,
    sourceRows: () => ['fn add_subscription() {}'],
    openEvidence: (ref) => opened.push(ref),
    show: (n, line) => opened.push({ file: n.file, line }),
    MutationObserver: class { observe() {} },
  };
  vm.runInNewContext(fs.readFileSync('guide.js', 'utf8'), gCtx);
  await gCtx.initGuide();
  const card = gDom.elements.get('aiGuideCards').children[0];
  assert.match(card.children[3].textContent, /查看源码入口/);
  card.onclick();
  assert.equal(opened.length, 1);
  assert.equal(opened[0].file, 'lib.rs');
  assert.equal(opened[0].line, 1);
});

test('BUG-05：静态推演精确定位 conditionRefs[0]，且三态假设真实影响 jobs.ts:412 推演路径', () => {
  const dom = makeFakeDom();
  const jumped = [];
  const graph = {
    snapshot_id: 's1', nodes: [], edges: [], sites: [],
    sources: {
      'src/lib/jobs.ts': [
        'export async function translateEpisode() {',
        '  const engine = "llm";',
        '  if (job.running) return;',
        '  const items = [];',
        '  if (engine === "google") {',
        '    runGoogle();',
        '  }',
        '}',
      ].join('\n'),
    },
  };
  const api = loadMap({
    document: dom.document, g: graph, index: new Map(), sites: new Map(),
    show: (n, line) => jumped.push(`${n.file}:${line}`),
  });
  const wt = {
    feature_name: '字幕翻译',
    steps: [
      { step_id: 'step-01', role: '入口', title: '触发', kind: 'fact', primary_ref: { snapshot_id: 's1', file: 'src/lib/jobs.ts', line: 1 }, refs: [] },
      {
        step_id: 'step-02', role: '关键判断', title: '引擎与运行态检查', kind: 'fact',
        primary_ref: { snapshot_id: 's1', file: 'src/lib/jobs.ts', line: 2 },
        condition_refs: [{ snapshot_id: 's1', file: 'src/lib/jobs.ts', line: 3 }],
        refs: [{ snapshot_id: 's1', file: 'src/lib/jobs.ts', line: 2 }],
      },
      { step_id: 'step-03', role: '核心处理', title: '批量翻译', kind: 'hypothesis', primary_ref: { snapshot_id: 's1', file: 'src/lib/jobs.ts', line: 5 }, refs: [] },
    ],
  };

  assert.equal(api.inspectCondition(graph, { file: 'src/lib/jobs.ts', line: 3 }).pattern, 'early_exit');
  assert.equal(api.inspectCondition(graph, { file: 'src/lib/jobs.ts', line: 5 }).pattern, 'branch');

  // 1) 假设 job.running 成立 -> 提前返回，后续步骤 skipped 且 next 被阻断
  const mTrue = api.buildModel(graph, wt, { events: [], cursor: -1 });
  const rTrue = api.applyStaticSim(graph, mTrue, 2, { 1: 'true' });
  assert.equal(rTrue.stopIdx, 1);
  assert.equal(rTrue.blockedAfter, true);
  assert.equal(mTrue.nodes[1].simStatus, 'early_exit');
  assert.equal(mTrue.nodes[2].simStatus, 'skipped');
  assert.equal(mTrue.nodes[2].visited, false);
  assert.equal(mTrue.edges[1].observed, false);
  assert.match(rTrue.outcomeText, /提前返回/);

  // 2) 假设不成立 -> 继续执行到第 3 步
  const mFalse = api.buildModel(graph, wt, { events: [], cursor: -1 });
  const rFalse = api.applyStaticSim(graph, mFalse, 2, { 1: 'false' });
  assert.equal(rFalse.stopIdx, 2);
  assert.equal(rFalse.blockedAfter, false);
  assert.equal(mFalse.nodes[2].visited, true);
  assert.equal(mFalse.edges[1].observed, true);

  // 3) 条件不足 -> 停在条件节点，后续标为 uncertain 并明确说明
  const mUnk = api.buildModel(graph, wt, { events: [], cursor: -1 });
  const rUnk = api.applyStaticSim(graph, mUnk, 2, { 1: 'unknown' });
  assert.equal(rUnk.stopIdx, 1);
  assert.equal(rUnk.blockedAfter, true);
  assert.equal(mUnk.nodes[2].simStatus, 'uncertain');
  assert.equal(mUnk.nodes[2].visited, false);
  assert.match(rUnk.outcomeText, /缺少运行时状态/);

  // 4) 点击「跳到关键条件」必须精确定位 conditionRefs[0]（第 3 行而非 primary_ref 第 2 行）
  api.setWalkthrough(wt, { autoJump: false });
  api.goStep(3);
  jumped.length = 0;
  dom.elements.get('staticSimCond').click();
  assert.equal(jumped.at(-1), 'src/lib/jobs.ts:3');
});

test('findUpstream 与上游折叠：默认展示前 3 项，可展开全部', () => {
  const dom = makeFakeDom();
  const graph = {
    snapshot_id: 's1',
    nodes: [
      { id: 'c1', name: 'f1', qualname: 'f1', file: 'a.py', line: 1 },
      { id: 'c2', name: 'f2', qualname: 'f2', file: 'a.py', line: 2 },
      { id: 'c3', name: 'f3', qualname: 'f3', file: 'a.py', line: 3 },
      { id: 'c4', name: 'f4', qualname: 'f4', file: 'a.py', line: 4 },
      { id: 't', name: 'target', qualname: 'target', file: 't.py', line: 10 },
    ],
    edges: [
      { source: 'c1', target: 't', line: 1 },
      { source: 'c2', target: 't', line: 2 },
      { source: 'c3', target: 't', line: 3 },
      { source: 'c4', target: 't', line: 4 },
    ],
    sites: [], sources: { 'a.py': '1\n2\n3\n4\n', 't.py': 'x\n'.repeat(12) },
  };
  const api = loadMap({ document: dom.document, g: graph });
  const wt = {
    feature_name: '上游折叠',
    steps: [{ step_id: 'step-01', role: '核心处理', title: '目标', kind: 'fact', node_id: 't', primary_ref: { snapshot_id: 's1', file: 't.py', line: 10 }, refs: [] }],
  };
  api.setWalkthrough(wt, { autoJump: true });
  const row = dom.elements.get('mapUpstream').children[1];
  // 3 个芯片 + 1 个「展开全部」按钮
  assert.equal(row.children.length, 4);
  assert.match(row.children[3].textContent, /展开全部（共 4 项）/);
  row.children[3].click();
  const rowExpanded = dom.elements.get('mapUpstream').children[1];
  assert.equal(rowExpanded.children.length, 5);
  assert.match(rowExpanded.children[4].textContent, /收起上游/);
});

test('防抢滚守卫：回放重绘保留容器 scrollTop，仅高亮节点变化时用容器内差值滚入且不触碰外层页面', () => {
  const dom = makeFakeDom();
  const host = dom.elements.get('atlasMapSvg');
  host.scrollTop = 120;
  host.getBoundingClientRect = () => ({ top: 100, bottom: 400, height: 300 });
  const findNode = (root, pred) => {
    for (const c of root.children || []) {
      if (pred(c)) return c;
      const hit = findNode(c, pred);
      if (hit) return hit;
    }
    return null;
  };
  const rectsByStep = {
    0: { top: 120, bottom: 182, height: 62 },
    1: { top: 450, bottom: 512, height: 62 },
  };
  host.querySelector = (sel) => {
    const m = /data-step-idx="(\d+)"/.exec(sel);
    if (!m) return null;
    const n = findNode(host, (c) => c.attrs?.['data-step-idx'] === m[1]);
    if (n) n.getBoundingClientRect = () => rectsByStep[Number(m[1])];
    return n;
  };
  const origReplace = host.replaceChildren.bind(host);
  host.replaceChildren = (...xs) => { host.scrollTop = 0; origReplace(...xs); };

  const graph = { snapshot_id: 's1', nodes: [], edges: [], sites: [], sources: { 'a.py': '1\n2\n3\n' } };
  const api = loadMap({ document: dom.document, g: graph });
  const wt = {
    cache_key: 'wt_scroll', feature_name: '回放防抢滚',
    steps: [
      { step_id: 'step-01', role: '入口', title: '一', kind: 'fact', primary_ref: { snapshot_id: 's1', file: 'a.py', line: 1 }, refs: [{ file: 'a.py', line: 1, run_id: 'r1', scenario_id: 'r1/1', seq: 1 }] },
      { step_id: 'step-02', role: '处理', title: '二', kind: 'fact', primary_ref: { snapshot_id: 's1', file: 'a.py', line: 2 }, refs: [{ file: 'a.py', line: 2, run_id: 'r1', scenario_id: 'r1/1', seq: 3 }] },
    ],
  };
  const run = { run_id: 'r1', scenario_id: 'r1/1' };
  const events = [
    { seq: 1, run_id: 'r1', scenario_id: 'r1/1', file: 'a.py', line: 1, frame_id: 1 },
    { seq: 2, run_id: 'r1', scenario_id: 'r1/1', file: 'a.py', line: 9, frame_id: 1 },
    { seq: 3, run_id: 'r1', scenario_id: 'r1/1', file: 'a.py', line: 2, frame_id: 1 },
  ];

  api.setWalkthrough(wt, { autoJump: false });
  api.goStep(3, { alignSource: false, scroll: false });
  host.scrollTop = 120;
  api.setPlayback(run, events, 0);
  // 节点 0 已在容器视野内（120..182 in 100..400），scrollTop 保持 120
  assert.equal(host.scrollTop, 120);

  // 用户手动滚动地图容器至 180，下一帧 seq 2 高亮节点未变化（仍为 0），scrollTop 必须原样保留 180 不被拽回
  host.scrollTop = 180;
  api.setPlayback(run, events, 1);
  assert.equal(host.scrollTop, 180);

  // seq 3 高亮切到容器下方视野外的节点 1（bottom=512 > 400-8），仅调整 host.scrollTop (+120 -> 300)
  api.setPlayback(run, events, 2);
  assert.equal(host.scrollTop, 300);
});

test('buildModel：空讲解安全返回空模型不抛异常，状态管理完整保留字段', () => {
  const api = loadMap();
  const m = api.buildModel({ nodes: [], edges: [], sites: [] }, null, null);
  assert.deepEqual([...m.nodes], []);
  assert.deepEqual([...m.edges], []);
  assert.equal(m.hasRuntime, false);

  api.restoreState({ step: 3, selectedIdx: 2, simIdx: 4, focusMode: 'all', simDecisions: { 1: 'true' } });
  const st = api.getState();
  assert.equal(st.step, 3);
  assert.equal(st.selectedIdx, 2);
  assert.equal(st.simIdx, 4);
  assert.equal(st.focusMode, 'all');
  assert.deepEqual({ ...st.simDecisions }, { 1: 'true' });
});
