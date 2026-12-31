'use strict'
let chosenDuty='',dutyRoles=[]
const dutyHome={pm:'specDoc',po:'specDoc',read:'issues',write:'issues',run:'issues',approve:'issues',environment:'devices',manage:'admin',audit:'journal',legislate:'chamber'}
const dutyTitles={pm:dgText('プロジェクトマネージャー（PM）'),po:dgText('プロダクトオーナー（PO）'),read:dgText('課題閲覧'),write:dgText('課題登録'),run:dgText('再現実行'),approve:dgText('検証'),environment:dgText('環境管理'),manage:dgText('メンバー管理'),audit:dgText('システム監査'),legislate:dgText('要件審議')}
function issueDesk(roles){
  const jobs=roles.filter(r=>['write','run','approve'].includes(r))
  if(jobs.length===1){
    if(jobs[0]==='approve')return {title:dgText('検証する課題'),state:'review'}
    if(jobs[0]==='run')return {title:dgText('再現・調査する課題'),state:'working'}
    return {title:dgText('課題の登録・編集'),state:''}
  }
  return {title:dgText('課題一覧'),state:''}
}
function dutyAccess(roles){
  const has=r=>roles.includes(r),views={projectHub:systemAdmin?dgText('全体の一覧・新規作成'):dgText('参加先の切り替え・招待の承諾')}
  if(roles.length)for(const id of Object.keys(documentPages)){
    const approver=['pm','po'].filter(has).map(r=>r.toUpperCase()).join('・')
    views[id]=has('audit')?dgText('閲覧のみ ・ 現行版と発議履歴'):dgText('閲覧・発議')+(approver?' ／ '+approver+dgText(' として承認・却下'):'')
  }
  if(roles.length)views.charter=has('manage')?dgText('憲法の制定・改正、状態遷移図の編集'):
    canViewFlow(roles)?dgText('閲覧のみ ・ 憲法の履歴と状態遷移図'):dgText('閲覧のみ ・ 憲法と改正履歴')
  if(has('manage')||has('legislate'))views.decisions=[has('manage')&&dgText('改善依頼の確認'),has('legislate')&&dgText('議決・異議の審議')].filter(Boolean).join('、')
  if(has('pm')||has('po'))views.decisions=[views.decisions,dgText('文書の改訂案を確認')].filter(Boolean).join('、')
  if(has('legislate'))views.chamber=dgText('要件の提案・改正、指定された議案への投票')
  if(has('audit'))views.journal=dgText('権限変更・操作履歴の閲覧と出力')
  if(roles.some(r=>['read','write','run','approve'].includes(r))){
    views.records=recordDesk.description
    views.operations=operationsDesk.description(has('write'))
    const tasks=[has('write')&&dgText('登録・編集・タグ付け・確認依頼'),has('run')&&dgText('再現の実行・調査終了'),has('approve')&&dgText('検証・完了・差し戻し')].filter(Boolean)
    views.issues=tasks.join(' ／ ')||dgText('閲覧のみ ・ 課題と証跡を確認')
    views.reportTop=views.issues
    if(tasks.length||has('manage')||has('audit'))
      views.pulls=[has('write')&&dgText('起票・差分の確認'),has('run')&&dgText('検証結果の記録'),has('approve')&&dgText('変更依頼・承認'),has('manage')&&dgText('管理方式の設定')].filter(Boolean).join(' ／ ')||dgText('閲覧のみ ・ 統合履歴の確認')
    if(has('manage'))views.issues=[dgText('タグ管理'),...tasks].join(' ／ ')
    views.activity=[has('write')&&dgText('手順案の編集'),has('run')&&dgText('手順の確定・実測の記録')].filter(Boolean).join(' ／ ')||dgText('閲覧のみ ・ 手順と実測を確認')
    views.comments=has('write')?dgText('コメントと添付を追加'):dgText('閲覧のみ ・ 許可された添付を取得')
    views.playback=[has('run')&&dgText('再生・取消'),has('approve')&&dgText('比較結果を判定')].filter(Boolean).join(' ／ ')||dgText('閲覧のみ ・ 再生履歴と証跡を比較')
    views.inbox=dgText('自分宛ての通知を確認・既読にする')
    views.clients=dgText('連携キーの発行・失効 ／ ')+[dgText('課題閲覧'),has('run')&&dgText('再生'),has('write')&&dgText('証跡登録')].filter(Boolean).join('・')
  }
  if(has('environment')){
    views.devices=dgText('Windows 端末の登録と失効')
    views.protection=dgText('証跡の保護と保存期限の管理')
  }
  if(has('manage')||has('audit')){
    if(has('manage'))views.tagManager=dgText('ラベルと色の登録・変更・未使用タグの削除')
    views.cloud=has('manage')?dgText('クラウドの比較・見積を保存'):dgText('閲覧のみ ・ 見積根拠と履歴を確認')
    views.trialBudget=has('manage')&&has('run')?dgText('模擬予約・回収・精算'):dgText('閲覧のみ ・ 予約操作にはメンバー管理と実行が必要')
  }
  if(roles.some(r=>['read','write','run','approve','audit'].includes(r)))
    views.decisions??=dgText('閲覧のみ ・ 議決待ちと要件の充足状況')
  if(has('manage')||has('audit')){
    views.issues??=dgText('閲覧のみ ・ 課題の件名・状態・優先度')
    if(has('audit'))views.inbox=dgText('閲覧のみ ・ 自分宛ての通知履歴')
    views.clients??=dgText('閲覧のみ ・ 発行先・権限・有効期限')
  }
  if(roles.length&&!has('audit')){
    views.decisions??=dgText('文書の改訂案を確認')
    views.inbox??=documentAlerts.inboxLabel
  }
  if(has('audit')){
    views.protection=dgText('閲覧のみ ・ 保存方針・保護期限・削除状況')
    views.admin=dgText('閲覧のみ ・ 所属・担当・有効期限')
  }
  if(has('manage'))views.admin=dgText('招待・役割の変更・失効')
  views.personalSettings=settingsDesk.labels.personalGuide
  if(views.admin||views.clients||views.protection||has('po'))views.projectSettings=settingsDesk.labels.projectGuide
  return views
}
function operationGuide(id,roles,action){
  if(documentPages[id]||roles.length<2||!action||action.startsWith(dgText('閲覧のみ'))||id==='projectHub')return action
  if(id==='trialBudget')return dgText('メンバー管理＋再現実行 ｜ ')+action
  if(id==='clients')return dgText('連携キーの発行・失効 ｜ 課題閲覧')+
    (roles.includes('run')?dgText(' ／ 再現実行で再生'):'')+(roles.includes('write')?dgText(' ／ 課題登録で証跡登録'):'')
  const groups=new Map()
  if(id==='issues'&&roles.includes('manage')&&action.includes(dgText('タグ管理')))
    groups.set(dgText('タグ管理'),[dutyTitles.manage])
  for(const role of roles){
    const detail=dutyAccess([role])[id]
    if(!detail||detail.startsWith(dgText('閲覧のみ')))continue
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
    if(!access[id]||['projectHub','reportTop','personalSettings','projectSettings'].includes(id))continue
    const line=node('div','','dutyRow')
    line.append(node('strong',id==='issues'?issueDesk(roles).title:title),node('span',operationGuide(id,roles,access[id])))
    box.append(line)
  }
}
function clearDuty(){
  recordDesk.reset()
  prDesk.reset()
  resetReader()
  resetCharterPage()
  resetDocuments()
  documentAlerts.clear()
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
  el('duty').replaceChildren(new Option(dgText('すべての担当'),''),...all.map(r=>new Option(dutyTitles[r],r)))
  el('duty').value=chosenDuty
  el('mine').textContent=dgText('付与された役割 ／ ')+roles(grant)
  viewList(el('grantedViews'),all)
}
function describeDuty(id){
  const access=dutyAccess(dutyRoles)
  const name=dutyRoles.length===1?dutyTitles[dutyRoles[0]]:dgText('すべての担当')
  const action=id==='trialBudget'&&trialFrozen?dgText('閲覧のみ ・ 送信履歴の確認が必要です'):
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
  box.prepend(node('strong',selectedRoles.length?dgText('この役割で使える画面'):dgText('役割を選ぶと使える画面が表示されます')))
  if(audit||conflict)box.append(node('p',audit?dgText('監査人は業務操作と機密添付の閲覧を兼任できません。'):dgText('監査人を選ぶには、他の役割と機密許可を外してください。')))
  if(selectedRoles.includes('approve')&&selectedRoles.some(r=>r==='write'||r==='run'))
    box.append(node('p',selectedRoles.filter(r=>r==='write'||r==='run').map(r=>labels[r]).join('・')+
      dgText('と検証を兼任します。独立した確認が必要な場合は別のアカウントに検証を割り当ててください。'),'dutyWarning'))
}
el('roles').onchange=el('sensitive').onchange=previewRoles
