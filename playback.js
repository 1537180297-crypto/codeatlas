// 只按快照、运行、场景和真实帧编号取证。离线报告与在线页面共用这些规则。
function runEvents(graph, record){
  if(!record && graph.runs.length) return [];
  if(record && record.snapshot_id!==graph.snapshot_id) return [];
  return graph.events.filter(e=>(e.snapshot_id==null || e.snapshot_id===graph.snapshot_id) &&
    (record ? e.run_id===record.run_id && e.scenario_id===record.scenario_id :
      e.run_id==null && e.scenario_id==null));
}

// 命中判断只接受完整报告和运行标识，不能传入播放器的实例切片。
function matchEvent(graph,record,ref,node,symbol){
  return ref?.node && runEvents(graph,record).find(e=>e.node===ref.node &&
    (e.file??node?.file)===ref.file && (ref.seq==null || e.seq===ref.seq) &&
    (symbol ? e.event==='call' : e.line===ref.line && e.event==='line'));
}

function instances(rows){
  // 只拆分有明确首尾、嵌套关系连续的同步调用。父帧缺失、协程挂起时保留整段。
  const stack=[], groups=new Map();
  for(const [i,e] of rows.entries()){
    if(e.frame_id==null || ['yield','resume','throw'].includes(e.event)) return [];
    if(e.event==='call'){
      if((e.parent_frame_id??null)!==(stack.at(-1)?.id??null)) return [];
      stack.push({id:e.frame_id, start:i, node:e.node});
    }
    const top=stack.at(-1);
    if(!top || top.id!==e.frame_id ||
        (e.parent_frame_id??null)!==(stack.at(-2)?.id??null)) return [];
    if(e.event==='return' || e.event==='unwind'){
      stack.pop();
      if(!top.node) continue;
      if(!groups.has(top.node)) groups.set(top.node,[]);
      groups.get(top.node).push({...top,end:i});
    }
  }
  if(stack.length) return [];
  return [...groups.values()].filter(group=>group.length>1).flat().sort((a,b)=>a.start-b.start);
}

function routeSteps(steps, expanded, reversed){
  const minor = ['静态引用','断言','参数','说明'];
  let main=steps.length>7 ? steps.filter(s=>!minor.includes(s.role)) : steps;
  if(!main.length) main=steps;
  if(main.length>7){
    const keep = new Set([main[0],main.at(-1),main.find(s=>s.role==='关键判断')].filter(Boolean));
    for(const s of main) if(keep.size<7) keep.add(s);
    main=main.filter(s=>keep.has(s));
  }
  const visible=expanded ? steps : main;
  return {visible:reversed ? [...visible].reverse() : visible, extra:steps.filter(s=>!main.includes(s))};
}

if(typeof module!=='undefined') module.exports={runEvents,matchEvent,instances,routeSteps};
