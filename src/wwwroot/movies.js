'use strict'
const movieReasons={
  pending:'録画の結果待ち',disabled:'録画なし ／ 手順で無効',absent:'録画なし ／ 端末からの受領なし',
  capture:'録画なし ／ 対象画面を取得できませんでした',unavailable:'録画なし ／ 録画環境を確認してください',
  encode:'保存失敗 ／ MP4の変換・検査に失敗',upload:'保存失敗 ／ 転送エラー',
  quota:'保存失敗 ／ プロジェクトの容量不足',size:'保存失敗 ／ 1 MiB の上限超過',
  gap:'対象画面の更新が途切れました',interrupted:'実行が中断されました',limit:'30秒の上限に到達しました'
}
function closeMovies(box=el('batchInfo')){
  for(const video of box.querySelectorAll('video')){
    video.pause()
    URL.revokeObjectURL(video.src)
    video.removeAttribute('src')
    video.load()
  }
  box.replaceChildren()
}
function moviePanel(batch,m){
  const panel=node('section','','movie')
  if(m.offscreen)panel.append(node('strong','画面外描画 ／ 合成画面の動画'))
  const reason=movieReasons[m.reason]
  if(!m.durationMs){
    panel.append(node('strong',reason||'録画なし'))
    return panel
  }
  const state=m.deletedAt?'削除済み':m.expired?'保存期限切れ':m.deleted?'削除待ち':
    m.unreadable?'録画の原本を確認できません':reason?'部分録画 ／ '+reason:'録画済み'
  panel.append(node('strong',m.offscreen && state==='録画済み'?'動画保存済み':state))
  if(m.deletionReason)panel.append(node('p','削除理由　'+m.deletionReason))
  const protectedNow=m.protectUntil && Date.parse(m.protectUntil)>Date.now()
  panel.append(node('p','無音 MP4 ／ '+(m.durationMs/1000).toFixed(2)+' 秒 ／ '+
    (m.expires?'保存期限 '+localDate(m.expires):'期限なし')+
    (protectedNow?' ／ 保護期限 '+localDate(m.protectUntil):'')))
  if(m.file)panel.append(node('small','証跡 ID　'+m.file))
  if(!m.available){
    if(m.unreadable)panel.append(node('p','管理者に証跡 ID を伝え、保管先の確認を依頼してください。'))
    else if(!m.deleted&&!m.expired)panel.append(node('p','視聴には機密録画の閲覧許可が必要です。'))
    return panel
  }
  const path=queuePath()+'/'+batch+'/runs/'+m.id+'/video'
  const controls=node('div','','line')
  const open=button(m.offscreen?'合成動画を見る':'録画を見る',()=>run(()=>panel.openRecording(true)))
  panel.openRecording=async autoplay=>{
    const blob=await api(path,'GET',undefined,true)
    if(!panel.isConnected)return
    const player=node('video','')
    player.controls=true
    if(m.stepMs!=null)player.dataset.stepMs=m.stepMs
    player.playsInline=true
    player.muted=true
    player.setAttribute('aria-label',m.offscreen?'画面外描画の合成動画（無音）':'再現映像（無音）')
    player.src=URL.createObjectURL(blob)
    const cue=node('p','操作前')
    cue.setAttribute('aria-live','polite')
    const close=button(m.offscreen?'合成動画を閉じる':'録画を閉じる',()=>{
      player.pause()
      URL.revokeObjectURL(player.src)
      player.removeAttribute('src')
      player.load()
      player.remove()
      cue.remove()
      controls.replaceChildren(open)
      open.focus()
    })
    controls.replaceChildren(close)
    if(m.stepMs!=null){
      const step=m.stepMs/1000
      const seek=button('手順 1　保存へ移動（'+step.toFixed(2)+' 秒）',()=>{
        player.currentTime=step
        player.focus()
      })
      player.ontimeupdate=()=>{
        const text=player.currentTime>=step?'手順 1 ／ 保存を実行':'操作前'
        if(cue.textContent!==text)cue.textContent=text
      }
      controls.prepend(seek)
    }else cue.textContent='操作時刻の記録なし'
    player.onerror=()=>{cue.textContent='再生できません。閉じてから最新の記録を取得してください。'}
    panel.insertBefore(player,controls)
    panel.insertBefore(cue,controls)
    if(!autoplay)return player
    moveFocus(player)
    try{await player.play()}catch{return 'プレーヤーの再生ボタンで視聴してください。'}
  }
  controls.append(open)
  panel.append(controls)
  return panel
}
