// D3-A AI 项目导览、业务功能卡片、逐步关键源码与术语讲解（在线与离线单文件通用，全程 textContent 防 XSS）。
const CURRENT_SCHEMA_VERSION='d3a-v3';
const CURRENT_GUIDE_PROMPT_VERSION='guide-v3';
const CURRENT_WALKTHROUGH_PROMPT_VERSION='walkthrough-v3';
const KNOWN_PROFILE_MODELS={deepseek:'deepseek-v4-flash',openkodo:'glm-5.3'};

function currentReportKey(graph){
  if(typeof online!=='undefined' && online && typeof location!=='undefined'){
    const m=/^\/report\/([a-z0-9-]{1,48})\/atlas\.html$/.exec(location.pathname||'');
    if(m) return m[1];
  }
  return (graph && typeof graph.report_key==='string') ? graph.report_key : '';
}

function expectedModelForProfile(profile,profilesList){
  if(Array.isArray(profilesList) && profilesList.length){
    const hit=profilesList.find(p=>p.id===profile);
    if(hit) return hit.model;
  }
  return Object.hasOwn(KNOWN_PROFILE_MODELS,profile) ? KNOWN_PROFILE_MODELS[profile] : '';
}

function isValidGuideDoc(doc,profileKey,graph,profilesList){
  if(!doc || typeof doc!=='object' || !graph) return false;
  if(doc.status!=='complete') return false;
  if(doc.snapshot_id!==graph.snapshot_id) return false;
  if(doc.schema_version!==CURRENT_SCHEMA_VERSION || doc.prompt_version!==CURRENT_GUIDE_PROMPT_VERSION) return false;
  const rk=currentReportKey(graph);
  if(rk && doc.report_key!==rk) return false;
  const prof=doc.profile;
  if(typeof prof!=='string' || !prof || (profileKey && prof!==profileKey)) return false;
  const expModel=expectedModelForProfile(prof,profilesList);
  if(!expModel || doc.model!==expModel) return false;
  if(!Array.isArray(doc.modules) || !doc.modules.length) return false;
  if(!Array.isArray(doc.business_features) || !doc.business_features.length) return false;
  return true;
}

function isValidWalkthroughDoc(doc,key,graph,profilesList){
  if(!doc || typeof doc!=='object' || !graph) return false;
  if(doc.status!=='complete') return false;
  if(doc.snapshot_id!==graph.snapshot_id) return false;
  if(doc.schema_version!==CURRENT_SCHEMA_VERSION || doc.prompt_version!==CURRENT_WALKTHROUGH_PROMPT_VERSION) return false;
  const rk=currentReportKey(graph);
  if(rk && doc.report_key!==rk) return false;
  const prof=doc.profile;
  if(typeof prof!=='string' || !prof) return false;
  const expModel=expectedModelForProfile(prof,profilesList);
  if(!expModel || doc.model!==expModel) return false;
  if(typeof doc.fingerprint!=='string' || !/^[0-9a-f]{64}$/i.test(doc.fingerprint)) return false;
  const expectedKey='wt_'+doc.fingerprint.slice(0,16);
  if(doc.cache_key!==expectedKey) return false;
  if(key && key!==expectedKey) return false;
  if(!Array.isArray(doc.steps) || doc.steps.length<3 || doc.steps.length>7) return false;
  return true;
}

function validCachedGuides(graph,profilesList){
  const out={};
  for(const [profile,doc] of Object.entries(graph.guides||{})){
    if(isValidGuideDoc(doc,profile,graph,profilesList)){
      out[profile]=doc;
    }
  }
  return out;
}

function validCachedWalkthroughs(graph,profilesList){
  const out=[];
  for(const [key,doc] of Object.entries(graph.walkthroughs||{})){
    if(isValidWalkthroughDoc(doc,key,graph,profilesList)){
      out.push({key,doc});
    }
  }
  out.sort((a,b)=>String(b.doc.generated_at||'').localeCompare(String(a.doc.generated_at||'')));
  return out;
}

function findCachedWalkthrough(graph,featureKey,profile,guideProfile,profilesList){
  const valid=validCachedWalkthroughs(graph,profilesList).filter(item=>item.doc.feature_key===featureKey);
  if(!valid.length) return null;
  if(profile){
    const byProf=valid.filter(item=>item.doc.profile===profile);
    if(!byProf.length) return null;
    if(guideProfile){
      const exact=byProf.find(item=>item.doc.request_target?.guide_profile===guideProfile);
      if(exact) return exact;
    }
    return byProf[0];
  }
  if(guideProfile){
    const sameGuide=valid.find(item=>item.doc.request_target?.guide_profile===guideProfile);
    if(sameGuide) return sameGuide;
  }
  return valid[0];
}

function isMatchingWalkthroughCache(doc,previewResult,prof,snapshotId,graph,profilesList){
  if(!doc || !previewResult || !prof) return false;
  const gObj=graph||{snapshot_id:snapshotId,report_key:previewResult.report_key||''};
  if(!isValidWalkthroughDoc(doc,previewResult.cache_key,gObj,profilesList)) return false;
  if(doc.snapshot_id!==snapshotId) return false;
  if(doc.profile!==prof.id || (prof.model && doc.model!==prof.model)) return false;
  if(previewResult.schema_version && doc.schema_version!==previewResult.schema_version) return false;
  if(previewResult.prompt_version && doc.prompt_version!==previewResult.prompt_version) return false;
  if(previewResult.report_key && doc.report_key!==previewResult.report_key) return false;
  if(previewResult.fingerprint && doc.fingerprint!==previewResult.fingerprint) return false;
  if(previewResult.cache_key && doc.cache_key!==previewResult.cache_key) return false;
  return true;
}

function targetFromWalkthroughDoc(doc,graph,fallbackGuideProfile='',profilesList){
  if(!doc) return null;
  const rt=doc.request_target;
  if(rt && rt.kind==='business_feature' && rt.business_feature_id){
    return {
      kind:'bf',
      feature_key:rt.business_feature_id,
      guide_profile:rt.guide_profile||fallbackGuideProfile,
      name:rt.name||doc.feature_name||'',
      feature_ids:Array.isArray(rt.feature_ids)?rt.feature_ids:[],
      runs:Array.isArray(rt.runs)?rt.runs:null,
    };
  }
  if(rt && rt.kind==='question' && typeof rt.question==='string' && rt.question.trim()){
    return {
      kind:'question',
      question:rt.question,
      feature_ids:Array.isArray(rt.feature_ids)?rt.feature_ids:[],
      runs:Array.isArray(rt.runs)?rt.runs:null,
    };
  }
  if(doc.feature_key?.startsWith('bf_')){
    const guides=validCachedGuides(graph||{},profilesList);
    let ownerProfile=fallbackGuideProfile;
    for(const [gp,gdoc] of Object.entries(guides)){
      if((gdoc.business_features||[]).some(bf=>bf.feature_key===doc.feature_key)){
        ownerProfile=gp;
        break;
      }
    }
    return {kind:'bf',feature_key:doc.feature_key,guide_profile:ownerProfile,name:doc.feature_name||''};
  }
  return {kind:'question',question:doc.feature_name||''};
}

function confirmBarText(summary){
  if(!summary) return '请确认发送内容。';
  const parts=[summary.model||summary.profile||'当前模型'];
  if(summary.source_files!=null && summary.metadata_files){
    parts.push(`${summary.files} 个文件（${summary.source_files} 个摘要文件 + ${summary.metadata_files} 个关联路径）`);
  }else if(summary.files!=null){
    parts.push(`${summary.files} 个文件涉及路径或摘要`);
  }
  if(summary.runs) parts.push(`${summary.runs} 次关联运行`);
  if(summary.characters!=null) parts.push(`${summary.characters} 字符`);
  parts.push(`最多 ${summary.max_model_calls||2} 次模型请求`);
  return parts.join(' · ');
}

function openGuideRef(ref){
  if(!ref || ref.snapshot_id!==g.snapshot_id || !Object.hasOwn(g.sources,ref.file)){
    if($('aiGuideState')) $('aiGuideState').textContent='引用与当前快照不符，已阻止跳转。';
    return false;
  }
  if(typeof CodeAtlasMap!=='undefined' && CodeAtlasMap.getState && CodeAtlasMap.getState().step===1){
    CodeAtlasMap.goStep(2);
  }
  if(ref.seq!=null){
    openEvidence(ref);
    return true;
  }
  const rows=sourceRows(ref.file);
  if(typeof ref.line==='number' && ref.line>=1 && rows.length>=ref.line){
    openEvidence(ref);
    return true;
  }
  if(rows.length){
    show({name:ref.file,file:ref.file,line:1},1);
  }else{
    show({name:ref.file,file:ref.file,line:null,reason:'空文件'},null);
  }
  if(typeof CodeAtlasMap==='undefined') $('name').scrollIntoView({block:'start'});
  return true;
}

function renderGuideDoc(doc,activeFeatureKey,onSelectFeature){
  const box=$('aiGuideContent');
  if(!doc){
    box.hidden=true;
    return;
  }
  box.hidden=false;
  $('aiGuideMeta').textContent=[
    '模型 '+doc.model,
    '快照 '+doc.snapshot_id,
    doc.generated_at?'生成于 '+doc.generated_at.replace('T',' ').replace('+00:00',' UTC'):'',
    doc.cached===false?'仅存当前内存（未落盘）':'已核验快照锚点'
  ].filter(Boolean).join(' · ');

  const purpose=$('aiGuidePurpose');
  purpose.replaceChildren();
  const pText=document.createElement('span');
  pText.textContent=doc.purpose?.summary||'';
  purpose.append(pText);
  const pRefs=doc.purpose?.refs||[];
  if(pRefs.length){
    const det=document.createElement('details');
    det.className='purpose-refs';
    const sum=document.createElement('summary');
    sum.textContent=`依据来源（${pRefs.length} 处）`;
    det.append(sum);
    for(const ref of pRefs){
      const b=document.createElement('button');
      b.type='button';
      b.textContent=(ref.key||'')+' · '+ref.file.split('/').at(-1)+(ref.line?':'+ref.line:'');
      b.title=ref.file;
      b.onclick=()=>openGuideRef(ref);
      det.append(b);
    }
    purpose.append(det);
  }

  const mods=$('aiGuideModules');
  mods.replaceChildren();
  for(const m of doc.modules||[]){
    const b=document.createElement('button');
    b.type='button';
    b.title=(m.summary?m.summary+'\n':'')+(m.files||[]).join('\n');
    const title=document.createElement('strong');
    title.textContent=m.name;
    const sub=document.createElement('small');
    sub.textContent=(m.path||m.entry_file||'').split('/').slice(-2).join('/');
    b.append(title,sub);
    b.onclick=()=>openGuideRef(m.entry_ref||{snapshot_id:doc.snapshot_id,file:m.entry_file,line:null});
    mods.append(b);
  }

  const cachedFeatureKeys=new Set(
    (typeof g!=='undefined' ? validCachedWalkthroughs(g) : []).map(item=>item.doc.feature_key)
  );
  const cards=$('aiGuideCards');
  cards.replaceChildren();
  for(const bf of doc.business_features||[]){
    const hasCache=cachedFeatureKeys.has(bf.feature_key);
    const card=document.createElement('button');
    card.type='button';
    card.className='bf-card'+(hasCache?' ready':'')+(bf.feature_key===activeFeatureKey?' active':'');
    card.dataset.bfKey=bf.feature_key;
    const h=document.createElement('strong');
    h.textContent=bf.name;
    const desc=document.createElement('span');
    desc.textContent=bf.summary;
    const meta=document.createElement('small');
    const anchor=bf.anchor;
    const loc=anchor?(anchor.file.split('/').at(-1)+(anchor.line?':'+anchor.line:'')+(anchor.anchor_level==='file'?'（文件级入口）':'')):'';
    meta.textContent=[loc,(bf.entry_files||[]).length+' 个关联文件'].filter(Boolean).join(' · ');
    const badge=document.createElement('span');
    badge.className='bf-status'+(hasCache?' ready':'');
    badge.textContent=hasCache?'★ 已有讲解 · 进入学习':(online?'点击开始学习 →':'查看源码入口 →');
    card.append(h,desc,meta,badge);
    card.onclick=()=>onSelectFeature(bf);
    cards.append(card);
  }

  const unk=$('aiGuideUnknowns');
  unk.replaceChildren();
  if(doc.unknowns?.length){
    unk.hidden=false;
    unk.textContent='说明与缺口：'+doc.unknowns.join('；');
  }else{
    unk.hidden=true;
  }
}

function renderWalkthroughDoc(doc,mapOpts){
  const body=$('walkthroughBody');
  body.replaceChildren();
  if(!doc) return;
  $('walkthroughPanel').hidden=false;
  $('walkthroughTitle').textContent='逐步讲解 · '+(doc.feature_name||'功能解析');
  const runs=doc.resolved_runs||[];
  const cacheLabel=doc.status==='incomplete'
    ?'步骤不完整（未缓存）'
    :(doc.cached===false?'仅存当前内存（未落盘）':'可离线复用');
  $('walkthroughMeta').textContent=[
    doc.model||doc.profile,
    runs.length?`关联 ${runs.length} 次运行（${runs.map(r=>r.prefix+':'+r.label).join(' / ')}）`:'静态源码讲解（未关联运行记录）',
    cacheLabel
  ].filter(Boolean).join(' · ');

  if(doc.overview){
    const ov=document.createElement('p');
    ov.className='wt-overview';
    ov.textContent=doc.overview;
    body.append(ov);
  }
  if(doc.bridges?.length){
    const br=document.createElement('div');
    br.className='wt-bridge';
    br.textContent='跨语言静态候选桥接（非确定调用或实测）：'+
      doc.bridges.map(b=>`${b.from_file}:${b.from_line} --"${b.command}"--> ${b.to_file}:${b.to_line}`).join('；');
    body.append(br);
  }
  for(const [idx,step] of (doc.steps||[]).entries()){
    const card=document.createElement('div');
    card.className='wt-step';
    card.dataset.stepId=step.step_id||'';
    const head=document.createElement('div');
    head.className='wt-step-head';
    const role=document.createElement('span');
    role.className='wt-badge';
    role.textContent=`${idx+1}. ${step.role||'核心处理'}`;
    const kind=document.createElement('span');
    kind.className='wt-badge'+(step.kind==='fact'?'':' hyp');
    kind.textContent=step.kind==='fact'?'源码/事件事实':'推测';
    const title=document.createElement('strong');
    title.textContent=step.title||'';
    head.append(role,kind,title);
    card.append(head);

    const pWhat=document.createElement('p');
    pWhat.textContent='做了什么：'+(step.what||'');
    const pWhy=document.createElement('p');
    pWhy.textContent='为什么走到这里：'+(step.why||'');
    card.append(pWhat,pWhy);

    if(step.terms?.length){
      const tGrid=document.createElement('div');
      tGrid.className='wt-terms';
      for(const t of step.terms){
        const tb=document.createElement('div');
        tb.className='wt-term';
        const tn=document.createElement('strong');
        tn.textContent='术语 · '+t.term;
        const tm=document.createElement('span');
        tm.textContent=t.meaning;
        tb.append(tn,tm);
        tGrid.append(tb);
      }
      card.append(tGrid);
    }

    const refRow=document.createElement('div');
    refRow.className='wt-refs';
    for(const ref of step.refs||[]){
      const btn=document.createElement('button');
      btn.type='button';
      btn.textContent=(ref.key||'')+' · '+ref.file.split('/').at(-1)+(ref.line!=null?':'+ref.line:'');
      btn.title=ref.file+(ref.scenario_id?' · '+ref.scenario_id:'');
      btn.onclick=()=>openGuideRef(ref);
      refRow.append(btn);
    }
    card.append(refRow);

    if(step.evidence_note){
      const note=document.createElement('small');
      note.textContent=step.evidence_note;
      card.append(note);
    }
    body.append(card);
  }
  if(doc.unknowns?.length){
    const unk=document.createElement('div');
    unk.className='wt-unknowns';
    unk.textContent='未知与边界说明：'+doc.unknowns.join('；');
    body.append(unk);
  }
  if(typeof CodeAtlasMap!=='undefined'){
    CodeAtlasMap.setWalkthrough(doc,mapOpts||{autoJump:false});
  }
}

async function initGuide(){
  const guideState=$('aiGuideState'), walkState=$('walkthroughState');
  let profilesList=[], activeProfile='', activeGuide=null, activeFeatureKey='', activeWalk=null;
  let pendingGuide=null, pendingWalk=null;
  let guidePreviewSeq=0, guideViewSeq=0, walkPreviewSeq=0, walkViewSeq=0;
  let walkPreviewInflight=false, guideBusy=false, walkBusy=false;
  let savingNow=false, reexportNow=false;
  let activeWalkTarget=null;

  function currentRunSignature(){
    return (g.runs||[])
      .filter(r=>r.snapshot_id===g.snapshot_id)
      .map(r=>`${r.run_id||''}:${r.scenario_id||''}:${r.status||''}`)
      .join('|');
  }
  let lastRunSig=currentRunSignature();

  function sameWalkTarget(a,b){
    if(!a || !b || a.kind!==b.kind) return false;
    if(a.kind==='bf') return a.feature_key===b.feature_key && a.guide_profile===b.guide_profile;
    return a.question===b.question;
  }

  function clearGuideConfirm(){
    pendingGuide=null;
    $('aiGuideConfirm').hidden=true;
    $('aiGuideRaw').hidden=true;
    $('aiGuideRaw').textContent='';
    $('aiGuideToggleRaw').textContent='查看发送明细 ▾';
  }
  function invalidateGuidePreview(){
    guidePreviewSeq++;
    clearGuideConfirm();
  }
  function clearWalkConfirm(){
    pendingWalk=null;
    $('walkthroughConfirm').hidden=true;
    $('walkthroughRaw').hidden=true;
    $('walkthroughRaw').textContent='';
    $('walkthroughToggleRaw').textContent='查看发送明细 ▾';
  }
  function invalidateWalkPreview(){
    walkPreviewSeq++;
    walkPreviewInflight=false;
    clearWalkConfirm();
  }
  function currentPersistenceTarget(){
    if(!$('walkthroughPanel').hidden && activeWalk){
      return {mode:'walkthrough',doc:activeWalk};
    }
    if(activeGuide){
      return {mode:'guide',doc:activeGuide};
    }
    return null;
  }
  function syncPersistenceButtons(){
    const reexportBtn=$('aiGuideReexport');
    const saveBtn=$('aiGuideSavePending');
    const cur=currentPersistenceTarget();
    if(online && cur && cur.doc.cached===false && cur.doc.save_token){
      reexportBtn.hidden=true;
      if(saveBtn){
        saveBtn.hidden=false;
        saveBtn.disabled=savingNow;
      }
    }else if(online && cur && cur.doc.cached===true && cur.doc.offline_exported===false){
      reexportBtn.hidden=false;
      reexportBtn.disabled=reexportNow;
      if(saveBtn) saveBtn.hidden=true;
    }else{
      reexportBtn.hidden=true;
      if(saveBtn) saveBtn.hidden=true;
    }
  }
  function clearWalkthroughView(titleText=''){
    activeWalk=null;
    $('walkthroughTitle').textContent=titleText||'功能逐步讲解';
    $('walkthroughMeta').textContent='';
    $('walkthroughBody').replaceChildren();
    $('walkthroughRegen').hidden=true;
    if(typeof CodeAtlasMap!=='undefined') CodeAtlasMap.setWalkthrough(null,{autoJump:false});
    refreshSavedWalkthroughPills();
    syncPersistenceButtons();
  }

  function refreshSavedWalkthroughPills(){
    const saved=validCachedWalkthroughs(g,profilesList);
    const bar=$('walkthroughSaved');
    bar.replaceChildren();
    bar.hidden=!saved.length;
    for(const item of saved){
      const b=document.createElement('button');
      b.type='button';
      const unsavedTag=(item.doc.cached===false && item.doc.save_token)?' · 未落盘':'';
      b.textContent=`${item.doc.feature_name}（${item.doc.model||item.doc.profile}${unsavedTag}）`;
      if(activeWalk && activeWalk.cache_key===item.key) b.className='active';
      b.onclick=()=>{
        invalidateWalkPreview();
        walkViewSeq++;
        activeWalk=item.doc;
        activeFeatureKey=item.doc.feature_key||'';
        activeWalkTarget=targetFromWalkthroughDoc(item.doc,g,activeGuide?.profile||activeProfile,profilesList);
        renderGuideDoc(activeGuide,activeFeatureKey,onSelectBusinessFeature);
        renderWalkthroughDoc(activeWalk,{autoJump:true,jumpFirst:true});
        walkState.textContent=item.doc.cached===false && item.doc.save_token
          ?(item.doc.cache_warning||'当前回答仅保存在内存中，可点击上方「保存当前回答到本地」落盘。')
          :'';
        $('walkthroughRegen').hidden=!online || !selectedProfileObj()?.configured;
        refreshSavedWalkthroughPills();
        syncPersistenceButtons();
      };
      bar.append(b);
    }
  }
  function selectedProfileObj(){
    return profilesList.find(p=>p.id===activeProfile)||null;
  }
  function syncCachedGuideView(){
    const cached=validCachedGuides(g,profilesList);
    activeGuide=cached[activeProfile]||Object.values(cached)[0]||null;
    if(activeGuide){
      renderGuideDoc(activeGuide,activeFeatureKey,onSelectBusinessFeature);
      $('aiGuideGen').textContent=cached[activeProfile]?'重新生成导览':'用当前模型生成导览';
      guideState.textContent=online?'':'离线模式：已加载报告内缓存的项目导览与业务功能。';
    }else{
      $('aiGuideContent').hidden=true;
      $('aiGuideGen').textContent='AI 生成项目导览与业务功能';
      guideState.textContent=online
        ?(selectedProfileObj()?.configured?'点击上方按钮，由 AI 总结项目用途、主要模块并发现业务功能卡片。':'当前模型未配置服务端密钥，可先使用下方静态概览与源码检索。')
        :'离线模式且无缓存导览：已展示下方静态概览、文件与源码检索。';
    }
    refreshSavedWalkthroughPills();
    const saved=validCachedWalkthroughs(g,profilesList);
    if(saved.length && !activeWalk){
      $('walkthroughPanel').hidden=false;
      $('walkthroughTitle').textContent='已缓存的逐步讲解（点下方卡片展开）';
    }
    syncPersistenceButtons();
  }

  async function requestGuidePreview(){
    if(!online || guideBusy) return;
    if(g.pending){
      guideState.textContent='报告正在导入测试，请等待快照就绪后再生成项目导览。';
      return;
    }
    const prof=selectedProfileObj();
    if(!prof){
      guideState.textContent='未加载模型配置。';
      return;
    }
    invalidateGuidePreview();
    const pSeq=++guidePreviewSeq;
    const vSeq=++guideViewSeq;
    guideState.textContent='正在本机整理项目摘要…';
    try{
      const payload={snapshot_id:g.snapshot_id,mode:'guide',profile:prof.id};
      const res=await fetch('preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      const result=await readReply(res);
      if(pSeq!==guidePreviewSeq || vSeq!==guideViewSeq || prof.id!==activeProfile || payload.snapshot_id!==g.snapshot_id) return;
      pendingGuide={payload,stamp:result.stamp,profile:prof};
      $('aiGuideConfirmText').textContent=confirmBarText(result.summary)+' · 缓存至本地报告';
      $('aiGuideRaw').textContent=JSON.stringify(JSON.parse(result.content),null,2);
      $('aiGuideApprove').disabled=!prof.configured;
      $('aiGuideConfirm').hidden=false;
      guideState.textContent=prof.configured?'请确认后生成项目导览；点击「查看发送明细」可核对实际发送摘要。':'当前模型未配置密钥，仅可查看发送明细。';
    }catch(err){
      if(pSeq!==guidePreviewSeq) return;
      guideState.textContent=(err.message||'预览项目导览失败')+'。可继续使用下方静态概览。';
    }
  }

  async function confirmGuideGenerate(){
    if(!pendingGuide || guideBusy) return;
    const {payload,stamp,profile}=pendingGuide;
    if(profile.id!==activeProfile || payload.snapshot_id!==g.snapshot_id){
      invalidateGuidePreview();
      guideState.textContent='当前模型或快照已变化，请重新预览确认。';
      return;
    }
    pendingGuide=null;
    guidePreviewSeq++;
    const vSeq=++guideViewSeq;
    guideBusy=true;
    $('aiGuideApprove').disabled=true;
    $('aiGuideGen').disabled=true;
    guideState.textContent='正在请求 '+profile.model+' 生成项目导览与业务功能…';
    try{
      const res=await fetch('ask',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...payload,stamp})});
      const result=await readReply(res);
      g.guides=g.guides||{};
      g.guides[result.profile]=result;
      if(vSeq===guideViewSeq && activeProfile===result.profile){
        clearGuideConfirm();
        activeGuide=result;
        renderGuideDoc(activeGuide,activeFeatureKey,onSelectBusinessFeature);
        $('aiGuideGen').textContent='重新生成导览';
        guideState.textContent=result.cache_warning||'项目导览已生成并缓存到本地报告（离线可读）。';
      }
      syncPersistenceButtons();
    }catch(err){
      if(vSeq===guideViewSeq){
        clearGuideConfirm();
        guideState.textContent=(err.message||'生成项目导览失败')+'。已有缓存与静态概览仍可使用。';
      }
    }finally{
      guideBusy=false;
      $('aiGuideGen').disabled=false;
      $('aiGuideApprove').disabled=!pendingGuide || !selectedProfileObj()?.configured;
    }
  }

  async function requestWalkthroughPreview(target,forceRegen=false){
    const prevTarget=activeWalkTarget;
    invalidateWalkPreview();
    const vSeq=++walkViewSeq;
    activeWalkTarget=target;
    $('walkthroughPanel').hidden=false;
    if(typeof CodeAtlasMap!=='undefined') CodeAtlasMap.goStep(2);
    if(target.kind==='bf'){
      activeFeatureKey=target.feature_key;
    }else{
      activeFeatureKey='';
    }
    renderGuideDoc(activeGuide,activeFeatureKey,onSelectBusinessFeature);

    if(!online){
      if(target.kind==='bf'){
        const hit=findCachedWalkthrough(g,target.feature_key,activeProfile,target.guide_profile,profilesList);
        if(hit){
          activeWalk=hit.doc;
          activeWalkTarget=targetFromWalkthroughDoc(hit.doc,g,target.guide_profile,profilesList);
          renderWalkthroughDoc(activeWalk,{autoJump:true,jumpFirst:true});
          walkState.textContent='离线模式：已加载报告内缓存的逐步讲解。';
          refreshSavedWalkthroughPills();
          syncPersistenceButtons();
          if(typeof CodeAtlasMap==='undefined') $('walkthroughPanel').scrollIntoView({block:'nearest'});
          return;
        }
      }
      activeWalkTarget=null;
      clearWalkthroughView('暂无缓存 · '+(target.name||target.question||''));
      if(target.anchor && openGuideRef(target.anchor)){
        walkState.textContent='离线模式：当前功能暂无缓存讲解，已定位到入口源码。';
      }else{
        walkState.textContent='离线模式：当前功能暂无缓存讲解，可点击已缓存卡片或查看右侧源码。';
      }
      return;
    }

    if(!sameWalkTarget(prevTarget,target) || !activeWalk){
      clearWalkthroughView('准备逐步讲解 · '+(target.name||target.question||''));
    }else{
      $('walkthroughTitle').textContent='准备逐步讲解 · '+(target.name||target.question||'');
      syncPersistenceButtons();
    }

    if(g.pending){
      walkState.textContent='报告正在导入测试，请等待快照就绪后再生成逐步讲解。';
      return;
    }
    const prof=selectedProfileObj();
    if(!prof){
      walkState.textContent='未加载模型配置。';
      return;
    }
    const pSeq=++walkPreviewSeq;
    const runSig=currentRunSignature();
    walkPreviewInflight=true;
    walkState.textContent='正在本机定位关键源码与关联运行…';
    if(typeof CodeAtlasMap==='undefined') $('walkthroughPanel').scrollIntoView({block:'nearest'});
    try{
      const payload={snapshot_id:g.snapshot_id,mode:'walkthrough',profile:prof.id};
      if(target.kind==='bf'){
        payload.business_feature_id=target.feature_key;
        payload.guide_profile=target.guide_profile;
      }else{
        payload.question=target.question;
      }
      if(Array.isArray(target.feature_ids) && target.feature_ids.length){
        payload.feature_ids=target.feature_ids;
      }
      if(Array.isArray(target.runs)){
        payload.runs=target.runs;
      }
      const res=await fetch('preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      const result=await readReply(res);
      if(pSeq!==walkPreviewSeq || vSeq!==walkViewSeq || prof.id!==activeProfile
          || payload.snapshot_id!==g.snapshot_id || runSig!==currentRunSignature()){
        return;
      }
      if(target.kind==='question' && $('question').value.trim()!==target.question && !forceRegen){
        return;
      }
      walkPreviewInflight=false;
      const cachedDoc=g.walkthroughs?.[result.cache_key];
      if(!forceRegen && isMatchingWalkthroughCache(cachedDoc,result,prof,g.snapshot_id,g,profilesList)){
        activeWalk=cachedDoc;
        activeWalkTarget=targetFromWalkthroughDoc(cachedDoc,g,target.guide_profile||activeGuide?.profile||activeProfile,profilesList);
        renderWalkthroughDoc(activeWalk,{autoJump:true,jumpFirst:true});
        walkState.textContent=cachedDoc.cached===false && cachedDoc.save_token
          ?'已命中内存中的同条件回答，可点击上方按钮保存至本地报告。'
          :'已命中同条件本地缓存，无需重复调用模型。';
        $('walkthroughRegen').hidden=!prof.configured;
        refreshSavedWalkthroughPills();
        syncPersistenceButtons();
        return;
      }
      pendingWalk={payload,stamp:result.stamp,profile:prof,target,runSig,forceRegen};
      $('walkthroughConfirmText').textContent=confirmBarText(result.summary)+' · 缓存至本地报告';
      $('walkthroughRaw').textContent=JSON.stringify(JSON.parse(result.content),null,2);
      $('walkthroughApprove').disabled=!prof.configured;
      $('walkthroughConfirm').hidden=false;
      walkState.textContent=prof.configured?'确认后将生成逐步源码讲解与术语卡片；可展开查看发送明细。':'当前模型未配置密钥，仅可查看发送明细。';
    }catch(err){
      if(pSeq!==walkPreviewSeq) return;
      walkPreviewInflight=false;
      walkState.textContent=(err.message||'预览逐步讲解失败')+'。可继续浏览源码与静态关系。';
    }
  }

  async function confirmWalkthroughGenerate(){
    if(!pendingWalk || walkBusy) return;
    const {payload,stamp,profile,target,runSig,forceRegen}=pendingWalk;
    const targetMismatch=(
      profile.id!==activeProfile
      || payload.snapshot_id!==g.snapshot_id
      || runSig!==currentRunSignature()
      || !sameWalkTarget(activeWalkTarget,target)
      || (target.kind==='question' && !forceRegen && $('question').value.trim()!==target.question)
    );
    if(targetMismatch){
      invalidateWalkPreview();
      walkState.textContent='当前目标、模型、问题或运行记录已变化，请重新预览确认。';
      return;
    }
    pendingWalk=null;
    walkPreviewSeq++;
    walkPreviewInflight=false;
    const vSeq=++walkViewSeq;
    walkBusy=true;
    $('walkthroughApprove').disabled=true;
    walkState.textContent='正在请求 '+profile.model+' 生成逐步源码讲解与术语卡片…';
    try{
      const res=await fetch('ask',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...payload,stamp})});
      const result=await readReply(res);
      if(result.status==='complete' && result.cache_key){
        g.walkthroughs=g.walkthroughs||{};
        g.walkthroughs[result.cache_key]=result;
        refreshSavedWalkthroughPills();
      }
      // 只有当前仍停留在本次请求对应的视图时才刷新主面板，避免慢响应覆盖新点击的卡片或已切换模型
      if(vSeq===walkViewSeq){
        clearWalkConfirm();
        activeWalk=result;
        activeFeatureKey=result.feature_key?.startsWith('bf_')?result.feature_key:'';
        activeWalkTarget=targetFromWalkthroughDoc(result,g,target.guide_profile||activeGuide?.profile||activeProfile,profilesList);
        renderGuideDoc(activeGuide,activeFeatureKey,onSelectBusinessFeature);
        renderWalkthroughDoc(activeWalk,{autoJump:true,jumpFirst:true});
        $('walkthroughRegen').hidden=!selectedProfileObj()?.configured;
        walkState.textContent=result.cache_warning||'逐步讲解已生成并缓存到本地报告（离线可读）。';
      }
      syncPersistenceButtons();
    }catch(err){
      if(vSeq===walkViewSeq){
        clearWalkConfirm();
        walkState.textContent=(err.message||'生成逐步讲解失败')+'。已有缓存与源码阅读仍可使用。';
      }
    }finally{
      walkBusy=false;
      $('walkthroughApprove').disabled=!pendingWalk || !selectedProfileObj()?.configured;
    }
  }

  function onSelectBusinessFeature(bf){
    return requestWalkthroughPreview({
      kind:'bf',feature_key:bf.feature_key,name:bf.name,
      guide_profile:activeGuide?.profile||activeProfile,
      anchor:bf.anchor||null,
    },false);
  }

  $('aiGuideGen').onclick=()=>requestGuidePreview();
  $('aiGuideApprove').onclick=()=>confirmGuideGenerate();
  $('aiGuideCancel').onclick=()=>{invalidateGuidePreview();guideState.textContent='已取消生成项目导览。'};
  $('aiGuideToggleRaw').onclick=()=>{
    const raw=$('aiGuideRaw');
    raw.hidden=!raw.hidden;
    $('aiGuideToggleRaw').textContent=raw.hidden?'查看发送明细 ▾':'收起发送明细 ▴';
  };
  $('walkthroughApprove').onclick=()=>confirmWalkthroughGenerate();
  $('walkthroughCancel').onclick=()=>{invalidateWalkPreview();walkState.textContent='已取消生成逐步讲解。'};
  $('walkthroughToggleRaw').onclick=()=>{
    const raw=$('walkthroughRaw');
    raw.hidden=!raw.hidden;
    $('walkthroughToggleRaw').textContent=raw.hidden?'查看发送明细 ▾':'收起发送明细 ▴';
  };
  $('walkthroughClose').onclick=()=>{
    invalidateWalkPreview();
    walkViewSeq++;
    $('walkthroughPanel').hidden=true;
    if(typeof CodeAtlasMap!=='undefined') CodeAtlasMap.goStep(1);
    syncPersistenceButtons();
  };
  $('walkthroughRegen').onclick=()=>{
    if(activeWalkTarget) return requestWalkthroughPreview(activeWalkTarget,true);
  };
  $('findWalkthrough').onclick=()=>{
    const q=$('question').value.trim();
    if(!q){
      $('walkthroughPanel').hidden=false;
      walkState.textContent='请先在上方输入框描述你想了解的现象。';
      return;
    }
    return requestWalkthroughPreview({kind:'question',question:q},false);
  };
  $('question').addEventListener('input',()=>{
    if(activeWalkTarget?.kind==='question' && (pendingWalk || walkPreviewInflight)){
      invalidateWalkPreview();
      walkState.textContent='现象描述已修改，请重新点击「AI 逐步讲解此现象」。';
    }
  });
  if($('aiGuideSavePending')){
    $('aiGuideSavePending').onclick=async()=>{
      const cur=currentPersistenceTarget();
      if(!online || savingNow || !cur || cur.doc.cached!==false || !cur.doc.save_token) return;
      savingNow=true;
      syncPersistenceButtons();
      const targetState=cur.mode==='walkthrough'?walkState:guideState;
      targetState.textContent='正在将当前内存回答保存到本地报告…';
      try{
        const res=await fetch('save',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({save_token:cur.doc.save_token,snapshot_id:g.snapshot_id})});
        const out=await readReply(res);
        cur.doc.cached=true;
        cur.doc.offline_exported=out.offline_exported;
        delete cur.doc.save_token;
        delete cur.doc.cache_warning;
        if(cur.mode==='guide' && activeGuide===cur.doc) renderGuideDoc(activeGuide,activeFeatureKey,onSelectBusinessFeature);
        if(cur.mode==='walkthrough' && activeWalk===cur.doc) renderWalkthroughDoc(activeWalk);
        refreshSavedWalkthroughPills();
        if((cur.mode==='guide' && activeGuide===cur.doc) || (cur.mode==='walkthrough' && activeWalk===cur.doc)){
          targetState.textContent=out.cache_warning||'已将内存中的回答保存至本地报告并导出离线页面（未重复调用模型）。';
        }
      }catch(err){
        const msg=err.message||'保存失败，回答仍保留在内存中，请稍后重试';
        if(msg.includes('更新的回答') || msg.includes('已过期') || msg.includes('不匹配')){
          delete cur.doc.save_token;
          refreshSavedWalkthroughPills();
        }
        if((cur.mode==='guide' && activeGuide===cur.doc) || (cur.mode==='walkthrough' && activeWalk===cur.doc)){
          targetState.textContent=msg;
        }
      }finally{
        savingNow=false;
        syncPersistenceButtons();
      }
    };
  }
  $('aiGuideReexport').onclick=async()=>{
    const cur=currentPersistenceTarget();
    if(!online || reexportNow) return;
    reexportNow=true;
    syncPersistenceButtons();
    const targetState=(cur && cur.mode==='walkthrough')?walkState:guideState;
    targetState.textContent='正在重新导出离线 HTML…';
    try{
      const res=await fetch('export',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({snapshot_id:g.snapshot_id})});
      await readReply(res);
      if(cur) cur.doc.offline_exported=true;
      targetState.textContent='离线 HTML 已重新导出完成。';
    }catch(err){
      targetState.textContent=(err.message||'重新导出失败');
    }finally{
      reexportNow=false;
      syncPersistenceButtons();
    }
  };
  new MutationObserver(()=>{
    const sig=currentRunSignature();
    if(sig!==lastRunSig){
      lastRunSig=sig;
      if(pendingWalk || walkPreviewInflight){
        invalidateWalkPreview();
        walkState.textContent='运行记录已更新，请重新确认后再生成讲解。';
      }
    }
  }).observe($('runChoice'),{childList:true});

  if(online){
    try{
      const res=await fetch('/models');
      if(res.ok){
        profilesList=await res.json();
        const menu=$('aiGuideModel');
        menu.replaceChildren();
        for(const p of profilesList){
          menu.add(new Option(p.model+(p.configured?'':' · 未配置'),p.id));
        }
        activeProfile=(profilesList.find(p=>p.configured)||profilesList[0])?.id||'';
        menu.value=activeProfile;
        menu.hidden=false;
        $('aiGuideGen').hidden=false;
        $('findWalkthrough').hidden=false;
        menu.onchange=()=>{
          activeProfile=menu.value;
          invalidateGuidePreview();
          guideViewSeq++;
          invalidateWalkPreview();
          walkViewSeq++;
          syncCachedGuideView();
          if(activeWalk) $('walkthroughRegen').hidden=!selectedProfileObj()?.configured;
        };
      }
    }catch{
      guideState.textContent='问答服务不可用，已展示本地缓存或静态概览。';
    }
  }
  syncCachedGuideView();
}

if(typeof document!=='undefined' && typeof g!=='undefined'){
  initGuide().catch(()=>{
    if($('aiGuideState')) $('aiGuideState').textContent='导览初始化失败，可继续查看下方静态概览与源码。';
  });
}
