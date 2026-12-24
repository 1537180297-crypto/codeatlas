const test=require('node:test');
const assert=require('node:assert/strict');
const {runEvents,matchEvent,instances,routeSteps}=require('./playback.js');

test('实例之外的目标仍属于本次运行，其他场景不能代替它',()=>{
  const r={snapshot_id:'v',run_id:'r',scenario_id:'a'};
  const ref={file:'appdirs.py',line:408,node:'test'};
  const target={...r,...ref,event:'line',seq:8,frame_id:1,parent_frame_id:null};
  const events=rows.map(e=>({...e,...r}));
  events.at(-1).seq=9;
  events.splice(-1,0,target);
  const g={snapshot_id:'v',runs:[r],events:[{...target,scenario_id:'b'},...events]};
  const instance=instances(runEvents(g,r))[0];
  assert.ok(instance.end<events.indexOf(target));
  assert.equal(matchEvent(g,r,ref),target);
});

test('可信本地进入事件可按节点补全文件，不能充当行事件或覆盖已记录文件',()=>{
  const ref={file:'main.py',line:1,node:'main'};
  const event={node:'main',event:'call',line:1};
  const g={runs:[],events:[event]};
  assert.equal(matchEvent(g,null,ref,ref,true),event);
  assert.equal(matchEvent(g,null,ref,ref,false),undefined);
  event.file='other.py';
  assert.equal(matchEvent(g,null,ref,ref,true),undefined);
});

test('没有关键判断的九步路线折叠为七步，保留最后一步',()=>{
  const steps=Array.from({length:9},(_,i)=>({role:'结果候选',i}));
  const {visible,extra}=routeSteps(steps,false,false);
  assert.deepEqual(visible.map(s=>s.i),[0,1,2,3,4,5,8]);
  assert.deepEqual(extra,steps.slice(6,8));
});

test('同一个事件序号不能跨版本、运行或场景配对',()=>{
  const r={run_id:'run',snapshot_id:'v2',scenario_id:'a'};
  const event={run_id:'run',scenario_id:'a',seq:1};
  const g={snapshot_id:'v2',runs:[r],events:[
    event,{...event,run_id:'old'},{...event,scenario_id:'b'},{...event,snapshot_id:'v1'},{seq:1}
  ]};
  assert.deepEqual(runEvents(g,r),[event]);
  assert.deepEqual(runEvents(g,{...r,snapshot_id:'v1'}),[]);
  assert.deepEqual(runEvents(g,null),[]);
  assert.deepEqual(runEvents({...g,runs:[]},null),[{seq:1}]);
});

const rows=[
  ['call',1,null,'test'],['call',2,1,'work'],['call',3,2,'inner'],['return',3,2,'inner'],
  ['return',2,1,'work'],['call',6,1,'work'],['unwind',6,1,'work'],['return',1,null,'test']
].map(([event,frame_id,parent_frame_id,node],i)=>({event,frame_id,parent_frame_id,node,seq:i+1}));

test('用调用实例切分，包含子调用，保留原事件序号和异常退出',()=>{
  const ranges=instances(rows);
  assert.deepEqual(ranges.map(r=>[r.id,r.start,r.end]),[[2,1,4],[6,5,6]]);
  assert.equal(rows[ranges[1].end].event,'unwind');
  assert.equal(rows[ranges[0].start].seq,2);
});

test('缺少尾部、父帧、唯一定位或含协程暂停时不猜测边界',()=>{
  assert.deepEqual(instances(rows.slice(0,-1)),[]);
  for(const patch of [{parent_frame_id:null},{event:'yield'},{frame_id:null},{node:null}]){
    assert.deepEqual(instances(rows.map((e,i)=>i===1?{...e,...patch}:e)),[]);
  }
});

test('长路线保留首尾、关键判断并能完整展开，倒查不改变原数据',()=>{
  const steps=['入口',...Array(8).fill('结果候选'),'静态引用','关键判断','结果候选'].map((role,i)=>({role,i}));
  const {visible,extra}=routeSteps(steps,false,false);
  assert.ok(visible.length<=7);
  assert.equal(visible[0],steps[0]);
  assert.ok(visible.includes(steps[10]));
  assert.equal(visible.at(-1),steps.at(-1));
  assert.equal(new Set([...visible,...extra]).size,steps.length);
  assert.deepEqual(routeSteps(steps,true,true).visible,[...steps].reverse());
  assert.equal(steps[0].role,'入口');
});
