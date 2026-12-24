const $ = id => document.getElementById(id);
const index = new Map(g.nodes.map(n => [n.id, n]));
const sites = new Map((g.sites || []).map(s => [s.site_id, s]));
const online = location.protocol==='http:' && /^\/report\/[a-z0-9-]+\/atlas\.html$/.test(location.pathname);
const files = $('files'), code = $('code'), lines = new Map();
const kinds = {call:'进入', line:'执行', raise:'抛出异常', handled:'处理异常',
  unwind:'异常退出', yield:'暂停', resume:'恢复', throw:'带异常恢复'};
const labels = {not_run:'未执行', passed:'测试通过', failed:'测试失败', error:'执行异常',
  timeout:'超时', output_limit:'输出超限', skipped:'跳过', prepare_failed:'准备失败'};
let selected, opened, base = 0, current, run, events = [], checked = '';
const where = r => r.file + ':' + r.line;
const snippet = r => {
  if(!lines.has(r.file)) lines.set(r.file, g.sources[r.file].split(/\r\n?|\n/));
  return (lines.get(r.file)[r.line-1] || '').trim().slice(0,160);
};

function button(box, label, detail, action){
  const el = document.createElement('button');
  el.textContent = label;
  if(detail){
    const sub = document.createElement('small');
    sub.textContent = detail;
    el.append(sub);
  }
  el.onclick = action;
  $(box).append(el);
  return el;
}
function tab(view){
  for(const b of document.querySelectorAll('[data-view]')){
    const active = b.dataset.view === view;
    b.classList.toggle('active', active);
    $(b.dataset.view).hidden = !active;
  }
}
for(const b of document.querySelectorAll('[data-view]')) b.onclick = () => tab(b.dataset.view);

function overview(){
  const info = g.overview;
  $('back').hidden = !online;
  $('project').textContent = g.source.replace('https://github.com/','') + '　/　' + g.revision.slice(0,12);
  $('project').title = g.revision;
  $('stats').textContent = Object.entries(g.languages).map(([k,v])=>k+' × '+v).join('　')+
    '　/　'+g.nodes.length+' 个函数　'+g.edges.length+' 处推断调用　'+g.events.length+' 条事件';
  $('warn').hidden = !g.warnings.length;
  $('warn').querySelector('summary').textContent = g.warnings.length+' 条提示';
  $('warn').querySelector('pre').textContent = g.warnings.join('\n');
  if(info?.purpose){
    const r = info.purpose;
    $('purpose').hidden = false;
    $('purpose').textContent = snippet(r)+'　↗ '+where(r);
    $('purpose').onclick = () => showRef(r);
  }
  $('directories').textContent = (info?.directories || []).map(([p,n])=>p+' × '+n).join('　');
  $('components').textContent = (info?.components || []).map(c=>c.role+' · '+c.path+' ('+c.count+')').join('　');
  for(const r of info?.entries || []) button('entries',r.role,where(r),()=>showRef(r));
  if(!$('entries').childElementCount) $('entries').textContent = '未识别常规入口，可检索文件与定义。';
  $('manifest').textContent = '依赖清单　'+(g.dependencies.join('、')||'未识别')+'\n'+
    Object.entries(g.files).map(([p,f])=>f.language+'　'+p+'　'+depth(p)).join('\n')+'\n'+
    Object.entries(g.skipped).map(([p,r])=>'跳过 '+p+' · '+r).join('\n');
  for(const path of Object.keys(g.sources)) files.add(new Option(path,path));
  files.onchange = () => show({name:files.value,file:files.value,line:1});
}
function depth(file){
  return g.analysis?.[file] || (g.files[file]?.language==='text' ? '文本' : '历史快照');
}
function locate(file,line,site){
  if(!Object.hasOwn(g.sources,file)) return;
  if(opened!==file || line<=base || line>base+code.childElementCount){
    opened = files.value = file;
    code.replaceChildren();
    const rows = g.sources[file].split(/\r\n?|\n/);
    base = rows.length>10000 ? Math.max(0,line-1000) : 0;
    for(let i=base; i<Math.min(rows.length,base+10000); i++){
      const row = document.createElement('div'), num = document.createElement('span');
      num.textContent = i+1;
      row.append(num,rows[i]);
      code.append(row);
    }
  }
  code.querySelector('.hit')?.classList.remove('hit');
  for(const mark of code.querySelectorAll('mark')){
    const row = mark.parentNode;
    mark.replaceWith(mark.textContent);
    row.normalize();
  }
  const hit = code.children[line-base-1];
  if(!hit) return;
  hit.classList.add('hit');
  // Tree-sitter 的列以 UTF-8 字节计数，浏览器的字符串索引不能直接拿来切。
  if(site){
    for(let i=line; i<=Math.min(site.end,base+code.childElementCount); i++){
      const row = code.children[i-base-1];
      if(!row.lastChild || row.lastChild===row.firstChild) continue;
      const bytes = new TextEncoder().encode(row.lastChild.textContent), decoder = new TextDecoder();
      const from = i===line ? site.column-1 : 0, to = i===site.end ? site.end_column-1 : bytes.length;
      const mark = document.createElement('mark');
      mark.textContent = decoder.decode(bytes.slice(from,to));
      row.lastChild.replaceWith(decoder.decode(bytes.slice(0,from)),mark,decoder.decode(bytes.slice(to)));
    }
  }
  code.scrollTop = hit.offsetTop-code.clientHeight/3;
  code.scrollLeft = Math.max(0,(hit.querySelector('mark')?.offsetLeft || 0)-code.clientWidth/3);
}
function definition(box,n){
  button(box,n.qualname||n.name,where(n),()=>show(n)).dataset.id = n.id;
}
function showRef(r){
  const n = index.get(r.node) || {name:r.role||r.file,file:r.file,line:r.line};
  show(n,r.line,null,sites.get(r.site_id));
}
function relationships(n,site){
  $('links').replaceChildren();
  $('candidates').replaceChildren();
  if(site){
    $('candidates').textContent = site.expression.slice(0,240)+' · '+site.evidence;
    for(const id of site.candidates) definition('candidates',index.get(id));
  }
  if(!selected){
    for(const node of g.nodes) if(node.file===n.file) definition('links',node);
  }
  for(const s of sites.values()){
    const here = selected ? s.caller_id===selected || s.defining===selected : !s.caller_id && s.file===n.file;
    if(!here && !(selected && s.candidates.includes(selected))) continue;
    const type = s.phase==='definition' ? '定义时求值' : s.phase==='module' ? '模块顶层' : '函数体';
    const status = {resolved:'静态匹配',candidate:'候选 '+s.candidates.length,unknown:'未知'}[s.status];
    const owner = index.get(s.defining || s.caller_id) || {file:s.file,line:s.line,name:s.file};
    const el = button('links',(here?'':'上游 · ')+s.expression.slice(0,120),
      where(s)+':'+s.column+' · '+type+' · '+status+' · '+s.evidence,()=>show(owner,s.line,null,s));
    el.classList.toggle('active',s.site_id===site?.site_id);
  }
  if(!g.sites){
    for(const e of g.edges){
      if(e.source!==selected && e.target!==selected) continue;
      const a=index.get(e.source), b=index.get(e.target);
      button('links',a.name+' → '+b.name,a.file+':'+e.line+' → '+where(b),()=>show(a===n?b:a));
    }
  }
  if(!$('links').childElementCount) $('links').textContent = '没有可显示的静态调用或定义';
}
function show(n,line=n.line,el=null,site=null){
  $('events').querySelector('.active')?.classList.remove('active');
  el?.classList.add('active');
  selected = n.id;
  $('name').textContent = n.qualname||n.name;
  $('position').textContent = n.file+'　L'+line+(site?':'+site.column:'')+' · '+depth(n.file)+(n.reason?' · '+n.reason:'');
  locate(n.file,line,site);
  relationships(n,site);
  if(n.event && !n.id){
    const options = (n.candidates||[]).map(id=>index.get(id)).filter(Boolean);
    $('candidates').textContent = options.length?'候选定义 · 尚未唯一定位':'没有可跳转的候选定义，已显示事件原始位置';
    for(const option of options) definition('candidates',option);
  }
  for(const b of document.querySelectorAll('[data-id]')) b.classList.toggle('active',b.dataset.id===selected);
  for(const b of document.querySelectorAll('[data-ref]')) b.classList.toggle('active',b.dataset.ref===n.file+':'+line);
}
function search(){
  const q = $('filter').value.trim().toLowerCase(), box = $('list');
  box.replaceChildren();
  for(const n of g.nodes) if((n.qualname+' '+n.file).toLowerCase().includes(q)) definition('list',n);
  for(const [file,text] of Object.entries(g.sources)){
    if(file.toLowerCase().includes(q)) button('list',file,depth(file),()=>show({file,name:file,line:1}));
    if(!q || !text.toLowerCase().includes(q)) continue;
    let count=0;
    for(const [i,row] of text.split(/\r\n?|\n/).entries()){
      if(!row.toLowerCase().includes(q)) continue;
      button('list',row.trim().slice(0,120),file+':'+(i+1),()=>show({file,name:file,line:i+1}));
      if(++count===30) {button('list','本文件仅列前 30 处',file,()=>show({file,name:file,line:1})); break}
    }
  }
  if(!box.childElementCount) box.textContent='未找到匹配的文件、函数或原文。';
}
$('filter').oninput = search;

function forRun(r){
  return g.events.filter(e=>r ? r.snapshot_id===g.snapshot_id &&
    e.run_id===r.run_id && e.scenario_id===r.scenario_id : e.run_id==null && e.scenario_id==null);
}
function symbolTarget(ref){
  const n=index.get(ref?.node);
  return ['核对位置','入口候选','测试名称','直接引用'].includes(ref?.role) &&
    n?.file===ref.file && n.line===ref.line;
}
function hit(r,ref){
  const symbol=symbolTarget(ref);
  return ref?.node && forRun(r).find(e=>e.node===ref.node && e.file===ref.file &&
    (symbol ? e.event==='call' : e.line===ref.line && e.event==='line'));
}
function selectRun(i,focus=false){
  run = g.runs[i];
  events = forRun(run);
  $('runChoice').replaceChildren();
  g.runs.forEach((r,j)=>$('runChoice').add(new Option((j?'补选':'首批')+' · '+r.run_id.slice(0,8),j)));
  $('runChoice').value = i;
  $('runChoice').hidden = !run;
  if(run){
    $('run').className = run.status;
    $('status').textContent = (g.sample?'样例 · '+g.sample:'仓库自带测试')+'　'+labels[run.status]+
      (run.exit_code==null?'':' · 退出码 '+run.exit_code)+(run.truncated?' · 轨迹不完整':'');
    $('test').textContent = [run.framework,run.test_id,run.python&&'Python '+run.python,run.kernel].filter(Boolean).join('　');
    $('reason').textContent = run.reason || '测试通过只说明断言成立。采集限于测试期间的项目主线程，不含其他线程和子进程。';
    $('env').textContent = JSON.stringify(run,null,2);
  }else{
    $('status').textContent = events.length?'可信本地追踪 · 主线程，返回也可能是暂停或异常':'静态快照';
    $('env').textContent = '';
  }
  $('env').textContent += '\n快照 '+g.snapshot_id;
  $('events').replaceChildren();
  events.forEach((e,j)=>{
    const n = index.get(e.node) || e;
    const kind = e.event==='return' ? (run?'正常返回':'退出') : kinds[e.event];
    const el = button('events',(e.seq??j+1)+'　'+kind+'　'+(n.qualname||n.name),
      n.file+':'+e.line+(e.frame_id!=null?' · 调用 #'+e.frame_id:'')+
      (e.parent_frame_id!=null?' ← 父调用 #'+e.parent_frame_id:''),()=>show(n,e.line,el));
  });
  if(!events.length) $('events').textContent = g.events.length?
    '没有与当前快照、运行和场景匹配的事件':'没有已绑定的运行事件';
  if(current) renderRoute();
  if(focus) $('events').firstElementChild?.click();
}
$('runChoice').onchange = ()=>selectRun(Number($('runChoice').value),true);

function observedChain(target){
  // 仅追随同场景中有父调用编号的真实进入事件，不能用相邻事件猜测父子关系。
  const frames = new Map(events.filter(e=>e.event==='call' && e.frame_id).map(e=>[e.frame_id,e]));
  const chain = [], seen = new Set();
  let frame = target && frames.get(target.frame_id);
  while(frame && !seen.has(frame.frame_id)){
    seen.add(frame.frame_id);
    chain.unshift(frame);
    frame = frames.get(frame.parent_frame_id);
  }
  $('observed').hidden = chain.length<2;
  $('chain').replaceChildren();
  for(const e of chain){
    const b=button('chain','#'+e.frame_id+' · '+e.qualname,
      where(e)+(e.node?'':' · 定义未唯一匹配'),()=>show(index.get(e.node)||e,e.line));
    b.dataset.ref=where(e);
  }
}

function renderRoute(){
  const f=current;
  $('title').textContent = f.trigger;
  $('intro').textContent = '候选阅读顺序'+(run?' · # 为运行 '+run.run_id.slice(0,8)+' 的事件编号':'');
  $('steps').replaceChildren();
  $('extra').replaceChildren();
  const targetHit = hit(run,f.target);
  const goal = symbolTarget(f.target) ? '目标函数进入事件' : '目标行';
  observedChain(targetHit);
  $('summary').textContent = checked.startsWith('正在') ? checked :
    f.target && run ? (run.feature_id?'补选':'首批')+' · '+labels[run.status]+' · '+goal+' '+where(f.target)+
      (targetHit?' 已观测 #'+targetHit.seq:' 本次未观测')+(run.truncated?' · 轨迹不完整':'') : '';
  $('gaps').textContent = f.gaps.join(' ');
  const references = $('evidence');
  references.replaceChildren();
  $('refs').hidden = !f.source_refs.length;
  for(const r of f.source_refs) button('evidence',r.role+' · '+where(r),snippet(r),()=>showRef(r));
  for(const s of f.steps){
    const observed = hit(run,s);
    const extra = f.steps.length>7 && ['静态引用','断言','参数'].includes(s.role);
    const b = button(extra?'extra':'steps',s.role+' · '+where(s)+(observed?'　#'+observed.seq:''),
      snippet(s),()=>showRef(s));
    b.dataset.ref = where(s);
    b.classList.toggle('active',opened===s.file && code.querySelector('.hit span')?.textContent===String(s.line));
  }
  $('more').hidden = !$('extra').childElementCount;
  $('checks').hidden = false;
  $('goal').textContent = f.target ? '核对'+goal+' · '+where(f.target) : '缺少可核对的目标行';
  $('checkNote').textContent = checked;
  $('results').replaceChildren();
  g.runs.forEach((r,i)=>{
    if(r.snapshot_id!==g.snapshot_id) return;
    const observed = hit(r,f.target);
    const completeness = r.truncated?'轨迹不完整':r.checks?'未标记截断':'无采集记录';
    const match = !f.target?'缺少目标':observed?'已观测 #'+observed.seq:'本次未观测到'+goal;
    const ambiguous = forRun(r).some(e=>!e.node);
    button('results',(r.feature_id?'补选 '+r.trigger:'首批')+' · '+labels[r.status]+' · '+match+' · '+completeness,
      [r.test_id,r.reason,ambiguous?'含未唯一定位的事件':'',r.run_id.slice(0,8)].filter(Boolean).join(' · '),()=>{
        tab('trace');
        selectRun(i,true);
        if(observed){
          const el = $('events').children[events.indexOf(observed)];
          el?.click();
          if(el) $('events').scrollTop=el.offsetTop-$('events').firstElementChild.offsetTop-60;
        }
      }).classList.toggle('active',run===r);
  });
}
let request = 0;
async function choose(f){
  const version = ++request;
  current = f;
  tab('route');
  for(const b of $('matches').children) b.classList.toggle('active',b.dataset.feature===f.feature_id);
  checked = f.target ? '仅核对已有证据。离线、本地或停用隔离时不会补选。' : '缺少目标行，未补选。';
  const existing = g.runs.findIndex(r=>hit(r,f.target));
  if(existing>=0 && run!==g.runs[existing]) selectRun(existing);
  renderRoute();
  const first = f.steps.find(s=>s.role==='关键判断') || f.target || f.steps[0] || f.source_refs[0];
  if(first) showRef(first);
  if(!online || !g.execution_enabled || !f.target) return;
  checked = '正在核对已有运行。若未命中，将在隔离环境补选一例…';
  $('summary').textContent = $('checkNote').textContent = checked;
  try{
    const reply = await fetch('check',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(f.feature_id)});
    const data = await reply.json();
    if(version!==request) return;
    if(data.error) checked = data.error;
    else{
      checked = data.note;
      g.runs = data.runs;
      g.events = data.events;
      const i = g.runs.findIndex(r=>hit(r,f.target));
      selectRun(i<0?g.runs.length-1:i);
      $('stats').textContent = $('stats').textContent.replace(/\d+ 条事件$/,g.events.length+' 条事件');
    }
  }catch{
    if(version===request) checked = '核对服务不可用，保留原静态证据和事件。';
  }
  if(version===request) renderRoute();
}
function containsTerm(q,term){
  if(!q.includes(term)) return false;
  return !/^[a-z0-9_]+$/.test(term) || new RegExp('\\b'+term+'\\b').test(q);
}
function score(f,q){
  if(!q) return 1;
  const term=f.trigger.toLowerCase();
  if(term.startsWith('--') && f.aliases.includes(q)) return 105;
  if(term===q) return 100;
  if(term.startsWith('--') && (q.includes(term) || f.aliases.some(a=>a==='-h'?q===a:containsTerm(q,a)))) return 90;
  if(term.includes(q)) return 60;
  if(term.length>=2 && containsTerm(q,term)) return 50;
  return 0;
}
function find(submit=false){
  const raw=$('question').value.trim(), q=raw.toLowerCase(), box=$('matches');
  const matches=(g.features||[]).filter(f=>f.snapshot_id===g.snapshot_id && score(f,q))
    .sort((a,b)=>score(b,q)-score(a,q));
  box.replaceChildren();
  if(!matches.length){
    ++request;
    current = null;
    $('summary').textContent = '';
    $('checks').hidden = true;
    $('title').textContent = '未找到对应行为';
    $('intro').textContent = $('gaps').textContent = '';
    $('steps').replaceChildren();
    $('more').hidden = $('observed').hidden = $('refs').hidden = true;
    $('hint').textContent = !g.features?'历史报告保留原始源码和事件。重新导入可建立功能索引。':
      (raw?'未找到对应行为，已转到原文检索。':'缺少可用的行为材料，可按文件、定义或原文查找。');
    $('filter').value=raw;
    search();
    if(submit) tab('search');
    return;
  }
  $('hint').textContent = (g.overview?.purpose?'':'未找到 README 用途说明。')+
    (raw?'「'+raw+'」匹配 '+matches.length+' 项'+(matches.length>16?'，显示前 16 项':'')+'。':'选择候选功能，或输入现象查找。')+
    (online && g.execution_enabled?' 每份报告最多自动补选一个相关测试。':'');
  const suggested = raw ? matches : matches.filter(f=>f.trigger.startsWith('--') ||
    (f.target && f.steps[0]?.role==='测试名称'));
  for(const f of (suggested.length?suggested:matches).slice(0,16)){
    const r=f.target||f.steps[0]||f.source_refs[0];
    const b=button('matches',f.trigger+(f.aliases.length?' · '+f.aliases[0]:''),
      (f.target?'实现候选':'出处')+' · '+where(r),()=>choose(f));
    b.dataset.feature=f.feature_id;
  }
  if(submit && raw) choose(matches[0]);
}
$('find').onsubmit = e=>{e.preventDefault();find(true)};
overview();
selectRun(0,true);
if(!events.length){
  const n = g.nodes.find(n=>n.file===run?.test_id?.split('::')[0] && n.line===run.line) || g.nodes[0];
  if(n) show(n);
  else if(files.length) files.onchange();
  else $('name').textContent='未识别到函数';
}
tab(events.length?'trace':'search');
search();
find();
