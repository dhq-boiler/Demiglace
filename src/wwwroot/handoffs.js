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
  const header=node('div','','line')
  header.append(node('h3',dgText('担当者ワークフロー')),node('span',current.edges.length?dgText('第')+current.revision+dgText('版'):dgText('未設定'),'charterVersion'))
  const message=node('p',stale?dgText('状態またはAIの構成が変わりました。設定を見直して保存してください。'):
    dgText('設定した種別では、現在の状態と担当に合う相手だけを選べます。未設定の種別は従来どおりです。'))
  message.setAttribute('role','status')
  const view=node('div','','handoffRows')
  view.hidden=true
  const overview=node('div')
  host.replaceChildren(header,message,overview,view)
  const settingsSummary=node('p',[
    ...(data.requirement?.enabled?[dgText('未割り当てを許可するのは初期状態だけです。')]:[]),
    current.reviewHandoff?dgText('PMOへの自動移管は有効です。'):dgText('PMOへの自動移管は無効です。'),
    current.reviewHandoff&&current.startReview?dgText('事前登録済みのPMO審査を自動開始します。'):dgText('PMO審査の自動開始は無効です。')
  ].join(' '),'handoffContext')
  overview.append(settingsSummary)
  if(current.edges.length)showCharterRoutes(overview,data,flow)
  host.hidden=false
  const stateName=id=>dgState(flowNode(flow,id)?.label)||dgText('状態を再設定')
  const draft=current.edges.slice()
  function draw(){
    view.replaceChildren()
    for(const [i,e] of draft.entries()){
      const row=node('div','','handoffRow')
      row.append(node('strong',issueTypes[e.type]+' ／ '+stateName(e.state)),
        node('span',handoffName(data,e.from)+' → '+handoffName(data,e.to)))
      const remove=button(dgText('削除'),()=>{draft.splice(i,1);draw();targets();add.focus()})
      remove.setAttribute('aria-label',stateName(e.state)+dgText('の経路')+(i+1)+dgText('を削除'))
      row.append(remove)
      view.append(row)
    }
  }
  if(!manage)return
  const edit=button(dgText('担当ルールを編集'),()=>{
    overview.hidden=true
    view.hidden=false
    edit.hidden=true
    editor.hidden=false
    draw()
    type.focus()
  })
  header.append(edit)
  const editor=node('div','','handoffEditor')
  editor.hidden=true
  host.append(editor)
  const field=(name,items)=>{
    const label=node('label',name)
    const select=node('select','')
    label.append(select)
    editor.append(label)
    for(const [key,text] of items)select.add(new Option(text,key))
    return select
  }
  const type=field(dgText('対象の種別'),Object.entries(issueTypes))
  const state=field(dgText('引き継ぐ時の状態'),data.stages.map(id=>[id,stateName(id)]))
  const from=field(dgText('現在の担当'),[['',dgText('未割り当て')],...data.members.map(m=>[m.key,handoffName(data,m.key)])])
  const to=field(dgText('変更先'),[])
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
  const actions=node('div','','line')
  const add=button(dgText('経路を追加'),()=>{
    const edge={type:type.value,state:state.value,from:from.value,to:to.value}
    if(draft.some(e=>Object.keys(edge).every(k=>edge[k]===e[k]))){
      message.textContent=dgText('この経路は追加済みです。')
      return
    }
    draft.push(edge)
    draw()
    message.textContent=dgText('経路を追加しました。担当ルールを保存すると有効になります。')
    targets()
  })
  const targets=()=>{
    to.replaceChildren()
    for(const m of data.members)if(m.states.includes(state.value)&&m.key!==from.value)to.add(new Option(handoffName(data,m.key),m.key))
    if(from.value)to.add(new Option(dgText('未割り当て'),''))
    add.disabled=!to.options.length||draft.length>=128
  }
  state.onchange=from.onchange=targets
  targets()
  const save=button(dgText('担当ルールを保存'),()=>run(async()=>{
    if(!editor.isConnected||selected!==project||page!=='charter')return
    if(reviewHandoff.checked){
      const routes=draft.filter(e=>e.state==='working'&&isPmoAssignee(e.to))
      if(!routes.length||routes.some(e=>!e.from||isPmoAssignee(e.from)||
        draft.filter(x=>x.type===e.type&&x.state===e.state&&x.from===e.from).length!==1)){
        throw new Error(dgText('自動移管を有効にするには、「対応中」で各担当から demiglace-pmo だけに渡す経路を設定してください。'))
      }
    }
    if(current.edges.some(e=>!draft.some(x=>x.type===e.type))&&
      !confirm(dgText('最後の経路を削除した種別は、全候補から選べるようになります。保存しますか？')))return
    const result=await api('/'+project+'/assignee-flow','PUT',{
      revision:current.revision,flowRevision:flow.revision,directory:data.directory,edges:draft,
      reviewHandoff:reviewHandoff.checked,startReview:startReview.checked})
    if(selected===project&&editor.isConnected&&page==='charter')showHandoffs(result,flow)
    return dgText('担当者ワークフローを保存しました。')
  }),'primary')
  actions.append(add,save,button(dgText('キャンセル'),()=>showHandoffs(data,flow)))
  editor.append(actions,node('small',dgText('起票時の経路は「')+stateName('open')+dgText('」「未割り当て」で追加します。AIが渡すには担当変更専用キーが必要です。')))
}
