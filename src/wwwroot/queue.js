'use strict'
const queuePath=()=>recipePath()+'/'+playConfig.target.version+'/queue'
const pendingKey=()=>el('user').textContent+queuePath()
const queueLabels={investigating:dgText('AI調査中'),waiting:dgText('端末での実行待ち'),active:dgText('実行中'),stopping:dgText('取消要求済み・停止確認待ち'),
  blocked:dgText('解放確認待ち・再割当停止中'),expired:dgText('期限切れ'),restored:dgText('復元により停止'),revoked:dgText('権限失効'),
  cancelled:dgText('取消済み'),completed:dgText('完了'),failed:dgText('失敗'),preparing:dgText('準備'),playing:dgText('再生'),diagnosing:dgText('診断'),
  collecting:dgText('回収'),cleanup:dgText('後処理'),finished:dgText('終了'),running:dgText('実行中'),unknown:dgText('未確認'),restoreFailed:dgText('初期化失敗'),
  pending:dgText('未完了'),missing:dgText('欠落'),collected:dgText('回収済み'),released:dgText('解放済み'),...verdictNames}
let shownBatch,batchNumber
function traceLocation(trace){
  return dgText('{file} {line} 行').replace('{file}',trace.symbolDigest?'Original/Draft.cs':'Program.cs').replace('{line}',trace.line)
}
function diagnosis(agent,r){
  const panel=node('section','')
  panel.className='diagnosis'
  panel.append(node('strong',dgText('AI調査 ／ ')+agent.model),node('small',dgText('モデル版 ')+agent.digest.slice(0,12)))
  const report=r.report
  if(!report){
    panel.append(node('p',r.phase==='investigating'?dgText('観測結果を解析中'):
      ['cleanup','finished'].includes(r.phase)?dgText('調査報告なし。実行状況を確認してください。'):dgText('診断データの取得待ち')))
  }else if(report.status!=='reported'){
    panel.append(node('p',dgText('調査報告なし ／ ')+({timeout:dgText('時間切れ'),changed:dgText('モデルの版が変更されました'),
      invalid:dgText('応答形式を確認できません'),unavailable:dgText('Ollamaに接続できません')})[report.status]))
  }else{
    const link=node('a',dgText('手順1の例外とスタックを見る'))
    link.href='#trace-'+r.id
    panel.append(link)
    for(const [label,value] of [[dgText('原因の仮説'),report.hypothesis],[dgText('未確認事項'),report.unknown],[dgText('次の検証案'),report.nextCheck]])
      panel.append(node('strong',label),node('p',value))
    panel.append(node('small',dgText('追加操作 ／ 観測の解析のみ。提案した検証は未実施です。')))
  }
  return panel
}
function estimateQueue(){
  const r=playConfig.target.recipe
  el('estimate').textContent=dgText('実行時間の上限 ')+r.timeoutSeconds*Number(el('attempts').value)+
    dgText(' 秒 ／ 同時実行 1 件 ／ 課金 0 円 ／ ')+
    (playConfig.fixture&&r.environment.recording?dgText('無音録画は各30秒まで ／ 動画転送・保存は合計最大 ')+el('attempts').value+' MiB':dgText('録画なし'))+
    (r.safeRepeat?'':dgText(' ／ 連続実行の許可なし'))
}
function showQueue({batch,total=batch?.number,number=batch?.number,movies=[],waitingFor}){
  stopTracking()
  closeMovies()
  shownBatch=batch
  batchNumber=number
  const active=activeBatch(batch)
  el('olderBatch').disabled=!(number>1)
  el('newerBatch').disabled=!(number<total)
  el('cancelBatch').hidden=!canRun()||batch?.actor!==el('user').textContent||!['waiting','active'].includes(batch?.state)
  updateControls()
  trackBatch(batch,active,waitingFor)
  markHistoryChanged()
  const box=el('batchInfo')
  box.replaceChildren()
  if(!batch){box.textContent=dgText('まだ予約はありません。');return}
  box.append(node('strong',(number?number+' / '+total+dgText(' 群　'):'')+queueLabels[batch.state]+'　'+batch.runs.length+' / '+batch.request.count+dgText(' 回')),
    node('p',batch.actor+dgText(' ／ 受付 ')+new Date(batch.created).toLocaleString()+dgText(' ／ 期限 ')+new Date(batch.expires).toLocaleString()),
    node('small',dgText('試行群 ')+batch.id))
  box.append(node('p',modeName(batch.request)+' ／ '+(batch.deviceName||dgText('対応端末に自動割当'))+
    (batch.request.baseline?dgText(' ／ 修正前 v')+batch.request.baseline+' → v'+batch.version:'')))
  if(batch.agent)box.append(node('p',dgText('調査先 ／ ')+batch.agent.model+dgText(' ・ 端末 ')+batch.agentDevice))
  for(const [i,r] of batch.runs.entries()){
    box.append(node('p',(i+1)+dgText(' 回目　')+queueLabels[r.phase]+dgText(' ／ 実行 ')+queueLabels[r.execution]+
      ' ／ '+queueLabels[r.verdict]+dgText(' ／ 回収 ')+queueLabels[r.collection]+dgText(' ／ 後処理 ')+queueLabels[r.cleanup]),
      node('small',dgText('実行 ')+r.id+(r.deviceId?dgText(' ／ 端末 ')+r.deviceId:'')))
    if(r.trace){
      const fact=node('p',dgText('手順1 ／ 保存時に System.InvalidOperationException ／ ')+traceLocation(r.trace)+dgText(' ／ title は空文字'))
      fact.id='trace-'+r.id
      fact.tabIndex=-1
      box.append(fact,node('pre',r.trace.frames.join('\n')))
    }
    if(batch.agent)box.append(diagnosis(batch.agent,r))
    const movie=movies.find(m=>m.id===r.id)
    if(movie)box.append(moviePanel(batch.id,movie))
  }
}
el('attempts').onchange=estimateQueue
el('olderBatch').onclick=()=>run(()=>getQueue(batchNumber-1))
el('newerBatch').onclick=()=>run(()=>getQueue(batchNumber+1))
el('latestBatch').onclick=()=>run(async()=>{await getQueue(null,true);await refreshRegressions()})
el('enqueue').onclick=()=>run(submitReplay)
async function submitReplay(){
  const key=pendingKey(), path=queuePath()
  const pending=JSON.parse(sessionStorage.getItem(key))
  const count=Number(el('attempts').value)
  const agentId=el('playMode').value==='ai'?el('agent').value:null
  const deviceId=el('playDevice').value||null
  const baseline=el('playMode').value==='verify'?Number(el('baseline').value):null
  if(pending && ((pending.deviceId??null)!==deviceId || (pending.baseline??null)!==baseline))
    throw Error(dgText('前回の受付が未確認です。再生先と修正前の版を確認してください。'))
  if(pending && (pending.agentId??null)!==agentId)throw Error(dgText('受付が未確認です。「最新を取得」で前回の調査先を確認してください。'))
  if(pending && pending.count!==count)
    throw Error(dgText('前回の受付が未確認です。試行回数を ')+pending.count+dgText(' 回に戻して再確認してください。'))
  const body=pending||{count,agentId,deviceId,baseline,digest:playConfig.target.digest,requestId:crypto.randomUUID()}
  sessionStorage.setItem(key,JSON.stringify(body))
  try{
    const batch=await api(path,'POST',body)
    showQueue({batch})
    sessionStorage.removeItem(key)
  }catch(error){
    if(error.status){sessionStorage.removeItem(key);throw error}
    if(!token) throw error
    try{
      showQueue(await api(path+'?requestId='+body.requestId))
      sessionStorage.removeItem(key)
    }catch{throw Error(dgText('受付を確認できません。同じ回数で再度押すと、同じ要求 ID で確認します。'))}
  }
  moveFocus(el('playStatus'))
  return dgText('受付結果を確認しました。')
}
el('cancelBatch').onclick=()=>run(async()=>{
  const batch=await api(queuePath()+'/'+shownBatch.id+'/cancel','POST')
  await getQueue(batch.number)
  moveFocus(el('playStatus'))
  return queueLabels[batch.state]
})
