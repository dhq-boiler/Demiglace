'use strict'
let chosenDuty='',dutyRoles=[]
const dutyHome={pm:'specDoc',po:'specDoc',read:'issues',write:'issues',run:'issues',approve:'issues',environment:'devices',manage:'admin',audit:'journal',legislate:'chamber'}
const dutyTitles={pm:'プロジェクトマネージャー（PM）',po:'プロダクトオーナー（PO）',read:'課題閲覧',write:'課題登録',run:'再現実行',approve:'検証',environment:'環境管理',manage:'メンバー管理',audit:'システム監査',legislate:'要件審議'}
function issueDesk(roles){
  const jobs=roles.filter(r=>['write','run','approve'].includes(r))
  if(jobs.length===1){
    if(jobs[0]==='approve')return {title:'検証する課題',state:'review'}
    if(jobs[0]==='run')return {title:'再現・調査する課題',state:'working'}
    return {title:'課題の登録・編集',state:''}
  }
  return {title:'課題一覧',state:''}
}
function dutyAccess(roles){
  const has=r=>roles.includes(r),views={projectHub:systemAdmin?'全体の一覧・新規作成':'参加先の切り替え・招待の承諾'}
  if(roles.length)for(const id of Object.keys(documentPages)){
    const approver=['pm','po'].filter(has).map(r=>r.toUpperCase()).join('・')
    views[id]=has('audit')?'閲覧のみ ・ 現行版と発議履歴':'閲覧・発議'+(approver?' ／ '+approver+' として承認・却下':'')
  }
  if(roles.length)views.charter=has('manage')?'憲法の制定・改正、状態遷移図の編集':
    canViewFlow(roles)?'閲覧のみ ・ 憲法の履歴と状態遷移図':'閲覧のみ ・ 憲法と改正履歴'
  if(has('manage')||has('legislate'))views.decisions=[has('manage')&&'改善依頼の確認',has('legislate')&&'議決・異議の審議'].filter(Boolean).join('、')
  if(has('pm')||has('po'))views.decisions=[views.decisions,'文書の改訂案を確認'].filter(Boolean).join('、')
  if(has('legislate'))views.chamber='要件の提案・改正、指定された議案への投票'
  if(has('audit'))views.journal='権限変更・操作履歴の閲覧と出力'
  if(roles.some(r=>['read','write','run','approve'].includes(r))){
    const tasks=[has('write')&&'登録・編集・タグ付け・確認依頼',has('run')&&'再現の実行・調査終了',has('approve')&&'検証・完了・差し戻し'].filter(Boolean)
    views.issues=tasks.join(' ／ ')||'閲覧のみ ・ 課題と証跡を確認'
    views.reportTop=views.issues
    if(tasks.length||has('manage')||has('audit'))
      views.pulls=[has('write')&&'起票・差分の確認',has('run')&&'検証結果の記録',has('approve')&&'変更依頼・承認',has('manage')&&'管理方式の設定'].filter(Boolean).join(' ／ ')||'閲覧のみ ・ 統合履歴の確認'
    if(has('manage'))views.issues=['タグ管理',...tasks].join(' ／ ')
    views.activity=[has('write')&&'手順案の編集',has('run')&&'手順の確定・実測の記録'].filter(Boolean).join(' ／ ')||'閲覧のみ ・ 手順と実測を確認'
    views.comments=has('write')?'コメントと添付を追加':'閲覧のみ ・ 許可された添付を取得'
    views.playback=[has('run')&&'再生・取消',has('approve')&&'比較結果を判定'].filter(Boolean).join(' ／ ')||'閲覧のみ ・ 再生履歴と証跡を比較'
    views.inbox='自分宛ての通知を確認・既読にする'
    views.clients='連携キーの発行・失効 ／ '+['課題閲覧',has('run')&&'再生',has('write')&&'証跡登録'].filter(Boolean).join('・')
  }
  if(has('environment')){
    views.devices='Windows 端末の登録と失効'
    views.protection='証跡の保護と保存期限の管理'
  }
  if(has('manage')||has('audit')){
    if(has('manage'))views.tagManager='ラベルと色の登録・変更・未使用タグの削除'
    views.cloud=has('manage')?'クラウドの比較・見積を保存':'閲覧のみ ・ 見積根拠と履歴を確認'
    views.trialBudget=has('manage')&&has('run')?'模擬予約・回収・精算':'閲覧のみ ・ 予約操作にはメンバー管理と実行が必要'
  }
  if(roles.some(r=>['read','write','run','approve','audit'].includes(r)))
    views.decisions??='閲覧のみ ・ 議決待ちと要件の充足状況'
  if(has('manage')||has('audit')){
    views.issues??='閲覧のみ ・ 課題の件名・状態・優先度'
    views.inbox??='閲覧のみ ・ 自分宛ての通知履歴'
    views.clients??='閲覧のみ ・ 発行先・権限・有効期限'
  }
  if(has('audit')){
    views.protection='閲覧のみ ・ 保存方針・保護期限・削除状況'
    views.admin='閲覧のみ ・ 所属・担当・有効期限'
  }
  if(has('manage'))views.admin='招待・役割の変更・失効'
  return views
}
function operationGuide(id,roles,action){
  if(documentPages[id]||roles.length<2||!action||action.startsWith('閲覧のみ')||id==='projectHub')return action
  if(id==='trialBudget')return 'メンバー管理＋再現実行 ｜ '+action
  if(id==='clients')return '連携キーの発行・失効 ｜ 課題閲覧'+
    (roles.includes('run')?' ／ 再現実行で再生':'')+(roles.includes('write')?' ／ 課題登録で証跡登録':'')
  const groups=new Map()
  if(id==='issues'&&roles.includes('manage')&&action.includes('タグ管理'))
    groups.set('タグ管理',[dutyTitles.manage])
  for(const role of roles){
    const detail=dutyAccess([role])[id]
    if(!detail||detail.startsWith('閲覧のみ'))continue
    if(!groups.has(detail))groups.set(detail,[])
    groups.get(detail).push(dutyTitles[role])
  }
  if(groups.size===1&&groups.get(action)?.length>1)return action
  return [...groups].map(([detail,names])=>names.join('・')+' ｜ '+detail).join('\n')||action
}
function viewList(box,roles){
  const access=dutyAccess(roles)
  box.replaceChildren()
  for(const [id,title] of railItems){
    if(!access[id]||['projectHub','reportTop'].includes(id))continue
    const line=node('div','','dutyRow')
    line.append(node('strong',id==='issues'?issueDesk(roles).title:title),node('span',operationGuide(id,roles,access[id])))
    box.append(line)
  }
}
function clearDuty(){
  prDesk.reset()
  resetReader()
  resetCharterPage()
  resetDocuments()
  resetDocumentTask()
  el('projectRole').textContent=''
  chosenDuty=''
  dutyRoles=[]
  el('duty').replaceChildren()
  el('dutyPicker').hidden=true
  el('myRoles').open=false
  for(const id of ['mine','grantedViews','dutyName','dutyAction','rolePreview'])el(id).replaceChildren()
}
function setDuty(grant,requested){
  const all=grant.roles
  el('projectRole').textContent=profileName(all)
  chosenDuty=all.length>1 && all.includes(requested)?requested:''
  dutyRoles=chosenDuty?[chosenDuty]:all
  el('dutyPicker').hidden=all.length<2
  el('duty').replaceChildren(new Option('すべての担当',''),...all.map(r=>new Option(dutyTitles[r],r)))
  el('duty').value=chosenDuty
  el('mine').textContent='付与された役割 ／ '+roles(grant)
  viewList(el('grantedViews'),all)
}
function describeDuty(id){
  const access=dutyAccess(dutyRoles)
  const name=dutyRoles.length===1?dutyTitles[dutyRoles[0]]:'すべての担当'
  const action=id==='trialBudget'&&trialFrozen?'閲覧のみ ・ 送信履歴の確認が必要です':
    operationGuide(id,dutyRoles,access[id]||'')
  if(el('dutyName').textContent!==name)el('dutyName').textContent=name
  if(el('dutyAction').textContent!==action)el('dutyAction').textContent=action
  const allowed=new Set(allowedPages().map(([key])=>key))
  for(const a of el('shortcuts').children)a.hidden=!allowed.has(a.hash==='#query'?'issues':'reportTop')
}
el('duty').onchange=()=>{
  const next=el('duty').value
  el('duty').value=chosenDuty
  run(async()=>{
    await refresh(selected,next)
    if(chosenDuty===next)nextFocus=el('heading')
  })
}
function previewRoles(){
  const boxes=[...el('roles').querySelectorAll('input')]
  const selectedRoles=boxes.filter(b=>b.checked).map(b=>b.value)
  syncProfile(selectedRoles)
  const audit=selectedRoles.includes('audit')
  const sensitive=[...el('sensitive').querySelectorAll('input')]
  const conflict=selectedRoles.some(r=>r!=='audit')||sensitive.some(b=>b.checked)
  for(const b of boxes)b.disabled=b.value==='audit'?conflict:audit
  el('sensitive').disabled=audit
  const box=el('rolePreview')
  viewList(box,selectedRoles)
  box.prepend(node('strong',selectedRoles.length?'この役割で使える画面':'役割を選ぶと使える画面が表示されます'))
  if(audit||conflict)box.append(node('p',audit?'監査人は業務操作と機密添付の閲覧を兼任できません。':'監査人を選ぶには、他の役割と機密許可を外してください。'))
  if(selectedRoles.includes('approve')&&selectedRoles.some(r=>r==='write'||r==='run'))
    box.append(node('p',selectedRoles.filter(r=>r==='write'||r==='run').map(r=>labels[r]).join('・')+
      'と検証を兼任します。独立した確認が必要な場合は別のアカウントに検証を割り当ててください。','dutyWarning'))
}
el('roles').onchange=el('sensitive').onchange=previewRoles
