// D3-B 轻量原生 SVG 交互式源码地图、上游反查、4 步新手工作台与双轨动态可视化（独立 IIFE，纯 DOM/SVG API）。
((global) => {
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const getG = () => (typeof g !== 'undefined' ? g : global.g);
  const getIndex = () => (typeof index !== 'undefined' ? index : global.index);
  const getSites = () => (typeof sites !== 'undefined' ? sites : global.sites);
  const getShow = () => (typeof show === 'function' ? show : global.show);

  const shortFile = (f) => String(f || '').split('/').at(-1) || '';
  const clip = (s, n) => { const t = String(s || '').trim(); return t.length > n ? t.slice(0, n - 1) + '…' : t; };

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, String(v));
    return node;
  }

  function pickPrimaryRef(step) {
    if (step?.primary_ref?.file) return step.primary_ref;
    const refs = Array.isArray(step?.refs) ? step.refs : [];
    return refs.find((r) => r && r.file && r.seq == null) || refs[0] || null;
  }

  function stepEventRefs(step) {
    const out = [], seen = new Set();
    for (const r of [step?.primary_ref, ...(Array.isArray(step?.refs) ? step.refs : [])]) {
      if (!r || r.seq == null) continue;
      const key = `${r.run_id || ''}|${r.scenario_id || ''}|${r.seq}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(r);
    }
    return out;
  }

  function refMatchesEvent(ref, ev, run) {
    if (!ref || !ev || ref.seq == null || ev.seq !== ref.seq) return false;
    const evRun = ev.run_id || run?.run_id || '';
    const evScene = ev.scenario_id || run?.scenario_id || '';
    if (ref.run_id && evRun && ref.run_id !== evRun) return false;
    if (ref.scenario_id && evScene && ref.scenario_id !== evScene) return false;
    return true;
  }

  function matchStepRuntime(step, ev, run) {
    if (!ev) return false;
    const evRefs = step.evRefs || [];
    if (evRefs.length) return evRefs.some((r) => refMatchesEvent(r, ev, run));
    const pref = step.primaryRef;
    if (!pref || !pref.file || pref.line == null || !ev.file || ev.line == null) return false;
    return ev.file === pref.file && ev.line === pref.line;
  }

  function pickActiveNodeIdx(nodes, curEvent, run) {
    if (!curEvent) return -1;
    let bestIdx = -1, bestScore = -1;
    for (const n of nodes) {
      if (!matchStepRuntime(n, curEvent, run)) continue;
      let score = 0;
      if (n.rawPrimaryRef?.seq != null && refMatchesEvent(n.rawPrimaryRef, curEvent, run)) score += 8;
      if (n.primaryRef?.file === curEvent.file && n.primaryRef?.line === curEvent.line) score += 4;
      if (n.nodeId && curEvent.node === n.nodeId) score += 2;
      if (n.file && curEvent.file === n.file) score += 1;
      if (score > bestScore) { bestScore = score; bestIdx = n.idx; }
    }
    return bestIdx;
  }

  function isFrameAncestor(frameById, ancId, descId) {
    let cur = descId, guard = 0;
    while (cur != null && guard++ < 64) {
      const ev = frameById.get(cur);
      if (!ev || ev.parent_frame_id == null) return false;
      if (ev.parent_frame_id === ancId) return true;
      cur = ev.parent_frame_id;
    }
    return false;
  }

  function observedEdgeKind(frameById, aEvs, bEvs) {
    if (!aEvs.length || !bEvs.length) return '';
    for (const ae of aEvs) {
      if (ae.frame_id == null) continue;
      for (const be of bEvs) if (be.parent_frame_id === ae.frame_id) return 'direct_call';
    }
    for (const ae of aEvs) {
      if (ae.frame_id == null) continue;
      for (const be of bEvs) if (be.frame_id != null && isFrameAncestor(frameById, ae.frame_id, be.frame_id)) return 'stack_call';
    }
    for (const ae of aEvs) {
      if (ae.frame_id == null) continue;
      for (const be of bEvs) if (be.frame_id === ae.frame_id && ae.seq < be.seq) return 'same_frame';
    }
    return '';
  }

  function classifyEdge(graph, walkthrough, a, b) {
    const edges = Array.isArray(graph?.edges) ? graph.edges : [];
    const sites = Array.isArray(graph?.sites) ? graph.sites : [];
    const bridges = Array.isArray(walkthrough?.bridges) ? walkthrough.bridges : [];
    if (a.nodeId && b.nodeId && edges.some((e) => e.source === a.nodeId && e.target === b.nodeId)) {
      return { kind: 'direct', label: '确定调用' };
    }
    const stepSiteIds = new Set([a.primarySiteId, ...(a.relatedSiteIds || [])].filter(Boolean));
    for (const s of sites) {
      const fromA = (a.nodeId && (s.caller_id === a.nodeId || s.defining === a.nodeId)) || stepSiteIds.has(s.site_id);
      if (!fromA || !b.nodeId || !(s.candidates || []).includes(b.nodeId)) continue;
      return s.status === 'resolved' ? { kind: 'direct', label: '确定调用' } : { kind: 'indirect', label: '回调 / 候选' };
    }
    const aFiles = new Set([a.file, ...(a.refs || []).map((r) => r?.file)].filter(Boolean));
    const bFiles = new Set([b.file, ...(b.refs || []).map((r) => r?.file)].filter(Boolean));
    const br = bridges.find((x) => aFiles.has(x.from_file) && bFiles.has(x.to_file));
    if (br) return { kind: 'bridge', label: '跨语言 "' + clip(br.command, 20) + '"' };
    if (a.role === '回调登记' || b.role === '回调登记') return { kind: 'indirect', label: '回调触发（静态）' };
    return { kind: 'flow', label: '阅读衔接' };
  }

  function buildModel(graph, walkthrough, playback) {
    const rawSteps = Array.isArray(walkthrough?.steps) ? walkthrough.steps : [];
    const events = Array.isArray(playback?.events) ? playback.events : [];
    const run = playback?.run || null;
    const cursor = typeof playback?.cursor === 'number' ? playback.cursor : -1;
    const curEvent = cursor >= 0 && cursor < events.length ? events[cursor] : null;
    const visitedEvents = cursor >= 0 ? events.slice(0, cursor + 1) : events;
    const nodeIdx = new Map((graph?.nodes || []).map((n) => [n.id, n]));
    const frameById = new Map();
    for (const ev of visitedEvents) if (ev.frame_id != null && !frameById.has(ev.frame_id)) frameById.set(ev.frame_id, ev);

    const matchedByStep = [];
    const nodes = rawSteps.map((st, idx) => {
      const pref = pickPrimaryRef(st);
      const astNode = st.node_id ? nodeIdx.get(st.node_id) : null;
      const file = pref?.file || astNode?.file || '';
      const line = pref?.line ?? astNode?.line ?? null;
      const evRefs = stepEventRefs(st);
      const item = {
        idx, stepId: st.step_id || ('step-0' + (idx + 1)),
        role: st.role || '核心处理', title: st.title || ('步骤 ' + (idx + 1)),
        kind: st.kind === 'fact' ? 'fact' : 'hypothesis',
        nodeId: st.node_id || null,
        primarySiteId: st.primary_site_id || null,
        relatedSiteIds: Array.isArray(st.related_site_ids) ? st.related_site_ids : [],
        file, line,
        shortLoc: file ? (shortFile(file) + (line != null ? ':' + line : '')) : '',
        hasCondition: Array.isArray(st.condition_refs) && st.condition_refs.length > 0,
        conditionRefs: Array.isArray(st.condition_refs) ? st.condition_refs : [],
        rawPrimaryRef: st.primary_ref || null,
        primaryRef: pref, evRefs,
        refs: Array.isArray(st.refs) ? st.refs : [],
        visited: false, active: false, simStatus: '',
      };
      const matched = events.length ? visitedEvents.filter((ev) => matchStepRuntime(item, ev, run)) : [];
      matchedByStep.push(matched);
      item.visited = matched.length > 0;
      return item;
    });

    const activeIdx = events.length ? pickActiveNodeIdx(nodes, curEvent, run) : -1;
    if (activeIdx >= 0) nodes[activeIdx].active = true;

    const edges = [];
    for (let i = 0; i + 1 < nodes.length; i++) {
      const info = classifyEdge(graph, walkthrough, nodes[i], nodes[i + 1]);
      const obsKind = events.length ? observedEdgeKind(frameById, matchedByStep[i], matchedByStep[i + 1]) : '';
      edges.push({ from: i, to: i + 1, kind: info.kind, label: info.label, observed: Boolean(obsKind), observedKind: obsKind });
    }
    return { title: walkthrough?.feature_name || '交互式源码地图', hasRuntime: events.length > 0, nodes, edges };
  }

  function inspectCondition(graph, ref) {
    if (!ref?.file || ref.line == null) return { snippet: '', pattern: 'branch' };
    const text = graph?.sources?.[ref.file];
    if (typeof text !== 'string') return { snippet: '', pattern: 'branch' };
    const rows = text.split(/\r\n?|\n/);
    const lineText = rows[ref.line - 1] || '';
    const nextText = rows[ref.line] || '';
    const trimmed = lineText.trim();
    const indent = lineText.length - lineText.trimStart().length;
    const nextIndent = nextText.length - nextText.trimStart().length;
    const stmt = (/[{:]$/.test(trimmed) && nextText.trim() && nextIndent > indent) ? (trimmed + ' ' + nextText.trim()) : trimmed;
    const isGuard = /\b(if|elif)\b/.test(trimmed) && /\b(return|throw|raise)\b/.test(stmt);
    return { snippet: clip(trimmed, 76), pattern: isGuard ? 'early_exit' : 'branch' };
  }

  function applyStaticSim(graph, model, simIdx, decisions) {
    const out = { stopIdx: -1, stopReason: '', blockedAfter: false, outcomeText: '' };
    if (!model.nodes.length) return out;
    const idx = Math.max(0, Math.min(simIdx, model.nodes.length - 1));
    let blocker = -1, blockerKind = '';
    for (let i = 0; i <= idx; i++) {
      const n = model.nodes[i];
      if (!n.hasCondition) continue;
      const choice = decisions?.[i] || '';
      const info = inspectCondition(graph, n.conditionRefs[0]);
      if (choice === 'unknown') { blocker = i; blockerKind = 'unknown'; break; }
      if (info.pattern === 'early_exit' && choice === 'true') { blocker = i; blockerKind = 'early_exit'; break; }
    }
    const effIdx = blocker >= 0 ? blocker : idx;
    model.nodes.forEach((n, i) => {
      const choice = decisions?.[i] || '';
      const info = n.hasCondition ? inspectCondition(graph, n.conditionRefs[0]) : null;
      n.visited = i <= effIdx;
      n.active = i === effIdx;
      if (blocker >= 0 && i > blocker) n.simStatus = blockerKind === 'early_exit' ? 'skipped' : 'uncertain';
      else if (i === blocker && blockerKind === 'early_exit') n.simStatus = 'early_exit';
      else if (i === blocker && blockerKind === 'unknown') n.simStatus = 'uncertain';
      else if (n.hasCondition && i <= effIdx && choice === 'false' && info?.pattern === 'branch') n.simStatus = 'alt_branch';
      else if (n.hasCondition && i <= effIdx && choice === 'true' && info?.pattern === 'branch') n.simStatus = 'taken';
      else n.simStatus = '';
    });
    model.edges.forEach((e) => { e.observed = e.to <= effIdx; });
    out.stopIdx = effIdx;
    out.blockedAfter = blocker >= 0 && blocker === effIdx;
    const cur = model.nodes[effIdx];
    if (cur.hasCondition) {
      const info = inspectCondition(graph, cur.conditionRefs[0]);
      const choice = decisions?.[effIdx] || '';
      const codeHint = info.snippet ? `「${info.snippet}」` : `${shortFile(cur.conditionRefs[0].file)}:${cur.conditionRefs[0].line}`;
      if (choice === 'unknown') {
        out.outcomeText = `推演结果（静态 · 未实际运行）：缺少运行时状态，无法判断 ${codeHint} 的真假，后续步骤保持待定。`;
      } else if (info.pattern === 'early_exit' && choice === 'true') {
        out.outcomeText = `推演结果（静态 · 未实际运行）：假设 ${codeHint} 成立 → 触发提前返回/中断，当前调用在此结束，不会进入后续步骤。`;
      } else if (info.pattern === 'early_exit' && choice === 'false') {
        out.outcomeText = `推演结果（静态 · 未实际运行）：假设 ${codeHint} 不成立 → 跳过提前返回，继续执行后续步骤。`;
      } else if (choice === 'true') {
        out.outcomeText = `推演结果（静态 · 未实际运行）：假设 ${codeHint} 成立 → 进入条件成立分支并继续推演。`;
      } else if (choice === 'false') {
        out.outcomeText = effIdx === model.nodes.length - 1
          ? `推演结果（静态 · 未实际运行）：假设 ${codeHint} 不成立 → 跳过该收尾动作。`
          : `推演结果（静态 · 未实际运行）：假设 ${codeHint} 不成立 → 跳过条件成立分支体，转入 else 或后续流程。`;
      }
    }
    return out;
  }

  function findUpstream(graph, target, walkthrough, events) {
    const out = [], seen = new Set();
    const nodeIdx = new Map((graph?.nodes || []).map((n) => [n.id, n]));
    const push = (item) => {
      const key = [item.badge, item.file, item.label].join('|');
      if (seen.has(key) || out.length >= 12) return;
      seen.add(key);
      out.push(item);
    };
    if (target?.nodeId) {
      const byFrame = new Map();
      for (const ev of events || []) if (ev.frame_id != null && !byFrame.has(ev.frame_id)) byFrame.set(ev.frame_id, ev);
      for (const ev of events || []) {
        if (ev.node !== target.nodeId || ev.parent_frame_id == null) continue;
        const p = byFrame.get(ev.parent_frame_id);
        if (!p) continue;
        const pn = nodeIdx.get(p.node);
        push({ badge: '实测父调用', label: pn ? (pn.qualname || pn.name) : (p.file || '父调用帧'),
          file: pn?.file || p.file || '', line: p.line ?? pn?.line ?? null, nodeId: pn?.id || null, siteId: null });
      }
      for (const e of graph?.edges || []) {
        if (e.target !== target.nodeId) continue;
        const src = nodeIdx.get(e.source);
        if (src) push({ badge: '静态确定调用', label: src.qualname || src.name, file: src.file, line: e.line ?? src.line, nodeId: src.id, siteId: null });
      }
      for (const s of graph?.sites || []) {
        if (s.status === 'resolved' || !(s.candidates || []).includes(target.nodeId)) continue;
        const owner = nodeIdx.get(s.defining || s.caller_id);
        push({ badge: '候选 / 间接调用', label: owner ? (owner.qualname || owner.name) : clip(s.expression, 36),
          file: s.file, line: s.line, nodeId: owner?.id || null, siteId: s.site_id });
      }
    }
    const targetFiles = new Set([target?.file, ...(target?.refs || []).map((r) => r?.file)].filter(Boolean));
    for (const br of walkthrough?.bridges || []) {
      if (targetFiles.has(br.to_file)) {
        push({ badge: '跨语言桥接', label: 'invoke("' + br.command + '")', file: br.from_file, line: br.from_line, nodeId: null, siteId: null });
      }
    }
    return out;
  }

  function drawEdge(svg, edge, y1, y2, cx, isSim) {
    const isLit = edge.observed;
    const stroke = isLit ? (isSim ? '#d97706' : '#059669') : edge.kind === 'direct' ? '#0e7490' : edge.kind === 'bridge' ? '#c27803' : '#7b93aa';
    const marker = isLit ? (isSim ? 'url(#arr-br)' : 'url(#arr-obs)') : edge.kind === 'direct' ? 'url(#arr-dir)' : edge.kind === 'bridge' ? 'url(#arr-br)' : 'url(#arr-flow)';
    const attrs = { x1: cx, y1, x2: cx, y2: y2 - 3, stroke, 'stroke-width': isLit ? 2.8 : edge.kind === 'direct' ? 2.2 : 1.7, 'marker-end': marker };
    if (isSim || (!isLit && edge.kind !== 'direct')) attrs['stroke-dasharray'] = '5 4';
    svg.append(svgEl('line', attrs));
    const midY = (y1 + y2) / 2;
    const obsTag = edge.observedKind === 'direct_call' ? '● 实测调用 · ' : edge.observedKind === 'stack_call' ? '● 实测调用栈 · ' : edge.observedKind === 'same_frame' ? '● 同帧推进 · ' : '● 实测经由 · ';
    const labelText = isLit ? ((isSim ? '▸ 静态推演 · ' : obsTag) + edge.label) : edge.label;
    const tw = Math.min(265, Math.max(72, labelText.length * 10 + 18));
    svg.append(svgEl('rect', {
      x: cx + 10, y: midY - 10, width: tw, height: 20, rx: 10,
      fill: isLit ? (isSim ? '#fff4db' : '#e6f9f1') : edge.kind === 'bridge' ? '#fff7e6' : '#f4f8fb',
      stroke: isLit ? (isSim ? '#f0b849' : '#6ee7b7') : edge.kind === 'bridge' ? '#f0cf8c' : '#d5e2ee',
    }));
    const t = svgEl('text', {
      x: cx + 19, y: midY + 4, fill: isLit ? (isSim ? '#92400e' : '#047857') : edge.kind === 'bridge' ? '#92400e' : '#4a657d',
      'font-size': 11, 'font-family': 'system-ui,sans-serif',
    });
    t.textContent = labelText;
    svg.append(t);
  }

  function nodeBadgeInfo(node, isHot, isSim) {
    if (isSim && node.simStatus === 'early_exit') return { text: '↩ 提前返回', fill: '#b45309', fg: '#fff' };
    if (isSim && node.simStatus === 'skipped') return { text: '⊘ 未进入', fill: '#e5e7eb', fg: '#4b5563' };
    if (isSim && node.simStatus === 'uncertain') return { text: '? 待定', fill: '#fde68a', fg: '#92400e' };
    if (isSim && node.simStatus === 'alt_branch') return { text: '✕ 另分支', fill: '#fef3c7', fg: '#92400e' };
    if (isHot) return { text: isSim ? '▶ 当前推演' : '▶ 当前执行', fill: isSim ? '#b45309' : '#047857', fg: '#fff' };
    if (node.visited) return { text: isSim ? '▸ 已推演' : '● 已执行', fill: isSim ? '#fde68a' : '#d1fae5', fg: isSim ? '#92400e' : '#065f46' };
    if (node.hasCondition) return { text: '◆ 关键条件', fill: '#fef3c7', fg: '#92400e' };
    return null;
  }

  function drawNode(svg, node, y, selectedIdx, hasRuntime, isSim, onPick) {
    const x = 18, w = 484, h = 62;
    const isSel = node.idx === selectedIdx, isHot = node.active;
    const dimmed = (isSim && (node.simStatus === 'skipped' || node.simStatus === 'uncertain') && !isHot)
      || ((hasRuntime || isSim) && !node.visited && !isSel);
    const fill = isHot ? (isSim ? '#fef3c7' : '#d4f7e7') : isSel ? '#e6f7f3' : node.visited ? (isSim ? '#fffbeb' : '#f2fcf8') : '#ffffff';
    const stroke = isHot ? (isSim ? '#d97706' : '#047857') : isSel ? '#007a68' : node.visited ? (isSim ? '#f59e0b' : '#34d399') : '#c7d7e6';
    const grp = svgEl('g', {
      class: 'map-node', cursor: 'pointer', opacity: dimmed ? '0.45' : '1',
      'data-step-idx': node.idx, 'data-highlight': isSel || isHot ? '1' : '0',
    });
    grp.append(svgEl('rect', { x, y, width: w, height: h, rx: 10, fill, stroke, 'stroke-width': isHot ? 2.8 : isSel ? 2.2 : 1.3 }));
    grp.append(svgEl('circle', { cx: x + 22, cy: y + 31, r: 12, fill: isHot ? (isSim ? '#b45309' : '#006c60') : isSel ? '#006c60' : '#e2eef7' }));
    const num = svgEl('text', { x: x + 22, y: y + 35, 'text-anchor': 'middle', fill: isHot || isSel ? '#fff' : '#1b4766', 'font-size': 12, 'font-weight': '700' });
    num.textContent = String(node.idx + 1);
    const head = svgEl('text', { x: x + 44, y: y + 25, fill: '#10293e', 'font-size': 13.5, 'font-weight': '650' });
    head.textContent = `[${node.role}] ${clip(node.title, 22)}`;
    const sub = svgEl('text', { x: x + 44, y: y + 46, fill: '#4e6a82', 'font-size': 11.5, 'font-family': 'Consolas,monospace' });
    sub.textContent = (node.shortLoc || '源码未锚定') + (node.kind === 'fact' ? '  · 事实' : '  · 推测');
    grp.append(num, head, sub);
    const badge = nodeBadgeInfo(node, isHot, isSim);
    if (badge) {
      const bw = badge.text.length * 11 + 14;
      grp.append(svgEl('rect', { x: x + w - bw - 10, y: y + 10, width: bw, height: 20, rx: 10, fill: badge.fill }));
      const bt = svgEl('text', { x: x + w - bw / 2 - 10, y: y + 24, 'text-anchor': 'middle', fill: badge.fg, 'font-size': 11, 'font-weight': '600' });
      bt.textContent = badge.text;
      grp.append(bt);
    }
    grp.addEventListener('click', () => onPick(node.idx));
    svg.append(grp);
  }

  function scrollHostToNode(host, hl) {
    if (!host || !hl || typeof host.getBoundingClientRect !== 'function' || typeof hl.getBoundingClientRect !== 'function') return false;
    const hr = host.getBoundingClientRect();
    const nr = hl.getBoundingClientRect();
    if (!hr || !nr || hr.height <= 0) return false;
    const pad = 8;
    if (nr.top < hr.top + pad) host.scrollTop = Math.max(0, (host.scrollTop || 0) - (hr.top + pad - nr.top));
    else if (nr.bottom > hr.bottom - pad) host.scrollTop = (host.scrollTop || 0) + (nr.bottom - (hr.bottom - pad));
    return true;
  }

  function renderSvg(host, model, selectedIdx, isSim, onPick, hlKey) {
    const prevTop = host.scrollTop || 0;
    host.replaceChildren();
    if (!model.nodes.length) {
      state.lastHighlightKey = '';
      host.append(el('div', 'map-empty', '请先在「① 认识项目与选功能」点击任意业务功能卡片，生成或打开逐步讲解后即可查看交互式源码地图。'));
      return;
    }
    const stepH = 62, gap = 36, pad = 12, cx = 260;
    const totalH = pad * 2 + model.nodes.length * stepH + Math.max(0, model.nodes.length - 1) * gap;
    const svg = svgEl('svg', { viewBox: `0 0 520 ${totalH}`, width: '100%', role: 'img', 'aria-label': model.title });
    const defs = svgEl('defs');
    for (const [id, color] of [['arr-dir', '#0e7490'], ['arr-br', '#c27803'], ['arr-flow', '#7b93aa'], ['arr-obs', '#059669']]) {
      const m = svgEl('marker', { id, viewBox: '0 0 10 10', refX: 8, refY: 5, markerWidth: 6, markerHeight: 6, orient: 'auto' });
      m.append(svgEl('path', { d: 'M0,1 L9,5 L0,9 z', fill: color }));
      defs.append(m);
    }
    svg.append(defs);
    for (const edge of model.edges) drawEdge(svg, edge, pad + edge.from * (stepH + gap) + stepH, pad + edge.to * (stepH + gap), cx, isSim);
    for (const node of model.nodes) drawNode(svg, node, pad + node.idx * (stepH + gap), selectedIdx, model.hasRuntime, isSim, onPick);
    host.append(svg);
    host.scrollTop = prevTop;
    if (hlKey && hlKey !== state.lastHighlightKey) {
      const hl = host.querySelector?.(`.map-node[data-step-idx="${selectedIdx}"]`) || host.querySelector?.('.map-node[data-highlight="1"]');
      if (scrollHostToNode(host, hl)) state.lastHighlightKey = hlKey;
    }
  }

  const state = {
    step: 1, walkthrough: null, selectedIdx: 0, focusMode: 'focus', simIdx: 0, simDecisions: {},
    upstreamExpanded: false, lastHighlightKey: '', playback: { run: null, events: [], cursor: -1 }, advancedOpen: false, inited: false,
  };

  function jumpToLocation(ref) {
    const graph = getG();
    if (!ref || !ref.file || typeof graph === 'undefined') return;
    if (ref.snapshot_id && ref.snapshot_id !== graph.snapshot_id) return;
    if (!Object.hasOwn(graph.sources || {}, ref.file)) return;
    const siteMap = getSites(), nodeMap = getIndex(), showFn = getShow();
    if (typeof showFn !== 'function') return;
    const sId = ref.siteId || ref.site_id || null;
    if (sId && siteMap?.has(sId)) {
      const s = siteMap.get(sId);
      const owner = (ref.nodeId && nodeMap?.get(ref.nodeId)) || { name: shortFile(ref.file), file: ref.file, line: ref.line ?? s.line };
      showFn(owner, ref.line ?? s.line, s);
      return;
    }
    const n = (ref.nodeId && nodeMap?.get(ref.nodeId)) || { name: shortFile(ref.file), file: ref.file, line: ref.line };
    showFn(n, ref.line ?? n.line, null);
  }

  function renderUpstreamBox(node) {
    const box = document.getElementById('mapUpstream');
    if (!box) return;
    box.replaceChildren();
    if (!node) { box.hidden = true; return; }
    const items = findUpstream(getG(), node, state.walkthrough, state.playback.events);
    box.hidden = false;
    box.append(el('strong', '', `上游触发来源 · 第 ${node.idx + 1} 步（${clip(node.title, 20)}）：`));
    if (!items.length) { box.append(el('small', '', '未查到更早的静态或实测上游调用（可能为最外层入口或框架事件派发）。')); return; }
    const row = el('div', 'upstream-list');
    const visible = state.upstreamExpanded ? items : items.slice(0, 3);
    for (const it of visible) {
      const b = el('button', 'upstream-chip', `[${it.badge}] ${it.label} · ${shortFile(it.file)}${it.line != null ? ':' + it.line : ''}`);
      b.type = 'button';
      b.onclick = () => jumpToLocation(it);
      row.append(b);
    }
    if (items.length > 3) {
      const more = el('button', 'upstream-chip', state.upstreamExpanded ? '收起上游 ▴' : `展开全部（共 ${items.length} 项）▾`);
      more.type = 'button';
      more.onclick = () => { state.upstreamExpanded = !state.upstreamExpanded; renderUpstreamBox(node); };
      row.append(more);
    }
    box.append(row);
  }

  function syncWalkthroughSteps() {
    const body = document.getElementById('walkthroughBody'), nav = document.getElementById('wtStepNav');
    if (!body || !nav) return;
    const cards = [...body.children].filter((c) => c.className === 'wt-step');
    nav.hidden = !cards.length;
    if (!cards.length) return;
    const idx = Math.max(0, Math.min(state.selectedIdx, cards.length - 1));
    state.selectedIdx = idx;
    cards.forEach((c, i) => { c.hidden = state.focusMode === 'focus' && i !== idx; c.dataset.active = i === idx ? '1' : '0'; });
    const set = (id, fn) => { const e = document.getElementById(id); if (e) fn(e); };
    set('wtStepMeter', (e) => { e.textContent = `第 ${idx + 1} / ${cards.length} 步`; });
    set('wtPrevStep', (e) => { e.disabled = idx <= 0; });
    set('wtNextStep', (e) => { e.disabled = idx >= cards.length - 1; });
    set('wtModeToggle', (e) => { e.textContent = state.focusMode === 'focus' ? '展开全部步骤' : '切回单步聚焦'; });
  }

  function renderStaticBranchControls(node, simOutcome) {
    const box = document.getElementById('staticSimBranch');
    if (!box) return;
    box.replaceChildren();
    if (!node || !node.hasCondition) { box.hidden = true; return; }
    box.hidden = false;
    const condRef = node.conditionRefs[0];
    const info = inspectCondition(getG(), condRef);
    const head = el('div', 'row');
    const codeTag = el('small', '', `条件语句（${shortFile(condRef.file)}:${condRef.line}）：${info.snippet || '见右侧高亮行'}`);
    const locBtn = el('button', 'upstream-chip', `定位条件行 ${shortFile(condRef.file)}:${condRef.line}`);
    locBtn.type = 'button';
    locBtn.onclick = () => jumpToLocation(condRef);
    head.append(codeTag, locBtn);
    const choices = el('div', 'row');
    const curChoice = state.simDecisions[node.idx] || '';
    for (const [val, label] of [['true', '✓ 假设成立'], ['false', '✕ 假设不成立'], ['unknown', '? 条件不足']]) {
      const b = el('button', curChoice === val ? 'active' : '', label);
      b.type = 'button';
      b.dataset.branchChoice = val;
      b.onclick = () => {
        jumpToLocation(condRef);
        state.simDecisions = { ...state.simDecisions, [node.idx]: val };
        renderAll();
      };
      choices.append(b);
    }
    box.append(head, choices);
    if (simOutcome.outcomeText) box.append(el('div', 'sim-outcome', simOutcome.outcomeText));
  }

  function renderStaticSim(model, simOutcome) {
    const panel = document.getElementById('staticSimPanel'), player = document.getElementById('player');
    if (!panel || !player) return;
    const hasReal = model.hasRuntime;
    player.hidden = state.step !== 3 || !hasReal;
    panel.hidden = state.step !== 3 || hasReal;
    if (state.step !== 3 || hasReal) return;
    const info = document.getElementById('staticSimInfo'), meter = document.getElementById('staticSimMeter');
    const prev = document.getElementById('staticSimPrev'), next = document.getElementById('staticSimNext'), condBtn = document.getElementById('staticSimCond');
    if (!model.nodes.length) {
      if (info) info.textContent = '请先在「① 认识项目与选功能」选择一个业务功能卡片以开启静态路径推演。';
      if (meter) meter.textContent = '0 / 0';
      if (prev) prev.disabled = true;
      if (next) next.disabled = true;
      if (condBtn) condBtn.hidden = true;
      renderStaticBranchControls(null, {});
      return;
    }
    const idx = simOutcome.stopIdx >= 0 ? simOutcome.stopIdx : Math.max(0, Math.min(state.simIdx, model.nodes.length - 1));
    state.simIdx = idx;
    const node = model.nodes[idx];
    if (meter) meter.textContent = `推演第 ${idx + 1} / ${model.nodes.length} 步`;
    if (prev) prev.disabled = idx <= 0;
    if (next) next.disabled = idx >= model.nodes.length - 1 || simOutcome.blockedAfter;
    if (condBtn) condBtn.hidden = !model.nodes.some((n) => n.hasCondition);
    if (info) {
      const condNote = node.hasCondition ? `（含 ${node.conditionRefs.length} 处关键条件：${node.conditionRefs.map((r) => shortFile(r.file) + ':' + r.line).join('、')}）` : '';
      info.textContent = `[${node.role}] ${node.title} · ${node.shortLoc}${condNote}`;
    }
    renderStaticBranchControls(node, simOutcome);
  }

  function renderAll() {
    const host = document.getElementById('atlasMapSvg');
    const graph = getG();
    if (!host || typeof graph === 'undefined') return;
    const model = buildModel(graph, state.walkthrough, state.playback);
    const isSim = state.step === 3 && !model.hasRuntime;
    const simOutcome = isSim ? applyStaticSim(graph, model, state.simIdx, state.simDecisions) : { stopIdx: -1, blockedAfter: false, outcomeText: '' };
    const liveHot = state.step === 3 && model.hasRuntime ? model.nodes.find((n) => n.active) : null;
    const highlightIdx = isSim ? Math.max(0, simOutcome.stopIdx) : liveHot ? liveHot.idx : state.selectedIdx;
    const hlKey = `${state.walkthrough?.cache_key || model.title}|${state.step}|${highlightIdx}`;
    renderSvg(host, model, highlightIdx, isSim, (idx) => selectStepNode(idx, true), hlKey);
    renderUpstreamBox(model.nodes[highlightIdx] || null);
    const badge = document.getElementById('mapModeBadge');
    if (badge) {
      badge.textContent = model.hasRuntime ? '双轨联动 · 真实测试回放' : isSim ? '静态路径推演 · 未实际运行' : '静态源码地图 · 未实际运行';
      badge.className = 'map-mode-badge ' + (model.hasRuntime ? 'real' : 'static');
    }
    syncWalkthroughSteps();
    renderStaticSim(model, simOutcome);
  }

  function selectStepNode(idx, jumpSource, overrideRef) {
    const steps = state.walkthrough?.steps || [];
    if (!steps.length) return;
    let clamped = Math.max(0, Math.min(idx, steps.length - 1));
    const isStaticSim = state.step === 3 && !state.playback.events.length;
    if (isStaticSim) {
      const m = buildModel(getG(), state.walkthrough, state.playback);
      const sim = applyStaticSim(getG(), m, clamped, state.simDecisions);
      if (sim.stopIdx >= 0 && sim.stopIdx < clamped) clamped = sim.stopIdx;
    }
    if (jumpSource) {
      const targetRef = overrideRef || pickPrimaryRef(steps[clamped]);
      if (targetRef) jumpToLocation({ ...targetRef, nodeId: targetRef.nodeId || steps[clamped].node_id || null });
    }
    state.selectedIdx = clamped;
    state.upstreamExpanded = false;
    if (isStaticSim) state.simIdx = clamped;
    renderAll();
  }

  function goStep(stepNum, opts) {
    const n = Math.max(1, Math.min(4, Number(stepNum) || 1));
    const align = opts?.alignSource !== false;
    const prevStep = state.step;
    const setH = (id, h) => { const e = typeof document !== 'undefined' ? document.getElementById(id) : null; if (e) e.hidden = h; };
    if (n === 2 || n === 3) setH('workspaceSplit', false);
    if (align && n === 3 && !state.playback.events.length && state.walkthrough?.steps?.length) {
      const idx = Math.max(0, Math.min(state.simIdx, state.walkthrough.steps.length - 1));
      const st = state.walkthrough.steps[idx];
      const pref = pickPrimaryRef(st);
      if (pref) jumpToLocation({ ...pref, nodeId: st.node_id || null });
    } else if (align && n === 3 && state.playback.events.length && prevStep !== 3 && typeof global.__atlasPlayback === 'function') {
      global.__atlasPlayback().sync?.(true);
    }
    state.step = n;
    if (typeof document === 'undefined') return;
    for (const b of document.querySelectorAll('.step-nav button')) b.classList.toggle('active', Number(b.dataset.step) === n);
    setH('stage1', n !== 1);
    setH('workspaceSplit', n !== 2 && n !== 3);
    setH('atlasMapPanel', n !== 2 && n !== 3);
    setH('walkthroughPanel', n !== 2);
    setH('stage4', n !== 4);
    if (align && n === 3 && state.playback.events.length && prevStep === 3 && typeof global.__atlasPlayback === 'function') {
      global.__atlasPlayback().sync?.(false);
    }
    renderAll();
    if (opts?.scroll !== false && typeof global.scrollTo === 'function') global.scrollTo(0, 0);
  }

  function revealSource(openAdv) {
    if (state.step === 1 || state.step === 4) goStep(2, { alignSource: false });
    if (openAdv) toggleAdvanced(true);
  }

  function toggleAdvanced(force) {
    state.advancedOpen = typeof force === 'boolean' ? force : !state.advancedOpen;
    const drawer = document.getElementById('advancedTools'), btn = document.getElementById('toggleAdvanced');
    if (drawer) drawer.hidden = !state.advancedOpen;
    if (btn) btn.textContent = state.advancedOpen ? '收起进阶工具 ▴' : '进阶工具 ▾';
  }

  function setWalkthrough(doc, opts) {
    state.walkthrough = doc || null;
    state.selectedIdx = 0;
    state.simIdx = 0;
    state.simDecisions = {};
    state.upstreamExpanded = false;
    state.lastHighlightKey = '';
    if (doc && opts?.autoJump) goStep(2, { alignSource: false });
    else renderAll();
    if (doc && opts?.jumpFirst) {
      const first = (doc.steps || [])[0];
      const pref = pickPrimaryRef(first);
      if (pref) jumpToLocation({ ...pref, nodeId: first?.node_id || null });
    }
  }

  function setPlayback(run, events, cursor) {
    state.playback = { run: run || null, events: Array.isArray(events) ? events : [], cursor: typeof cursor === 'number' ? cursor : -1 };
    const step3Btn = document.querySelector('.step-nav button[data-step="3"]');
    if (step3Btn) step3Btn.textContent = state.playback.events.length ? '③ 动态回放（真实测试）' : '③ 静态路径推演';
    renderAll();
  }

  function init() {
    if (state.inited || typeof document === 'undefined') return;
    state.inited = true;
    for (const b of document.querySelectorAll('.step-nav button')) b.addEventListener('click', () => goStep(Number(b.dataset.step)));
    document.getElementById('toggleAdvanced')?.addEventListener('click', () => toggleAdvanced());
    document.getElementById('wtPrevStep')?.addEventListener('click', () => selectStepNode(state.selectedIdx - 1, true));
    document.getElementById('wtNextStep')?.addEventListener('click', () => selectStepNode(state.selectedIdx + 1, true));
    document.getElementById('wtModeToggle')?.addEventListener('click', () => { state.focusMode = state.focusMode === 'focus' ? 'all' : 'focus'; syncWalkthroughSteps(); });
    document.getElementById('staticSimPrev')?.addEventListener('click', () => selectStepNode(state.simIdx - 1, true));
    document.getElementById('staticSimNext')?.addEventListener('click', () => selectStepNode(state.simIdx + 1, true));
    document.getElementById('staticSimReset')?.addEventListener('click', () => { state.simDecisions = {}; selectStepNode(0, true); });
    document.getElementById('staticSimCond')?.addEventListener('click', () => {
      const m = buildModel(getG(), state.walkthrough, state.playback);
      const nextCond = m.nodes.find((n) => n.hasCondition && n.idx > state.simIdx) || m.nodes.find((n) => n.hasCondition);
      if (!nextCond) return;
      const cleaned = { ...state.simDecisions };
      for (const k of Object.keys(cleaned)) if (Number(k) < nextCond.idx) delete cleaned[k];
      state.simDecisions = cleaned;
      selectStepNode(nextCond.idx, true, nextCond.conditionRefs[0]);
    });
    document.getElementById('stage4Back2')?.addEventListener('click', () => goStep(2));
    document.getElementById('stage4Back3')?.addEventListener('click', () => goStep(3));
    if (typeof global.__atlasPlayback === 'function') {
      const pb = global.__atlasPlayback();
      setPlayback(pb.run, pb.events, pb.cursor);
    }
    goStep(1, { alignSource: false, scroll: false });
  }

  global.CodeAtlasMap = {
    buildModel, findUpstream, inspectCondition, applyStaticSim, goStep, revealSource, toggleAdvanced,
    setWalkthrough, setPlayback, selectStepNode,
    getState: () => ({
      step: state.step, selectedIdx: state.selectedIdx, simIdx: state.simIdx,
      focusMode: state.focusMode, simDecisions: { ...state.simDecisions },
    }),
    restoreState: (s) => {
      if (!s) return;
      state.selectedIdx = s.selectedIdx || 0;
      state.simIdx = s.simIdx || 0;
      state.focusMode = s.focusMode || 'focus';
      state.simDecisions = s.simDecisions ? { ...s.simDecisions } : {};
      state.upstreamExpanded = false;
      goStep(s.step || 1, { alignSource: false, scroll: false });
    },
    init,
  };
  if (typeof document !== 'undefined' && typeof getG() !== 'undefined') init();
})(typeof globalThis !== 'undefined' ? globalThis : window);
