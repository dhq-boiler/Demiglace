'use strict'
const clientsPath=()=>'/'+selected+'/clients'
let hideKey
function forgetKey(){
  clearTimeout(hideKey)
  el('issuedKey').value=''
  el('newKey').hidden=true
}
function initClients(roles=[]){
  forgetKey()
  el('clients').open=false
  el('clients').hidden=!roles.some(role=>['read','write','run','approve'].includes(role))
  el('clientAgent').replaceChildren(new Option('通常の連携',''))
  el('agentLimits').textContent=''
  for(const opt of el('clientMode').options)opt.disabled=opt.value==='govern'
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
  el('clientGovern').hidden=el('clientGovern').disabled=!govern
  el('clientAccess').hidden=el('clientAccess').disabled=single||govern
  el('clientTarget').hidden=el('clientTarget').disabled=!single
}
el('clientMode').onchange=changeClientMode
el('clients').ontoggle=()=>{if(!el('clients').open)forgetKey()}
el('dismissKey').onclick=forgetKey
el('issuedKey').onclick=()=>el('issuedKey').select()
const scopeLabels={govern:'統治案件の担当操作',read:'課題閲覧',run:'再生・取消',evidence:'機密ログ登録',observe:'1実行の観測のみ'}
async function listClients(){
  const clients=await api(clientsPath())
  el('clientList').replaceChildren()
  if(!clients.length)el('clientList').textContent='有効な連携キーはありません。'
  for(const client of clients){
    const detail=client.scopes.map(x=>scopeLabels[x]).join('・')
    row('clientList',(client.agentName?'AI　':'')+client.name+' ／ '+detail+' ／ 期限 '+localDate(client.expires)+
      (client.run?' ／ 実行 '+client.run:'')+' ／ キー ID '+client.id,button('失効',()=>run(async()=>{
        if(!confirm(client.name+' の連携を停止しますか？ このキーの実行予約も停止対象になります。'))return
        forgetKey()
        await api(clientsPath()+'/'+client.id,'DELETE')
        await listClients()
        return '連携キーを失効しました。'
      }),'danger'))
  }
}
el('refreshClients').onclick=()=>run(listClients)
form('clientForm',async()=>{
  forgetKey()
  const body={name:el('clientName').value,minutes:Number(el('clientMinutes').value),scopes:['read']}
  if(el('clientAgent').value)body.agentName=el('clientAgent').value
  if(el('clientMode').value==='govern'){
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
  return '発行しました。キーの表示は今回限りです。'
})
