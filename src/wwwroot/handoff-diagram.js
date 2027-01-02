'use strict'
function showCharterRoutes(host,data,flow){
  const select=node('select'),view=node('div')
  const label=node('label',dgText('経路を表示する種別'),'handoffPicker')
  for(const type of new Set([...data.current.edges,...(data.current.moves||[])].map(e=>e.type)))select.add(new Option(issueTypes[type],type))
  label.append(select)
  host.append(label,view)
  select.onchange=()=>renderHandoffMap(view,data,flow,select.value)
  select.onchange()
}

function showIssueRoutes(){
  const data=assignmentGuide,view=el('issueRoutes')
  const type=fields.namedItem('type').value
  view.replaceChildren()
  const panel=el('issueHandoff')
  // A disabled issue form would also block keyboard navigation between read-only stages.
  if(el('fields').disabled)el('fields').before(panel)
  else el('assigneeHint').after(panel)
  panel.hidden=!data.current.edges.length&&!data.current.moves?.length&&!current?.reviewTransfer
  if(panel.hidden)return
  if(current?.reviewTransfer){
    view.append(reviewTransferRoles(current.reviewTransfer,{...current.fields,assigneeName:persistedAssignee}))
    view.append(node('p',dgText('レビュー移管中は担当と種別を変更できません。差し戻し・再開時は実装責任者に担当が戻ります。')))
  }
  if(current&&current.fields.type!==type&&current.fields.assignee){
    view.append(node('p',dgText('種別を変更中です。元の種別に戻すと保存済みの担当経路を確認できます。')))
    return
  }
  if(!data.current.edges.some(e=>e.type===type)&&!data.current.moves?.some(e=>e.type===type)){
    if(!current?.reviewTransfer)view.append(node('p',issueTypes[type]+dgText('の担当ルールは未設定です。通常の候補から選べます。')))
    return
  }
  const position={state:current?.state||'open',key:current?ownerValue(current.fields.assignee,current.fields.agentName):''}
  const name=current?assignmentLabel({...current.fields,assigneeName:persistedAssignee}):dgText('未割り当て')
  const here=current?.reviewTransfer?'':current?dgText('保存済みの担当　')+name:dgText('起票時　未割り当て')
  view.append(node('p',issueTypes[type]+dgText(' ／ 第')+data.current.revision+dgText('版　')+here,'handoffContext'))
  if(current&&data.members.find(m=>m.key===position.key)?.canPass){
    view.append(node('small',dgText('担当AIの引き継ぎには、この課題専用のキーが必要です。課題ID　')+current.id))
  }
  const map=node('div')
  view.append(map)
  renderHandoffMap(map,data,issueFlow,type,position,current?.reviewTransfer)
}

function renderHandoffMap(host,data,flow,type,position,transfer){
  const edges=data.current.edges.filter(e=>e.type===type)
  const graph=node('div','','handoffMap'),list=node('details','','handoffList')
  const caption=node('p',data.stale?dgText('構成の変更により経路は保留中です。管理者の再確認が必要です。'):
    data.current.reviewHandoff||transfer||data.current.moves?.some(e=>e.type===type)?dgText('矢印の先の状態を選ぶと、移動先の条件と担当の変更を確認できます。'):
    dgText('担当の交代と状態の変更は別の操作です。矢印の先の状態を選ぶと、移動先の条件を確認できます。'),'handoffCaption')
  const routes=node('ul')
  list.append(node('summary',dgText('経路と条件を一覧で読む')),routes)
  host.replaceChildren(caption,graph,list)
  const statesById=new Map()
  const member=key=>data.members.find(m=>m.key===key)
  const badge=key=>{
    const element=node('span',handoffName(data,key),'handoffPerson')
    if(member(key)?.agent)element.classList.add('isAgent')
    if(!key)element.classList.add('isEmpty')
    return element
  }
  for(const stage of flow.nodes){
    const now=stage.id===position?.state
    const section=node('div','','handoffStage')
    section.tabIndex=-1
    section.setAttribute('role','group')
    section.setAttribute('aria-label',dgState(stage.label))
    statesById.set(stage.id,section)
    const heading=node('div','','handoffStageName')
    heading.append(node('strong',dgState(stage.label)))
    if(now){
      section.setAttribute('aria-current','step')
      heading.append(node('span',dgText('現在地')))
    }
    const paths=node('div','','handoffPaths')
    section.append(heading,paths)
    graph.append(section)
    function note(text){
      paths.append(node('p',text))
      routes.append(node('li',dgState(stage.label)+' ／ '+text))
    }
    const at=edges.filter(e=>e.state===stage.id)
    if(now)at.sort((a,b)=>Number(b.from===position.key)-Number(a.from===position.key))
    if(stage.approver)note(dgText('指名承認　')+(data.approvers[stage.id]||dgText('承認者を再設定してください')))
    else if(isEnd(flow,stage.id))note(dgText('終了後は担当を変更できません。'))
    else if(!at.length)note(dgText('この状態での担当変更はありません。'))
    else if(now&&!transfer&&!at.some(e=>e.from===position.key&&activeHandoff(data,e)))note(dgText('現在の担当から渡せる相手はいません。'))
    for(const edge of at){
      const active=activeHandoff(data,edge)
      const next=now&&!transfer&&edge.from===position.key&&active
      const row=node('div','','handoffPair')
      const arrow=node('span','→','handoffArrow')
      arrow.setAttribute('aria-hidden','true')
      row.append(badge(edge.from),arrow,badge(edge.to))
      const mode=active?handoffMode(data,type,stage.id,edge.to):''
      const pass=active&&!(now&&transfer)&&member(edge.from)?.canPass&&edge.to?dgText('担当AIも変更可'):''
      const status=!active?dgText('保留・設定を確認'):next?dgText('変更先の候補'):''
      const automatic=reviewHandoffTarget(data,type,edge.from)===edge.to&&stage.id==='working'&&
        flow.edges.some(e=>e.from===stage.id&&flowAction(e,flow)==='review')
      const info=[status,mode,pass,automatic?dgText('レビュー依頼時に自動移管'):''].filter(Boolean).join(' ／ ')
      if(next)row.classList.add('isNext')
      if(info)row.append(node('small',info))
      routes.append(node('li',[dgState(stage.label),handoffName(data,edge.from)+' → '+handoffName(data,edge.to),info].filter(Boolean).join(' ／ ')))
      paths.append(row)
    }
    const changes=node('div','','handoffChanges')
    for(const route of data.current.moves||[]){
      if(route.type!==type||route.state!==stage.id||now&&(transfer||route.from!==position.key))continue
      const text=handoffName(data,route.from)+' → '+handoffName(data,route.to)
      note(dgText('状態変更時の担当　')+(dgState(flowNode(flow,route.nextState)?.label)||dgText('状態を再設定'))+' ／ '+text)
    }
    for(const edge of flow.edges.filter(e=>e.from===stage.id)){
      const action=flowAction(edge,flow)
      const back=action==='return'||action==='reopen'
      const label=dgState(flowNode(flow,edge.to).label)
      const verb=actions[action]||dgText('状態変更')
      const title=[edge.label||verb,edge.label&&back&&verb].filter(Boolean).join('・')
      const rule=[roleNames[flowRole(edge,flow)]+dgText('権限'),flowReason(edge,flow)?dgText('理由必須'):'',
        back&&now&&transfer?dgText('担当は次の実装責任者に戻ります。')+' '+implementerLabel(transfer):''].filter(Boolean).join(' ／ ')
      const go=node('button','','handoffJump'+(back?' isBack':''))
      go.type='button'
      go.append(node('strong',title+(back?' ↩ ':' → ')+label),node('small',rule))
      go.setAttribute('aria-label',dgState(stage.label)+dgText('から')+label+dgText('の条件を表示　')+title+' ／ '+rule)
      go.onclick=()=>statesById.get(edge.to).focus()
      changes.append(go)
      routes.append(node('li',dgState(stage.label)+' → '+label+' ／ '+title+' ／ '+rule))
    }
    if(changes.childElementCount)paths.append(changes)
  }
}
