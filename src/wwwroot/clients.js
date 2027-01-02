'use strict'
const clientsPath=()=>'/'+selected+'/clients'
let hideKey
let controlVersion=null
let auditClients=false
let clientsGeneration=0
let keyGeneration=0
let mcpProjectRequest
let mcpProjectChoices=[]
function clientContext(){
  const generation=clientsGeneration, project=selected, session=token
  return ()=>generation===clientsGeneration&&project===selected&&session===token&&!el('clients').hidden
}
function displayControl(data){
  controlVersion=data
  const stopped=data.stopped
  const pending=data.pendingReplays||[]
  const list=el('pendingReplays')
  list.replaceChildren()
  list.hidden=!pending.length
  if(pending.length){
    const title=document.createElement('strong')
    title.textContent=dgText('停止・回収が未確認の再生 ')+pending.length+dgText('件')
    const rows=document.createElement('ul')
    for(const run of pending){
      const item=document.createElement('li')
      const status=run.state==='blocked'?dgText('回収未確認'):dgText('停止要求中')
      item.textContent='#'+run.issueNumber+dgText(' ／ レシピ第')+run.version+dgText('版・予約')+run.number+
        ' ／ '+(run.deviceName||dgText('端末名なし'))+' ／ '+status+dgText(' ／ 開始 ')+localDate(run.started)
      rows.append(item)
    }
    list.append(title,rows,dgText('実行先で終了を確認し、後処理が済んだら「状態を更新」を押してください。'))
  }
  const panel=el('automationPanel')
  panel.hidden=false
  panel.classList.toggle('halted',stopped)
  el('automationState').textContent=(stopped?dgText('受付停止中 ／ 端末の停止は未確認'):dgText('受付中'))+
    (data.changedAt?dgText(' ／ 最終変更 ')+localDate(data.changedAt):'')
  el('automationHint').textContent=stopped?
    dgText('各端末で実行中の処理を確認してください。再開しても失効したキーと取り消した審査依頼は復活しません。'):
    dgText('緊急停止すると、このプロジェクトの全員の連携キーが失効し、AIの再生・審査・PMO自動完了を停止します。')
  el('automationAction').textContent=stopped?dgText('受付を再開'):dgText('緊急停止')
  el('automationAction').classList.toggle('danger',!stopped)
  el('clientForm').hidden=stopped
  el('mcpPermissionPanel').hidden=el('mcpClientPanel').hidden=stopped||el('clients').hidden
  if(stopped){
    clientsGeneration++
    forgetKey()
    resetClientChoices()
    resetMcpClients()
    resetMcpPermissions()
    el('clientList').replaceChildren()
  }
}
async function refreshControl(){
  if(auditClients)return listClients()
  const project=selected
  const current=clientContext()
  const data=await api('/'+project+'/automation')
  if(current()&&(!controlVersion||data.revision>=controlVersion.revision))displayControl(data)
}
el('automationRefresh').onclick=()=>run(refreshControl)
el('automationAction').onclick=()=>run(async()=>{
  const project=selected, state=controlVersion
  const current=clientContext()
  if(!state)return
  const message=state.stopped?dgText('端末と権限を確認し、新しい依頼の受付を再開しますか？'):
    dgText('全員のREST・MCPキーを失効し、処理中と待機中の審査を取り消します。元には戻せません。緊急停止しますか？')
  if(!confirm(el('heading').textContent+'\n'+message))return
  try{
    const result=await api('/'+project+'/automation','POST',{action:state.stopped?'resume':'stop',revision:state.revision})
    if(current())displayControl(result)
  }catch(error){
    if(current())await refreshControl()
    throw error
  }
})
function forgetKey(){
  keyGeneration++
  clearTimeout(hideKey)
  el('issuedKey').value=''
  el('issuedKeyScopes').hidden=true
  el('issuedKeyScopes').textContent=''
  el('issuedKeyExpiry').textContent=''
  el('issuedKeyExpiryWarning').textContent=''
  el('issuedKeyExpiryWarning').hidden=true
  el('newKey').hidden=true
}
function initClients(roles=[]){
  clientsGeneration++
  forgetKey()
  controlVersion=null
  el('pendingReplays').replaceChildren()
  el('pendingReplays').hidden=true
  el('automationPanel').hidden=true
  el('automationAction').hidden=!roles.includes('manage')
  auditClients=roles.includes('audit')
  el('clientForm').hidden=auditClients
  resetMcpClients()
  resetMcpPermissions()
  el('clients').open=false
  el('clients').hidden=!auditClients&&!roles.some(role=>['read','write','run','approve'].includes(role))
  el('mcpClientPanel').hidden=auditClients||el('clients').hidden
  el('mcpPermissionPanel').hidden=el('clients').hidden
  el('clientAgent').replaceChildren(new Option(dgText('通常の連携'),''))
  el('agentLimits').textContent=''
  for(const opt of el('clientMode').options)opt.disabled=['govern','impact','inspect','translate','explain','dispatch','handoff','triage'].includes(opt.value)
  el('clientForm').reset()
  el('clientName').readOnly=false
  el('clientList').replaceChildren()
  setClientAccess(roles)
  el('clientEndpoint').textContent=location.origin+'/mcp'
  changeClientMode()
}
function setClientAccess(roles,agentScopes){
  for(const [id,role,reason] of [
    ['clientRun','run','選択中の担当に再現実行の権限がありません。'],
    ['clientEvidence','write','選択中の担当に課題登録の権限がありません。']
  ]){
    const input=el(id), limit=el(id+'Limit')
    const message=!roles.includes(role)?reason:
      agentScopes&&!agentScopes.includes(input.value)?'このAIには許可されていません。':''
    input.disabled=!!message
    limit.hidden=!message
    limit.textContent=dgText(message)
  }
}
function resetClientChoices(){
  el('clientRun').checked=el('clientEvidence').checked=false
  el('clientNoExpiry').checked=false
  updateClientExpiry('client',canIssueClientWithoutExpiry())
}
function canIssueClientWithoutExpiry(){
  return !el('clientAgent').value&&el('clientMode').value==='project'
}
function updateClientExpiry(prefix,eligible){
  const choice=el(prefix+'NoExpiry')
  el(prefix+'NoExpiryChoice').hidden=choice.disabled=!eligible
  if(!eligible)choice.checked=false
  const noExpiry=choice.checked
  el(prefix+'Duration').hidden=el(prefix+'Minutes').disabled=noExpiry
  el(prefix+'ExpiryHelp').hidden=!noExpiry
}
function clientValidity(prefix,eligible){
  if(eligible&&el(prefix+'NoExpiry').checked)return {noExpiry:true}
  return {minutes:Number(el(prefix+'Minutes').value)}
}
function clientExpiryLabel(expires){
  return expires===null?dgText('無期限'):localDate(expires)
}
const noExpiryWarning=()=>dgText('無期限のキーは安全に保管し、不要になったら失効してください。')
el('clientNoExpiry').onchange=()=>updateClientExpiry('client',canIssueClientWithoutExpiry())
el('mcpClientNoExpiry').onchange=()=>updateClientExpiry('mcpClient',true)
function changeClientMode(){
  forgetKey()
  resetClientChoices()
  const single=el('clientMode').value==='observe'
  const govern=el('clientMode').value==='govern'
  const triage=el('clientMode').value==='triage'
  el('triageAccess').hidden=el('triageAccess').disabled=!triage
  el('clientReadHint').hidden=!single
  const issues=triage?refs.filter(r=>!r.classified&&!r.tags?.length&&!r.tagRevision):[]
  el('triageIssue').replaceChildren(new Option(issues.length?dgText('対象の課題を選択'):dgText('初回タグの対象候補はありません。'),''),
    ...issues.map(r=>new Option('#'+r.number+' '+r.title,r.id)))
  el('handoffAccess').hidden=el('handoffAccess').disabled=el('clientMode').value!=='handoff'
  el('clientGovern').hidden=el('clientGovern').disabled=!govern
  el('clientAccess').hidden=el('clientAccess').disabled=el('clientMode').value!=='project'
  el('clientTarget').hidden=el('clientTarget').disabled=!single
}
el('clientMode').onchange=changeClientMode
el('clients').ontoggle=()=>{
  if(!el('clients').open){
    forgetKey()
    resetClientChoices()
    resetMcpClients()
    resetMcpPermissions()
  }else if(selected)run(refreshControl)
}
el('dismissKey').onclick=forgetKey
el('issuedKey').onclick=()=>el('issuedKey').select()
const scopeLabels={triage:dgText('初回タグ設定専用'),handoff:dgText('担当変更専用'),translate:dgText('翻訳専用'),inspect:dgText('要件インスペクション専用'),dispatch:dgText('担当課題の自動着手専用'),explain:dgText('コードの説明専用'),impact:dgText('文書の影響分析専用'),govern:dgText('統治案件の担当操作'),read:dgText('課題閲覧'),run:dgText('再生・取消'),evidence:dgText('機密ログ登録'),observe:dgText('1実行の観測のみ')}
const clientPermissions={read:dgText('閲覧'),run:dgText('再現実行'),evidence:dgText('証跡登録')}
function clientScopeSummary(scopes){
  return scopes.map(scope=>clientPermissions[scope]||scopeLabels[scope]||scope).join(document.documentElement.lang==='en'?', ':'・')
}
async function listClients(){
  const current=clientContext(), path=clientsPath()
  if(!current()||controlVersion?.stopped)return
  const clients=await api(path)
  if(!current())return
  el('clientList').replaceChildren()
  if(!clients.length)el('clientList').textContent=dgText('有効な連携キーはありません。')
  for(const client of clients){
    const detail=client.features?client.scopes.map(scope=>{
      const [id,level]=scope.split(':'), feature=client.features.find(f=>f.id===id)
      return (feature?.[document.documentElement.lang==='en'?'en':'ja']||id)+' '+(mcpPermissionLevels[level]||level)
    }).join(document.documentElement.lang==='en'?', ':'・'):clientScopeSummary(client.scopes)
    const grouped=!!client.mcpGroup
    const granular=grouped&&client.scopes.some(scope=>scope.includes(':'))
    const identity=client.name+dgText(' ／ キー ID ')+(client.mcpGroup||client.id)
    const revoke=(all=false)=>run(async()=>{
      if(!current())return
      const message=grouped?identity+'\n'+(all?dgText('このキーをすべての対象プロジェクトで失効しますか？'):
        dgText('このキーを表示中のプロジェクトだけで失効しますか？')):
        client.name+dgText(' の連携を停止しますか？ このキーの実行予約も停止対象になります。')
      if(!confirm(message))return
      forgetKey()
      await api(path+'/'+client.id+(all?'/mcp-group':''),'DELETE')
      if(!current())return
      await listClients()
      return all?dgText('すべての対象プロジェクトでキーを失効しました。'):
        grouped?dgText('表示中のプロジェクトでキーを失効しました。'):dgText('連携キーを失効しました。')
    })
    const local=button(grouped?dgText('このプロジェクトで失効'):dgText('失効'),()=>revoke(),'danger')
    const actions=[local]
    if(grouped){
      local.dataset.revoke='project'
      const all=button(dgText('全プロジェクトで失効'),()=>revoke(true),'danger')
      all.dataset.revoke='group'
      actions.push(all)
    }
    const expiry=client.expires===null?' ／ '+clientExpiryLabel(client.expires):dgText(' ／ 期限 ')+clientExpiryLabel(client.expires)
    const entry=row('clientList',(client.agentName?'AI　':'')+identity+' ／ '+detail+expiry+
      (client.scopes.some(x=>x==='handoff'||x==='triage')?dgText(' ／ 課題 ')+client.issue:'')+(client.run?dgText(' ／ 実行 ')+client.run:'')+
      (grouped?' ／ '+dgText(granular?'機能別の権限（MCP専用）':'複数プロジェクト（MCP専用）'):''),...actions)
    entry.dataset.client=client.id
    if(client.expires===null){
      const warning=document.createElement('small')
      warning.className='clientExpiryWarning'
      warning.textContent=noExpiryWarning()
      entry.firstElementChild.append(warning)
    }
  }
}
el('refreshClients').onclick=()=>run(listClients)
form('clientForm',async()=>{
  const body={name:el('clientName').value,...clientValidity('client',canIssueClientWithoutExpiry()),scopes:['read']}
  if(el('clientMode').value==='triage')body.issue=el('triageIssue').value.trim()
  if(el('clientMode').value==='handoff')body.issue=el('handoffIssue').value.trim()
  if(el('clientAgent').value)body.agentName=el('clientAgent').value
  if(['impact','inspect','translate','explain','dispatch','handoff','triage'].includes(el('clientMode').value))body.scopes=[el('clientMode').value]
  else if(el('clientMode').value==='govern'){
    body.scopes=['govern']
    body.issue=el('clientIssue').value.trim()
    body.model=el('clientModel').value.trim()
  }else if(el('clientMode').value==='observe'){
    body.scopes=['observe']
    body.batch=el('clientBatch').value.trim()
    body.run=el('clientRunId').value.trim()
  }else{
    for(const input of el('clientAccess').querySelectorAll('input:enabled:checked'))body.scopes.push(input.value)
  }
  return issueClient(clientsPath(),body)
})
async function issueClient(path,body,{panel,onIssued}={}){
  forgetKey()
  const current=clientContext(), generation=keyGeneration
  const active=()=>current()&&generation===keyGeneration&&el('clients').open&&(!panel||panel.open&&!panel.hidden)
  let issued
  try{
    issued=await api(path,'POST',body)
  }catch(error){
    if(active())throw error
    return
  }
  if(!active())return
  if(onIssued)onIssued()
  if(!body.projects){
    resetClientChoices()
    if(issued.client.scopes.includes('read')){
      const scopes=el('issuedKeyScopes')
      scopes.textContent=dgText('許可した操作　{actions}').replace('{actions}',clientScopeSummary(issued.client.scopes))
      scopes.hidden=false
    }
  }
  el('issuedKey').value=issued.token
  const {expires}=issued.client
  const expiry=body.projects?dgText('表示中のプロジェクトの有効期限　{expiry}'):dgText('有効期限　{expiry}')
  el('issuedKeyExpiry').textContent=expiry.replace('{expiry}',clientExpiryLabel(expires))
  const warning=el('issuedKeyExpiryWarning')
  warning.hidden=!body.noExpiry&&expires!==null
  warning.textContent=expires===null?noExpiryWarning():
    body.noExpiry?dgText('無期限を選択しましたが、表示中のプロジェクトでは所属の期限が適用されています。'):''
  el('newKey').hidden=false
  el('issuedKey').select()
  hideKey=setTimeout(forgetKey,60000)
  await listClients()
  if(active()){
    nextFocus=el('issuedKey')
    return dgText('発行しました。キーの表示は今回限りです。')
  }
}
function resetMcpClients(){
  mcpProjectRequest=null
  mcpProjectChoices=[]
  el('mcpClientPanel').open=false
  el('mcpClientForm').reset()
  updateClientExpiry('mcpClient',true)
  el('mcpClientProjects').replaceChildren()
  el('mcpClientStatus').textContent=''
  el('retryMcpProjects').hidden=true
  el('issueMcpClient').disabled=true
}
function mcpProjectSelection(){
  return mcpProjectChoices.filter(choice=>choice.include.checked)
}
function updateMcpProjects(){
  const chosen=mcpProjectSelection()
  const hasCurrent=chosen.some(choice=>choice.id===selected)
  for(const {include,permissions} of mcpProjectChoices){
    include.disabled=!include.checked&&chosen.length>=16
    permissions.disabled=!include.checked
    if(!include.checked)permissions.querySelectorAll('input:not([value="read"])').forEach(input=>{input.checked=false})
  }
  el('issueMcpClient').disabled=!hasCurrent||chosen.length<2||chosen.length>16
  el('mcpClientStatus').textContent=dgText('{count} / 16 件を選択').replace('{count}',chosen.length)
}
function mcpProjectChoice(project){
  const group=document.createElement('fieldset')
  group.className='mcpProjectChoice'
  group.dataset.project=project.id
  const legend=document.createElement('legend')
  legend.textContent=project.name+(project.id===selected?' ／ '+dgText('表示中のプロジェクト'):'')
  const id=document.createElement('code')
  id.id='mcp-project-'+project.id
  id.textContent=project.id
  group.setAttribute('aria-describedby',id.id)
  const label=document.createElement('label')
  const include=document.createElement('input')
  include.type='checkbox'
  include.name='mcpProject'
  include.value=project.id
  include.onchange=updateMcpProjects
  label.append(include,dgText('対象に含める'))
  const permissions=document.createElement('fieldset')
  permissions.className='mcpProjectPermissions'
  const permissionLegend=document.createElement('legend')
  permissionLegend.textContent=dgText('許可する操作')
  permissions.append(permissionLegend)
  for(const [scope,text] of Object.entries(clientPermissions)){
    if(!project.scopes.includes(scope))continue
    const label=document.createElement('label')
    const input=document.createElement('input')
    input.type='checkbox'
    input.value=scope
    input.checked=input.disabled=scope==='read'
    label.append(input,scope==='read'?dgText('閲覧（必須）'):text)
    permissions.append(label)
  }
  group.append(legend,id,label,permissions)
  return {id:project.id,group,include,permissions}
}
async function loadMcpProjects(){
  const request=mcpProjectRequest={}, current=clientContext()
  const active=()=>current()&&el('clients').open&&el('mcpClientPanel').open&&mcpProjectRequest===request
  el('retryMcpProjects').hidden=true
  el('mcpClientStatus').textContent=dgText('対象プロジェクトを取得中…')
  try{
    const projects=await api(clientsPath()+'/mcp-projects')
    if(!active())return
    const eligible=projects.filter(project=>project.scopes.includes('read'))
    if(eligible.length<2||!eligible.some(project=>project.id===selected)){
      el('mcpClientStatus').textContent=dgText('表示中のプロジェクトを含む、閲覧できるプロジェクトが2件以上必要です。')
      return
    }
    eligible.sort((a,b)=>Number(b.id===selected)-Number(a.id===selected)||
      a.name.localeCompare(b.name,document.documentElement.lang)||a.id.localeCompare(b.id))
    mcpProjectChoices=eligible.map(mcpProjectChoice)
    el('mcpClientProjects').replaceChildren(...mcpProjectChoices.map(choice=>choice.group))
    updateMcpProjects()
  }catch{
    if(!active())return
    el('mcpClientStatus').textContent=dgText('対象プロジェクトを取得できませんでした。')
    el('retryMcpProjects').hidden=false
  }
}
el('mcpClientPanel').ontoggle=()=>{
  if(el('mcpClientPanel').open&&el('clients').open&&!el('mcpClientPanel').hidden)loadMcpProjects()
  else if(mcpProjectRequest){
    forgetKey()
    resetMcpClients()
  }
}
el('retryMcpProjects').onclick=()=>{
  el('mcpClientStatus').focus()
  loadMcpProjects()
}
form('mcpClientForm',async()=>{
  const chosen=mcpProjectSelection()
  if(chosen.length<2||chosen.length>16||!chosen.some(choice=>choice.id===selected))
    throw Error(dgText('表示中のプロジェクトを含む2〜16件を選択してください。'))
  const projects=chosen.map(({id,permissions})=>({
    project:id,scopes:['read',...[...permissions.querySelectorAll('input:checked:not(:disabled)')].map(input=>input.value)]
  }))
  return issueClient(clientsPath()+'/mcp-projects',{
    name:el('mcpClientName').value,...clientValidity('mcpClient',true),projects
  },{panel:el('mcpClientPanel'),onIssued:()=>{
    if(!el('mcpClientNoExpiry').checked)return
    el('mcpClientNoExpiry').checked=false
    updateClientExpiry('mcpClient',true)
  }})
})
