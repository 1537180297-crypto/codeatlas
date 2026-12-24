const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const {runEvents}=require('./playback.js');
const reader={online:false,runEvents};
vm.runInNewContext(fs.readFileSync('reader.js','utf8'),reader);

test('源码引用保留最内层函数，事件引用切换到对应运行',()=>{
  const outer={file:'a',line:2,end:10},inner={file:'a',line:4,end:6};
  const run={snapshot_id:'s',scenario_id:'b',run_id:'r'};
  const event={...run,seq:7,file:'a',line:5};
  const calls=[];
  Object.assign(reader,{g:{snapshot_id:'s',nodes:[outer,inner],sources:{a:''},runs:[run],events:[event]},
    show:(n,line)=>calls.push([n,line]),remember:()=>calls.push('save'),
    selectRun:i=>calls.push(i),tab:t=>calls.push(t),jumpTo:e=>calls.push(e),
    $:()=>({scrollIntoView(){}})});
  reader.openEvidence({snapshot_id:'s',file:'a',line:5});
  reader.openEvidence(event);
  assert.deepEqual(calls,[[inner,5],'save',0,'trace',event]);
});

test('选区排除下一行行首，并允许在源码区外松开',()=>{
  const rows=[562,563,564].map(n=>{
    const row={nodeType:1};
    const span={nodeType:1,textContent:String(n),closest:()=>row};
    const text={nodeType:3,textContent:'code',parentElement:row};
    span.nextSibling=text;
    row.firstChild=span;
    row.closest=()=>row;
    return row;
  });
  rows.forEach((row,i)=>{row.previousElementSibling=rows[i-1]});
  const box={childElementCount:3,children:rows,firstElementChild:rows[0],lastElementChild:rows[2]};
  const range={startContainer:rows[0],endContainer:rows[1],endOffset:0,intersectsNode:()=>true};
  assert.deepEqual([...reader.selectedRows(range,box)],[562,562]);
  range.endOffset=1;
  assert.deepEqual([...reader.selectedRows(range,box)],[562,562]);
  range.endContainer=rows[1].firstChild;
  range.endOffset=2;
  assert.deepEqual([...reader.selectedRows(range,box)],[562,562]);
  range.endContainer=rows[1].firstChild.nextSibling;
  range.endOffset=0;
  assert.deepEqual([...reader.selectedRows(range,box)],[562,562]);
  range.endOffset=2;
  assert.deepEqual([...reader.selectedRows(range,box)],[562,563]);
  range.endContainer={nodeType:1,closest:()=>null};
  assert.deepEqual([...reader.selectedRows(range,box)],[562,564]);
  range.endContainer=box;
  range.endOffset=2;
  assert.deepEqual([...reader.selectedRows(range,box)],[562,563]);
  assert.equal(reader.codeRow({nodeType:1,closest:()=>null}),null);
  assert.equal(reader.codeRow(rows[0].firstChild),rows[0]);
});

test('滚动容器拖出可视区外时按当前可见行裁剪，而非整文件首尾',()=>{
  const rows=Array.from({length:20},(_,i)=>{
    const row={firstChild:{textContent:String(i+1)},nodeType:1,offsetTop:i*20,offsetHeight:20};
    row.closest=()=>row;
    row.previousElementSibling=null;
    return row;
  });
  rows.forEach((r,i)=>{r.previousElementSibling=rows[i-1]});
  const box={childElementCount:20,children:rows,firstElementChild:rows[0],lastElementChild:rows[19],
    scrollTop:100,clientHeight:100};
  const outside={nodeType:1,closest:()=>null};
  assert.deepEqual([...reader.selectedRows(
    {startContainer:outside,endContainer:rows[8],endOffset:2,intersectsNode:()=>true},box)],[6,9]);
  assert.deepEqual([...reader.selectedRows(
    {startContainer:rows[6],endContainer:outside,endOffset:0,intersectsNode:()=>true},box)],[7,10]);
});

test('回答卡片在运行列表变动后不因缺少 run 对象崩溃',()=>{
  const appended=[];
  const makeEl=tag=>{
    const el={tag,textContent:'',children:[],append(...xs){this.children.push(...xs)}};
    return el;
  };
  Object.assign(reader,{
    g:{snapshot_id:'s',runs:[]},
    runLabel:r=>r.test_id,
    document:{createElement:makeEl},
    $:()=>({prepend(el){appended.push(el)}})
  });
  reader.renderAnswer({question:'q',file:'a.py',start:1,end:2,snapshot_id:'s',runs:['missing-id']},
    'glm-5.3',{facts:[],hypotheses:[],unknowns:['u']});
  assert.equal(appended.length,1);
  assert.ok(appended[0].children.some(c=>c.textContent.includes('missing-id')));
});

test('优先当前有效场景，未执行时默认仅源码',()=>{
  const a={snapshot_id:'s',run_id:'a',scenario_id:'1',status:'not_run'};
  const graph={snapshot_id:'s',runs:[a],events:[]};
  assert.equal(reader.defaultRun(graph,a),'');
  const b={...a,run_id:'b',status:'passed'},c={...b,run_id:'c'};
  graph.runs.push(b,c);
  assert.equal(reader.defaultRun(graph,a),'b');
  assert.equal(reader.defaultRun(graph,c),'c');
});

test('HTML 错误页只展示状态码，JSON 错误保留说明',async()=>{
  await assert.rejects(reader.readReply(new Response('<html>',{status:403})),/HTTP 403/);
  await assert.rejects(reader.readReply(new Response('{"error":"正在处理"}',{status:409})),/正在处理/);
});

test('补查确认只标出新增片段和新增事件',()=>{
  const before={sources:{S1:{}},runs:{C:{events:{'C#1':'line'}}}};
  const after={sources:{S1:{},S2:{file:'other.py',lines:{'S2:L4':'a','S2:L5':'b'}}},
    runs:{C:{events:{'C#1':'line','C#8':'return'}}}};
  assert.deepEqual([...reader.addedEvidence(before,after)],['other.py S2:L4–S2:L5','C#8']);
});

test('仅提出补查不展示空首答，已有内容则保留',()=>{
  const pending={status:'needs_confirmation',unknowns:['缺少观测引用']};
  assert.ok(reader.pendingAnswer({...pending,steps:[]}));
  assert.ok(reader.pendingAnswer({...pending,candidates:[]}));
  assert.equal(reader.pendingAnswer({...pending,steps:[{}]}),false);
  assert.equal(reader.pendingAnswer({...pending,candidates:[{}]}),false);
  assert.equal(reader.pendingAnswer({status:'complete',unknowns:['未知']}),false);
});

test('预览精确标记去重后不连续的行',()=>{
  const before={sources:{S1:{}},runs:{}};
  const after={sources:{S1:{},S2:{file:'a.py',lines:{'S2:L1':'','S2:L4':'','S2:L5':''}}},runs:{}};
  assert.deepEqual([...reader.addedEvidence(before,after)],['a.py S2:L1、S2:L4–S2:L5']);
});

test('追问时保留选中项，并重新排序前十六个候选',()=>{
  const items=Array.from({length:20},(_,i)=>({feature_id:String(i)}));
  reader.score=(f,q)=>f.feature_id===q?10:0;
  const selected=new Set(['18']);
  for(const q of ['19','7']){
    const ranked=reader.rankCandidates(items,q,selected);
    assert.equal(ranked.length,16);
    assert.equal(ranked[0].feature_id,'18');
    assert.equal(ranked[1].feature_id,q);
  }
});


test('候选对照和三场景回答只要求当前模式字段，跨文件引用可定位',()=>{
  const cards=[], jumps=[];
  const makeEl=tag=>({tag,textContent:'',children:[],append(el){this.children.push(el)}});
  const node={id:'entry',file:'lib.py',line:1,end:8};
  const site={site_id:'site',file:'lib.py',line:4};
  Object.assign(reader,{
    g:{snapshot_id:'s',runs:[],nodes:[node],sources:{'lib.py':'code'}},
    sites:new Map([['site',site]]),show:(...args)=>jumps.push(args),
    document:{createElement:makeEl},$:()=>({prepend:el=>cards.push(el),scrollIntoView(){}})
  });
  const ref={snapshot_id:'s',key:'C1',file:'lib.py',line:4,site_id:'site'};
  const data={question:'q',snapshot_id:'s',runs:['a','b','c']};
  const item={text:'<script>不可执行</script>',kind:'hypothesis',refs:[ref]};
  reader.renderAnswer({...data,mode:'compare'},'model',{candidates:[
    {...item,id:'F1',trigger:'save',recommended:true}],unknowns:[]});
  reader.renderAnswer({...data,mode:'explain'},'model',{steps:[item],unknowns:[]});
  assert.ok(cards[0].children.some(el=>el.textContent.includes('建议先看')));
  for(const card of cards){
    assert.ok(card.children.some(el=>el.textContent.startsWith('C · c')));
    const p=card.children.find(el=>el.tag==='p');
    assert.ok(p.textContent.includes('<script>'));
    p.children[0].onclick();
  }
  assert.deepEqual(jumps,[[node,4,site],[node,4,site]]);
});
