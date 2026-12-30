'use strict'
const agentLabels={...scopeLabels,builder:dgText('実装'),supervisor:dgText('監督'),judge:dgText('司法')}
const agentDuties=['builder','supervisor','judge']
const agentPath=()=>'/'+selected+'/issue-agents'
let agentDirectory,editingAgent
function selectInviteType(ai){
  el('inviteHuman').setAttribute('aria-pressed',String(!ai))
  el('inviteAgent').setAttribute('aria-pressed',String(ai))
  el('edit').hidden=el('inviteHelp').hidden=ai
  el('inviteAgentHelp').hidden=!ai
  if(el('agentPolicy').parentElement===el('memberForm'))el('agentPolicy').hidden=!ai
  else el('agentPolicy').hidden=false
}
el('inviteHuman').onclick=()=>selectInviteType(false)
el('inviteAgent').onclick=()=>run(async()=>{
  const target=el('memberForm')
  if(el('agentPolicy').parentElement!==target){
    const data=await api(agentPath())
    if(target.hidden||el('inviteKind').hidden)return
    renderAgentRoster(data)
    target.append(el('agentPolicy'))
  }
  selectInviteType(true)
  moveFocus(el('inviteAgent'))
})
function showMemberGroup(ai){
  el('humanPanel').hidden=ai
  el('agentPanel').hidden=!ai
  el('showHumans').setAttribute('aria-pressed',String(!ai))
  el('showAgents').setAttribute('aria-pressed',String(ai))
}
el('showHumans').onclick=()=>showMemberGroup(false)
el('showAgents').onclick=()=>run(async()=>{
  if(!el('agentPanel').hidden)return
  renderAgentRoster(await api(agentPath()))
  showMemberGroup(true)
  moveFocus(el('showAgents'))
})
function setAgentPermissions(values=[]){
  const allowed=agentDirectory.owners.find(o=>o.id===el('agentOwner').value)?.permissions||[]
  const box=el('agentPermissions')
  box.replaceChildren(node('legend',dgText('許可する操作')))
  for(const key of ['read','run','evidence','observe','impact','inspect','translate','explain','dispatch','handoff']){
    const label=node('label',''),input=document.createElement('input')
    input.type='checkbox'
    input.value=key
    input.checked=values.includes(key)
    input.disabled=!allowed.includes(key)
    label.append(input,agentLabels[key]+(input.disabled?dgText('（責任者の権限外）'):''))
    box.append(label)
  }
  const read=box.querySelector('[value=read]')
  const duty=el('agentDuty')
  const sync=()=>{
    const exclusive=box.querySelector(':is([value=impact],[value=inspect],[value=translate],[value=explain],[value=dispatch],[value=handoff]):checked')
    const occupied=!!box.querySelector('input:checked')||!!duty.value
    for(const input of box.querySelectorAll('input')){
      const compatible=['dispatch','handoff'].includes(input.value)&&['dispatch','handoff'].includes(exclusive?.value)
      input.disabled=!allowed.includes(input.value)||(!input.checked&&!compatible&&
        (['impact','inspect','translate','explain','dispatch','handoff'].includes(input.value)?occupied:!!exclusive))
    }
    duty.disabled=!!exclusive
    if(box.querySelector(':is([value=run],[value=evidence]):checked'))read.checked=read.disabled=true
  }
  box.onchange=duty.onchange=sync
  el('agentDuty').replaceChildren(new Option(dgText('なし'),''),...agentDuties.filter(k=>allowed.includes(k)).map(k=>new Option(agentLabels[k],k)))
  el('agentDuty').value=values.find(k=>agentDuties.includes(k))||''
  sync()
}
function editAgent(agent){
  editingAgent=agent
  const owner=el('agentOwner')
  owner.replaceChildren(...agentDirectory.owners.map(o=>new Option(o.account,o.id)))
  if(agent)owner.value=agent.owner
  owner.disabled=el('agentAlias').readOnly=!!agent
  el('agentAlias').value=agent?.name||''
  el('cancelAgent').hidden=!agent
  el('agentMode').textContent=agent?dgText('AIの権限を編集'):dgText('AIエージェントを登録')
  el('saveAgent').textContent=agent?dgText('変更を保存'):dgText('登録する')
  el('saveAgent').disabled=!owner.value
  setAgentPermissions(agent?.permissions)
}
el('agentOwner').onchange=()=>setAgentPermissions()
el('cancelAgent').onclick=()=>editAgent()
function renderAgentRoster(data){
  agentDirectory=data
  el('agentRoster').replaceChildren()
  if(!data.items.length)el('agentRoster').textContent=dgText('AIエージェントは未登録です。')
  for(const a of data.items){
    const active=data.owners.some(o=>o.id===a.owner)
    const rights=active?a.permissions.map(k=>agentLabels[k]).join('・')||dgText('担当名のみ'):dgText('責任者が無効')
    const change=button(dgText('権限を編集'),()=>{editAgent(a);moveFocus(el('agentPermissions').querySelector('input:enabled'))})
    change.disabled=!active
    row('agentRoster','AI　'+a.name+dgText(' ／ 責任者 ')+(a.account||dgText('元メンバー'))+' ／ '+rights,change,
      button(dgText('登録解除'),()=>run(async()=>{
        if(confirm(a.name+dgText(' の登録を解除し、専用キーを失効しますか？')))return saveAgentPolicy(a.owner,a.name,[],true)
      }),'danger'))
  }
  editAgent()
}
async function saveAgentPolicy(owner,name,permissions,remove=false){
  const result=await api(agentPath(),'PUT',{revision:agentDirectory.revision,owner,name,permissions,remove})
  renderAgentRoster(result)
  forgetKey()
  if(!el('clients').hidden){
    await loadMyAgents()
    await listClients()
  }
  if(writable)await loadRefs()
  if(el('agentPolicy').parentElement===el('memberForm')){
    showPage('admin','push',true)
    showMemberGroup(true)
  }
  moveFocus(el('showAgents'))
  return remove?dgText('AIの登録を解除しました。'):dgText('AIの権限を保存しました。専用キーは連携キー画面で発行してください。')
}
form('agentPolicy',async()=>{
  const owner=el('agentOwner').value,name=el('agentAlias').value
  if(!editingAgent&&agentDirectory.items.some(a=>a.name===name&&a.owner===owner))
    throw Error(dgText('登録済みです。一覧の「権限を編集」を選んでください。'))
  const values=[...el('agentPermissions').querySelectorAll(':checked')].map(i=>i.value)
  for(const key of ['impact','inspect','translate','explain'])
    if(values.includes(key)&&agentDirectory.items.some(a=>a!==editingAgent&&a.permissions.includes(key)))
      throw Error(agentLabels[key]+dgText('の担当は登録済みです。変更する場合は先に現在の担当の許可を外してください。'))
  if(el('agentDuty').value)values.push(el('agentDuty').value)
  return saveAgentPolicy(owner,name,values)
})
async function loadMyAgents(){
  const {items}=await api(agentPath()+'?mine=true')
  const select=el('clientAgent')
  select.replaceChildren(new Option(dgText('通常の連携'),''),...items.filter(a=>a.permissions.length).map(a=>new Option('AI　'+a.name,a.name)))
  select.onchange=()=>{
    const agent=items.find(a=>a.name===select.value)
    const rights=agent?.permissions
    el('agentLimits').textContent=agent?dgText('許可範囲　')+rights.map(k=>agentLabels[k]).join('・'):''
    el('clientName').readOnly=!!agent
    el('clientName').value=agent?.name||''
    for(const [id,scope,role] of [['clientRun','run','run'],['clientEvidence','evidence','write']]){
      el(id).checked=false
      el(id).disabled=agent?!rights.includes(scope):!dutyRoles.includes(role)
    }
    const mode=el('clientMode')
    for(const opt of mode.options)opt.disabled=['impact','inspect','translate','explain','dispatch','handoff','triage'].includes(opt.value)?!rights?.includes(opt.value):
      opt.value==='govern'?!rights?.some(k=>agentDuties.includes(k)):
      !!agent&&!rights.includes(opt.value==='project'?'read':'observe')
    mode.value=Array.from(mode.options).find(o=>!o.disabled).value
    changeClientMode()
  }
  select.onchange()
}
