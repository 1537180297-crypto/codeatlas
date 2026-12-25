const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');

function loadGuide(extra={}){
  const ctx={online:false,...extra};
  vm.runInNewContext(fs.readFileSync('guide.js','utf8'),ctx);
  return ctx;
}

function makeSteps(n=3){
  return Array.from({length:n},(_,i)=>({
    step_id:`step-0${i+1}`,role:'入口',title:`步骤${i+1}`,what:'w',why:'y',kind:'fact',
    refs:[{key:'S1:L1',snapshot_id:'s1',file:'a.py',line:1}],terms:[],
  }));
}

function makeGuideDoc(over={}){
  return {
    status:'complete',schema_version:'d3a-v3',prompt_version:'guide-v3',
    snapshot_id:'s1',report_key:'demo',profile:'deepseek',model:'deepseek-v4-flash',
    purpose:{summary:'离线项目说明',refs:[]},
    modules:[{name:'核心',path:'src',summary:'s',files:['a.py'],entry_file:'a.py'}],
    business_features:[
      {feature_key:'bf_1',name:'字幕翻译',summary:'离线卡片',entry_files:['a.py'],keywords:[]},
      {feature_key:'bf_2',name:'导出字幕',summary:'无缓存卡片',entry_files:['a.py'],keywords:[]},
    ],
    unknowns:[],
    ...over,
  };
}

function makeWalkDoc(fpHex,over={}){
  const fp=(fpHex+'0'.repeat(64)).slice(0,64);
  const ck='wt_'+fp.slice(0,16);
  return {
    status:'complete',schema_version:'d3a-v3',prompt_version:'walkthrough-v3',
    snapshot_id:'s1',report_key:'demo',cache_key:ck,fingerprint:fp,
    feature_key:'bf_1',feature_name:'字幕翻译',
    profile:'deepseek',model:'deepseek-v4-flash',
    request_target:{kind:'business_feature',business_feature_id:'bf_1',guide_profile:'deepseek',name:'字幕翻译'},
    resolved_runs:[],steps:makeSteps(3),unknowns:[],
    generated_at:'2026-12-25T01:00:00Z',
    ...over,
  };
}

function makeFakeDom(){
  const elements=new Map();
  function makeEl(tag='div'){
    const el={
      tag,textContent:'',className:'',title:'',type:'',value:'',hidden:false,disabled:false,
      dataset:{},children:[],options:[],listeners:{},
      append(...xs){this.children.push(...xs)},
      replaceChildren(...xs){this.children=[...xs]},
      add(opt){this.options.push(opt); if(this.options.length===1) this.value=opt.value;},
      addEventListener(ev,fn){(this.listeners[ev]||=[]).push(fn)},
      scrollIntoView(){},
    };
    return el;
  }
  const ids=[
    'aiGuide','aiGuideModel','aiGuideGen','aiGuideSavePending','aiGuideReexport','aiGuideState',
    'aiGuideConfirm','aiGuideConfirmText','aiGuideApprove','aiGuideCancel','aiGuideToggleRaw','aiGuideRaw',
    'aiGuideContent','aiGuideMeta','aiGuidePurpose','aiGuideModules','aiGuideCards','aiGuideUnknowns',
    'walkthroughPanel','walkthroughTitle','walkthroughMeta','walkthroughRegen','walkthroughClose',
    'walkthroughSaved','walkthroughState','walkthroughConfirm','walkthroughConfirmText',
    'walkthroughApprove','walkthroughCancel','walkthroughToggleRaw','walkthroughRaw','walkthroughBody',
    'findWalkthrough','question','runChoice','name'
  ];
  for(const id of ids) elements.set(id,makeEl('div'));
  const observers=[];
  return {
    elements,
    observers,
    $:id=>elements.get(id),
    document:{createElement:makeEl},
    Option:function(text,value){return {text,value}},
    MutationObserver:class{
      constructor(cb){this.cb=cb; observers.push(this);}
      observe(){}
      trigger(){this.cb();}
    },
  };
}

test('R3-M02：离线与在线统一校验 snapshot_id/status/版本/报告归属/模型/指纹/缓存键',()=>{
  const mod=loadGuide();
  const okWt=makeWalkDoc('abcdef1234567890',{snapshot_id:'s-new',feature_key:'bf_ok'});
  const graph={
    snapshot_id:'s-new',report_key:'demo',
    guides:{
      deepseek:makeGuideDoc({snapshot_id:'s-old',profile:'deepseek'}),
      openkodo:makeGuideDoc({snapshot_id:'s-new',profile:'openkodo',model:'glm-5.3',
        business_features:[{feature_key:'bf_ok',name:'ok',summary:'s',entry_files:['a.py'],keywords:[]}]}),
    },
    walkthroughs:{
      [okWt.cache_key]:okWt,
    },
  };
  assert.deepEqual(Object.keys(mod.validCachedGuides(graph)),['openkodo']);
  assert.equal(mod.validCachedWalkthroughs(graph).length,1);
  assert.equal(mod.findCachedWalkthrough(graph,'bf_ok','deepseek').key,okWt.cache_key);

  // 逐项篡改 9 个字段，离线查找与在线匹配必须全部拒绝
  const mutations=[
    {snapshot_id:'s-other'},
    {status:'incomplete'},
    {status:'weird'},
    {schema_version:'d3a-v2'},
    {prompt_version:'walkthrough-v2'},
    {report_key:'other-report'},
    {model:'wrong-model'},
    {profile:'openkodo'},
    {fingerprint:'1111111111111111'.repeat(4)},
    {fingerprint:'abcdef1234567890'},
    {cache_key:'wt_0000000000000000'},
  ];
  for(const patch of mutations){
    const badWt={...okWt,...patch};
    const badGraph={...graph,walkthroughs:{[okWt.cache_key]:badWt}};
    assert.equal(mod.findCachedWalkthrough(badGraph,'bf_ok','deepseek'),null,`离线未拦截篡改: ${JSON.stringify(patch)}`);
    assert.equal(mod.isMatchingWalkthroughCache(badWt,{
      cache_key:okWt.cache_key,schema_version:'d3a-v3',prompt_version:'walkthrough-v3',
      report_key:'demo',fingerprint:okWt.fingerprint,
    },{id:'deepseek',model:'deepseek-v4-flash'},'s-new',badGraph),false,`在线未拦截篡改: ${JSON.stringify(patch)}`);
  }
  // 导览同样拒绝异报告与旧版本
  assert.deepEqual(Object.keys(mod.validCachedGuides({...graph,report_key:'other-report'})),[]);
  assert.deepEqual(Object.keys(mod.validCachedGuides({
    ...graph,guides:{openkodo:{...graph.guides.openkodo,schema_version:'d3a-v2'}},
  })),[]);
});

test('方案 A 确认文案包含模型、文件数、字符数和上限提示',()=>{
  const mod=loadGuide();
  const txt=mod.confirmBarText({model:'glm-5.3',files:29,source_files:19,metadata_files:10,runs:3,characters:12400,max_model_calls:2});
  assert.match(txt,/glm-5\.3/);
  assert.match(txt,/29 个文件（19 个摘要文件 \+ 10 个关联路径）/);
  assert.match(txt,/3 次关联运行/);
  assert.match(txt,/12400 字符/);
  assert.match(txt,/最多 2 次/);
});

test('恶意脚本与伪造跨快照引用被纯文本隔离且拦截跳转',()=>{
  const dom=makeFakeDom();
  const jumps=[];
  const mod=loadGuide({
    ...dom,
    g:{snapshot_id:'s1',sources:{'a.py':'x=1\n','empty.py':''}},
    sourceRows:f=>f==='empty.py'?[]:['x=1'],
    openEvidence:ref=>jumps.push(['ev',ref]),
    show:(...args)=>jumps.push(['show',...args]),
  });

  const guideDoc={
    snapshot_id:'s1',model:'deepseek-v4-flash',
    purpose:{summary:'<script>alert(1)</script>',refs:[{key:'R1:L1',snapshot_id:'s1',file:'a.py',line:1}]},
    modules:[{name:'<b>模块</b>',path:'src',summary:'desc',files:['a.py'],entry_file:'a.py',
      entry_ref:{key:'F1',snapshot_id:'s1',file:'a.py',line:1}}],
    business_features:[{
      feature_key:'bf_1',name:'<img src=x onerror=alert(1)>',summary:'安全渲染',
      entry_files:['a.py'],keywords:['字幕'],
      anchor:{snapshot_id:'s1',file:'a.py',line:1,anchor_level:'symbol'},
    }],
    unknowns:[],
  };
  mod.renderGuideDoc(guideDoc,'bf_1',()=>{});
  const purposeEl=dom.$('aiGuidePurpose');
  assert.equal(purposeEl.children[0].textContent,'<script>alert(1)</script>');
  assert.equal(dom.$('aiGuideCards').children[0].children[0].textContent,'<img src=x onerror=alert(1)>');

  const wtDoc={
    feature_name:'测试讲解',model:'glm-5.3',resolved_runs:[],
    bridges:[{from_file:'a.ts',from_line:1,command:'translate_texts',to_file:'b.rs',to_line:2}],
    steps:[{
      step_id:'step-01',role:'关键判断',title:'判断',what:'做了什么',why:'为什么',kind:'hypothesis',
      terms:[{term:'Tauri invoke',meaning:'前后端桥接'}],
      refs:[{key:'S1:L1',snapshot_id:'s1',file:'a.py',line:1},{key:'BAD',snapshot_id:'other',file:'a.py',line:1}],
      evidence_note:'静态源码证据，未实际运行',
    }],
    unknowns:['静态推演'],
  };
  mod.renderWalkthroughDoc(wtDoc);
  const stepCard=dom.$('walkthroughBody').children.find(c=>c.className==='wt-step');
  assert.ok(stepCard);
  const termBox=stepCard.children.find(c=>c.className==='wt-terms');
  assert.equal(termBox.children[0].children[0].textContent,'术语 · Tauri invoke');

  assert.equal(mod.openGuideRef({snapshot_id:'other',file:'a.py',line:1}),false);
  assert.equal(mod.openGuideRef({snapshot_id:'s1',file:'not-exist.py',line:1}),false);
  assert.equal(mod.openGuideRef({snapshot_id:'s1',file:'a.py',line:1}),true);
  assert.equal(mod.openGuideRef({snapshot_id:'s1',file:'empty.py',line:null}),true);
  assert.equal(jumps.length,2);
  assert.equal(jumps[0][0],'ev');
  assert.equal(jumps[1][0],'show');
  assert.equal(jumps[1][1].line,null);
  assert.equal(jumps[1][2],null);
  assert.equal(jumps[1][1].reason,'空文件');
});

test('离线模式不发网络请求，直接呈现已缓存导览与讲解，切到无缓存卡片必须清空旧讲解',async()=>{
  const dom=makeFakeDom();
  let fetched=0;
  const wt1=makeWalkDoc('aaaaaaaaaaaaaaaa');
  const graph={
    snapshot_id:'s1',report_key:'demo',sources:{'a.py':'x=1\n'},
    guides:{deepseek:makeGuideDoc()},
    walkthroughs:{[wt1.cache_key]:wt1},
  };
  const mod=loadGuide({...dom,online:false,g:graph,fetch:()=>{fetched++;throw Error('不应联网')}});
  await mod.initGuide();
  assert.equal(fetched,0);
  assert.equal(dom.$('aiGuideContent').hidden,false);
  assert.equal(dom.$('aiGuideCards').children.length,2);
  dom.$('aiGuideCards').children[0].onclick();
  assert.equal(fetched,0);
  assert.equal(dom.$('walkthroughPanel').hidden,false);
  assert.match(dom.$('walkthroughTitle').textContent,/字幕翻译/);
  assert.ok(dom.$('walkthroughBody').children.length>0);
  // M-03: 点击无缓存卡片，必须清空上一张卡片的标题、元信息与所有步骤
  dom.$('aiGuideCards').children[1].onclick();
  assert.equal(fetched,0);
  assert.match(dom.$('walkthroughTitle').textContent,/暂无缓存.*导出字幕/);
  assert.equal(dom.$('walkthroughMeta').textContent,'');
  assert.equal(dom.$('walkthroughBody').children.length,0);
  assert.equal(dom.$('walkthroughRegen').hidden,true);
});

test('在线竞态保护 + R3-M04：在途未落盘回答切走后切回仍可保存，且不会错用其他回答令牌',async()=>{
  const dom=makeFakeDom();
  const calls=[];
  let resolveSlowAsk;
  const wtSavedB=makeWalkDoc('bbbbbbbbbbbbbbbb',{
    feature_key:'bf_b',feature_name:'功能 B',profile:'deepseek',model:'deepseek-v4-flash',cached:true,offline_exported:true,
    request_target:{kind:'business_feature',business_feature_id:'bf_b',guide_profile:'deepseek',name:'功能 B'},
  });
  const wtUnsavedA=makeWalkDoc('aaaaaaaaaaaaaaaa',{
    feature_key:'bf_a',feature_name:'功能 A',profile:'openkodo',model:'glm-5.3',
    cached:false,offline_exported:false,save_token:'tok-unsaved-a',cache_warning:'仅存内存',
    request_target:{kind:'business_feature',business_feature_id:'bf_a',guide_profile:'deepseek',name:'功能 A'},
  });
  const graph={
    snapshot_id:'s1',report_key:'demo',sources:{'a.py':'x=1\n'},
    guides:{deepseek:makeGuideDoc({
      business_features:[
        {feature_key:'bf_a',name:'功能 A',summary:'A',entry_files:['a.py'],keywords:[]},
        {feature_key:'bf_b',name:'功能 B',summary:'B',entry_files:['a.py'],keywords:[]},
      ],
    })},
    walkthroughs:{[wtSavedB.cache_key]:wtSavedB},
  };
  const fakeFetch=(url,opts)=>{
    calls.push({url,body:opts?.body?JSON.parse(opts.body):null});
    if(url==='/models'){
      return Promise.resolve(new Response(JSON.stringify([
        {id:'deepseek',model:'deepseek-v4-flash',configured:true},
        {id:'openkodo',model:'glm-5.3',configured:true},
      ]),{status:200}));
    }
    if(url==='preview'){
      const b=JSON.parse(opts.body);
      const fp=b.business_feature_id==='bf_b'?'bbbbbbbbbbbbbbbb':'aaaaaaaaaaaaaaaa';
      const fpFull=(fp+'0'.repeat(64)).slice(0,64);
      return Promise.resolve(new Response(JSON.stringify({
        status:'preview',stamp:'st-'+b.business_feature_id+'-'+b.profile,
        cache_key:'wt_'+fpFull.slice(0,16),fingerprint:fpFull,
        schema_version:'d3a-v3',prompt_version:'walkthrough-v3',report_key:'demo',
        content:JSON.stringify({mode:'walkthrough'}),
        summary:{model:b.profile,files:2,characters:500,max_model_calls:2},
      }),{status:200}));
    }
    if(url==='ask'){
      return new Promise(r=>{resolveSlowAsk=r});
    }
    if(url==='save'){
      return Promise.resolve(new Response(JSON.stringify({saved:true,cached:true,offline_exported:true}),{status:200}));
    }
    throw Error('unexpected '+url);
  };
  const mod=loadGuide({
    ...dom,online:true,g:graph,fetch:fakeFetch,
    readReply:async res=>JSON.parse(await res.text()),
  });
  await mod.initGuide();

  // 1. 取消确认零请求
  await dom.$('aiGuideCards').children[0].onclick();
  assert.equal(dom.$('walkthroughConfirm').hidden,false);
  dom.$('walkthroughCancel').onclick();
  assert.equal(dom.$('walkthroughConfirm').hidden,true);
  assert.equal(calls.filter(c=>c.url==='ask').length,0);

  // 2. 切模型失效票据
  await dom.$('aiGuideCards').children[0].onclick();
  dom.$('aiGuideModel').value='openkodo';
  dom.$('aiGuideModel').onchange();
  assert.equal(dom.$('walkthroughConfirm').hidden,true);

  // 3. 发起功能 A 讲解，在途期间切到已保存的功能 B；A 返回 cached=false+save_token 后不覆盖 B 且此时保存按钮隐藏
  await dom.$('aiGuideCards').children[0].onclick();
  const pAsk1=dom.$('walkthroughApprove').onclick();
  const pAsk2=dom.$('walkthroughApprove').onclick();
  assert.equal(calls.filter(c=>c.url==='ask').length,1);

  const pillB=dom.$('walkthroughSaved').children.find(b=>b.textContent.includes('功能 B'));
  pillB.onclick();
  assert.match(dom.$('walkthroughTitle').textContent,/功能 B/);

  resolveSlowAsk(new Response(JSON.stringify(wtUnsavedA),{status:200}));
  await Promise.all([pAsk1,pAsk2]);

  // 当前仍在功能 B，不覆盖 B 且不显示 A 的保存按钮（防错提令牌）
  assert.ok(graph.walkthroughs[wtUnsavedA.cache_key]);
  assert.match(dom.$('walkthroughTitle').textContent,/功能 B/);
  assert.equal(dom.$('aiGuideSavePending').hidden,true);

  // R3-M04 场景一：再切回功能 A 的胶囊，保存按钮必须出现；切回 B 又必须隐藏；切回 A 点击保存才提交 tok-unsaved-a
  const pillA=dom.$('walkthroughSaved').children.find(b=>b.textContent.includes('功能 A'));
  assert.match(pillA.textContent,/未落盘/);
  pillA.onclick();
  assert.equal(dom.$('aiGuideSavePending').hidden,false);

  const pillB2=dom.$('walkthroughSaved').children.find(b=>b.textContent.includes('功能 B'));
  pillB2.onclick();
  assert.equal(dom.$('aiGuideSavePending').hidden,true);

  const pillA2=dom.$('walkthroughSaved').children.find(b=>b.textContent.includes('功能 A'));
  pillA2.onclick();
  assert.equal(dom.$('aiGuideSavePending').hidden,false);
  await dom.$('aiGuideSavePending').onclick();
  const saveCall=calls.find(c=>c.url==='save');
  assert.deepEqual(saveCall.body,{save_token:'tok-unsaved-a',snapshot_id:'s1'});
  assert.equal(dom.$('aiGuideSavePending').hidden,true);
});

test('H-03 延迟预览竞态：在途预览未返回时改问题、切模型或新增运行，旧响应一律作废',async()=>{
  const dom=makeFakeDom();
  const calls=[];
  let resolveSlowPreview;
  const graph={
    snapshot_id:'s1',report_key:'demo',sources:{'a.py':'x=1\n'},runs:[{snapshot_id:'s1',run_id:'r1',scenario_id:'r1/1',status:'passed'}],
    guides:{},walkthroughs:{},
  };
  const fakeFetch=(url,opts)=>{
    calls.push({url,body:opts?.body?JSON.parse(opts.body):null});
    if(url==='/models'){
      return Promise.resolve(new Response(JSON.stringify([
        {id:'deepseek',model:'deepseek-v4-flash',configured:true},
        {id:'openkodo',model:'glm-5.3',configured:true},
      ]),{status:200}));
    }
    if(url==='preview'){
      return new Promise(r=>{resolveSlowPreview=r});
    }
    throw Error('不应发出 ask: '+url);
  };
  const mod=loadGuide({...dom,online:true,g:graph,fetch:fakeFetch,readReply:async res=>JSON.parse(await res.text())});
  await mod.initGuide();

  dom.$('question').value='Q1';
  const pPrev1=dom.$('findWalkthrough').onclick();
  dom.$('question').value='Q2';
  for(const fn of dom.$('question').listeners.input||[]) fn();
  dom.$('aiGuideModel').value='openkodo';
  dom.$('aiGuideModel').onchange();
  resolveSlowPreview(new Response(JSON.stringify({
    status:'preview',stamp:'st-old',cache_key:'wt_1111111111111111',content:JSON.stringify({mode:'walkthrough'}),
    summary:{model:'deepseek-v4-flash',files:1,characters:100,max_model_calls:2},
  }),{status:200}));
  await pPrev1;
  assert.equal(dom.$('walkthroughConfirm').hidden,true);
  await dom.$('walkthroughApprove').onclick();
  assert.equal(calls.filter(c=>c.url==='ask').length,0);

  dom.$('question').value='Q2';
  const pPrev2=dom.$('findWalkthrough').onclick();
  graph.runs.push({snapshot_id:'s1',run_id:'r2',scenario_id:'r2/1',status:'passed'});
  for(const obs of dom.observers) obs.trigger();
  resolveSlowPreview(new Response(JSON.stringify({
    status:'preview',stamp:'st-old-run',cache_key:'wt_2222222222222222',content:JSON.stringify({mode:'walkthrough'}),
    summary:{model:'glm-5.3',files:1,characters:100,max_model_calls:2},
  }),{status:200}));
  await pPrev2;
  assert.equal(dom.$('walkthroughConfirm').hidden,true);
  assert.equal(calls.filter(c=>c.url==='ask').length,0);
});

test('H-04 + M-01 + M-02：跨模型重讲恢复原始目标与导览模型，自由问题恢复原始提问',async()=>{
  const dom=makeFakeDom();
  const calls=[];
  const wtGlm=makeWalkDoc('cccccccccccccccc',{
    feature_key:'bf_glm',feature_name:'GLM生成的展示名',profile:'openkodo',model:'glm-5.3',
    request_target:{kind:'business_feature',business_feature_id:'bf_glm',guide_profile:'openkodo',name:'GLM卡片'},
  });
  const wtQ=makeWalkDoc('dddddddddddddddd',{
    feature_key:'q_123',feature_name:'模型改写后的标题',profile:'deepseek',model:'deepseek-v4-flash',
    request_target:{kind:'question',question:'为什么 -H 报错？'},
  });
  const wtNew=makeWalkDoc('eeeeeeeeeeeeeeee',{
    feature_key:'bf_glm',feature_name:'GLM卡片',profile:'deepseek',model:'deepseek-v4-flash',
    cached:false,offline_exported:false,save_token:'tok-mem-1',cache_warning:'仅存内存',
    request_target:{kind:'business_feature',business_feature_id:'bf_glm',guide_profile:'openkodo',name:'GLM卡片'},
  });
  const graph={
    snapshot_id:'s1',report_key:'demo',sources:{'a.py':'x=1\n'},runs:[],
    guides:{
      deepseek:makeGuideDoc({profile:'deepseek',model:'deepseek-v4-flash',
        business_features:[{feature_key:'bf_ds',name:'DS卡片',summary:'s',entry_files:['a.py'],keywords:[]}]}),
      openkodo:makeGuideDoc({profile:'openkodo',model:'glm-5.3',
        business_features:[{feature_key:'bf_glm',name:'GLM卡片',summary:'s',entry_files:['a.py'],keywords:[]}]}),
    },
    walkthroughs:{[wtGlm.cache_key]:wtGlm,[wtQ.cache_key]:wtQ},
  };
  const fakeFetch=(url,opts)=>{
    const body=opts?.body?JSON.parse(opts.body):null;
    calls.push({url,body});
    if(url==='/models'){
      return Promise.resolve(new Response(JSON.stringify([
        {id:'deepseek',model:'deepseek-v4-flash',configured:true},
        {id:'openkodo',model:'glm-5.3',configured:true},
      ]),{status:200}));
    }
    if(url==='preview'){
      return Promise.resolve(new Response(JSON.stringify({
        status:'preview',stamp:'st-regen',cache_key:wtNew.cache_key,schema_version:'d3a-v3',prompt_version:'walkthrough-v3',
        report_key:'demo',fingerprint:wtNew.fingerprint,content:JSON.stringify({mode:'walkthrough'}),
        summary:{model:'deepseek-v4-flash',files:1,characters:200,max_model_calls:2},
      }),{status:200}));
    }
    if(url==='ask'){
      return Promise.resolve(new Response(JSON.stringify(wtNew),{status:200}));
    }
    if(url==='save'){
      return Promise.resolve(new Response(JSON.stringify({saved:true,cached:true,offline_exported:true}),{status:200}));
    }
    throw Error('unexpected '+url);
  };
  const mod=loadGuide({...dom,online:true,g:graph,fetch:fakeFetch,readReply:async res=>JSON.parse(await res.text())});
  await mod.initGuide();

  const pills=dom.$('walkthroughSaved').children;
  const glmPill=pills.find(p=>p.textContent.includes('GLM生成的展示名'));
  glmPill.onclick();
  await dom.$('walkthroughRegen').onclick();
  const prevCall1=calls.filter(c=>c.url==='preview').at(-1);
  assert.equal(prevCall1.body.profile,'deepseek');
  assert.equal(prevCall1.body.guide_profile,'openkodo');
  assert.equal(prevCall1.body.business_feature_id,'bf_glm');

  await dom.$('walkthroughApprove').onclick();
  assert.equal(dom.$('aiGuideSavePending').hidden,false);
  assert.equal(dom.$('aiGuideReexport').hidden,true);
  await dom.$('aiGuideSavePending').onclick();
  const saveCall=calls.find(c=>c.url==='save');
  assert.deepEqual(saveCall.body,{save_token:'tok-mem-1',snapshot_id:'s1'});
  assert.equal(dom.$('aiGuideSavePending').hidden,true);
  assert.equal(calls.filter(c=>c.url==='ask').length,1);

  const qPill=dom.$('walkthroughSaved').children.find(p=>p.textContent.includes('模型改写后的标题'));
  qPill.onclick();
  await dom.$('walkthroughRegen').onclick();
  const prevCall2=calls.filter(c=>c.url==='preview').at(-1);
  assert.equal(prevCall2.body.question,'为什么 -H 报错？');
});

test('R4-M02：保存回答期间切换到另一份讲解时，旧保存响应不得污染当前状态栏',async()=>{
  const dom=makeFakeDom();
  let resolveSave;
  const wtUnsaved=makeWalkDoc('aaaaaaaaaaaaaaaa',{
    feature_key:'bf_1',feature_name:'未落盘A',cached:false,offline_exported:false,
    save_token:'tok-slow',cache_warning:'仅存内存',
  });
  const wtOther=makeWalkDoc('bbbbbbbbbbbbbbbb',{
    feature_key:'bf_2',feature_name:'已落盘B',
  });
  const graph={
    snapshot_id:'s1',report_key:'demo',sources:{'a.py':'x=1\n'},runs:[],
    guides:{deepseek:makeGuideDoc()},
    walkthroughs:{[wtUnsaved.cache_key]:wtUnsaved,[wtOther.cache_key]:wtOther},
  };
  const fakeFetch=url=>{
    if(url==='/models'){
      return Promise.resolve(new Response(JSON.stringify([{id:'deepseek',model:'deepseek-v4-flash',configured:true}]),{status:200}));
    }
    if(url==='save') return new Promise(r=>{resolveSave=r});
    throw Error('unexpected '+url);
  };
  const mod=loadGuide({...dom,online:true,g:graph,fetch:fakeFetch,readReply:async res=>JSON.parse(await res.text())});
  await mod.initGuide();
  const pills=dom.$('walkthroughSaved').children;
  pills.find(p=>p.textContent.includes('未落盘A')).onclick();
  const saving=dom.$('aiGuideSavePending').onclick();
  pills.find(p=>p.textContent.includes('已落盘B')).onclick();
  assert.equal(dom.$('walkthroughState').textContent,'');
  resolveSave(new Response(JSON.stringify({saved:true,cached:true,offline_exported:true}),{status:200}));
  await saving;
  assert.equal(dom.$('walkthroughState').textContent,'');
  assert.equal(wtUnsaved.cached,true);
});
