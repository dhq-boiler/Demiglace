'use strict'
const profiles={manager:['manage','read'],participant:['read'],auditor:['audit']}
function profileName(roles){
  if(roles.includes('audit'))return 'プロジェクト監査人'
  if(roles.includes('manage'))return 'プロジェクト管理者'
  return 'プロジェクト参加者'
}
function syncProfile(roles){
  el('profile').value=Object.keys(profiles).find(key=>
    profiles[key].every(role=>roles.includes(role)))||''
}
el('profile').onchange=()=>{
  const preset=profiles[el('profile').value]
  if(!preset)return
  for(const box of el('roles').querySelectorAll('input'))box.checked=preset.includes(box.value)
  for(const box of el('sensitive').querySelectorAll('input'))box.checked=false
  previewRoles()
}

function usesReader(id){
  const has=role=>dutyRoles.includes(role)
  if(id==='decisions')return !has('manage')&&!has('legislate')
  if(id==='admin'||id==='protection')return has('audit')
  return ['issues','clients','inbox'].includes(id)&&!dutyRoles.some(r=>['read','write','run','approve'].includes(r))
}
let readerView='',readerPage=0,readerGeneration=0
function resetReader(){
  readerGeneration++
  readerView=''
  el('viewReader').hidden=true
  for(const id of ['viewContent','viewHeading','viewHint','viewPage'])el(id).replaceChildren()
}
function viewTime(value){
  return value?new Date(value).toLocaleString('ja-JP'):'期限なし'
}
function renderView(view,data){
  const box=el('viewContent')
  box.replaceChildren()
  if(view==='decisions'){
    const list=node('dl','','viewStats')
    for(const [label,value] of [['議決待ち',data.pendingVotes+' 件'],['要件充足',data.required?data.satisfied+' / '+data.required:'未測定'],
      ['不合格',data.failed+' 件'],['未実施',data.untested+' 件'],['差し戻し',data.returns+' 回'],['審議への介入',data.interventions+' 回']]){
      const card=node('div','')
      card.append(node('dt',label),node('dd',value))
      list.append(card)
    }
    box.append(list)
    return
  }
  if(view==='protection')box.append(node('p','使用量 '+data.used.toLocaleString()+' / '+data.quotaBytes.toLocaleString()+
    ' B　保存期間 '+(data.retentionSeconds==null?'無期限':data.retentionSeconds+' 秒')))
  const add=(title,detail)=>{
    const line=node('article','','viewEntry')
    line.append(node('strong',title),node('span',detail))
    box.append(line)
  }
  for(const x of view==='inbox'?oldestFirst(data.items):data.items){
    switch(view){
      case 'issues':add('#'+x.number+'　'+x.title,(data.flow?.nodes.find(n=>n.id===x.state)?.label||states[x.state]||x.state)+' ／ 優先度 '+(priorities[x.priority]||x.priority)+' ／ 第'+x.revision+'版');break
      case 'admin':add(x.name+' ・ '+profileName(x.roles),(!x.current?'期限切れ':x.pending?'招待中':'参加中')+' ／ '+roles(x));break
      case 'clients':add(x.name+' ・ '+x.account,x.scopes.map(key=>scopeLabels[key]||key).join('・')+' ／ '+(x.revoked?'失効済み':Date.parse(x.expires)<=Date.now()?'期限切れ':'有効期限')+' '+viewTime(x.revoked||x.expires));break
      case 'inbox':add('#'+x.number+'　'+(actions[x.action]||x.action),viewTime(x.at));break
      case 'protection':add((kinds[x.kind]||x.kind)+' ・ '+x.file,
        (x.deleted?'削除済み':x.expired?'期限切れ':'保存中')+' ／ 保存 '+viewTime(x.expires)+' ／ 保護 '+(x.protectUntil?viewTime(x.protectUntil):'指定なし'));break
    }
  }
  if(!data.items.length)box.append(node('p','表示する記録はありません。'))
}
async function openReader(id,n=0){
  const generation=++readerGeneration
  if(id==='decisions')showDocumentTask()
  el('viewBack').textContent=id==='inbox'?'新しい40件':'前の40件'
  el('viewMore').textContent=id==='inbox'?'以前の40件':'次の40件'
  readerView=id
  readerPage=n
  el('viewHeading').textContent=railItems.find(([key])=>key===id)[1]
  el('viewHint').textContent=({clients:'現在の登録情報のみ表示します。キー本体は表示しません。',protection:'ファイルの内容や削除理由は表示しません。',
    decisions:'承認済み要件と議決待ちの概要です。',issues:'課題本文や添付は表示しません。',admin:'招待・変更・失効は管理者の担当です。',
    inbox:'本人への通知を古い順に表示します。'})[id]
  el('viewContent').textContent='読み込み中…'
  el('viewPage').textContent=''
  el('viewBack').hidden=el('viewMore').hidden=true
  if(id==='decisions'&&documentOnly()){
    el('viewHint').textContent='文書の改訂案を確認できます。'
    el('viewContent').replaceChildren()
    return
  }
  try{
    const data=await api('/'+selected+'/views/'+id+'?page='+n)
    if(generation!==readerGeneration)return
    renderView(id,data)
    el('viewBack').hidden=!n
    el('viewMore').hidden=!data.more
    if(n||data.more)el('viewPage').textContent=(n+1)+' ページ'
  }catch(error){
    if(generation===readerGeneration)el('viewContent').textContent=error.message||'取得できませんでした。'
  }
}
el('viewRefresh').onclick=()=>openReader(readerView,readerPage)
el('viewBack').onclick=()=>openReader(readerView,readerPage-1)
el('viewMore').onclick=()=>openReader(readerView,readerPage+1)
