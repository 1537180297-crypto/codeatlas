function enclosingNode(nodes,ref){
  return nodes.filter(n=>n.file===ref.file && (n.first??n.line)<=ref.line && n.end>=ref.line)
    .sort((a,b)=>(a.end-a.line)-(b.end-b.line) || b.column-a.column)[0];
}

function defaultRun(graph,current){
  const usable=graph.runs.filter(r=>r.snapshot_id===graph.snapshot_id && r.scenario_id &&
    r.status!=='not_run' && (r.status==='passed' || runEvents(graph,r).length));
  return (usable.includes(current)?current:usable[0])?.run_id||'';
}

async function readReply(response){
  let result;
  try{
    result=JSON.parse(await response.text());
  }catch{
    throw Error('问答服务响应异常（HTTP '+response.status+'）');
  }
  if(!response.ok) throw Error(result?.error||'问答请求失败（HTTP '+response.status+'）');
  return result;
}

function edgeRow(box,bottom){
  if(!box.clientHeight) return bottom?box.lastElementChild:box.firstElementChild;
  const top=box.scrollTop, end=top+box.clientHeight;
  const rows=[...box.children];
  if(bottom){
    for(let i=rows.length-1; i>=0; i--) if(rows[i].offsetTop<end) return rows[i];
    return box.lastElementChild;
  }
  return rows.find(r=>r.offsetTop+r.offsetHeight>top)||box.firstElementChild;
}

function emptyRowEnd(range,last){
  const node=range.endContainer;
  if(node===last) return range.endOffset<=1;
  if(node===last.firstChild || node.parentNode===last.firstChild) return true;
  if(range.endOffset!==0) return false;
  const firstCode=last.firstChild?.nextSibling;
  return !firstCode || node===firstCode || (node.parentNode===firstCode && node===firstCode.firstChild);
}

function codeRow(node){
  return (node?.nodeType===1?node:node?.parentElement)?.closest('#code > div')||null;
}

// Range 的结束位置不属于选区。区外松开时将两端限制在当前可见源码行内。
function selectedRows(range,box){
  if(!box.childElementCount || !range.intersectsNode(box)) return null;
  const first=range.startContainer===box?box.children[range.startOffset]:
    codeRow(range.startContainer)||edgeRow(box,false);
  let last=range.endContainer===box?box.children[range.endOffset-1]:codeRow(range.endContainer);
  if(range.endContainer!==box){
    if(!last) last=edgeRow(box,true);
    else if(last!==first && emptyRowEnd(range,last)) last=last.previousElementSibling;
  }
  if(!first || !last) return null;
  const start=Number(first.firstChild.textContent), end=Number(last.firstChild.textContent);
  return start<=end?[start,end]:null;
}

// 查看器只接受由服务端还原的定位对象。模型文字始终按纯文本显示。
function openEvidence(ref){
  if(ref.snapshot_id!==g.snapshot_id || !Object.hasOwn(g.sources,ref.file)){
    $('qaState').textContent='引用与当前快照不符。';
    return;
  }
  if(ref.seq==null){
    const node=enclosingNode(g.nodes,ref);
    if(node) show(node,ref.line);
    else showRef(ref);
  }else{
    const i=g.runs.findIndex(r=>r.snapshot_id===g.snapshot_id &&
      r.run_id===ref.run_id && r.scenario_id===ref.scenario_id);
    const event=i<0?null:runEvents(g,g.runs[i]).find(e=>e.seq===ref.seq &&
      e.file===ref.file && e.line===ref.line);
    if(!event){
      $('qaState').textContent='事件已失效，请刷新报告。';
      return;
    }
    remember();
    selectRun(i);
    tab('trace');
    jumpTo(event,false);
  }
  $('name').scrollIntoView({block:'start'});
}

function renderAnswer(data,model,answer){
  const card=document.createElement('div');
  $('answers').prepend(card);
  function add(tag,text){
    const el=document.createElement(tag);
    el.textContent=text;
    card.append(el);
    return el;
  }
  add('strong',data.question);
  add('small',model+' · '+data.file+' L'+data.start+'–'+data.end+' · '+data.snapshot_id);
  data.runs.forEach((id,i)=>{
    const r=g.runs.find(x=>x.run_id===id);
    add('small','AB'[i]+' · '+(r?runLabel(r)+' · '+id+' / '+r.scenario_id:id));
  });
  for(const [group,label] of [['facts','事实'],['hypotheses','推测'],['unknowns','未知']]){
    if(!answer[group].length) continue;
    add('h3',label);
    for(const item of answer[group]){
      const p=add('p',group==='unknowns'?item:item.text);
      for(const ref of item.refs||[]){
        const link=document.createElement('button');
        link.textContent=ref.key+(ref.seq==null?'':' · L'+ref.line);
        link.title=ref.file+' · '+(ref.scenario_id||'源码');
        link.onclick=()=>openEvidence(ref);
        p.append(link);
      }
    }
  }
  add('small','已核对引用位置。请点击引用核实结论。');
}

async function initReader(){
  const state=$('qaState'), panel=$('qaControls');
  state.textContent='正在读取模型配置…';
  const response=await fetch('/models');
  if(!response.ok) throw Error();
  const profiles=await response.json();
  for(const p of profiles){
    $('model').add(new Option(p.model+(p.configured?'':' · 未配置'),p.id));
  }
  $('model').value=(profiles.find(p=>p.configured)||profiles[0]).id;
  let preview=null, busy=false;
  function clearPreview(){
    preview=null;
    $('ask').disabled=true;
    $('payload').hidden=true;
    state.textContent='';
  }
  function selectLines(start,end){
    clearPreview();
    $('qaFile').textContent=opened;
    $('fromLine').value=start;
    $('toLine').value=end;
  }
  function useCurrent(){
    if(!position) return;
    const count=sourceRows(opened).length;
    if(!count){
      selectLines('','');
      state.textContent='当前文件为空，无可选源码行。';
      return;
    }
    selectLines(Math.max(1,position.line-2),Math.min(count,position.line+2));
  }
  function updateRuns(){
    for(const id of ['runA','runB']){
      const el=$(id), prev=el.value;
      el.replaceChildren(new Option(id==='runA'?'仅源码':'不对照',''));
      for(const r of g.runs){
        if(r.snapshot_id===g.snapshot_id && r.scenario_id)
          el.add(new Option(runLabel(r)+' · '+(labels[r.status]||r.status)+
            (r.truncated?' · 采集不完整':'')+' · '+(r.test_id||r.run_id.slice(0,8)),r.run_id));
      }
      el.value=prev;
      if(el.selectedIndex<0) el.selectedIndex=0;
    }
  }
  updateRuns();
  new MutationObserver(updateRuns).observe($('runChoice'),{childList:true});
  let firstOpen=true;
  function openPanel(){
    if(!firstOpen) return;
    firstOpen=false;
    $('runA').value=defaultRun(g,run);
    useCurrent();
  }
  $('qa').ontoggle=()=>{if($('qa').open) openPanel()};
  panel.hidden=false;
  state.textContent='';
  if($('qa').open) openPanel();
  $('useLine').onclick=useCurrent;
  panel.oninput=clearPreview;
  let dragging=false;
  code.addEventListener('mousedown',e=>{
    dragging=e.button===0 && !!codeRow(e.target);
  });
  document.addEventListener('mouseup',()=>{
    if(!dragging) return;
    dragging=false;
    const selection=getSelection();
    if(busy || !selection.rangeCount || selection.isCollapsed) return;
    const rows=selectedRows(selection.getRangeAt(0),code);
    if(!rows) return;
    openPanel();
    selectLines(...rows);
    $('qa').open=true;
    state.textContent='已选中源码，请核对范围和运行。';
  });
  async function submit(send){
    if(busy) return;
    const data={snapshot_id:g.snapshot_id,file:$('qaFile').textContent,
      start:$('fromLine').valueAsNumber,end:$('toLine').valueAsNumber,
      runs:[$('runA').value,$('runB').value].filter(Boolean),
      profile:$('model').value,question:$('askText').value.trim()};
    if(!$('runA').value && $('runB').value){
      state.textContent='请先选择运行 A。';
      return;
    }
    const profile=profiles.find(p=>p.id===data.profile);
    if(send){
      if(!preview) return;
      data.stamp=preview;
      preview=null;
    }else clearPreview();
    busy=true;
    const controls=panel.querySelectorAll('button,select,input,textarea');
    controls.forEach(el=>el.disabled=true);
    state.textContent=send?'正在请求 '+profile.model+'…':'正在本机核对选区…';
    try{
      let res;
      try{
        res=await fetch(send?'ask':'preview',{method:'POST',
          headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
      }catch{
        throw Error('无法连接问答服务');
      }
      const result=await readReply(res);
      if(send){
        renderAnswer(data,profile.model,result);
        $('payload').hidden=true;
        state.textContent='回答已生成。切换模型后可重新预览同一问题。';
      }else{
        $('payload').textContent=result.content;
        $('payload').hidden=false;
        preview=result.stamp;
        state.textContent=profile.configured?'请核对下方资料，确认后发送给 '+profile.model:'此模型未配置密钥，可继续查阅预览。';
      }
    }catch(err){
      clearPreview();
      state.textContent=(err.message||'问答请求失败')+'。'+(send?'请重新预览后再发送。':'')+'可继续查看源码与回放。';
    }finally{
      busy=false;
      controls.forEach(el=>el.disabled=false);
      $('ask').disabled=!preview || !profile.configured;
    }
  }
  $('preview').onclick=()=>submit(false);
  $('ask').onclick=()=>submit(true);
}

if(online) initReader().catch(()=>{
  $('qaState').textContent='问答服务不可用，可继续查看源码和回放。';
});
