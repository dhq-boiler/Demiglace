'use strict'
const categories={source:dgText('ソース'),image:dgText('画像'),log:dgText('ログ'),variables:dgText('変数'),video:dgText('動画'),audio:dgText('音声')}
let rules, fileId
for(const [value,title] of Object.entries(categories)){
  const label=document.createElement('label'),box=document.createElement('input')
  box.type='checkbox'
  box.value=value
  label.append(box,title)
  el('categories').append(label)
  el('category').add(new Option(title,value))
}
function initProtection(roles=[]){
  el('protection').open=false
  el('protection').hidden=!roles.includes('environment')
  el('policyBody').hidden=el('manageFile').hidden=true
  el('inventory').replaceChildren()
  el('policyForm').reset()
  el('manageFile').reset()
  for(const id of ['usageLabel','fileId','verdict','consentText']) el(id).textContent=''
  rules=null
  fileId=null
}
const policyPath=()=>'/'+selected+'/protection'
const localDate=v=>new Date(v).toLocaleString(dgPreferences.locale)
const bytes=v=>v.toLocaleString(dgPreferences.locale)+' B'
function expiryText(item){
  return dgText('保存 ')+(item.expires?localDate(item.expires)+dgText('まで'):dgText('無期限'))+
    (item.protectUntil?dgText(' ／ 保護 ')+localDate(item.protectUntil)+dgText('まで'):'')
}
async function loadPolicy(){
  const data=await api(policyPath())
  rules=data.policy
  el('quota').value=rules.quotaBytes
  el('ttl').value=rules.retentionSeconds??''
  el('destination').value=rules.destination??''
  el('categories').querySelectorAll('input').forEach(box=>box.checked=rules.categories?.includes(box.value)??false)
  el('usageLabel').textContent=bytes(data.used)+' / '+bytes(rules.quotaBytes)
  el('policyBody').hidden=false
  el('manageFile').hidden=true
  el('inventory').replaceChildren()
  for(const m of data.files){
    const status=m.deletedAt?dgText('削除済み ')+localDate(m.deletedAt):m.blocked?dgText('削除待ち'):expiryText(m)
    const buttons=m.blocked?[]:[button(dgText('管理'),()=>{
      fileId=m.file
      el('manageFile').reset()
      el('fileId').textContent=fileId
      el('verdict').textContent=''
      el('manageFile').hidden=false
      operation()
      moveFocus(el('operation'))
    })]
    row('inventory',m.file+' ／ '+bytes(m.bytes)+' ／ '+status+(m.deleteReason?' ／ '+m.deleteReason:''),...buttons)
  }
  if(!data.files.length) el('inventory').textContent=dgText('添付はありません。')
}
el('reloadPolicy').onclick=()=>run(loadPolicy)
form('policyForm',async()=>{
  await api(policyPath(),'PUT',{quotaBytes:Number(el('quota').value),
    retentionSeconds:Number(el('ttl').value)||null,destination:el('destination').value.trim()||null,
    categories:Array.from(el('categories').querySelectorAll(':checked'),box=>box.value),revision:rules.revision})
  await loadPolicy()
  return dgText('設定を保存しました。保存期間は新規添付から適用されます。')
})
function operation(){
  const op=el('operation').value
  for(const id of ['extend','delete','inspect']) el(id+'Box').hidden=op!==id
  el('applyPolicy').textContent=el('operation').selectedOptions[0].textContent
  el('consentText').textContent=dgText('保存済み送信先 ')+(rules.destination||dgText('（未設定）'))+dgText(' 向けの検査を許可する')
  el('consent').checked=false
  el('verdict').textContent=''
}
el('operation').onchange=operation
form('manageFile',async()=>{
  const path=policyPath()+'/'+fileId
  const op=el('operation').value
  if(op==='inspect'){
    el('verdict').textContent=''
    const result=await api(path+'/inspect','POST',{destination:rules.destination||'',revision:rules.revision,approved:el('consent').checked})
    el('consent').checked=false
    const reasons={approval:dgText('明示許可がありません'),destination:dgText('宛先が未登録です'),category:dgText('種別が未許可です'),
      policyChanged:dgText('設定が更新されました。再取得してください'),scopeUnverified:dgText('収録範囲を確認できません'),
      unverified:dgText('許可された診断項目以外が含まれます')}
    el('verdict').textContent=result.hold?dgText('送信保留 ／ ')+reasons[result.hold]:dgText('検査通過（未送信） ／ ')+result.preview.join('、')
    return
  }
  if(op==='delete'){
    const reason=el('deleteReason').value.trim()
    if(!reason) throw Error(dgText('削除理由を入力してください。'))
    if(!confirm(fileId+dgText(' を削除します。元に戻せません。続けますか？'))) return
    await api(path,'POST',{reason})
  }else{
    if(!el('protectUntil').value) throw Error(dgText('保護期限を指定してください。'))
    await api(path,'POST',{until:new Date(el('protectUntil').value).toISOString()})
  }
  await loadPolicy()
  if(current) showEntries((await api(issueRoot()+'/'+current.id)).entries)
  return op==='delete'?dgText('配信を停止しました。削除状況は再取得して確認してください。'):dgText('保護期限を延長しました。')
})
