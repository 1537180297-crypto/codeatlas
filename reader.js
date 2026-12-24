// 查看器只接受由服务端还原的定位对象。模型文字始终按纯文本显示。
function openEvidence(ref){
  if(ref.snapshot_id!==g.snapshot_id || !Object.hasOwn(g.sources,ref.file)){
    $('qaState').textContent='引用与当前快照不符。';
    return;
  }
  if(ref.seq==null){
    showRef(ref);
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
    add('small','AB'[i]+' · '+runLabel(r)+' · '+id+' / '+r.scenario_id);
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
    const rows=g.sources[opened].split(/\r\n?|\n/);
    const count=rows.length-(rows.at(-1)==='');
    selectLines(Math.max(1,position.line-2),Math.min(count,position.line+2));
  }
  function updateRuns(){
    for(const id of ['runA','runB']){
      const el=$(id), prev=el.value;
      el.replaceChildren(new Option(id==='runA'?'仅源码':'不对照',''));
      for(const r of g.runs){
        if(r.snapshot_id===g.snapshot_id && r.scenario_id)
          el.add(new Option(runLabel(r)+' · '+(r.test_id||r.run_id.slice(0,8)),r.run_id));
      }
      el.value=prev;
      if(el.selectedIndex<0) el.selectedIndex=0;
    }
  }
  updateRuns();
  if(run?.scenario_id) $('runA').value=run.run_id;
  new MutationObserver(updateRuns).observe($('runChoice'),{childList:true});
  useCurrent();
  let firstOpen=true;
  $('qa').ontoggle=()=>{
    if(!firstOpen || !$('qa').open) return;
    firstOpen=false;
    if(!state.textContent){
      useCurrent();
      if(run?.scenario_id) $('runA').value=run.run_id;
    }
  };
  panel.hidden=false;
  state.textContent='';
  $('useLine').onclick=useCurrent;
  panel.oninput=clearPreview;
  code.addEventListener('mouseup',()=>{
    const selection=getSelection();
    if(busy || !selection.rangeCount || selection.isCollapsed) return;
    const range=selection.getRangeAt(0);
    const row=node=>(node.nodeType===1?node:node.parentElement)?.closest('#code > div');
    const first=row(range.startContainer), last=row(range.endContainer);
    if(!first || !last) return;
    selectLines(Number(first.firstChild.textContent),Number(last.firstChild.textContent));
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
      const res=await fetch(send?'ask':'preview',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
      const result=await res.json();
      if(!res.ok) throw Error(result.error);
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
      state.textContent=err.message+'。可继续查看源码与回放。';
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
