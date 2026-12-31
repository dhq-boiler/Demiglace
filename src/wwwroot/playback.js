'use strict'
let playConfig,trackId=0,pollTimer,clockTimer
const modeName=req=>req.agentId?dgText('再生してAIで調査'):req.baseline?dgText('修正を検証'):dgText('再生のみ')
const activeBatch=b=>b && ['waiting','active','stopping','blocked'].includes(b.state)
const playOptions=(version,baseline)=>recipePath()+'/playback'+(version?'?version='+version+(baseline?'&baseline='+baseline:''):'')
function announcePlayback(text){
  if(el('playUpdates').textContent!==text)el('playUpdates').textContent=text
}
function clearPlayback(){
  announcePlayback('')
  resetRegression()
  resetComparison()
  resetHistory()
  stopTracking()
  closeMovies()
  playConfig=shownBatch=null
  el('playback').hidden=true
  for(const id of ['playDevice','playVersion','agent','baseline','playBuild','capability','agentNote','stepInfo','playStatus'])el(id).replaceChildren()
}
function fillDevices(id=''){
  const picker=el('playDevice')
  const ai=el('playMode').value==='ai'
  const devices=playConfig.devices.filter(d=>!ai||d.agent)
  picker.replaceChildren()
  if(!ai)picker.add(new Option(playConfig.offscreen?dgText('画面外描画の端末を選択'):playConfig.kit?dgText('録画用の端末を選択'):dgText('対応端末に自動割当'),''))
  for(const d of devices)picker.add(new Option(d.name+' · '+d.id.slice(0,8),d.id))
  if(id && devices.some(d=>d.id===id))picker.value=id
  if(!picker.length)picker.add(new Option(dgText('登録AIのある端末なし'),''))
  picker.disabled=devices.length===0
  updateControls()
}
function updateControls(){
  const {target,fixture,devices,compatible,baselineHash}=playConfig
  const r=target.recipe
  const d=devices.find(x=>x.id===el('playDevice').value)
  const mode=el('playMode').value
  const ai=mode==='ai',verify=mode==='verify'
  const agent=ai && d?.agent
  el('agentRow').hidden=!ai
  el('agent').replaceChildren(new Option(agent?agent.model+' · '+agent.digest.slice(0,8):dgText('未登録'),agent?agent.id:''))
  el('agent').disabled=true
  el('baselineRow').hidden=!verify
  const note=ai&&!playConfig.supportsAgent?dgText('AI 調査は保存例外サンプルの不具合版で利用できます。'):ai?(agent?dgText('端末内のOllamaに保存操作・例外名・行番号・スタック・タイトルの空判定だけを渡します。'):
    dgText('保存例外サンプル用のAIを端末で登録し、端末・AIを更新してください。')):
    verify?(!el('baseline').value?dgText('修正前と修正後の確定版が必要です。'):
      compatible?dgText('修正前 ')+baselineHash.slice(0,12)+dgText(' → 修正後 ')+r.environment.buildHash.slice(0,12)+dgText(' ／ ビルド以外は同一です。'):
      dgText('ビルドだけを変更した確定版を選んでください。手順やテスト条件の変更は比較できません。')):dgText('AIへの送信なし。')
  const seen=d?(d.seen?dgText('最終通信 ')+localDate(d.seen):dgText('通信未確認')):devices.length?dgText('端末指定なし'):dgText('端末登録待ち')
  el('capability').textContent=r.environment.process+dgText(' ／ 必要な能力 ')+r.capabilities+' ／ '+seen
  const capture=playConfig.offscreen?(devices.length?dgText('合成画像を無音MP4に変換します。'):dgText('専用ランナーを登録して端末一覧を更新してください。')):
    dgText('指定端末で対象ウィンドウだけを無音MP4に録画します。')
  const kitNote=playConfig.kit?dgText('Windows Kit ／ {sample}。{hint}{capture}')
    .replace('{sample}',dgText(playConfig.sample)).replace('{hint}',kitHints[playConfig.kitVariant||'Original']).replace('{capture}',capture):null
  el('agentNote').textContent=(kitNote||(fixture?dgText('保存テストの')+dgText(playConfig.sample)+dgText('を操作し、判定・取得できたスタック')+(r.environment.recording?dgText('・対象窓の無音MP4'):'')+dgText('をサーバに返します。'):
    dgText('Windows端末では事前検査まで。ビルドとデータのハッシュを端末に渡し、検査結果を受け取ります。自動操作・録画は未対応です。')))+note
  el('enqueue').textContent=ai?dgText('▶ 再生してAIで調査'):verify?dgText('▶ 修正を検証'):dgText('▶ 再生を予約')
  el('enqueue').disabled=!!((playConfig.kit&&!d)||(ai&&!agent)||(verify&&!compatible)||(activeBatch(shownBatch)&&shownBatch.actor===el('user').textContent))
  el('repeatBatch').hidden=!canRun()||!shownBatch||!!activeBatch(shownBatch)
  el('rerun').hidden=el('repeatBatch').hidden||!shownBatch?.runs.length
  estimateQueue()
}
async function openPlayback(version){
  const config=await api(playOptions(version))
  clearPlayback()
  if(!config.latest)return
  playConfig=config
  el('comparison').hidden=config.latest<2
  const target=config.target, r=target.recipe
  el('playVersion').replaceChildren()
  el('baseline').replaceChildren()
  for(let n=config.latest;n>=1;n--){
    el('playVersion').add(new Option(dgText('確定版 ')+n,n))
    if(n<target.version)el('baseline').add(new Option(dgText('確定版 ')+n,n))
  }
  el('playVersion').value=target.version
  el('playBuild').textContent=(config.kit?dgText(config.sample)+' ／ ':'')+dgText('ビルド ')+r.environment.buildHash.slice(0,12)
  el('playBuild').title=r.environment.buildHash
  el('queueEntry').hidden=el('enqueue').hidden=el('refreshAgents').hidden=el('scopeBox').hidden=!canRun()
  el('playMode').value='play'
  const max=r.safeRepeat?Math.min(10,Math.floor(86400/r.timeoutSeconds)):1
  el('attempts').replaceChildren(...Array.from({length:max},(_,i)=>new Option((i+1)+dgText(' 回'),i+1)))
  fillDevices()
  el('playEmpty').hidden=true
  el('playback').hidden=false
  const pending=sessionStorage.getItem(pendingKey())
  await getQueue(null,true)
  if(config.latest>=2)await loadRegressions()
  if(pending && sessionStorage.getItem(pendingKey()))await restoreSettings(JSON.parse(pending))
}
async function configureMode(id){
  const version=playConfig.target.version
  if(el('playMode').value==='verify' && el('baseline').value){
    playConfig.compatible=false
    updateControls()
    playConfig=await api(playOptions(version,el('baseline').value))
  }
  fillDevices(id)
}
async function restoreSettings(req){
  const d=playConfig.devices.find(x=>req.agentId?x.agent?.id===req.agentId:x.id===req.deviceId)
  if((req.deviceId||req.agentId)&&!d)throw Error(dgText('元の端末またはAIが解除されています。端末・AIを更新してください。'))
  el('playMode').value=req.agentId?'ai':req.baseline?'verify':'play'
  if(req.baseline)el('baseline').value=req.baseline
  el('attempts').value=req.count
  await configureMode(d?.id)
}
el('playVersion').onchange=()=>run(async()=>{
  try{await openPlayback(Number(el('playVersion').value))}
  finally{if(playConfig)el('playVersion').value=playConfig.target.version}
})
el('playMode').onchange=el('baseline').onchange=()=>run(()=>configureMode(el('playDevice').value))
el('playDevice').onchange=updateControls
el('checkPublished').onclick=()=>run(async()=>{
  await openPlayback()
  if(!playConfig)return dgText('確定した再現手順はまだありません。')
  moveFocus(el('playVersion'))
  return dgText('確定版を取得しました。再生は開始していません。')
})
el('refreshAgents').onclick=()=>run(async()=>{
  playConfig=await api(playOptions(playConfig.target.version,el('baseline').value))
  fillDevices(el('playDevice').value)
  return dgText('再生先を更新しました。選択内容を確認してください。')
})
el('repeatBatch').onclick=()=>run(async()=>{
  await restoreSettings(previousSettings())
  return dgText('履歴の条件を設定しました。まだ予約していません。')
})

function previousSettings(){
  const req=shownBatch.request
  const deviceId=shownBatch.runs.at(-1)?.deviceId||req.deviceId
  return {...req,deviceId}
}
el('rerun').onclick=()=>run(async()=>{
  const req=previousSettings()
  await restoreSettings({...req,count:1})
  if(el('enqueue').disabled || req.digest!==playConfig.target.digest ||
     (req.deviceId && el('playDevice').value!==req.deviceId) ||
     (req.agentId && el('agent').value!==req.agentId))
    throw Error(dgText('端末・AI・手順版が一致しません。設定を更新してください。'))
  return submitReplay()
})

function stopTracking(){
  trackId++
  clearTimeout(pollTimer)
  clearInterval(clockTimer)
  el('syncWarning').hidden=true
}
function trackBatch(batch,active,waitingFor){
  el('progressBox').hidden=!batch
  if(!batch)return
  const last=batch.runs.at(-1)
  const waiting=batch.state==='waiting'
  const phase=waiting?'waiting':batch.state==='active'?last?.phase:batch.state
  const r=playConfig.target.recipe
  const step=r.steps[0]
  const reason={
    registration:dgText('Windows端末の登録を待っています。'),
    preflight:dgText('端末の事前検査を受信しました。自動実行には未対応です。'),
    kitSymbols:dgText('指定端末で診断用シンボルを確認できません。診断対応の Windows Kit を起動してください。別の端末を使う場合は予約を取り消して選び直してください。'),
    capacity:dgText('同時実行枠の解放を待っています。'),
    offline:dgText('直近2分に端末からの応答がありません。ランナーを確認してください。')
  }
  const detail={
    waiting:reason[waitingFor]||(playConfig.offscreen?dgText('指定した端末の画面外描画ランナーが予約を取得するまでお待ちください。'):playConfig.kit?dgText('指定した端末で')+playConfig.sample+dgText('に対応した Windows Kit ランナーを起動してください。'):playConfig.fixture?dgText('対応端末の取得待ちです。指定先で save-demo が待機中か確認してください。'):
      dgText('事前検査のみ対応しています。検査後も自動実行待ちのままです。')),
    preparing:dgText('初期状態を復元しています。'),
    playing:r.steps.length===1?dgText('手順 1 / 1　')+actionNames[step.action]+' ／ '+step.target:dgText('全 ')+r.steps.length+dgText(' 手順 ／ 現在の番号は未報告です。'),
    diagnosing:dgText('観測値を照合しています。'),investigating:dgText('診断結果から原因の仮説を作成しています。'),
    stopping:dgText('端末からの停止・解放報告を待っています。'),blocked:dgText('端末の解放が未確認です。再割当を停止しています。'),
    revoked:dgText('実行権限・端末・AIの登録を確認してください。'),expired:dgText('受付期限を過ぎました。')
  }
  const status=dgText('第')+batch.number+dgText('群 ／ ')+queueLabels[phase]+' ／ '+batch.runs.length+' / '+batch.request.count+dgText(' 回')+(detail[phase]?'　'+detail[phase]:'')
  const result=status+(!active && last && verdictNames[last.verdict]?dgText(' ／ 最終試行 ')+verdictNames[last.verdict]:'')
  if(el('playStatus').textContent!==result)el('playStatus').textContent=result
  announcePlayback(result)
  el('stepInfo').textContent=active?dgText('自動更新中 ・ 画面を閉じても予約は継続します。'):''
  el('remaining').textContent=''
  if(!active)return
  if(phase!=='blocked'){
    const end=waiting?Date.parse(batch.expires):Math.min(Date.parse(batch.expires),Date.parse(last.deadline))
    const tick=()=>{
      const sec=Math.max(0,Math.ceil((end-Date.now())/1000))
      el('remaining').textContent=(waiting?dgText('受付期限まで '):dgText('実行期限まで '))+(sec>=3600?Math.floor(sec/3600)+dgText('時間 '):'')+Math.floor(sec/60)%60+dgText('分 ')+sec%60+dgText('秒')
    }
    tick()
    clockTimer=setInterval(tick,1000)
  }
  const id=trackId,path=queuePath()+'?number='+batch.number
  async function poll(){
    if(id!==trackId)return
    if(!busy&&!document.hidden){
      try{
        const result=await api(path)
        if(id!==trackId)return
        if(!busy){
          const recovered=!el('syncWarning').hidden
          el('syncWarning').hidden=true
          const next=result.batch
          if(result.waitingFor!==waitingFor || next.state!==batch.state || next.runs.length!==batch.runs.length ||
             next.runs.at(-1)?.events.length!==last?.events.length){
            const lostFocus=el('batchInfo').contains(document.activeElement)||document.activeElement===el('cancelBatch')
            showQueue(result)
            if(lostFocus && (document.activeElement===document.body||el('cancelBatch').hidden))moveFocus(el('playStatus'))
            if(recovered)announcePlayback(dgText('通信が復旧しました。')+el('playStatus').textContent)
            if(!activeBatch(next))await refreshRegressions()
            return
          }
          if(recovered){
            el('stepInfo').textContent=dgText('通信が復旧しました。自動更新中です。')
            announcePlayback(dgText('通信が復旧しました。')+el('playStatus').textContent)
          }
        }
      }catch(error){
        if(id!==trackId)return
        if(error.status===403||error.status===404){clearPlayback();announcePlayback(dgText('実行状況を取得できません。課題と閲覧権限を確認してください。'));return}
        el('syncWarning').textContent=dgText('通信が途切れました。最後の確認結果を表示中です。自動で再接続します。')
        el('syncWarning').hidden=false
        el('stepInfo').textContent=dgText('再接続中 ／ 残り時間は推定です。')
        announcePlayback(el('syncWarning').textContent)
      }
    }
    pollTimer=setTimeout(poll,2500)
  }
  pollTimer=setTimeout(poll,2500)
}
async function getQueue(n,focus=false){
  const key=pendingKey(),pending=sessionStorage.getItem(key)
  if(!n && pending){
    try{
      const result=await api(queuePath()+'?requestId='+JSON.parse(pending).requestId)
      sessionStorage.removeItem(key)
      showQueue(result)
      return
    }catch(error){if(error.status!==404)throw error}
  }
  showQueue(await api(queuePath()+(n?'?number='+n:focus?'?focus=true':'')))
}
