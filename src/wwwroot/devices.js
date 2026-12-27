'use strict'
const checkNames={sdk:'.NET 10 SDK',vs:'VS 2026 Community',mcp:'vs-mcp 接続・ツール',
  desktop:'操作可能な画面',session:'セッションの空き',port:'固定ポートの空き',process:'対象アプリの停止',
  audio:'音声入出力',gpu:'ハードウェア描画',workspace:'専用領域',fixture:'テストデータ',source:'ソース版'}
const devicePath=()=>'/'+selected+'/devices'
let hideCode
function clearCode(){
  clearTimeout(hideCode)
  el('pairCode').textContent=''
  el('pairBox').hidden=true
}
function initDevices(roles=[]){
  clearCode()
  el('deviceList').replaceChildren()
  el('devices').hidden=!roles.includes('environment')
  el('devices').open=false
}
el('issueCode').onclick=()=>run(async()=>{
  clearCode()
  const pair=await api(devicePath()+'/code','POST')
  el('pairCode').textContent=pair.code
  el('pairUntil').textContent='有効期限 '+localDate(pair.expires)
  el('kitSetup').hidden=!pair.kitAvailable
  el('pairBox').hidden=false
  hideCode=setTimeout(clearCode,300000)
})
el('kitStarter').onclick=()=>run(async()=>{
  const file=await api(devicePath()+'/starter','GET',undefined,true)
  const link=document.createElement('a')
  link.href=URL.createObjectURL(file)
  link.download='Start-Demiglace.zip'
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),30000)
  return '起動ファイルのダウンロードを開始しました。コードはファイルに含まれません。'
})
async function listDevices(){
  clearCode()
  const list=await api(devicePath())
  const box=el('deviceList')
  box.replaceChildren()
  if(!list.length)box.textContent='登録された端末はありません。'
  for(const d of list){
    const item=node('article','')
    const state=d.revoked?'解除済み':d.recent?'直近2分に応答あり':'接続未確認'
    item.append(node('strong',d.name+' ／ '+state),node('p','登録 '+localDate(d.registered)+' ／ '+d.id))
    if(d.probe?.product==='fixture')item.append(node('p','保存例外サンプル ／ 最終通信 '+localDate(d.seen)))
    else if(d.probe){
      const p=d.probe
      item.append(node('p',p.product+' ／ 最終検査 '+localDate(d.seen)+(p.batch?' ／ 試行群 '+p.batch:' ／ 対象未選択')))
      const keys=Object.keys(checkNames).filter(k=>p.batch||!['source','fixture'].includes(k))
      for(const ok of [false,true]){
        const text=keys.filter(k=>p.checks.includes(k)===ok).map(k=>checkNames[k]).join('、')
        if(text)item.append(node('p',(ok?'確認済み　':'要確認　')+text))
      }
    }
    if(!d.revoked)item.append(button('登録解除',()=>run(async()=>{
      if(!confirm(d.name+' の接続を解除しますか？ 再接続には新しい登録が必要です。'))return
      await api(devicePath()+'/'+d.id,'DELETE')
      await listDevices()
      return '端末の登録を解除しました。'
    })))
    box.append(item)
  }
}
el('reloadDevices').onclick=()=>run(listDevices)
el('devices').ontoggle=()=>{if(!el('devices').open) clearCode()}
