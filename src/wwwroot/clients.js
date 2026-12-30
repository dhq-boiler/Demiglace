'use strict'
const clientsPath=()=>'/'+selected+'/clients'
let hideKey
let controlVersion=null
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
  if(stopped){forgetKey();el('clientList').replaceChildren()}
}
async function refreshControl(){
  const project=selected
  const data=await api('/'+project+'/automation')
  if(project===selected && (!controlVersion || data.revision>=controlVersion.revision))displayControl(data)
}
el('automationRefresh').onclick=()=>run(refreshControl)
el('automationAction').onclick=()=>run(async()=>{
  const project=selected, state=controlVersion
  if(!state)return
  const message=state.stopped?dgText('端末と権限を確認し、新しい依頼の受付を再開しますか？'):
    dgText('全員のREST・MCPキーを失効し、処理中と待機中の審査を取り消します。元には戻せません。緊急停止しますか？')
  if(!confirm(el('heading').textContent+'\n'+message))return
  try{
    const result=await api('/'+project+'/automation','POST',{action:state.stopped?'resume':'stop',revision:state.revision})
    if(project===selected)displayControl(result)
  }catch(error){
    if(project===selected)await refreshControl()
    throw error
  }
})
function forgetKey(){
  clearTimeout(hideKey)
  el('issuedKey').value=''
  el('newKey').hidden=true
}
function initClients(roles=[]){
  forgetKey()
  controlVersion=null
  el('pendingReplays').replaceChildren()
  el('pendingReplays').hidden=true
  el('automationPanel').hidden=true
  el('automationAction').hidden=!roles.includes('manage')
  el('clientForm').hidden=false
  el('clients').open=false
  el('clients').hidden=!roles.some(role=>['read','write','run','approve'].includes(role))
  el('clientAgent').replaceChildren(new Option(dgText('通常の連携'),''))
  el('agentLimits').textContent=''
  for(const opt of el('clientMode').options)opt.disabled=['govern','impact','inspect','translate','explain','dispatch','handoff','triage'].includes(opt.value)
  el('clientForm').reset()
  el('clientName').readOnly=false
  el('clientList').replaceChildren()
  el('clientRun').disabled=!roles.includes('run')
  el('clientEvidence').disabled=!roles.includes('write')
  el('clientEndpoint').textContent=location.origin+'/mcp'
  changeClientMode()
}
function changeClientMode(){
  forgetKey()
  const single=el('clientMode').value==='observe'
  const govern=el('clientMode').value==='govern'
  const triage=el('clientMode').value==='triage'
  el('triageAccess').hidden=el('triageAccess').disabled=!triage
  el('clientReadHint').hidden=triage
  const issues=triage?refs.filter(r=>!r.classified&&!r.tags?.length&&!r.tagRevision):[]
  el('triageIssue').replaceChildren(new Option(issues.length?dgText('対象の課題を選択'):dgText('初回タグの対象候補はありません。'),''),
    ...issues.map(r=>new Option('#'+r.number+' '+r.title,r.id)))
  el('handoffAccess').hidden=el('handoffAccess').disabled=el('clientMode').value!=='handoff'
  el('clientGovern').hidden=el('clientGovern').disabled=!govern
  el('clientAccess').hidden=el('clientAccess').disabled=single||govern||['impact','inspect','translate','explain','dispatch','handoff','triage'].includes(el('clientMode').value)
  el('clientTarget').hidden=el('clientTarget').disabled=!single
}
el('clientMode').onchange=changeClientMode
el('clients').ontoggle=()=>{if(!el('clients').open)forgetKey();else if(selected)run(refreshControl)}
el('dismissKey').onclick=forgetKey
el('issuedKey').onclick=()=>el('issuedKey').select()
const scopeLabels={triage:dgText('初回タグ設定専用'),handoff:dgText('担当変更専用'),translate:dgText('翻訳専用'),inspect:dgText('要件インスペクション専用'),dispatch:dgText('担当課題の自動着手専用'),explain:dgText('コードの説明専用'),impact:dgText('文書の影響分析専用'),govern:dgText('統治案件の担当操作'),read:dgText('課題閲覧'),run:dgText('再生・取消'),evidence:dgText('機密ログ登録'),observe:dgText('1実行の観測のみ')}
async function listClients(){
  const clients=await api(clientsPath())
  el('clientList').replaceChildren()
  if(!clients.length)el('clientList').textContent=dgText('有効な連携キーはありません。')
  for(const client of clients){
    const detail=client.scopes.map(x=>scopeLabels[x]).join('・')
    row('clientList',(client.agentName?'AI　':'')+client.name+' ／ '+detail+dgText(' ／ 期限 ')+localDate(client.expires)+
      (client.scopes.some(x=>x==='handoff'||x==='triage')?dgText(' ／ 課題 ')+client.issue:'')+(client.run?dgText(' ／ 実行 ')+client.run:'')+dgText(' ／ キー ID ')+client.id,button(dgText('失効'),()=>run(async()=>{
        if(!confirm(client.name+dgText(' の連携を停止しますか？ このキーの実行予約も停止対象になります。')))return
        forgetKey()
        await api(clientsPath()+'/'+client.id,'DELETE')
        await listClients()
        return dgText('連携キーを失効しました。')
      }),'danger'))
  }
}
el('refreshClients').onclick=()=>run(listClients)
form('clientForm',async()=>{
  forgetKey()
  const body={name:el('clientName').value,minutes:Number(el('clientMinutes').value),scopes:['read']}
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
    if(el('clientRun').checked)body.scopes.push('run')
    if(el('clientEvidence').checked)body.scopes.push('evidence')
  }
  const issued=await api(clientsPath(),'POST',body)
  el('issuedKey').value=issued.token
  el('newKey').hidden=false
  el('issuedKey').select()
  hideKey=setTimeout(forgetKey,60000)
  await listClients()
  return dgText('発行しました。キーの表示は今回限りです。')
})
