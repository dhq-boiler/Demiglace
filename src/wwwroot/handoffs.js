'use strict'
let persistedAssignee
const handoffName=(data,key)=>{
  if(!key)return '未割り当て'
  const m=data.members.find(m=>m.key===key)
  return m?(m.agent?'AI　':'人間　')+m.name:'所属・権限を確認'
}
function handoffMode(data,type,state,key){
  if(!key||!data.members.find(m=>m.key===key)?.agent)return ''
  if(!data.stale&&state==='open'&&data.dispatch[type]===key)return '自動着手の対象（保存後に実行条件を確認）'
  if(!data.stale&&state==='open'&&data.coordinator===key&&data.current.edges.some(e=>
    e.type===type&&e.state===state&&e.from===key&&e.to===data.dispatch[type]))return 'PMOからの引き継ぎ対象（条件付き）'
  return '担当の指定のみ'
}
function activeHandoff(data,e){
  return !data.stale&&(!e.to||data.members.some(m=>m.key===e.to&&m.states.includes(e.state)))
}
function assigneeChoices(value){
  const type=fields.namedItem('type').value,state=current?.state||'open'
  const original=current?ownerValue(current.fields.assignee,current.fields.agentName):''
  const data=assignmentGuide,tip=el('assigneeHint')
  const edges=data?.current.edges.filter(e=>e.type===type)||[]
  const changing=original&&current.fields.type!==type&&
    (edges.length||data?.current.edges.some(e=>e.type===current.fields.type))
  tip.hidden=!writable||(!edges.length&&!changing)
  el('issueAgents').hidden=!writable||approvalLocked(state)||!tip.hidden
  if(tip.hidden){tip.textContent='';return}
  const options=new Set([original])
  const stage=states[state]
  if(!changing)for(const e of edges)if(e.state===state&&e.from===original&&activeHandoff(data,e))options.add(e.to)
  const count=options.size-1
  const reason=changing?'担当中の課題は種別を変更できません。元の種別に戻してください。':
    data.stale?'構成が変わりました。管理者が憲章の設定を確認するまで担当変更は保留です。':
    !options.has(value)?'選択中の担当は候補外です。選び直してください。':
    !count?'この状態から渡せる相手はいません。':count+'件の変更先があります。保存時に担当が確定します。'
  const mode=options.has(value)&&value!==original?handoffMode(data,type,state,value):''
  tip.textContent='憲章の担当ルール 第'+data.current.revision+'版 ／ '+issueTypes[type]+'・'+stage+'　'+reason+(mode?' '+mode:'')
  return changing?new Set():options
}
fields.namedItem('type').addEventListener('change',()=>{
  populateAssignees(fields.namedItem('assignee').value)
  showIssueRoutes()
})
fields.namedItem('assignee').addEventListener('change',event=>{
  const value=event.target.value,choices=assigneeChoices(value)
  event.target.setCustomValidity(choices&&!choices.has(value)?'担当を選び直してください。':'')
})
function showHandoffs(data,flow){
  const host=el('handoffCharter'),project=selected
  const {current,manage,stale}=data
  const header=node('div','','line')
  header.append(node('h3','担当者ワークフロー'),node('span',current.edges.length?'第'+current.revision+'版':'未設定','charterVersion'))
  const message=node('p',stale?'状態またはAIの構成が変わりました。設定を見直して保存してください。':
    '設定した種別では、現在の状態と担当に合う相手だけを選べます。未設定の種別は従来どおりです。')
  message.setAttribute('role','status')
  const view=node('div','','handoffRows')
  view.hidden=true
  const overview=node('div')
  host.replaceChildren(header,message,overview,view)
  if(current.edges.length)showCharterRoutes(overview,data,flow)
  host.hidden=false
  const stateName=id=>flowNode(flow,id)?.label||'状態を再設定'
  const draft=current.edges.slice()
  function draw(){
    view.replaceChildren()
    for(const [i,e] of draft.entries()){
      const row=node('div','','handoffRow')
      row.append(node('strong',issueTypes[e.type]+' ／ '+stateName(e.state)),
        node('span',handoffName(data,e.from)+' → '+handoffName(data,e.to)))
      const remove=button('削除',()=>{draft.splice(i,1);draw();targets();add.focus()})
      remove.setAttribute('aria-label',stateName(e.state)+'の経路'+(i+1)+'を削除')
      row.append(remove)
      view.append(row)
    }
  }
  if(!manage)return
  const edit=button('担当ルールを編集',()=>{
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
  const type=field('対象の種別',Object.entries(issueTypes))
  const state=field('引き継ぐ時の状態',data.stages.map(id=>[id,stateName(id)]))
  const from=field('現在の担当',[['','未割り当て'],...data.members.map(m=>[m.key,handoffName(data,m.key)])])
  const to=field('変更先',[])
  const actions=node('div','','line')
  const add=button('経路を追加',()=>{
    const edge={type:type.value,state:state.value,from:from.value,to:to.value}
    if(draft.some(e=>Object.keys(edge).every(k=>edge[k]===e[k]))){
      message.textContent='この経路は追加済みです。'
      return
    }
    draft.push(edge)
    draw()
    message.textContent='経路を追加しました。担当ルールを保存すると有効になります。'
    targets()
  })
  const targets=()=>{
    to.replaceChildren()
    for(const m of data.members)if(m.states.includes(state.value)&&m.key!==from.value)to.add(new Option(handoffName(data,m.key),m.key))
    if(from.value)to.add(new Option('未割り当て',''))
    add.disabled=!to.options.length||draft.length>=128
  }
  state.onchange=from.onchange=targets
  targets()
  const save=button('担当ルールを保存',()=>run(async()=>{
    if(!editor.isConnected||selected!==project||page!=='charter')return
    if(current.edges.some(e=>!draft.some(x=>x.type===e.type))&&
      !confirm('最後の経路を削除した種別は、全候補から選べるようになります。保存しますか？'))return
    const result=await api('/'+project+'/assignee-flow','PUT',{
      revision:current.revision,flowRevision:flow.revision,directory:data.directory,edges:draft})
    if(selected===project&&editor.isConnected&&page==='charter')showHandoffs(result,flow)
    return '担当者ワークフローを保存しました。'
  }),'primary')
  actions.append(add,save,button('キャンセル',()=>showHandoffs(data,flow)))
  editor.append(actions,node('small','起票時の経路は「'+stateName('open')+'」「未割り当て」で追加します。AIが渡すには担当変更専用キーが必要です。'))
}
