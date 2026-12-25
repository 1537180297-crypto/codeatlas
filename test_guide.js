const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');

function loadGuide(extra={}){
  const ctx={online:false,...extra};
  vm.runInNewContext(fs.readFileSync('guide.js','utf8'),ctx);
  return ctx;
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

test('缓存按 snapshot_id 过滤，不同快照记录绝不混用',()=>{
  const mod=loadGuide();
  const graph={
    snapshot_id:'s-new',
    guides:{
      deepseek:{snapshot_id:'s-old',business_features:[{feature_key:'bf_old'}]},
      openkodo:{snapshot_id:'s-new',business_features:[{feature_key:'bf_ok'}]},
    },
    walkthroughs:{
      w1:{snapshot_id:'s-old',feature_key:'bf_ok',steps:[{}],generated_at:'2026-12-25T02:00:00Z'},
      w2:{snapshot_id:'s-new',feature_key:'bf_ok',profile:'deepseek',steps:[{}],generated_at:'2026-12-25T01:00:00Z'},
    },
  };
  assert.deepEqual(Object.keys(mod.validCachedGuides(graph)),['openkodo']);
  assert.equal(mod.validCachedWalkthroughs(graph).length,1);
  assert.equal(mod.findCachedWalkthrough(graph,'bf_ok','deepseek').key,'w2');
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

  // 渲染含 XSS 字符串的导览与逐步讲解（全程走 textContent）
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

  // 点击有效引用允许跳转，点击跨快照非法引用必须阻止；空文件必须传递 line=null（不伪造 L1）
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
  const graph={
    snapshot_id:'s1',sources:{'a.py':'x=1\n'},
    guides:{deepseek:{
      snapshot_id:'s1',profile:'deepseek',model:'deepseek-v4-flash',
      purpose:{summary:'离线项目说明',refs:[]},modules:[],
      business_features:[
        {feature_key:'bf_1',name:'字幕翻译',summary:'离线卡片',entry_files:['a.py'],keywords:[]},
        {feature_key:'bf_2',name:'导出字幕',summary:'无缓存卡片',entry_files:['a.py'],keywords:[]},
      ],
      unknowns:[],
    }},
    walkthroughs:{wt_1:{
      snapshot_id:'s1',cache_key:'wt_1',feature_key:'bf_1',feature_name:'字幕翻译',
      profile:'deepseek',model:'deepseek-v4-flash',resolved_runs:[],
      steps:[{step_id:'step-01',role:'入口',title:'入口',what:'w',why:'y',kind:'fact',refs:[{key:'S1:L1',snapshot_id:'s1',file:'a.py',line:1}],terms:[]}],
      unknowns:[],
    }},
  };
  const mod=loadGuide({...dom,online:false,g:graph,fetch:()=>{fetched++;throw Error('不应联网')}});
  await mod.initGuide();
  assert.equal(fetched,0);
  assert.equal(dom.$('aiGuideContent').hidden,false);
  assert.equal(dom.$('aiGuideCards').children.length,2);
  // 点击缓存卡片离线直接展开讲解，零网络请求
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

test('在线竞态保护：取消确认零请求、切模型失效票据、慢响应不覆盖新卡片',async()=>{
  const dom=makeFakeDom();
  const calls=[];
  let resolveSlowAsk;
  const graph={
    snapshot_id:'s1',sources:{'a.py':'x=1\n'},
    guides:{deepseek:{
      snapshot_id:'s1',profile:'deepseek',model:'deepseek-v4-flash',
      purpose:{summary:'demo',refs:[]},modules:[],
      business_features:[
        {feature_key:'bf_a',name:'功能 A',summary:'A',entry_files:['a.py'],keywords:[]},
        {feature_key:'bf_b',name:'功能 B',summary:'B',entry_files:['a.py'],keywords:[]},
      ],
      unknowns:[],
    }},
    walkthroughs:{},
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
      return Promise.resolve(new Response(JSON.stringify({
        status:'preview',stamp:'st-'+b.business_feature_id+'-'+b.profile,
        cache_key:'ck-'+b.business_feature_id+'-'+b.profile,
        content:JSON.stringify({mode:'walkthrough'}),
        summary:{model:b.profile,files:2,characters:500,max_model_calls:2},
      }),{status:200}));
    }
    if(url==='ask'){
      return new Promise(r=>{resolveSlowAsk=r});
    }
    throw Error('unexpected '+url);
  };
  const mod=loadGuide({
    ...dom,online:true,g:graph,fetch:fakeFetch,
    readReply:async res=>JSON.parse(await res.text()),
  });
  await mod.initGuide();

  // 1. 点击卡片 A 预览后取消，不应触发 /ask
  await dom.$('aiGuideCards').children[0].onclick();
  assert.equal(dom.$('walkthroughConfirm').hidden,false);
  dom.$('walkthroughCancel').onclick();
  assert.equal(dom.$('walkthroughConfirm').hidden,true);
  assert.equal(calls.filter(c=>c.url==='ask').length,0);

  // 2. 再次点击卡片 A 预览，然后切换模型，原确认条必须失效
  await dom.$('aiGuideCards').children[0].onclick();
  assert.equal(dom.$('walkthroughConfirm').hidden,false);
  dom.$('aiGuideModel').value='openkodo';
  dom.$('aiGuideModel').onchange();
  assert.equal(dom.$('walkthroughConfirm').hidden,true);

  // 3. 点卡片 A 预览并连点两次确认，只能发 1 次 /ask；请求期间切点卡片 B，A 迟到返回只写缓存不覆盖 B
  await dom.$('aiGuideCards').children[0].onclick();
  const pAsk1=dom.$('walkthroughApprove').onclick();
  const pAsk2=dom.$('walkthroughApprove').onclick();
  assert.equal(calls.filter(c=>c.url==='ask').length,1);

  await dom.$('aiGuideCards').children[1].onclick();
  assert.match(dom.$('walkthroughTitle').textContent,/功能 B/);

  resolveSlowAsk(new Response(JSON.stringify({
    status:'complete',snapshot_id:'s1',cache_key:'ck-bf_a-openkodo',
    feature_key:'bf_a',feature_name:'功能 A',profile:'openkodo',model:'glm-5.3',
    resolved_runs:[],steps:[{step_id:'step-01',role:'入口',title:'A步骤',what:'w',why:'y',kind:'fact',refs:[],terms:[]}],
    unknowns:[],
  }),{status:200}));
  await Promise.all([pAsk1,pAsk2]);

  // A 已入缓存，但当前面板标题仍保持功能 B 不被覆盖
  assert.ok(graph.walkthroughs['ck-bf_a-openkodo']);
  assert.match(dom.$('walkthroughTitle').textContent,/功能 B/);
});

test('H-03 延迟预览竞态：在途预览未返回时改问题、切模型或新增运行，旧响应一律作废',async()=>{
  const dom=makeFakeDom();
  const calls=[];
  let resolveSlowPreview;
  const graph={
    snapshot_id:'s1',sources:{'a.py':'x=1\n'},runs:[{snapshot_id:'s1',run_id:'r1',scenario_id:'r1/1',status:'passed'}],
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

  // 1. 选 DeepSeek 输入 Q1 发起在途预览；返回前改 Q2 并切到 openkodo
  dom.$('question').value='Q1';
  const pPrev1=dom.$('findWalkthrough').onclick();
  dom.$('question').value='Q2';
  for(const fn of dom.$('question').listeners.input||[]) fn();
  dom.$('aiGuideModel').value='openkodo';
  dom.$('aiGuideModel').onchange();
  resolveSlowPreview(new Response(JSON.stringify({
    status:'preview',stamp:'st-old',cache_key:'ck-old',content:JSON.stringify({mode:'walkthrough'}),
    summary:{model:'deepseek-v4-flash',files:1,characters:100,max_model_calls:2},
  }),{status:200}));
  await pPrev1;
  assert.equal(dom.$('walkthroughConfirm').hidden,true);
  await dom.$('walkthroughApprove').onclick();
  assert.equal(calls.filter(c=>c.url==='ask').length,0);

  // 2. 在途预览期间 /check 新增运行记录，旧预览返回后也不得弹出确认条
  dom.$('question').value='Q2';
  const pPrev2=dom.$('findWalkthrough').onclick();
  graph.runs.push({snapshot_id:'s1',run_id:'r2',scenario_id:'r2/1',status:'passed'});
  for(const obs of dom.observers) obs.trigger();
  resolveSlowPreview(new Response(JSON.stringify({
    status:'preview',stamp:'st-old-run',cache_key:'ck-old-run',content:JSON.stringify({mode:'walkthrough'}),
    summary:{model:'glm-5.3',files:1,characters:100,max_model_calls:2},
  }),{status:200}));
  await pPrev2;
  assert.equal(dom.$('walkthroughConfirm').hidden,true);
  assert.equal(calls.filter(c=>c.url==='ask').length,0);
});

test('H-04 + M-01 + M-02：缓存校验版本归属、内存未落盘走 /save、重新讲解恢复原始目标与导览模型',async()=>{
  const dom=makeFakeDom();
  const calls=[];
  const graph={
    snapshot_id:'s1',sources:{'a.py':'x=1\n'},runs:[],
    guides:{
      deepseek:{snapshot_id:'s1',profile:'deepseek',model:'deepseek-v4-flash',purpose:{summary:'d',refs:[]},modules:[],
        business_features:[{feature_key:'bf_ds',name:'DS卡片',summary:'s',entry_files:['a.py'],keywords:[]}],unknowns:[]},
      openkodo:{snapshot_id:'s1',profile:'openkodo',model:'glm-5.3',purpose:{summary:'g',refs:[]},modules:[],
        business_features:[{feature_key:'bf_glm',name:'GLM卡片',summary:'s',entry_files:['a.py'],keywords:[]}],unknowns:[]},
    },
    walkthroughs:{
      wt_glm_bf:{
        snapshot_id:'s1',report_key:'demo',schema_version:'d3a-v2',prompt_version:'walkthrough-v2',
        cache_key:'wt_glm_bf',feature_key:'bf_glm',feature_name:'GLM生成的展示名',
        profile:'openkodo',model:'glm-5.3',fingerprint:'fp-glm',
        request_target:{kind:'business_feature',business_feature_id:'bf_glm',guide_profile:'openkodo',name:'GLM卡片'},
        resolved_runs:[],steps:[{step_id:'step-01',role:'入口',title:'s',what:'w',why:'y',kind:'fact',refs:[],terms:[]}],unknowns:[],
      },
      wt_q:{
        snapshot_id:'s1',report_key:'demo',schema_version:'d3a-v2',prompt_version:'walkthrough-v2',
        cache_key:'wt_q',feature_key:'q_123',feature_name:'模型改写后的标题',
        profile:'deepseek',model:'deepseek-v4-flash',fingerprint:'fp-q',
        request_target:{kind:'question',question:'为什么 -H 报错？'},
        resolved_runs:[],steps:[{step_id:'step-01',role:'入口',title:'s',what:'w',why:'y',kind:'fact',refs:[],terms:[]}],unknowns:[],
      },
    },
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
        status:'preview',stamp:'st-regen',cache_key:'wt_new',schema_version:'d3a-v2',prompt_version:'walkthrough-v2',
        report_key:'demo',fingerprint:'fp-new',content:JSON.stringify({mode:'walkthrough'}),
        summary:{model:'deepseek-v4-flash',files:1,characters:200,max_model_calls:2},
      }),{status:200}));
    }
    if(url==='ask'){
      return Promise.resolve(new Response(JSON.stringify({
        status:'complete',snapshot_id:'s1',cache_key:'wt_new',feature_key:'bf_glm',feature_name:'GLM卡片',
        profile:'deepseek',model:'deepseek-v4-flash',cached:false,offline_exported:false,save_token:'tok-mem-1',
        cache_warning:'仅存内存',resolved_runs:[],
        steps:[{step_id:'step-01',role:'入口',title:'s',what:'w',why:'y',kind:'fact',refs:[],terms:[]}],unknowns:[],
      }),{status:200}));
    }
    if(url==='save'){
      return Promise.resolve(new Response(JSON.stringify({saved:true,cached:true,offline_exported:true}),{status:200}));
    }
    throw Error('unexpected '+url);
  };
  const mod=loadGuide({...dom,online:true,g:graph,fetch:fakeFetch,readReply:async res=>JSON.parse(await res.text())});
  await mod.initGuide();

  // H-04: 缓存命中校验拒绝版本/报告/模型不匹配
  assert.equal(mod.isMatchingWalkthroughCache(graph.walkthroughs.wt_q,
    {cache_key:'wt_q',schema_version:'d3a-v2',prompt_version:'walkthrough-v2',report_key:'other-report',fingerprint:'fp-q'},
    {id:'deepseek',model:'deepseek-v4-flash'},'s1'),false);
  assert.equal(mod.isMatchingWalkthroughCache(graph.walkthroughs.wt_q,
    {cache_key:'wt_q',schema_version:'d3a-v2',prompt_version:'walkthrough-v2',report_key:'demo',fingerprint:'fp-q'},
    {id:'deepseek',model:'deepseek-v4-flash'},'s1'),true);

  // M-02: 在 DeepSeek 导览下点击 GLM 已保存卡片并点“重新讲解”，必须保留原 guide_profile='openkodo' 与 business_feature_id='bf_glm'
  const pills=dom.$('walkthroughSaved').children;
  const glmPill=pills.find(p=>p.textContent.includes('GLM生成的展示名'));
  glmPill.onclick();
  await dom.$('walkthroughRegen').onclick();
  const prevCall1=calls.filter(c=>c.url==='preview').at(-1);
  assert.equal(prevCall1.body.profile,'deepseek');
  assert.equal(prevCall1.body.guide_profile,'openkodo');
  assert.equal(prevCall1.body.business_feature_id,'bf_glm');

  // M-01: 确认生成返回 cached=false + save_token -> 显示保存按钮、隐藏重导出按钮；点击保存调用 /save（不重复 /ask）
  await dom.$('walkthroughApprove').onclick();
  assert.equal(dom.$('aiGuideSavePending').hidden,false);
  assert.equal(dom.$('aiGuideReexport').hidden,true);
  await dom.$('aiGuideSavePending').onclick();
  const saveCall=calls.find(c=>c.url==='save');
  assert.deepEqual(saveCall.body,{save_token:'tok-mem-1',snapshot_id:'s1'});
  assert.equal(dom.$('aiGuideSavePending').hidden,true);
  assert.equal(calls.filter(c=>c.url==='ask').length,1);

  // M-02: 点击已保存自由问题卡片并重新讲解，必须恢复原始问题“为什么 -H 报错？”而非模型改写标题
  const qPill=dom.$('walkthroughSaved').children.find(p=>p.textContent.includes('模型改写后的标题'));
  qPill.onclick();
  await dom.$('walkthroughRegen').onclick();
  const prevCall2=calls.filter(c=>c.url==='preview').at(-1);
  assert.equal(prevCall2.body.question,'为什么 -H 报错？');
});
