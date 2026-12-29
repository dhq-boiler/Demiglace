'use strict'
let visibleOrder=null
const workStates={none:dgText('まだ委託はありません'),waiting:dgText('着手待ち'),active:dgText('作業中'),stopping:dgText('中断確認待ち'),
  cancelled:dgText('中断済み'),expired:dgText('期限切れ'),revoked:dgText('委任失効'),quota_exceeded:dgText('上限到達'),
  submitted:dgText('提出済み・独立判定前'),blocked:dgText('要照合')}
const stopLabels={policy_changed:dgText('権限・委任条件が変更されました。停止確認後に再計画してください'),evidence_missing:dgText('提出物または自己テストの証拠が不足しています'),lease_lost:dgText('実装担当との通信が途切れました'),mandate_changed:dgText('要件の版または議決が変わりました'),
  isolation_denied:dgText('提出範囲を確認してください'),dependency:dgText('先行課題が未完了です'),restored:dgText('復元後の照合が必要です'),
  cancelled:dgText('中断要求'),expired:dgText('期限切れ'),revoked:dgText('担当の変更または失効'),attempt_limit:dgText('試行回数の上限'),
  quota_exceeded:dgText('利用枠の上限'),storage_limit:dgText('保存容量の上限')}
function resetWork(show=false){
  visibleOrder=null
  el('workPanel').hidden=!show
  el('workPanel').open=false
  el('workSummary').replaceChildren()
  el('workState').textContent=''
  el('workCancel').hidden=true
  el('workCancel').reset()
}
function showWork(w){
  visibleOrder=w
  el('workState').textContent=workStates[w.state]||dgText('状態不明')
  el('workSummary').replaceChildren()
  el('workCancel').hidden=!['waiting','active'].includes(w.state)
  if(w.state==='none')return
  const line=text=>row('workSummary',text)
  line(dgText('作業ID　')+w.wbs+dgText(' ／ 課題 v')+w.revision+dgText(' ／ 委託 v')+w.version)
  line(dgText('期限　')+new Date(w.deadline).toLocaleString(dgPreferences.locale)+dgText(' ／ 見積 ')+w.estimateSeconds+dgText('秒'))
  line(dgText('試行 ')+w.attempts+'/'+w.maxAttempts+dgText(' ／ 呼出 ')+w.calls+'/'+w.maxCalls+
    dgText(' ／ トークン ')+w.tokens+'/'+w.maxTokens+dgText(' ／ 推定 ')+w.yen+'/'+w.maxYen+dgText('円'))
  if(w.stopReason)line((stopLabels[w.stopReason]||w.stopReason)+(w.reason?' ／ '+w.reason:''))
  if(w.state==='blocked')line(dgText('実行結果が不明です。変更と外部操作の記録を照合し、再実行は保留してください。'))
  w.tasks.forEach((task,i)=>line((i<w.done?dgText('完了　'):dgText('未完了　'))+(i+1)+'　'+task))
  if(w.submission)line(dgText('自己テスト付き提出 ／ SHA-256 ')+w.submission.artifactDigest)
}
const workUrl=()=>issueRoot()+'/'+current.id+'/work'
el('workRefresh').onclick=()=>run(async()=>{
  const w=await api(workUrl())
  if(w.id!==visibleOrder?.id)el('workCancel').reset()
  showWork(w)
})
form('workCancel',async()=>{
  const w=visibleOrder
  if(!w||w.issue!==current.id)throw Error(dgText('委託状況を更新してください。'))
  showWork(await api(workUrl()+'/cancel','POST',{order:w.id,version:w.version,
    reason:el('workCancel').elements.reason.value}))
  el('workCancel').reset()
  await refreshDashboard()
  moveFocus(el('workRefresh'))
  return dgText('中断要求を記録しました。委託状況で停止を確認してください。')
})
