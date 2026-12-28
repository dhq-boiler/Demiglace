'use strict'
let visibleOrder=null
const workStates={none:'まだ委託はありません',waiting:'着手待ち',active:'作業中',stopping:'中断確認待ち',
  cancelled:'中断済み',expired:'期限切れ',revoked:'委任失効',quota_exceeded:'上限到達',
  submitted:'提出済み・独立判定前',blocked:'要照合'}
const stopLabels={policy_changed:'権限・委任条件が変更されました。停止確認後に再計画してください',evidence_missing:'提出物または自己試験の証拠が不足しています',lease_lost:'実装担当との通信が途切れました',mandate_changed:'要件の版または議決が変わりました',
  isolation_denied:'提出範囲を確認してください',dependency:'先行課題が未完了です',restored:'復元後の照合が必要です',
  cancelled:'中断要求',expired:'期限切れ',revoked:'担当の変更または失効',attempt_limit:'試行回数の上限',
  quota_exceeded:'利用枠の上限',storage_limit:'保存容量の上限'}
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
  el('workState').textContent=workStates[w.state]||'状態不明'
  el('workSummary').replaceChildren()
  el('workCancel').hidden=!['waiting','active'].includes(w.state)
  if(w.state==='none')return
  const line=text=>row('workSummary',text)
  line('作業ID　'+w.wbs+' ／ 課題 v'+w.revision+' ／ 委託 v'+w.version)
  line('期限　'+new Date(w.deadline).toLocaleString('ja-JP')+' ／ 見積 '+w.estimateSeconds+'秒')
  line('試行 '+w.attempts+'/'+w.maxAttempts+' ／ 呼出 '+w.calls+'/'+w.maxCalls+
    ' ／ トークン '+w.tokens+'/'+w.maxTokens+' ／ 推定 '+w.yen+'/'+w.maxYen+'円')
  if(w.stopReason)line((stopLabels[w.stopReason]||w.stopReason)+(w.reason?' ／ '+w.reason:''))
  if(w.state==='blocked')line('実行結果が不明です。変更と外部操作の記録を照合し、再実行は保留してください。')
  w.tasks.forEach((task,i)=>line((i<w.done?'完了　':'未完了　')+(i+1)+'　'+task))
  if(w.submission)line('自己テスト付き提出 ／ SHA-256 '+w.submission.artifactDigest)
}
const workUrl=()=>issueRoot()+'/'+current.id+'/work'
el('workRefresh').onclick=()=>run(async()=>{
  const w=await api(workUrl())
  if(w.id!==visibleOrder?.id)el('workCancel').reset()
  showWork(w)
})
form('workCancel',async()=>{
  const w=visibleOrder
  if(!w||w.issue!==current.id)throw Error('委託状況を更新してください。')
  showWork(await api(workUrl()+'/cancel','POST',{order:w.id,version:w.version,
    reason:el('workCancel').elements.reason.value}))
  el('workCancel').reset()
  await refreshDashboard()
  moveFocus(el('workRefresh'))
  return '中断要求を記録しました。委託状況で停止を確認してください。'
})
