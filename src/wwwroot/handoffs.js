'use strict'
let persistedAssignee
const handoffName=(data,key)=>{
  if(!key)return dgText('未割り当て')
  const m=data.members.find(m=>m.key===key)
  return m?(m.agent?'AI　':dgText('人間　'))+m.name:dgText('所属・権限を確認')
}
function handoffMode(data,type,state,key){
  if(!key||!data.members.find(m=>m.key===key)?.agent)return ''
  if(!data.stale&&state==='open'&&data.dispatch[type]===key)return dgText('自動着手の対象（保存後に実行条件を確認）')
  if(!data.stale&&state==='open'&&data.coordinator===key&&data.current.edges.some(e=>
    e.type===type&&e.state===state&&e.from===key&&e.to===data.dispatch[type]))return dgText('PMOからの引き継ぎ対象（条件付き）')
  return dgText('担当の指定のみ')
}
function activeHandoff(data,e){
  return !data.stale&&(!e.to||data.members.some(m=>m.key===e.to&&m.states.includes(e.state)))
}
const isPmoAssignee=key=>key.startsWith('ai:')&&key.endsWith(':demiglace-pmo')
function reviewHandoffTarget(data,type,from){
  if(!data?.current.reviewHandoff||!from||isPmoAssignee(from)||!data.members.some(m=>m.key===from))return null
  const routes=data.current.edges.filter(e=>e.type===type&&e.state==='working'&&e.from===from)
  return routes.length===1&&isPmoAssignee(routes[0].to)&&activeHandoff(data,routes[0])?routes[0].to:null
}
function showReviewHandoff(box,issue,data){
  if(!data?.manage||!writable||issue.state!=='review'||issue.resolution||issue.reviewTransfer||approvalLocked(issue.state))return
  const {type,assignee,agentName}=issue.fields
  const target=reviewHandoffTarget(data,type,ownerValue(assignee,agentName))
  if(!target)return
  const project=selected,workflowRevision=data.current.revision
  const panel=node('div','','reviewHandoffAction')
  const description=node('p',dgText('現在の担当をPMOに変更し、これまでの担当を実装責任者として記録します。差し戻し・再開時は実装責任者に担当が戻ります。'))
  description.id='reviewHandoffHint'
  const handoff=button(dgText('PMOへレビューを移管'),()=>{
    if(selected!==project||current!==issue)return
    if(!discardDraft()||!confirm(dgText('この課題の現在の担当をPMOに変更しますか？')))return
    run(async()=>{
      const saved=await api(issueRoot()+'/'+issue.id+'/review-handoff','POST',{revision:issue.revision,workflowRevision})
      await loadRefs()
      await openReport(saved.id,false,false)
      moveFocus(el('issueHeading'))
      await loadInbox()
      return dgText('PMOへレビューを移管しました。')
    })
  })
  handoff.type='button'
  handoff.id='reviewHandoff'
  handoff.setAttribute('aria-describedby',description.id)
  panel.append(description,handoff)
  box.append(panel)
}
function assigneeChoices(value){
  const type=fields.namedItem('type').value,state=current?.state||'open'
  const original=current?ownerValue(current.fields.assignee,current.fields.agentName):''
  const data=assignmentGuide,tip=el('assigneeHint')
  if(current?.reviewTransfer){
    tip.hidden=false
    tip.textContent=dgText('レビュー移管中は担当と種別を変更できません。差し戻し・再開時は実装責任者に担当が戻ります。')
    el('issueAgents').hidden=true
    return new Set([original])
  }
  const edges=data?.current.edges.filter(e=>e.type===type)||[]
  const changing=original&&current.fields.type!==type&&
    (edges.length||data?.current.edges.some(e=>e.type===current.fields.type))
  tip.hidden=!writable||(!edges.length&&!changing)
  el('issueAgents').hidden=!writable||approvalLocked(state)||!tip.hidden
  if(tip.hidden){tip.textContent='';return}
  const options=new Set([original])
  const stage=states[state]
  if(!changing)for(const e of edges)if(e.state===state&&e.from===original&&activeHandoff(data,e))options.add(e.to)
  if(state!=='open'&&data.requirement?.enabled)options.delete('')
  const count=options.size-(options.has(original)?1:0)
  const reason=changing?dgText('担当中の課題は種別を変更できません。元の種別に戻してください。'):
    data.stale?dgText('構成が変わりました。管理者が憲章の設定を確認するまで担当変更は保留です。'):
    !options.has(value)?dgText('選択中の担当は候補外です。選び直してください。'):
    !count?dgText('この状態から渡せる相手はいません。'):count+dgText('件の変更先があります。保存時に担当が確定します。')
  const mode=options.has(value)&&value!==original?handoffMode(data,type,state,value):''
  tip.textContent=dgText('憲章の担当ルール 第')+data.current.revision+dgText('版 ／ ')+issueTypes[type]+'・'+stage+'　'+reason+(mode?' '+mode:'')
  return changing?new Set():options
}
fields.namedItem('type').addEventListener('change',()=>{
  populateAssignees(fields.namedItem('assignee').value)
  showIssueRoutes()
})
fields.namedItem('assignee').addEventListener('change',event=>{
  const value=event.target.value,choices=assigneeChoices(value)
  event.target.setCustomValidity(choices&&!choices.has(value)?dgText('担当を選び直してください。'):'')
})
function showHandoffs(data,flow){
  const host=el('handoffCharter'),project=selected
  const {current,manage,stale}=data
  const draft=current.edges.slice(),moves=(current.moves||[]).slice()
  const header=node('div','','line')
  header.append(node('h3',dgText('担当者ワークフロー')),node('span',current.revision?dgText('第')+current.revision+dgText('版'):dgText('未設定'),'charterVersion'))
  const message=node('p',stale?dgText('構成の変更により経路は保留中です。管理者の再確認が必要です。'):
    dgText('同じ状態の行は手動の担当変更です。状態をまたぐ行は、状態を変えるときの引き継ぎを示します。'))
  message.setAttribute('role','status')
  const overview=node('div'),editor=node('div','','handoffEditor'),matrix=node('div','','assignmentMatrix')
  const diagram=node('details','','assignmentDiagram')
  diagram.append(node('summary',dgText('種別ごとの経路図と条件')))
  if(current.edges.length||moves.length)showCharterRoutes(diagram,data,flow)
  diagram.hidden=!current.edges.length&&!moves.length
  editor.hidden=true
  host.replaceChildren(header,message,overview,editor,matrix,diagram)
  host.hidden=false
  const condensed=[
    ...(data.requirement?.enabled?[dgText('未割り当てを許可するのは初期状態だけです。')]:[]),
    current.reviewHandoff?dgText('PMOへの自動移管は有効です。'):dgText('PMOへの自動移管は無効です。'),
    current.reviewHandoff&&current.startReview?dgText('事前登録済みのPMO審査を自動開始します。'):dgText('PMO審査の自動開始は無効です。')
  ]
  overview.append(node('p',condensed.join(' '),'handoffContext'))
  const shown=reviewDiagram(flow)
  const stateName=id=>dgState(flowNode(shown,id)?.label)||dgText('状態を再設定')
  const columns=['対象の種別','遷移元状態','遷移元担当','遷移先状態','遷移先担当'].map(dgText)
  const filters=node('div','','matrixFilters')
  const choice=(parent,title,values,id)=>{
    const label=node('label',title),select=node('select')
    select.id=id
    for(const [value,name] of values)select.add(new Option(name,value))
    label.append(select)
    parent.append(label)
    return select
  }
  const kind=choice(filters,dgText('種別で絞り込み'),[['',dgText('すべて')],...Object.entries(issueTypes)],'matrixKind')
  const stage=choice(filters,dgText('状態で絞り込み'),[['',dgText('すべて')],...shown.nodes.map(n=>[n.id,stateName(n.id)])],'matrixStage')
  const configured=node('input'),only=node('label','','matrixOnly'),count=node('span','','matrixCount')
  configured.type='checkbox'
  only.append(configured,dgText('設定した経路のみ'))
  count.setAttribute('role','status')
  filters.append(only,count)
  const table=node('table','','matrixTable'),body=table.createTBody()
  table.setAttribute('aria-label',dgText('担当者ワークフロー'))
  const heading=table.createTHead().insertRow()
  for(const title of columns){
    const th=node('th',title)
    th.scope='col'
    heading.append(th)
  }
  const viewport=node('div','','matrixViewport')
  viewport.tabIndex=0
  viewport.setAttribute('role','region')
  viewport.setAttribute('aria-label',dgText('担当者ワークフロー'))
  viewport.append(table)
  const empty=node('p',dgText('該当する経路がありません。'))
  matrix.append(filters,viewport,empty)
  let editing=null
  function draw(){
    body.replaceChildren()
    const automatic=editor.hidden?current.reviewHandoff:reviewHandoff.checked
    const addRow=(k,src,who,dest,target,mode,rule=null,extra='')=>{
      if(kind.value&&k!==kind.value||stage.value&&src!==stage.value&&dest!==stage.value||configured.checked&&!rule)return
      const row=body.insertRow()
      row.dataset.source=src
      row.dataset.target=dest
      row.dataset.type=k
      if(rule)row.className='handoffRow'
      if(rule===editing&&rule)row.classList.add('matrixEditing')
      const values=[issueTypes[k],stateName(src),who,stateName(dest),target]
      for(const [index,value] of values.entries()){
        const cell=row.insertCell()
        cell.dataset.label=columns[index]
        cell.append(node('span',value))
      }
      const result=row.cells[4]
      if(mode)result.append(node('small',mode,rule?'matrixRule':'matrixMode'))
      if(extra)result.append(node('small',extra,'matrixMode'))
      if(!editor.hidden&&rule){
        const controls=node('div','','matrixActions')
        const change=button(dgText('編集'),()=>choose(rule))
        const remove=button(dgText('削除'),()=>{
          const list=rule.nextState?moves:draft
          list.splice(list.indexOf(rule),1)
          if(editing===rule)reset()
          draw()
          targets()
          add.focus()
        })
        for(const b of [change,remove])b.setAttribute('aria-label',b.textContent+' '+values.join(' / '))
        controls.append(change,remove)
        result.append(controls)
      }
    }
    const explicit=(rule)=>{
      const valid=activeHandoff(data,{...rule,state:rule.nextState||rule.state})&&
        (!rule.from||data.members.some(m=>m.key===rule.from))&&flowNode(flow,rule.state)
      addRow(rule.type,rule.state,handoffName(data,rule.from),rule.nextState||rule.state,handoffName(data,rule.to),
        !valid?dgText('保留・設定を確認'):rule.nextState?dgText('状態変更時に自動'):dgText('手動で変更'),rule)
    }
    for(const k of Object.keys(issueTypes)){
      const rules=[...draft,...moves].filter(e=>e.type===k)
      for(const n of shown.nodes){
        const own=rules.filter(e=>e.state===n.id)
        for(const rule of own)explicit(rule)
        const links=shown.edges.filter(e=>e.from===n.id)
        if(!links.length&&!own.length)addRow(k,n.id,dgText('現在の担当'),'—',dgText('変更なし'),dgText('遷移先なし'))
        for(const edge of links){
          const back=['return','reopen'].includes(flowAction(edge,shown))
          const pmo=automatic&&n.id==='working'&&edge.to==='review'?
            own.filter(e=>!e.nextState&&isPmoAssignee(e.to)):[]
          for(const e of pmo)addRow(k,n.id,handoffName(data,e.from),edge.to,handoffName(data,e.to),
            stale?dgText('保留・設定を確認'):dgText('PMOへ自動移管'))
          const other=own.some(e=>e.nextState===edge.to)||pmo.length
          const automaticTarget=data.requirement?.enabled&&!n.stage&&!n.approver&&
            !isEnd(shown,edge.to)&&n.id!=='review'&&(edge.to==='working'||n.id==='open')
          const transfer=back||n.stage&&edge.to==='working'
          const target=transfer?dgText('移管時は実装責任者に戻す'):automaticTarget?dgText('担当必須ルールに従う'):dgText('担当を維持')
          const mode=edge.description||edge.label||(n.approver?dgText('指名承認　')+(data.approvers[n.id]||dgText('要再設定')):
            isEnd(shown,edge.to)?dgText('終了'):dgText('既定'))
          addRow(k,n.id,other?dgText('上記以外の担当'):dgText('現在の担当'),edge.to,target,mode,null,
            !edge.description&&flowReason(edge,shown)?dgText('理由必須'):'')
        }
      }
      for(const rule of rules)if(!flowNode(shown,rule.state))explicit(rule)
    }
    empty.hidden=!!body.rows.length
    viewport.hidden=!body.rows.length
    count.textContent=body.rows.length+dgText('件')
  }
  kind.onchange=stage.onchange=configured.onchange=draw
  if(!manage){draw();return}
  const edit=button(dgText('担当ルールを編集'),()=>{
    overview.hidden=diagram.hidden=edit.hidden=true
    editor.hidden=false
    draw()
    type.focus()
  })
  header.append(edit)
  const row=node('div','','matrixInputs')
  editor.append(row)
  const type=choice(row,columns[0],Object.entries(issueTypes),'matrixType')
  const state=choice(row,columns[1],flow.nodes.filter(n=>data.stages.includes(n.id)).map(n=>[n.id,stateName(n.id)]),'matrixSource')
  const from=choice(row,columns[2],[['',dgText('未割り当て')],...data.members.map(m=>[m.key,handoffName(data,m.key)])],'matrixFrom')
  const dest=choice(row,columns[3],[],'matrixDest')
  const to=choice(row,columns[4],[],'matrixTo')
  const settings=node('fieldset','','reviewHandoffSettings')
  settings.append(node('legend',dgText('レビュー時のPMO連携')))
  const toggle=(id,title,description,checked)=>{
    const input=node('input'),label=node('label'),help=node('small',description)
    input.type='checkbox'
    input.id=id
    input.checked=!!checked
    help.id=id+'Hint'
    input.setAttribute('aria-describedby',help.id)
    label.append(input,node('span',title))
    settings.append(label,help)
    return input
  }
  const reviewHandoff=toggle('reviewHandoffEnabled',dgText('レビュー依頼時にPMOへ自動移管'),
    dgText('「対応中」の経路で現在の担当から demiglace-pmo への引き継ぎ先が一意に決まる課題が対象です。差し戻し・再開時は実装責任者に担当が戻ります。'),current.reviewHandoff)
  const startReview=toggle('startReviewEnabled',dgText('事前登録済みのPMO審査を自動開始'),
    dgText('自動移管が有効な場合に選べます。審査が事前登録されていない課題も、担当はPMOへ移管します。'),current.startReview)
  reviewHandoff.onchange=()=>{
    startReview.disabled=!reviewHandoff.checked
    if(startReview.disabled)startReview.checked=false
  }
  reviewHandoff.onchange()
  editor.append(settings)
  const tools=node('div','','line')
  const add=button(dgText('経路を追加'),()=>{
    const moving=dest.value!==state.value
    const rule={type:type.value,state:state.value,from:from.value,to:to.value}
    if(moving)rule.nextState=dest.value
    const list=moving?moves:draft
    if(list.some(e=>e!==editing&&e.type===rule.type&&e.state===rule.state&&e.from===rule.from&&
        (moving?e.nextState===rule.nextState:e.to===rule.to))){
      message.textContent=dgText('この経路は追加済みです。')
      return
    }
    if(editing){
      const previous=editing.nextState?moves:draft
      previous.splice(previous.indexOf(editing),1)
    }
    list.push(rule)
    if(kind.value)kind.value=rule.type
    if(stage.value&&stage.value!==rule.nextState)stage.value=rule.state
    reset()
    draw()
    message.textContent=dgText('経路を反映しました。担当ルールを保存すると有効になります。')
  })
  const cancelEdit=button(dgText('編集を取り消す'),()=>{reset();draw();type.focus()})
  const tip=node('small')
  cancelEdit.hidden=true
  function targets(){
    const moving=dest.value!==state.value
    const candidates=moving?data.moveTargets?.[dest.value]||[]:data.members.filter(m=>m.states.includes(state.value)).map(m=>m.key)
    const pmo=moving&&state.value==='working'&&dest.value==='review'&&reviewHandoff.checked&&
      draft.some(e=>e.type===type.value&&e.state==='working'&&e.from===from.value&&isPmoAssignee(e.to))
    const selected=to.value,keep=to.selectedIndex>=0
    to.replaceChildren()
    if(!pmo)for(const key of candidates)if(key!==from.value)to.add(new Option(handoffName(data,key),key))
    if(!moving&&from.value)to.add(new Option(dgText('未割り当て'),''))
    if(keep&&[...to.options].some(o=>o.value===selected))to.value=selected
    const full=(moving?moves:draft).length>=128&&(!editing||moving!==!!editing.nextState)
    add.disabled=full||!to.options.length||!state.value||!dest.value||from.selectedIndex<0
    tip.textContent=dgText(full?'経路はそれぞれ128件までです。':pmo?'この経路はPMOへの自動移管で設定します。':
      !to.options.length?'この状態から渡せる相手はいません。':moving?'状態を変更すると、指定した担当へ自動で引き継ぎます。':
      '同じ状態のまま、手動で渡せる相手を指定します。')
  }
  function destinations(){
    dest.replaceChildren()
    if(state.value){
      dest.add(new Option(stateName(state.value)+dgText('（同じ状態）'),state.value))
      for(const e of flow.edges)if(e.from===state.value&&e.from!=='review'&&data.moveTargets?.[e.to])
        dest.add(new Option(stateName(e.to),e.to))
    }
    targets()
  }
  function reset(){
    editing=null
    add.textContent=dgText('経路を追加')
    cancelEdit.hidden=true
    save.disabled=false
    targets()
  }
  function choose(rule){
    editing=rule
    type.value=rule.type
    state.value=rule.state
    from.value=rule.from
    destinations()
    dest.value=rule.nextState||rule.state
    targets()
    if([...to.options].some(o=>o.value===rule.to))to.value=rule.to
    else{to.selectedIndex=-1;add.disabled=true}
    add.textContent=dgText('変更を反映')
    cancelEdit.hidden=false
    save.disabled=true
    draw()
    type.focus()
  }
  state.onchange=destinations
  type.onchange=from.onchange=dest.onchange=targets
  to.onchange=targets
  reviewHandoff.addEventListener('change',()=>{targets();draw()})
  destinations()
  tools.append(add,cancelEdit,tip)
  editor.insertBefore(tools,settings)
  const actions=node('div','','line')
  const save=button(dgText('担当ルールを保存'),()=>run(async()=>{
    if(!editor.isConnected||selected!==project||page!=='charter')return
    if(reviewHandoff.checked){
      const routes=draft.filter(e=>e.state==='working'&&isPmoAssignee(e.to))
      if(moves.some(m=>m.state==='working'&&m.nextState==='review'&&routes.some(e=>e.type===m.type&&e.from===m.from)))
        throw new Error(dgText('この経路はPMOへの自動移管で設定します。'))
      if(!routes.length||routes.some(e=>!e.from||isPmoAssignee(e.from)||
        draft.filter(x=>x.type===e.type&&x.state===e.state&&x.from===e.from).length!==1)){
        throw new Error(dgText('自動移管を有効にするには、「対応中」で各担当から demiglace-pmo だけに渡す経路を設定してください。'))
      }
    }
    if(current.edges.some(e=>!draft.some(x=>x.type===e.type))&&
      !confirm(dgText('最後の経路を削除した種別は、全候補から選べるようになります。保存しますか？')))return
    const result=await api('/'+project+'/assignee-flow','PUT',{
      revision:current.revision,flowRevision:flow.revision,directory:data.directory,edges:draft,moves,
      reviewHandoff:reviewHandoff.checked,startReview:startReview.checked})
    if(selected===project&&editor.isConnected&&page==='charter')showHandoffs(result,flow)
    return dgText('担当者ワークフローを保存しました。')
  }),'primary')
  actions.append(save,button(dgText('キャンセル'),()=>showHandoffs(data,flow)))
  editor.append(actions,node('small',dgText('起票時の経路は「')+stateName('open')+dgText('」「未割り当て」で追加します。AIが渡すには担当変更専用キーが必要です。')))
  draw()
}
