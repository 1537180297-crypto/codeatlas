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
  const rows=[562,563,564].map(n=>({firstChild:{textContent:String(n)}}));
  rows.forEach((row,i)=>Object.assign(row,{nodeType:1,closest:()=>row,previousElementSibling:rows[i-1]}));
  const box={childElementCount:3,children:rows,firstElementChild:rows[0],lastElementChild:rows[2]};
  const range={startContainer:rows[0],endContainer:rows[1],endOffset:0,intersectsNode:()=>true};
  assert.deepEqual([...reader.selectedRows(range,box)],[562,562]);
  range.endContainer={nodeType:1,closest:()=>null};
  assert.deepEqual([...reader.selectedRows(range,box)],[562,564]);
  range.endContainer=box;
  range.endOffset=2;
  assert.deepEqual([...reader.selectedRows(range,box)],[562,563]);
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
