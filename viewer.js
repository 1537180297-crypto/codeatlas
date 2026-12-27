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
let view, cursor=-1, timer, position, pin, reversed=false, expanded=false, activeRange='', query='';
const trail=[];
const where = r => r.file + ':' + r.line;
function sourceRows(file){
  if(!lines.has(file)){
    const rows=g.sources[file].split(/\r\n?|\n/);
    if(rows.at(-1)==='') rows.pop();
    lines.set(file,rows);
  }
  return lines.get(file);
}
const snippet = r => (sourceRows(r.file)[r.line-1] || '').trim().slice(0,160);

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
function tab(next){
  view=next;
  for(const b of document.querySelectorAll('[data-view]')){
    const active = b.dataset.view === view;
    b.classList.toggle('active', active);
    $(b.dataset.view).hidden = !active;
  }
  if(view==='trace' && cursor>=0){
    const box=$('events');
    box.scrollTop=box.children[cursor].offsetTop-box.clientHeight/3;
  }
}
for(const b of document.querySelectorAll('[data-view]')) b.onclick = () => tab(b.dataset.view);

function overview(){
  const info = g.overview;
  $('back').hidden = !online;
  $('project').textContent = g.source.replace('https://github.com/','') + '　/　' + g.revision.slice(0,12);
  if(g.upstream) $('project').textContent=g.upstream.source.replace('https://github.com/','')+'　/　'+g.upstream.revision.slice(0,12)+' · 受控样例';
  $('project').title = (g.upstream?.revision||g.revision)+' · '+g.snapshot_id;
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
  files.onchange = () => {
    const f = files.value;
    show({name:f,file:f,line:sourceRows(f).length?1:null});
  };
}
function depth(file){
  return g.analysis?.[file] || (g.files[file]?.language==='text' ? '文本' : '历史快照');
}
function locate(file,line,site){
  if(!Object.hasOwn(g.sources,file)) return;
  const rows = sourceRows(file);
  const hasLine = typeof line==='number' && line>=1 && rows.length>=line;
  if(opened!==file || (hasLine && (line<=base || line>base+code.childElementCount))){
    opened = files.value = file;
    code.replaceChildren();
    base = rows.length>10000 ? Math.max(0,(hasLine?line:1)-1000) : 0;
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
  if(!hasLine) return;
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
  show(n,r.line,sites.get(r.site_id));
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
      where(s)+':'+s.column+' · '+type+' · '+status+' · '+s.evidence,()=>show(owner,s.line,s));
    el.classList.toggle('active',s.site_id===(site||pin)?.site_id);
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
function remember(){
  pause();
  if(!position) return;
  trail.push({position,pin,view,current,runId:run?.run_id,scene:run?.scenario_id,
    range:activeRange,cursor,checked,reversed,expanded,question:query,
    mapState:typeof CodeAtlasMap!=='undefined'?CodeAtlasMap.getState():null,
    filter:$('filter').value,top:code.scrollTop,left:code.scrollLeft,scroll:window.scrollY,
    panels:['steps','events','list','links','matches'].map(id=>[$(id).scrollTop,$(id).scrollLeft]),
    details:[...document.querySelectorAll('details')].map(el=>el.open)});
  if(trail.length>50) trail.shift();
  $('returnTo').disabled=false;
}
function show(n,line=n.line,site=null){
  remember();
  display(n,line,site);
}
function display(n,line=n.line,site=null,following=false){
  position={n,line,site,following};
  selected=n.id;
  if(!following) pin=site;
  const e=events[cursor];
  $('context').textContent=[
    pin && '静态调用点 '+where(pin)+':'+pin.column+' · '+pin.expression.slice(0,60),
    !following && e && '回放停在 #'+(e.seq??cursor+1)+'，点击回放位置可返回'
  ].filter(Boolean).join('　');
  $('name').textContent = n.qualname||n.name;
  const rows = Object.hasOwn(g.sources,n.file) ? sourceRows(n.file) : [];
  const hasLine = typeof line==='number' && line>=1 && rows.length>=line;
  const locText = hasLine ? ('L'+line+(site?':'+site.column:'')) : '文件级定位';
  const noteReason = n.reason || (!rows.length && Object.hasOwn(g.sources,n.file) ? '空文件' : '');
  $('position').textContent = n.file+'　'+locText+' · '+depth(n.file)+(noteReason?' · '+noteReason:'');
  locate(n.file,line,site);
  relationships(n,site);
  if(n.event && !n.id){
    const options = (n.candidates||[]).map(id=>index.get(id)).filter(Boolean);
    $('candidates').textContent = options.length?'候选定义 · 尚未唯一定位':'没有可跳转的候选定义，已显示事件原始位置';
    for(const option of options) definition('candidates',option);
  }
  for(const b of document.querySelectorAll('[data-id]')) b.classList.toggle('active',b.dataset.id===selected);
  for(const b of document.querySelectorAll('[data-ref]')) b.classList.toggle('active',b.dataset.ref===n.file+':'+line);
  const active=$('steps').querySelector('.active');
  if(view==='route' && active){
    const box=$('steps');
    box.scrollTop=active.offsetTop-box.clientHeight/3;
  }
}
function search(){
  const q = $('filter').value.trim().toLowerCase(), box = $('list');
  box.replaceChildren();
  for(const n of g.nodes) if((n.qualname+' '+n.file).toLowerCase().includes(q)) definition('list',n);
  for(const [file,text] of Object.entries(g.sources)){
    if(file.toLowerCase().includes(q)) button('list',file,depth(file),()=>show({file,name:file,line:sourceRows(file).length?1:null}));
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

// 实例筛选只改变播放器的窗口，核对和调用链始终以整次运行作为依据。
function jumpTo(e,save=true){
  if(save) remember();
  if(!events.includes(e) && activeRange) selectRun(g.runs.indexOf(run));
  seek(events.indexOf(e),false);
}
function symbolTarget(ref){
  const n=index.get(ref?.node);
  return ['核对位置','入口候选','测试名称','直接引用'].includes(ref?.role) &&
    n?.file===ref.file && n.line===ref.line;
}
function hit(r,ref){
  return matchEvent(g,r,ref,index.get(ref?.node),symbolTarget(ref));
}
function pause(){
  clearInterval(timer);
  timer=null;
  $('play').textContent='播放';
}
function eventName(e){
  const n=index.get(e.node)||e;
  const kind=e.event==='return' ? (run?'正常返回':'退出') : kinds[e.event];
  return kind+' · '+(n.qualname||n.name);
}
function seek(i,save=true){
  const e=events[i];
  if(!e) return;
  if(save) remember();
  cursor=i;
  const box=$('events'), el=box.children[i];
  box.querySelector('.active')?.classList.remove('active');
  el.classList.add('active');
  if(!box.parentNode.hidden) box.scrollTop=el.offsetTop-box.clientHeight/3;
  $('prev').disabled=i===0;
  $('next').disabled=i===events.length-1;
  $('scrub').value=i;
  $('meter').textContent=(i+1)+' / '+events.length;
  $('now').textContent='#'+(e.seq??i+1)+'　'+eventName(e)+'　'+where({file:e.file||index.get(e.node).file,line:e.line});
  $('keyLine').value=String(i);
  if($('keyLine').selectedIndex<0) $('keyLine').value='';
  display(index.get(e.node)||e,e.line,null,true);
  if(typeof CodeAtlasMap!=='undefined') CodeAtlasMap.setPlayback(run,events,cursor);
  if(i===events.length-1) pause();
}
$('prev').onclick=()=>seek(cursor-1);
$('next').onclick=()=>seek(cursor+1);
$('now').onclick=()=>seek(cursor);
$('play').onclick=()=>{
  if(timer) return pause();
  remember();
  if(cursor===events.length-1) seek(0,false);
  $('play').textContent='暂停';
  timer=setInterval(()=>seek(cursor+1,false),650);
};
let scrubbing=false;
$('scrub').oninput=()=>{
  const next=Number($('scrub').value);
  if(next===cursor) return;
  if(!scrubbing) remember();
  scrubbing=true;
  seek(next,false);
};
$('scrub').onchange=$('scrub').onblur=()=>{scrubbing=false};
$('keyLine').onchange=()=>{if($('keyLine').value!=='') seek(Number($('keyLine').value))};
document.addEventListener('visibilitychange',()=>{if(document.hidden) pause()});

function keyLines(steps=[]){
  const menu=$('keyLine'), keys=new Map();
  menu.replaceChildren(new Option('跳到关键行…',''));
  for(const s of steps){
    const e=hit(run,s);
    if(e) keys.set(e,s.role);
  }
  // 有命中时只列路线关键行，完整记录仍可从事件列表逐条查阅。
  const hasRoute=events.some(e=>keys.has(e));
  for(const [i,e] of events.entries()){
    const n=index.get(e.node)||e;
    if(hasRoute ? keys.has(e) : i===0 || i===events.length-1 || ['call','unwind','raise','handled'].includes(e.event)){
      menu.add(new Option('#'+(e.seq??i+1)+' '+(keys.get(e)||eventName(e))+' · '+n.file+':'+e.line,i));
    }
  }
  if(cursor>=0 && [...menu.options].some(o=>o.value===String(cursor))) menu.value=cursor;
}
function runLabel(r){
  return r.example?.label || (r.feature_id?'补选 · '+r.trigger:g.sample?'受控样例':'首批');
}
function exampleFor(r){
  return r && r.snapshot_id===g.snapshot_id && r.example?.feature_id===current?.feature_id ? r.example : null;
}
function compare(){
  const ex=run?.example;
  $('exampleInfo').hidden=$('comparison').hidden=!ex;
  $('outputs').replaceChildren();
  if(!ex) return;
  $('exampleInfo').textContent=ex.label+'　·　命令退出码 '+ex.command_exit+'　·　业务函数进入 '+ex.business_calls+
    ' 次　·　'+ex.output.trim().split('\n').at(-1).trim();
  g.runs.forEach((r,i)=>{
    if(!r.example || r.snapshot_id!==g.snapshot_id) return;
    const x=r.example,b=button('outputs',x.label,'命令退出码 '+x.command_exit+' · 业务函数进入 '+x.business_calls+' 次',()=>switchRun(i));
    const pre=document.createElement('pre');
    pre.textContent=x.output;
    b.append(pre);
    b.classList.toggle('active',r===run);
  });
}
function selectRun(i,range=''){
  pause();
  cursor=-1;
  pin=null;
  run=g.runs[i];
  const full=runEvents(g,run);
  const ranges=run?.truncated?[]:instances(full);
  const group=ranges.find(x=>String(x.id)===range);
  events=group ? full.slice(group.start,group.end+1) : full;
  const picker=$('instance');
  picker.hidden=!ranges.length;
  picker.replaceChildren(new Option('整段场景 · '+full.length+' 条事件',''));
  for(const x of ranges){
    const name=index.get(x.node)?.qualname||x.node;
    picker.add(new Option(name+' · 调用 #'+x.id+' → #'+full[x.end].seq,x.id));
  }
  picker.value=activeRange=group ? range : '';
  const menu=$('runChoice');
  menu.replaceChildren();
  g.runs.forEach((r,j)=>{
    if(r.snapshot_id!==g.snapshot_id) return;
    const title=runLabel(r)+' · '+(r.test_id||'无测试')+' · '+r.run_id.slice(0,8)+' / 场景 '+r.scenario_id.split('/').at(-1);
    menu.add(new Option(title,j));
  });
  menu.value=i;
  menu.hidden=!run;
  const notice=[];
  if(g.runs.some(r=>r.snapshot_id!==g.snapshot_id)) notice.push('其他版本的运行记录已隔离。');
  if(run){
    $('run').className=run.status;
    $('status').textContent=(g.sample?'受控样例 · '+g.sample:'仓库自带测试')+'　'+labels[run.status]+
      (run.exit_code==null?'':' · 测试退出码 '+run.exit_code)+(run.truncated?' · 轨迹不完整':'');
    $('test').textContent=[run.framework,run.test_id,run.python&&'Python '+run.python,run.kernel].filter(Boolean).join('　');
    $('reason').textContent=run.reason || '仅采集测试期间项目主线程。未观测到某行不能证明它从未执行。';
    $('env').textContent=JSON.stringify(run,null,2);
    if(run.status!=='passed' || run.truncated || !full.length){
      notice.push([labels[run.status],run.reason,run.truncated?'采集不完整，只能回放已记录部分':'',
        !full.length?'没有匹配当前快照和场景的事件，可继续阅读源码':''].filter(Boolean).join(' · '));
    }
  }else{
    $('run').className='';
    $('status').textContent=events.length?'可信本地追踪 · 主线程，返回也可能是暂停或异常':'静态快照';
    $('env').textContent=$('reason').textContent=$('test').textContent='';
    if(!events.length) notice.push(g.pending?'静态快照已就绪，等待隔离测试。':'暂无可回放事件，仍可查阅源码和静态关系。');
  }
  $('progress').textContent=g.pending?'等待测试':run?runLabel(run)+' · '+labels[run.status]+(run.truncated?' · 不完整':''):
    events.length?'可信本地追踪':'静态快照';
  $('progress').classList.toggle('warn',!!notice.length);
  $('notice').textContent=notice.join(' ');
  $('env').textContent+='\n快照 '+g.snapshot_id;
  $('events').replaceChildren();
  events.forEach((e,j)=>{
    const n=index.get(e.node)||e;
    button('events','#'+(e.seq??j+1)+'　'+eventName(e),
      n.file+':'+e.line+(e.frame_id!=null?' · 调用 #'+e.frame_id:'')+
      (e.parent_frame_id!=null?' ← 父调用 #'+e.parent_frame_id:'')+(!e.node?' · 未唯一定位':''),()=>seek(j));
  });
  $('traceHeading').textContent='事件先后 · '+events.length+' 条，唯一定位 '+events.filter(e=>e.node).length+
    ' 条'+(group?' · 仅当前调用':' · 整段场景');
  $('transport').hidden=!events.length;
  $('play').disabled=events.length<2;
  $('scrub').max=Math.max(0,events.length-1);
  if(!events.length) $('events').textContent='没有可回放的事件';
  compare();
  if(current) renderRoute();
  else keyLines();
  if(typeof CodeAtlasMap!=='undefined') CodeAtlasMap.setPlayback(run,events,cursor);
}
function focusRun(){
  const ex=exampleFor(run);
  const judge=ex?.steps.find(s=>s.role==='关键判断');
  if(events.length){
    const i=judge?events.indexOf(hit(run,judge)):0;
    seek(Math.max(i,0),false);
  }else{
    const n=g.nodes.find(n=>n.file===run?.test_id?.split('::')[0] && n.line===run.line) || g.nodes[0];
    if(n) display(n);
    else if(files.length) display({name:files.value,file:files.value,line:sourceRows(files.value).length?1:null});
    else $('name').textContent='未识别到函数';
  }
}
function switchRun(i,range=''){
  remember();
  const example=g.runs[i]?.example;
  if(example && current?.feature_id!==example.feature_id){
    current=g.features.find(f=>f.feature_id===example.feature_id);
    highlightFeature();
  }
  selectRun(i,range);
  focusRun();
}
$('runChoice').onchange=()=>switchRun(Number($('runChoice').value));
$('instance').onchange=()=>switchRun(g.runs.indexOf(run),$('instance').value);

function observedChain(target){
  // 仅追随同场景中有父调用编号的真实进入事件，不能用相邻事件猜测父子关系。
  const frames = new Map(runEvents(g,run).filter(e=>e.event==='call' && e.frame_id).map(e=>[e.frame_id,e]));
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
      where(e)+(e.node?'':' · 定义未唯一匹配'),()=>jumpTo(e));
    b.dataset.ref=where(e);
  }
}

const explanations={
  '测试输入':'测试把这组输入交给被测代码。','入口':'从这里进入处理流程，沿引用查下游。',
  '参数解析':'把输入解析为后续判断使用的参数。','回调登记':'登记稍后由框架调用的函数。',
  '关键判断':'核对条件和后续分支实际经过的行。','结果候选':'核对这里的输出、返回或退出行为。',
  '断言':'检查测试预期，内部路径仍需单独核对。','静态引用':'查看引用和可能的下游定义。',
  '测试名称':'从已有用例查找输入与预期。','入口候选':'可能接收输入的定义，需核对实际调用。',
  '参数':'查找这个选项的声明和处理逻辑。','报错':'核对触发错误的条件与结果。'
};
function highlightFeature(){
  for(const b of $('matches').children) b.classList.toggle('active',b.dataset.feature===current?.feature_id);
}
function routeButton(box,s,next){
  const observed=hit(run,s);
  const badge=observed?'本次 #'+(observed.seq??events.indexOf(observed)+1):s.site_id?'静态引用':s.node?'推测 · 未观测':'原文 · 路径未知';
  const b=button(box,s.role+' · '+where(s),snippet(s),()=>{
    if(observed) jumpTo(observed);
    else showRef(s);
  });
  const info=document.createElement('small'), tag=document.createElement('strong');
  tag.textContent=badge+(next?'　→ '+next.role:'');
  info.textContent=s.explanation||explanations[s.role]||'核对原文和上下文，确认与输入的关系。';
  b.prepend(tag);
  b.insertBefore(info,b.lastChild);
  b.dataset.ref=where(s);
  b.classList.toggle('active',opened===s.file && position?.line===s.line);
}
function renderRoute(){
  const f=current, ex=exampleFor(run), steps=ex?.steps||f.steps;
  $('title').textContent = ex?.label||f.trigger;
  $('intro').textContent = (reversed?'逆向阅读':'阅读顺序')+' · 箭头为阅读建议，# 为本场景事件。';
  $('guide').hidden=false;
  $('reverse').textContent=reversed?'按入口顺读':'从结果倒查';
  $('branches').textContent=expanded?'收起分支与引用':'展开分支与引用';
  $('steps').replaceChildren();
  $('extra').replaceChildren();
  const targetHit = hit(run,f.target);
  const goal = ex ? '帮助退出行' : symbolTarget(f.target) ? '目标函数进入事件' : '目标行';
  observedChain(ex?hit(run,steps.at(-1)):targetHit);
  $('summary').textContent = checked.startsWith('正在') ? checked :
    f.target && run ? runLabel(run)+' · '+labels[run.status]+' · '+goal+' '+where(f.target)+
      (targetHit?' 已观测 #'+targetHit.seq:' 本次未观测')+(run.truncated?' · 轨迹不完整':'') : '';
  $('gaps').textContent = ex?'受控样例的输出、退出码和业务调用次数由测试断言核对。':f.gaps.join(' ');
  const references = $('evidence');
  references.replaceChildren();
  $('refs').hidden = !f.source_refs.length;
  for(const r of f.source_refs) button('evidence',r.role+' · '+where(r),snippet(r),()=>showRef(r));
  const {visible,extra}=routeSteps(steps,expanded,reversed);
  visible.forEach((s,i)=>routeButton('steps',s,visible[i+1]));
  if(!expanded) for(const s of extra) routeButton('extra',s);
  if(expanded){
    if(ex){
      for(const [i,r] of g.runs.entries()){
        if(r!==run && exampleFor(r)) button('steps','切换分支 · '+r.example.label,r.example.steps.at(-1).explanation,()=>switchRun(i));
      }
    }
    // 分支在同一调用的实际记录中展开，不将其他调用的下一行当作本次走向。
    const rows=runEvents(g,run);
    for(const s of steps.filter(s=>s.role==='关键判断')){
      for(const [i,e] of rows.entries()){
        if(!s.node || e.node!==s.node || e.file!==s.file || e.line!==s.line || e.event!=='line' || !e.frame_id) continue;
        const next=rows.slice(i+1).find(x=>x.frame_id===e.frame_id && ['line','return','unwind','yield'].includes(x.event));
        if(next) button('steps','判断 #'+e.seq+' 后 · 同一调用 #'+e.frame_id,
          '#'+next.seq+' '+eventName(next)+' · '+where(next),()=>jumpTo(next));
      }
    }
    $('relationships').open=true;
  }
  keyLines(steps);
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
    const ambiguous = runEvents(g,r).some(e=>!e.node);
    button('results',runLabel(r)+' · '+labels[r.status]+' · '+match+' · '+completeness,
      [r.test_id,r.reason,ambiguous?'含未唯一定位的事件':'',r.run_id.slice(0,8)].filter(Boolean).join(' · '),()=>{
        remember();
        tab('trace');
        selectRun(i);
        if(observed) seek(events.indexOf(observed),false);
        else focusRun();
        $('player').scrollIntoView({block:'start'});
      }).classList.toggle('active',run===r);
  });
}
$('reverse').onclick=()=>{
  remember();
  reversed=!reversed;
  renderRoute();
  $('steps').scrollTop=0;
  const s=routeSteps(exampleFor(run)?.steps||current.steps,expanded,reversed).visible[0];
  if(s) follow(s);
};
$('branches').onclick=()=>{expanded=!expanded;renderRoute()};
function follow(s){
  const e=hit(run,s);
  if(e) jumpTo(e,false);
  else display(index.get(s.node)||{name:s.role,file:s.file,line:s.line},s.line,sites.get(s.site_id));
}
function startFeature(){
  const steps=exampleFor(run)?.steps||current.steps;
  const first=steps.find(s=>s.role==='关键判断')||current.target||steps[0]||current.source_refs[0];
  if(events.length && !hit(run,first)) seek(0,false);
  if(first) follow(first);
}
let request = 0;
async function choose(f,fromForm=false){
  if(!fromForm) remember();
  const version = ++request;
  current = f;
  pin=null;
  reversed=expanded=false;
  tab('route');
  highlightFeature();
  checked = f.target ? '仅核对已有证据。离线、本地或停用隔离时不会补选。' : '缺少目标行，未补选。';
  const existing = g.runs.findIndex(r=>hit(r,f.target));
  if(!exampleFor(run) && existing>=0 && (run!==g.runs[existing] || activeRange)) selectRun(existing);
  if(typeof CodeAtlasMap!=='undefined') CodeAtlasMap.revealSource?.(true);
  renderRoute();
  startFeature();
  const original=position;
  if(!online || !g.execution_enabled || !f.target) return;
  checked = '正在核对已有运行。若未命中，将在隔离环境补选一例…';
  $('summary').textContent = $('checkNote').textContent = checked;
  try{
    const reply = await fetch('check',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(f.feature_id)});
    const data = await reply.json();
    if(version!==request) return;
    if(data.error) checked = data.error;
    else if(data.runs.some(r=>r.snapshot_id!==g.snapshot_id)){
      checked='报告版本已变化，保留本页原记录。请重新打开报告。';
    }
    else{
      checked = data.note;
      g.runs = data.runs;
      g.events = data.events;
      const i = g.runs.findIndex(r=>hit(r,f.target));
      const same=g.runs.findIndex(r=>r.run_id===run?.run_id && r.scenario_id===run?.scenario_id);
      const keep=position!==original && same>=0;
      const old=position, last=cursor, site=pin;
      selectRun(keep?same:i<0?g.runs.length-1:i,keep?$('instance').value:'');
      if(keep){
        pin=site;
        seek(last,false);
        if(!old.following) display(old.n,old.line,old.site);
      }else startFeature();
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
  if(submit) remember();
  query=$('question').value;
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
    $('guide').hidden=true;
    keyLines();
    $('intro').textContent = $('gaps').textContent = '';
    $('steps').replaceChildren();
    $('more').hidden = $('observed').hidden = $('refs').hidden = true;
    $('hint').textContent = !g.features?'历史报告保留原始源码和事件。重新导入可建立功能索引。':
      (raw?'未找到对应行为，已转到原文检索。':'缺少可用的行为材料，可按文件、定义或原文查找。');
    $('filter').value=raw;
    search();
    if(submit){
      tab('search');
      if(typeof CodeAtlasMap!=='undefined') CodeAtlasMap.revealSource?.(true);
    }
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
  if(submit && raw) choose(matches[0],true);
  else highlightFeature();
}
$('returnTo').onclick=()=>{
  pause();
  const saved=trail.pop();
  $('returnTo').disabled=!trail.length;
  if(!saved) return;
  ++request;
  $('question').value=saved.question;
  find();
  $('filter').value=saved.filter;
  search();
  current=saved.current;
  highlightFeature();
  checked=saved.checked.startsWith('正在')?'请重新选择功能核对最新记录。':saved.checked;
  reversed=saved.reversed;
  expanded=saved.expanded;
  const i=g.runs.findIndex(r=>r.run_id===saved.runId && r.scenario_id===saved.scene);
  if(!current){
    $('guide').hidden=$('checks').hidden=true;
    $('summary').textContent='';
    $('title').textContent='从上方选择一个功能';
    $('intro').textContent=$('gaps').textContent='';
    $('steps').replaceChildren();
    $('more').hidden=$('refs').hidden=$('observed').hidden=true;
  }
  selectRun(i<0?g.runs.findIndex(r=>r.snapshot_id===g.snapshot_id):i,saved.range);
  tab(saved.view);
  pin=saved.pin;
  if(events.length) seek(Math.max(saved.cursor,0),false);
  const p=saved.position;
  display(p.n,p.line,p.site,p.following);
  if(saved.mapState && typeof CodeAtlasMap!=='undefined') CodeAtlasMap.restoreState(saved.mapState);
  document.querySelectorAll('details').forEach((el,j)=>el.open=saved.details[j]);
  code.scrollTop=saved.top;
  code.scrollLeft=saved.left;
  ['steps','events','list','links','matches'].forEach((id,j)=>$(id).scrollTo(saved.panels[j][1],saved.panels[j][0]));
  window.scrollTo(0,saved.scroll);
};

function stopWaiting(message){
  g.pending=false;
  $('notice').textContent=message;
  $('progress').textContent='未加载运行结果';
  $('progress').classList.add('warn');
}
async function waitForRun(){
  // 导入阶段只轮询摘要。完成时再取一次同版记录，保留当前阅读位置。
  for(let i=0;i<60;i++){
    await new Promise(resolve=>setTimeout(resolve,2000));
    try{
      const rows=await (await fetch('/history')).json();
      if(rows.find(r=>r.key===location.pathname.split('/')[2])?.status==='pending') continue;
      const graph=await (await fetch('atlas.json')).json();
      if(graph.snapshot_id!==g.snapshot_id || graph.runs.some(r=>r.snapshot_id!==g.snapshot_id)){
        stopWaiting('报告版本已变化，已阻止加载其他版本的事件。请重新打开报告。');
        return;
      }
      if(graph.pending) continue;
      const old=position;
      Object.assign(g,{pending:false,runs:graph.runs,events:graph.events,execution_enabled:graph.execution_enabled});
      $('stats').textContent=$('stats').textContent.replace(/\d+ 条事件$/,g.events.length+' 条事件');
      checked='首批记录已更新，可重新选择功能核对或补选。';
      selectRun(g.runs.findIndex(r=>r.snapshot_id===g.snapshot_id));
      if(!g.runs.length && graph.warnings.length){
        $('notice').textContent=graph.warnings.at(-1);
        $('progress').classList.add('warn');
      }
      if(events.length) seek(0,false);
      if(old) display(old.n,old.line,old.site);
      return;
    }catch{ /* 暂时断开时仍能阅读静态内容 */ }
  }
  stopWaiting('尚未收到运行结果，请稍后重新打开报告。');
}
$('find').onsubmit = e=>{e.preventDefault();find(true)};
overview();
selectRun(g.runs.findIndex(r=>r.snapshot_id===g.snapshot_id));
tab(events.length?'trace':'search');
search();
find();
if(run?.example){
  $('overview').open=false;
  $('question').value='--help';
  find();
  current=g.features.find(f=>f.feature_id===run.example.feature_id);
  if(current){
    tab('route');
    highlightFeature();
    renderRoute();
  }
}
focusRun();
if(typeof window!=='undefined') window.__atlasPlayback = () => ({
  run, events, cursor,
  sync: (save=false) => { if(events.length && cursor>=0) seek(cursor,save); else focusRun(); },
});
if(online && g.pending) waitForRun();
