'use strict'
const profiles={manager:['manage','read'],participant:['read'],auditor:['audit']}
function profileName(roles){
  if(roles.includes('audit'))return dgText('プロジェクト監査人')
  if(roles.includes('manage'))return dgText('プロジェクト管理者')
  return dgText('プロジェクト参加者')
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
  el('readerNotices').hidden=true
  el('readerNotices').replaceChildren()
  issueLanguage.setSummary(null)
  el('viewReader').hidden=true
  for(const id of ['viewContent','viewHeading','viewHint','viewPage'])el(id).replaceChildren()
}
function viewTime(value){
  return value?new Date(value).toLocaleString(dgPreferences.locale):dgText('期限なし')
}
function renderView(view,data){
  issueLanguage.setSummary(view==='issues'?data:null)
  const box=el('viewContent')
  box.replaceChildren()
  if(view==='decisions'){
    const list=node('dl','','viewStats')
    for(const [label,value] of [[dgText('議決待ち'),data.pendingVotes+dgText(' 件')],[dgText('要件充足'),data.required?data.satisfied+' / '+data.required:dgText('未測定')],
      [dgText('不合格'),data.failed+dgText(' 件')],[dgText('未実施'),data.untested+dgText(' 件')],[dgText('差し戻し'),data.returns+dgText(' 回')],[dgText('審議への介入'),data.interventions+dgText(' 回')]]){
      const card=node('div','')
      card.append(node('dt',label),node('dd',value))
      list.append(card)
    }
    box.append(list)
    return
  }
  if(view==='protection')box.append(node('p',dgText('使用量 ')+data.used.toLocaleString()+' / '+data.quotaBytes.toLocaleString()+
    dgText(' B　保存期間 ')+(data.retentionSeconds==null?dgText('無期限'):data.retentionSeconds+dgText(' 秒'))))
  const add=(title,detail)=>{
    const line=node('article','','viewEntry')
    line.append(node('strong',title),node('span',detail))
    box.append(line)
  }
  for(const x of view==='inbox'?oldestFirst(data.items):data.items){
    switch(view){
      case 'issues':add('#'+x.number+'　'+issueLanguage.title(x,data.translatedTitles),(data.flow?.nodes.find(n=>n.id===x.state)?.label||states[x.state]||x.state)+dgText(' ／ 優先度 ')+(priorities[x.priority]||x.priority)+dgText(' ／ 第')+x.revision+dgText('版'));break
      case 'admin':add(x.name+' ・ '+profileName(x.roles),(!x.current?dgText('期限切れ'):x.pending?dgText('招待中'):dgText('参加中'))+' ／ '+roles(x));break
      case 'clients':{
        const validity=x.revoked?dgText('失効済み')+' '+viewTime(x.revoked):
          x.expires===null?dgText('無期限'):
          (Date.parse(x.expires)<=Date.now()?dgText('期限切れ'):dgText('有効期限'))+' '+viewTime(x.expires)
        add(x.name+' ・ '+x.account,x.scopes.map(key=>scopeLabels[key]||key).join('・')+' ／ '+validity)
        break
      }
      case 'inbox':add('#'+x.number+'　'+(actions[x.action]||x.action),viewTime(x.at));break
      case 'protection':add((kinds[x.kind]||x.kind)+' ・ '+x.file,
        (x.deleted?dgText('削除済み'):x.expired?dgText('期限切れ'):dgText('保存中'))+dgText(' ／ 保存 ')+viewTime(x.expires)+dgText(' ／ 保護 ')+(x.protectUntil?viewTime(x.protectUntil):dgText('指定なし')));break
    }
  }
  if(!data.items.length)box.append(node('p',dgText('表示する記録はありません。')))
}
async function openReader(id,n=0){
  issueLanguage.setSummary(null)
  const generation=++readerGeneration
  el('readerNotices').hidden=true
  el('readerNotices').replaceChildren()
  if(id==='decisions'||id==='inbox')documentAlerts.refresh()
  el('viewBack').textContent=id==='inbox'?dgText('新しい40件'):dgText('前の40件')
  el('viewMore').textContent=id==='inbox'?dgText('以前の40件'):dgText('次の40件')
  readerView=id
  readerPage=n
  el('viewHeading').textContent=railItems.find(([key])=>key===id)[1]
  el('viewHint').textContent=({clients:dgText('現在の登録情報のみ表示します。キー本体は表示しません。'),protection:dgText('ファイルの内容や削除理由は表示しません。'),
    decisions:dgText('承認済み要件と議決待ちの概要です。'),issues:dgText('課題本文や添付は表示しません。'),admin:dgText('招待・変更・失効は管理者の担当です。'),
    inbox:dgText('本人への通知を古い順に表示します。')})[id]
  el('viewContent').textContent=dgText('読み込み中…')
  el('viewPage').textContent=''
  el('viewBack').hidden=el('viewMore').hidden=true
  if(id==='inbox'&&!dutyRoles.some(r=>r==='manage'||r==='audit')){
    el('viewHint').textContent=documentAlerts.inboxLabel
    el('viewContent').replaceChildren()
    return
  }
  if(id==='decisions'&&documentOnly()){
    el('viewHint').textContent=dgText('文書の改訂案を確認できます。')
    el('viewContent').replaceChildren()
    return
  }
  try{
    const data=await api('/'+selected+'/views/'+id+'?page='+n)
    if(generation!==readerGeneration)return
    if(id==='issues')observeIssues(data.listStamp)
    renderView(id,data)
    el('viewBack').hidden=!n
    el('viewMore').hidden=!data.more
    if(n||data.more)el('viewPage').textContent=(n+1)+dgText(' ページ')
  }catch(error){
    if(generation===readerGeneration)el('viewContent').textContent=error.message||dgText('取得できませんでした。')
  }
}
el('viewRefresh').onclick=()=>openReader(readerView,readerPage)
el('viewBack').onclick=()=>openReader(readerView,readerPage-1)
el('viewMore').onclick=()=>openReader(readerView,readerPage+1)
