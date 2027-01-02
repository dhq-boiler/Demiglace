'use strict'
const baseLabels={...states}
const flowDialog=el('flowEditor')
let issueFlow,flowViewer,flowDraft,flowSelected,flowPeople=[],flowChanged=false
let flowOrderAtOpen=[],flowContentChanged=false
const flowNode=(flow,id)=>flow.nodes.find(n=>n.id===id)
const isEnd=(flow,id)=>id==='done'||!!flowNode(flow,id)?.terminal
function flowAction(e,flow=issueFlow){
  const {from,to}=e
  if(isEnd(flow,from))return 'reopen'
  if((from==='review'||flowNode(flow,from)?.approver)&&!isEnd(flow,to)&&to!=='review'&&!flowNode(flow,to)?.approver)return 'return'
  if(flowNode(flow,from)?.approver)return 'authorize'
  if(to==='done')return 'complete'
  return to==='review'?'review':from==='open'&&to==='working'?'start':'go:'+to
}
const flowRole=(e,flow=issueFlow)=>e.role||((e.from==='review'||flowNode(flow,e.from)?.approver||isEnd(flow,e.to))?'approve':'write')
const flowReason=(e,flow=issueFlow)=>e.requireReason||['authorize','return','complete'].includes(flowAction(e,flow))
const flowRoute=(state,action)=>issueFlow.edges.find(e=>e.from===state&&flowAction(e)===action)
const flowCaption=(state,action)=>flowRoute(state,action)?.label||actions[action]
const reviewStates={'review-ai':'レビュー中（AI）','review-human':'レビュー中（人間）'}
const shownState=item=>item.reviewStage?.state||item.state
function reviewDiagram(flow){
  if(!flow.reviewStages?.enabled)return flow
  const stages=Object.entries(reviewStates).map(([id,label])=>({id,label:dgText(label),stage:true}))
  const nodes=flow.nodes.flatMap(n=>n.id==='review'?[n,...stages]:[n])
  const edges=flow.edges.filter(e=>e.from!=='review'||!['done','working'].includes(e.to))
  for(const {id} of stages){
    const ai=id==='review-ai'
    edges.push({from:'review',to:id,description:dgText(ai?'司法AIが検証を開始':'承認権限を持つ人が引き受け')},
      {from:id,to:'done',description:dgText(ai?'全項目合格・完了条件を満たした場合のみPMOが完了':'引受者が確認して完了')},
      {from:id,to:'working',description:dgText(ai?'不合格・証拠不足・中断で実装担当に差し戻し':'引受者が理由を記録して差し戻し')},
      {from:id,to:'review',description:dgText(ai?'参考チェック合格・先行課題の解決待ち':'引受けの解除・権限失効')})
  }
  return {...flow,nodes,edges}
}
function approvalLocked(state){
  return (state==='review'&&!!current?.reviewStage)||issueFlow?.nodes.some(n=>n.approver&&(state===n.id||state==='review'))
}
function applyIssueFlow(data,viewer){
  const prior=el('statusFilter').value
  const initial=!flowViewer
  flowViewer=viewer
  issueFlow=data
  states=Object.fromEntries(reviewDiagram(data).nodes.map(n=>[n.id,dgState(n.label)]))
  for(const key of Object.keys(actions))if(key.startsWith('go:'))delete actions[key]
  for(const n of data.nodes)actions['go:'+n.id]=dgState(n.label)+dgText('へ')
  const choices=statusChoices()
  options('statusFilter',choices)
  const mine=data.nodes.find(n=>n.approver&&n.approver===viewer)
  el('statusFilter').value=initial&&mine&&prior==='review'?mine.id:choices[prior]?prior:''
  el('statePicks').replaceChildren()
}
function resetIssueFlow(){
  flowDialog.close()
  flowChanged=false
  flowDraft=null
  flowPeople=[]
  applyIssueFlow({nodes:Object.entries(baseLabels).map(([id,label])=>({id,label})),edges:[]})
}
function flowStatus(message,error=false){
  el('flowStatus').textContent=message
  el('flowStatus').classList.toggle('error',error)
}
function updateFlowOrderControls(){
  const index=flowDraft.nodes.findIndex(n=>n.id===flowSelected)
  el('moveFlowLeft').setAttribute('aria-disabled',String(index<=0))
  el('moveFlowRight').setAttribute('aria-disabled',String(index<0||index===flowDraft.nodes.length-1))
  for(const b of el('flowGraph').querySelectorAll('button')){
    const selected=b.dataset.id===flowSelected
    b.setAttribute('aria-pressed',String(selected))
    if(selected)b.setAttribute('aria-keyshortcuts','ArrowLeft ArrowRight')
    else b.removeAttribute('aria-keyshortcuts')
  }
}
function selectFlowNode(id){
  flowSelected=id
  const n=flowDraft.nodes.find(x=>x.id===id)
  el('flowLabel').value=n?.label||''
  el('flowApprover').value=n?.approver||''
  el('flowType').value=isEnd(flowDraft,id)?'end':'normal'
  el('flowType').disabled=!!baseLabels[id]
  el('flowApprover').disabled=!!baseLabels[id]||isEnd(flowDraft,id)
  el('applyNode').textContent=n?dgText('状態を更新'):dgText('状態を追加')
  el('clearNode').hidden=!n
  el('removeNode').hidden=!n||!!baseLabels[id]
  updateFlowOrderControls()
  flowStatus(n?'「'+n.label+dgText('」を選択中。遷移先を選ぶか、下の欄で編集してください。'):dgText('追加した状態は前後の状態と矢印でつないでください。'))
}
function moveFlowNode(direction){
  if(!flowDraft)return
  const {nodes}=flowDraft
  const index=nodes.findIndex(n=>n.id===flowSelected),target=index+direction
  if(index<0||target<0||target>=nodes.length)return
  const graph=el('flowGraph'),viewport=el('flowViewport')
  const restoreNodeFocus=graph.contains(document.activeElement)
  const state=nodes[index]
  nodes[index]=nodes[target]
  nodes[target]=state
  renderFlowDiagram(flowDraft,graph,el('edgeList'),flowPeople)
  updateFlowOrderControls()
  markFlowChanged()
  const moved=graph.querySelector('[aria-pressed="true"]')
  if(restoreNodeFocus)moved.focus({preventScroll:true})
  const left=moved.offsetLeft+(moved.offsetWidth-viewport.clientWidth)/2
  const behavior=matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'
  viewport.scrollTo({left,behavior})
  flowStatus(dgText('{state}を移動しました。左から{position}番目（全{total}件）。')
    .replace('{position}',target+1).replace('{total}',nodes.length).replace('{state}',()=>dgState(state.label)))
}
el('moveFlowLeft').onclick=()=>moveFlowNode(-1)
el('moveFlowRight').onclick=()=>moveFlowNode(1)
el('flowGraph').onkeydown=event=>{
  if(event.target.dataset.id!==flowSelected||event.altKey||event.ctrlKey||event.metaKey||event.shiftKey)return
  if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return
  event.preventDefault()
  moveFlowNode(event.key==='ArrowLeft'?-1:1)
}
const roleNames={approve:dgText('検証'),write:dgText('登録'),run:dgText('再現実行')}
let editingEdge=null
function edgeError(e,prior){
  const {from,to}=e
  if(!prior&&flowDraft.edges.length>=32)return dgText('矢印は32本までです。')
  if(from===to||to==='open'||from==='open'&&to==='review'||to==='done'&&from!=='review')return dgText('この経路は開始または最終確認の条件に反します。')
  const source=flowNode(flowDraft,from),target=flowNode(flowDraft,to)
  if(isEnd(flowDraft,from)&&(isEnd(flowDraft,to)||target.approver||to==='review'))return dgText('再開先には通常状態を選んでください。')
  if(source.approver&&isEnd(flowDraft,to)||from==='review'&&target.approver)return dgText('承認を飛ばす経路は設定できません。')
  const action=flowAction(e,flowDraft)
  if(flowDraft.edges.some(x=>x!==prior&&x.from===from&&flowAction(x,flowDraft)===action))
    return dgText('同じ操作の経路があります。一覧の「編集」から変更してください。')
}
function edgeInput(){
  return {from:el('edgeFrom').value,to:el('edgeTo').value,label:el('edgeLabel').value.trim()||null,
    role:el('edgeRole').value||null,requireReason:el('edgeReason').checked}
}
function edgeHint(){
  const e=edgeInput()
  const fixed=e.from==='review'||flowNode(flowDraft,e.from)?.approver
  el('edgeRole').disabled=!!fixed
  if(fixed)el('edgeRole').value=''
  const must=flowReason({...e,requireReason:false},flowDraft)
  if(!must&&el('edgeReason').disabled)el('edgeReason').checked=!!editingEdge?.requireReason
  el('edgeReason').disabled=must
  if(must)el('edgeReason').checked=true
  el('edgeHint').textContent=edgeError(e,editingEdge)||(dgText('必要な権限　')+roleNames[flowRole(edgeInput(),flowDraft)]+(must?dgText(' ／ 理由は必須です。'):''))
}
function editEdge(e){
  editingEdge=e
  for(const [id,value] of [['edgeFrom',e?.from||'open'],['edgeTo',e?.to||'working']]){
    el(id).replaceChildren(...flowDraft.nodes.map(n=>new Option(n.label,n.id)))
    el(id).value=value
  }
  el('edgeLabel').value=e?.label||''
  el('edgeRole').value=e?.role||''
  el('edgeReason').checked=!!e?.requireReason
  el('edgeSave').textContent=e?dgText('遷移を更新'):dgText('遷移を追加')
  el('edgeCancel').hidden=!e
  edgeHint()
  if(e)el('edgeLabel').focus()
  else el('edgeHint').textContent=dgText('遷移元と遷移先を選んでください。既存の矢印は下の一覧から編集できます。')
}
for(const id of ['edgeFrom','edgeTo','edgeRole'])el(id).onchange=edgeHint
el('edgeCancel').onclick=()=>editEdge(null)
el('edgeForm').onsubmit=ev=>{
  ev.preventDefault()
  const e=edgeInput(),error=edgeError(e,editingEdge)
  if(error)return flowStatus(error,true)
  if(editingEdge)Object.assign(editingEdge,e)
  else flowDraft.edges.push(e)
  drawFlow(true)
  flowStatus(dgText('遷移を反映しました。保存前に図を確認してください。'))
}
function toggleEdge(from,to){
  if(from===to)return selectFlowNode(null)
  const edges=flowDraft.edges
  const index=edges.findIndex(e=>e.from===from&&e.to===to)
  if(index<0){
    const error=edgeError({from,to})
    if(error)return flowStatus(error,true)
    edges.push({from,to})
  }else edges.splice(index,1)
  drawFlow(true)
  flowStatus(index<0?dgText('矢印を追加しました。'):dgText('矢印を解除しました。'))
  el('flowGraph').querySelector('[data-id="'+to+'"]').focus()
}
const completionRoutes=flow=>flow.aiCompletion?.routes||[]
const completionEnabled=(flow,from,to)=>completionRoutes(flow).some(r=>r.from===from&&r.to===to)
function completionEdges(flow){
  return flow.edges.filter(e=>e.from!=='review'&&!isEnd(flow,e.from)&&!flowNode(flow,e.from)?.approver&&
    !isEnd(flow,e.to)&&flowRole(e,flow)==='write'&&!e.requireReason)
}
function showCompletionCount(){
  const count=completionRoutes(flowDraft).length
  const target=el('flowCompletionCount')
  target.classList.toggle('active',count>0)
  target.textContent=count?dgText('自動遷移 {n}件').replace('{n}',count):dgText('自動遷移なし')
}
function drawCompletion(){
  const container=el('flowCompletionRoutes')
  container.replaceChildren()
  const edges=completionEdges(flowDraft)
  const routes=completionRoutes(flowDraft)
  const valid=routes.filter(r=>edges.some(e=>e.from===r.from&&e.to===r.to))
  if(routes.length!==valid.length){
    flowDraft.aiCompletion.routes=valid
    el('flowCompletionWarning').hidden=false
  }
  showCompletionCount()
  if(!edges.length)container.append(node('p',dgText('対象の矢印がありません。遷移の追加・編集から通常の矢印を設定してください。')))
  for(const state of flowDraft.nodes){
    const from=state.id
    const choices=edges.filter(e=>e.from===from)
    if(!choices.length)continue
    const row=node('label','')
    const arrow=node('span','→')
    arrow.setAttribute('aria-hidden','true')
    const select=node('select','')
    select.dataset.from=from
    select.setAttribute('aria-label',dgText('自動遷移先')+' · '+dgState(state.label))
    select.setAttribute('aria-describedby','flowCompletionHelp')
    select.add(new Option(dgText('自動遷移しない'),''))
    for(const e of choices)select.add(new Option(dgState(flowNode(flowDraft,e.to).label),e.to))
    select.value=valid.find(r=>r.from===from)?.to||''
    row.classList.toggle('active',!!select.value)
    select.onchange=()=>{
      const next=completionRoutes(flowDraft).filter(r=>r.from!==from)
      if(select.value)next.push({from,to:select.value})
      flowDraft.aiCompletion={revision:flowDraft.aiCompletion?.revision??0,routes:next}
      row.classList.toggle('active',!!select.value)
      showCompletionCount()
      markFlowChanged(true)
      for(const path of el('flowGraph').querySelectorAll('path[data-from]'))
        path.classList.toggle('autoEdge',completionEnabled(flowDraft,path.dataset.from,path.dataset.to))
      for(const badge of el('edgeList').querySelectorAll('.completionBadge'))
        badge.hidden=!completionEnabled(flowDraft,badge.dataset.from,badge.dataset.to)
      flowStatus(dgText('自動遷移を設定しました。図を確認して変更を保存してください。'))
    }
    row.append(node('span',dgState(state.label)),arrow,select)
    container.append(row)
  }
}
function markFlowChanged(contentChanged=flowContentChanged){
  flowContentChanged=contentChanged
  flowChanged=contentChanged||flowDraft.nodes.some((n,index)=>n.id!==flowOrderAtOpen[index])
  const {revision}=flowDraft
  el('flowVersion').textContent=dgText('第')+revision+dgText('版')+(flowChanged?dgText(' ・ 未保存'):'')
  el('saveFlow').disabled=!flowChanged
}
function drawReviewPaths(){
  const enabled=!!flowDraft.reviewStages?.enabled
  el('reviewStages').checked=enabled
  const paths=el('reviewPaths')
  paths.hidden=!enabled
  paths.replaceChildren()
  if(!enabled)return
  const label=id=>dgState(flowNode(flowDraft,id).label)
  for(const [id,name] of Object.entries(reviewStates)){
    const row=node('div')
    row.append(node('strong',label('review')+' → '+dgText(name)+' → '+label('done')),
      node('span',dgText(id==='review-ai'?'全項目合格・完了条件を満たした場合のみPMOが完了':'引受者が確認して完了')))
    paths.append(row)
  }
  paths.append(node('small',dgText('不合格・証拠不足・中断で実装担当に差し戻し')+' → '+label('working')))
}
el('reviewStages').onchange=()=>{
  flowDraft.reviewStages={revision:flowDraft.reviewStages?.revision||0,enabled:el('reviewStages').checked}
  drawReviewPaths()
  markFlowChanged(true)
}
function drawFlow(changed=false){
  markFlowChanged(changed)
  drawReviewPaths()
  drawCompletion()
  editEdge(null)
  renderFlowDiagram(flowDraft,el('flowGraph'),el('edgeList'),flowPeople)
  selectFlowNode(null)
}
function renderFlowDiagram(flow,graph,list,people){
  const {nodes,edges}=flow
  const editable=!!people
  graph.replaceChildren()
  list.replaceChildren()
  const label=id=>dgState(nodes.find(n=>n.id===id).label)
  const pitch=nodes.length>5?140:editable?188:164
  const half=pitch/2-15
  const x=id=>nodes.findIndex(n=>n.id===id)*pitch+pitch/2
  const width=nodes.length*pitch
  graph.style.width=width+'px'
  const svg=(tag,attrs)=>{
    const elem=document.createElementNS('http://www.w3.org/2000/svg',tag)
    for(const [key,v] of Object.entries(attrs))elem.setAttribute(key,v)
    return elem
  }
  const links=edges.map(e=>({...e,original:e,fixed:e.description?['working','review'].includes(e.to):['return','reopen'].includes(flowAction(e,flow)),span:(x(e.to)-x(e.from))/pitch}))
  const extent=side=>Math.max(0,...links.filter(e=>e.span!==1).map(e=>side*e.span))
  const top=Math.max(62,26+extent(1)*17)
  const height=top+92+Math.max(62,26+extent(-1)*17)
  graph.style.height=height+'px'
  const canvas=svg('svg',{width,height,'aria-hidden':true})
  // Farther arcs use the outer ports so nested returns don't share their arrowheads.
  function port(edge,id){
    const adjacent=links.filter(e=>e.span!==1 && Math.sign(e.span)===Math.sign(edge.span) &&
      (e.from===id||e.to===id))
    const other=e=>x(e.from===id?e.to:e.from)
    // Opposite neighbours must stay on their own side, even for a shared return stop.
    const side=e=>Math.sign(other(e)-x(id))
    adjacent.sort((a,b)=>side(a)-side(b)||other(b)-other(a))
    const offset=adjacent.indexOf(edge)-(adjacent.length-1)/2
    return x(id)+offset*Math.min(22,(2*half-24)/Math.max(1,adjacent.length-1))
  }
  function curve(edge){
    const {from,to,span}=edge
    if(span===1)return 'M'+(x(from)+half)+' '+(top+46)+' H'+(x(to)-half-2)
    const a=port(edge,from),b=port(edge,to)
    const sign=Math.sign(span),y=sign===1?top:top+92
    const crest=y-sign*(14+Math.abs(span)*17)
    const bend=(b-a)*.22
    return 'M'+a+' '+y+' C'+a+' '+crest+' '+(a+bend)+' '+crest+' '+(a+b)/2+' '+crest+
      ' C'+(b-bend)+' '+crest+' '+b+' '+crest+' '+b+' '+y
  }
  const marker=svg('marker',{id:graph.id+'Arrow',viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:5,markerHeight:5,orient:'auto'})
  marker.append(svg('path',{d:'M0 0 L10 5 L0 10 Z',fill:'#19695e'}))
  canvas.append(marker)
  graph.append(canvas)
  function arrow(edge){
    const {from,to,fixed}=edge
    const path=svg('path',{d:curve(edge),fill:'none',stroke:fixed?'#658481':'#147566','stroke-width':2,
      'stroke-dasharray':fixed?'6 4':'none','marker-end':'url(#'+marker.id+')','data-from':from,'data-to':to})
    canvas.append(path)
    const line=node('div','','line')
    const description=label(from)+' → '+label(to)
    const summary=edge.description?description+' ／ '+edge.description:[description,edge.label,roleNames[flowRole(edge,flow)],flowReason(edge,flow)?dgText('理由必須'):''].filter(Boolean).join(' ／ ')
    path.append(svg('title',{}))
    path.firstChild.textContent=summary
    const automatic=completionEnabled(flow,from,to)
    path.classList.toggle('autoEdge',automatic)
    const badge=node('span',dgText('AI完了時に自動遷移'),'completionBadge')
    badge.dataset.from=from
    badge.dataset.to=to
    badge.hidden=!automatic
    const caption=node('span',summary+' ')
    caption.append(badge)
    line.append(caption)
    if(editable){
      const modify=button(dgText('編集'),()=>editEdge(edge.original))
      const remove=button(dgText('解除'),()=>toggleEdge(from,to))
      modify.setAttribute('aria-label',description+dgText(' を編集'))
      remove.setAttribute('aria-label',description+dgText(' を解除'))
      line.append(modify,remove)
    }else line.tabIndex=0
    line.onmouseenter=line.onfocusin=()=>path.classList.add('traceEdge')
    line.onmouseleave=line.onfocusout=()=>path.classList.remove('traceEdge')
    list.append(line)
  }
  for(const e of links)arrow(e)
  for(const n of nodes){
    const b=editable?button('',()=>flowSelected?toggleEdge(flowSelected,n.id):selectFlowNode(n.id)):node('div','')
    b.classList.add('flowState')
    b.classList.toggle('endNode',isEnd(flow,n.id))
    b.dataset.id=n.id
    b.style.left=x(n.id)-half+'px'
    b.style.width=2*half+'px'
    b.append(node('small',n.approver?(editable?dgText('承認 ／ ')+(people.find(m=>m.id===n.approver)?.name||dgText('要再設定')):dgText('承認')):
      n.stage?dgText('確認'):n.terminal?dgText('終了'):baseLabels[n.id]?({open:dgText('開始'),working:dgText('作業'),review:dgText('確認'),done:dgText('終了')})[n.id]:dgText('追加状態')),node('strong',dgState(n.label)))
    graph.append(b)
    b.style.top=top+'px'
    const highlight=active=>{
      for(const path of canvas.querySelectorAll('path[data-from]'))
        path.classList.toggle('traceEdge',active&&path.dataset.from===n.id)
    }
    b.onmouseenter=b.onfocus=()=>highlight(true)
    b.onmouseleave=b.onblur=()=>highlight(false)
  }
}
async function openFlow(){
  const [data,p]=await Promise.all([api('/'+selected+'/issue-flow'),api('/'+selected+'/members')])
  flowPeople=Object.entries(p.members).filter(([,g])=>g.current&&!g.pending&&g.roles.includes('approve')).map(([id,g])=>({id,name:g.name}))
  el('flowApprover').replaceChildren(new Option(dgText('なし（通常状態）'),''),
    ...flowPeople.map(m=>new Option(m.name,m.id)))
  flowDraft=data
  flowOrderAtOpen=data.nodes.map(n=>n.id)
  el('flowCompletionWarning').hidden=true
  el('flowCompletion').open=false
  drawFlow()
  flowDialog.showModal()
  el('flowViewport').scrollLeft=0
}
el('configureFlow').onclick=()=>run(openFlow)
function discardFlow(){return !flowChanged||confirm(dgText('保存していない状態遷移図の変更を破棄しますか？'))}
el('closeFlow').onclick=()=>{if(discardFlow())flowDialog.close()}
flowDialog.oncancel=e=>{if(flowDialog.inert||!discardFlow())e.preventDefault()}
el('reloadFlow').onclick=()=>{if(discardFlow()){flowDialog.close();run(openFlow)}}
el('clearNode').onclick=()=>selectFlowNode(null)
const newStep=()=>'s'+crypto.randomUUID().replaceAll('-','').slice(0,12)
el('flowType').onchange=()=>{
  el('flowApprover').disabled=el('flowType').value==='end'
  if(el('flowApprover').disabled)el('flowApprover').value=''
  el('flowApprover').onchange()
}
el('flowApprover').onchange=()=>{
  if(!flowSelected)el('applyNode').textContent=el('flowApprover').value?dgText('承認段階を追加'):dgText('状態を追加')
}
el('flowNodeForm').onsubmit=e=>{
  e.preventDefault()
  const label=el('flowLabel').value.trim(),approver=el('flowApprover').value||null
  const {nodes,edges}=flowDraft
  if(!label||label==='すべて'||nodes.some(n=>n.id!==flowSelected&&n.label.toLowerCase()===label.toLowerCase()))
    return flowStatus(dgText('空欄や重複を避けて状態名を入力してください。'),true)
  if(approver&&nodes.some(n=>n.id!==flowSelected&&n.approver===approver))
    return flowStatus(dgText('承認段階ごとに別の承認者を選んでください。'),true)
  const terminal=el('flowType').value==='end'&&flowSelected!=='done'
  const inserting=!flowSelected&&!!approver
  if(flowSelected)Object.assign(nodes.find(n=>n.id===flowSelected),{label,approver,terminal})
  else{
    if(nodes.length>=12)return flowStatus(dgText('状態は12件までです。'),true)
    const id=newStep()
    if(inserting){
      const incoming=edges.filter(edge=>edge.to==='review')
      if(!incoming.length)return flowStatus(dgText('最終確認への矢印をつないでから承認段階を追加してください。'),true)
      if(edges.length+2>32)return flowStatus(dgText('矢印は32本までです。'),true)
      for(const edge of incoming)edge.to=id
      edges.push({from:id,to:'review'},{from:id,to:'working'})
    }
    nodes.splice(terminal?nodes.length:nodes.findIndex(n=>n.id==='review'),0,{id,label,approver,terminal})
  }
  drawFlow(true)
  flowStatus(inserting?'「'+label+dgText('」を最終確認の直前につなぎました。'):'「'+label+dgText('」を反映しました。必要な矢印をつないで保存してください。'))
}
el('removeNode').onclick=()=>{
  if(!flowSelected||baseLabels[flowSelected])return
  flowDraft.nodes=flowDraft.nodes.filter(n=>n.id!==flowSelected)
  flowDraft.edges=flowDraft.edges.filter(e=>e.from!==flowSelected&&e.to!==flowSelected)
  drawFlow(true)
}
el('saveFlow').onclick=async()=>{
  el('saveFlow').disabled=true
  flowDialog.inert=true
  try{
    const saved=await api('/'+selected+'/issue-flow','PUT',flowDraft)
    const orderChanged=saved.orderRevision!==flowDraft.orderRevision
    const rulesChanged=saved.revision!==flowDraft.revision
    const reviewChanged=saved.reviewStages?.revision!==flowDraft.reviewStages?.revision
    flowChanged=false
    flowDialog.close()
    await run(async()=>{
      if(page==='charter'){
        if(orderChanged||rulesChanged)await loadCharterPage()
        else showCharterFlow(saved)
      }
      if((rulesChanged||reviewChanged)&&boardRoles.some(r=>['read','write','run','approve'].includes(r)))await loadRefs()
      if(rulesChanged)return dgText('状態遷移図の第')+saved.revision+dgText('版を保存しました。')
      if(orderChanged)return dgText('状態遷移図の変更を保存しました。')
      if(reviewChanged)return dgText('レビューの設定を保存しました。')
      return dgText('自動遷移の設定を保存しました。')
    })
  }catch(error){
    el('saveFlow').disabled=false
    flowStatus(error.message+(flowDraft.reviewStages?' '+dgText('進行中のレビューがなく、レビュー待ちから対応中へ差し戻せることを確認してください。'):''),true)
  }finally{flowDialog.inert=false}
}
