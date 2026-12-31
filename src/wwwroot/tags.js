'use strict'
let tagMap=new Map(), tagRevision=0, editingTag=null, canTriage, triageState, autoTriage=false

function resetTagForm(tag){
  editingTag=tag?.id||null
  el('tagForm').reset()
  el('tagSave').textContent=tag?dgText('変更を保存'):dgText('タグを追加')
  el('tagCancel').hidden=!tag
  if(tag){
    el('tagLabel').value=tag.label
    el('tagColor').value=tag.color
    el('tagLabel').focus()
  }
}
function resetTags(){
  tagMap.clear()
  triageSettings.reset()
  canTriage=triageState=undefined
  autoTriage=false
  initialTagJob=null
  tagRevision=0
  resetTagForm()
  el('tagManager').hidden=true
  el('manageTags').hidden=true
  for(const id of ['tagList','tagFilter','tagChoices'])el(id).replaceChildren()
}
function tagBadges(ids){
  const group=node('div','','tagGroup')
  for(const id of ids)if(tagMap.has(id))group.append(tagChip(tagMap.get(id)))
  if(!group.childElementCount)group.append(node('span',dgText('タグ未設定'),'tagEmpty'))
  return group
}
function checkedTags(){
  return Array.from(el('tagChoices').querySelectorAll('input:checked'),x=>x.value)
}
function triageDisclosure(){
  return dgText('安全検査を通った新規課題の件名・本文・種別とタグ候補だけを、初回の分類用に一度だけCodexに送信します。')
}
function drawTagJob(box){
  if(!current){
    if(autoTriage)box.append(node('span',triageDisclosure(),'triageHint'))
    return
  }
  const job=initialTagJob
  if(!job)return
  const states={
    queued:'自動分類の開始待ち',claimed:'トリアージAIが確認中',applied:'トリアージAIが初回タグを設定済み',
    unsafe:'安全検査で保留。AIに送信していません。',changed:'課題またはタグ候補の変更により自動分類を中止しました。',
    hidden:'公開状態または投稿制限により自動分類を中止しました。',full:'待機件数が上限に達しています。',
    stopped:'自動化の停止により分類を中止しました。',revoked:'自動分類の登録が失効しました。',
    expired:'自動分類の期限が切れました。',uncertain:'AIが分類を保留しました。担当者の確認が必要です。',
    failed:'自動分類に失敗しました。再送せず、担当者の確認を待ちます。',
    interrupted:'自動分類が中断しました。再送せず、担当者の確認を待ちます。'
  }
  const message=node('span',dgText(states[job.state]||'分類状況を取得できません。'),'triageHint')
  message.id='initialTagStatus'
  message.setAttribute('role','status')
  box.append(message)
  if(!job.canRetry||!needsInitialTags)return
  const item=current,root=issueRoot(),session=token
  const retry=button(dgText('未送信の課題を分類待ちに戻す'),()=>run(async()=>{
    if(current!==item||session!==token||root!==issueRoot()||initialTagJob!==job)return
    if(!confirm(dgText('保存済みの内容で分類を依頼しますか？')+'\n'+triageDisclosure()))return
    const result=await api(root+'/'+item.id+'/triage/requeue','POST',{
      revision:item.revision,request:job.request,registration:job.registration
    })
    if(current!==item||session!==token||root!==issueRoot()||initialTagJob!==job)return
    initialTagJob=result
    const chosen=checkedTags()
    chooseTags(chosen)
    moveFocus(el('initialTagStatus'))
  }))
  retry.type='button'
  retry.id='retryInitialTags'
  box.append(retry)
}
function chooseTags(ids){
  const box=el('tagChoices')
  box.replaceChildren()
  const first=canTriage!=null&&(!current||needsInitialTags)
  const locked=first&&(!current||!canTriage)
  drawTagJob(box)
  if(writable&&first)box.append(node('span',!current?dgText('起票後にトリアージ担当者が最初のタグを付けます。'):
    locked?dgText('初回のタグは指定されたトリアージ担当者だけが付けられます。'):
    dgText('初回のタグをまとめて選んで保存してください。'),'triageHint'))
  if(writable&&!locked){
    for(const tag of tagMap.values()){
      const chip=tagChip(tag,true)
      const check=document.createElement('input')
      check.type='checkbox'
      check.value=tag.id
      check.checked=ids.includes(tag.id)
      chip.prepend(check)
      box.append(chip)
    }
  }else if(!writable)box.append(...tagBadges(ids).children)
  if(!locked&&(!tagMap.size&&writable||!box.childElementCount))box.append(node('span',writable?dgText('登録されたタグがありません。'):dgText('タグ未設定'),'tagEmpty'))
  if(boardRoles.includes('manage')){
    const manage=button(tagMap.size?dgText('タグ管理'):dgText('最初のタグを作成'),()=>openTagManager(true))
    manage.type='button'
    box.append(manage)
  }
  el('tagArea').hidden=false
  el('tagHeading').textContent=!writable||locked?dgText('タグ'):current?dgText('タグ（タグだけの変更では課題版を維持）'):dgText('タグ（複数選択可）')
}
function displayTags(catalog){
  const filter=el('tagFilter').value
  if(tagRevision!==catalog.revision)resetTagForm()
  tagRevision=catalog.revision
  canTriage=catalog.canTriage
  triageState=catalog.triageState
  autoTriage=!!catalog.automaticTriage
  triageSettings.badge()
  tagMap=new Map(catalog.items.map(t=>[t.id,t]))
  options('tagFilter',{none:dgText('タグなし'),...Object.fromEntries(catalog.items.map(t=>[t.id,t.label]))})
  if(filter==='none'||tagMap.has(filter))el('tagFilter').value=filter
  if(!el('report').hidden)chooseTags(dirty?checkedTags():current?.fields.tags||[])
  const list=el('tagList')
  list.replaceChildren()
  el('manageTags').hidden=el('tagManager').hidden=!boardRoles.includes('manage')
  if(el('tagManager').hidden)return
  if(!tagMap.size)list.append(node('p',dgText('まだタグがありません。ラベルと色を決めて「タグを追加」を押してください。')))
  const counts=new Map()
  for(const item of refs)for(const id of item.tags||[])counts.set(id,(counts.get(id)||0)+1)
  for(const tag of tagMap.values()){
    const row=node('div','','tagRow')
    const count=counts.get(tag.id)||0
    const edit=button(dgText('編集'),()=>resetTagForm(tag))
    const remove=button(dgText('削除'),()=>{
      if(confirm(dgText('タグ「')+tag.label+dgText('」を削除しますか？')))run(()=>saveTag({id:tag.id,remove:true}))
    })
    for(const b of [edit,remove])b.setAttribute('aria-label',tag.label+dgText('を')+b.textContent)
    row.append(tagChip(tag),node('small',el('issues').hidden?'':count+dgText('件')),edit)
    if(!count)row.append(remove)
    list.append(row)
  }
  if(counts.size)list.append(node('small',dgText('使用中のタグはすべての課題から外すと削除できます。')))
}
async function saveTag(change){
  const catalog=await api('/'+selected+'/tags','POST',{revision:tagRevision,...change})
  displayTags(catalog)
  if(!el('issues').hidden)render()
  moveFocus(el('tagLabel'))
  return change.remove?dgText('タグを削除しました。'):dgText('タグを保存しました。')
}
form('tagForm',()=>saveTag({id:editingTag,label:el('tagLabel').value,color:el('tagColor').value}))
el('tagCancel').onclick=()=>resetTagForm()

function openTagManager(detail){
  showPage('tagManager','push',true)
  if(detail){
    el('tagReturn').textContent=dgText('課題の編集に戻る')
    el('tagReturn').onclick=()=>showPage('reportTop','push',true)
  }
}
function resetTagReturn(){
  el('tagReturn').textContent=dgText('課題一覧へ戻る')
  el('tagReturn').onclick=()=>showPage('issues','push',true)
}
async function reloadTags(){
  if(el('issues').hidden)displayTags(await api('/'+selected+'/tags'))
  else await loadRefs()
}
el('tagReload').onclick=()=>run(async()=>{await reloadTags();await triageSettings.read()})
el('manageTags').onclick=()=>openTagManager(false)

const triageSettings=(()=>{
  let version=0, snapshot=null
  const panel=el('tagTriageSettings'), formBox=el('tagTriageForm'), status=el('triageStatus')
  const enabled=el('triageEnabled'), choices=el('triageChoices'), states=el('triageState')
  const picked=()=>Array.from(choices.querySelectorAll('input:checked'),c=>c.value)
  function badge(){
    const stored=snapshot?.current
    const on=stored?.enabled??(canTriage!=null)
    const pending=stored&&!formBox.hidden&&(on!==enabled.checked||on&&(
      (stored.state||'')!==states.value||stored.targets.length!==picked().length||
      picked().some(key=>!stored.targets.includes(key))))
    el('triageBadge').textContent=pending?dgText('変更未保存'):on?dgText('有効'):dgText('無効')
    return pending
  }
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const advance=el('triageAdvanceToggle')
  function advanceStatus(automatic){
    const rule=automatic?.advance
    el('triageAdvance').hidden=!automatic?.registered||!rule
    if(!automatic?.registered||!rule)return
    const label=rule.label?dgState(rule.label):''
    const title=t('初回分類後に状態を進める','Move after initial AI triage')
    el('triageAdvanceTitle').textContent=label?title+' → '+label:title
    const guide=rule.configured&&!rule.enabled?
      t('経路が変更されたため停止中です。設定を解除し、遷移先を再確認してください。','Paused after a workflow change. Turn this off and review the destination.') :
      !rule.target?t('初回タグが必須の状態を指定し、未対応から直接進める経路を設定してください。承認・理由・追加権限を必要とする経路や対応開始は対象外です。',
        'Choose a status requiring initial tags and a direct path from Open. Starting work or requiring a reason, approval or additional permissions is not supported.') :
      t('新しい課題でAIが初回タグを保存したときだけ、担当を変えずに1段進めます。保留時と手動のタグ付けでは動きません。',
        'For new issues, move one step when AI saves the first tags. Keep the assignee. Held or manual classifications do not advance.')
    el('triageAdvanceHint').textContent=guide+(!rule.owner&&!rule.configured&&rule.target?
      t(' 有効化には担当AIを登録したPOの操作が必要です。',' The PO who registered the AI can enable this.'):'')
    advance.setAttribute('aria-checked',String(rule.configured))
    advance.textContent=rule.configured?(rule.enabled?t('有効','On'):t('停止中','Paused')):t('無効','Off')
    advance.disabled=!rule.configured&&!rule.canEnable
  }
  advance.onclick=()=>run(async()=>{
    const context=snapshot, project=selected, turn=version, rule=context?.automatic?.advance
    if(!rule||!project||advance.disabled)return
    if(badge())return t('先に担当と遷移先の変更を保存してください。','Save your triage settings first.')
    const label=rule.label?dgState(rule.label):''
    const message=rule.configured?t('初回分類後の自動遷移だけを解除しますか？','Turn off automatic status changes and keep AI triage?'):
      t('今後の新規課題を初回タグの保存後に「'+label+'」へ進めますか？ 担当は変わりません。',
        'Move new issues to “'+label+'” after initial AI tagging? The assignee will stay the same.')
    if(!confirm(message))return
    const data=await api('/'+project+'/tags/triage/advance','PUT',{
      revision:rule.revision,registration:context.automatic.revision,policy:context.current.revision,
      flowRevision:context.flowRevision,enabled:!rule.configured,state:rule.configured?null:rule.target
    })
    if(project!==selected||turn!==version||snapshot!==context)return
    show(data)
    status.textContent=data.automatic.advance.enabled?t('初回分類後の自動遷移を有効にしました。','Automatic status changes enabled.'):
      t('自動遷移を解除しました。初回タグの自動分類は継続します。','Automatic status changes disabled. Initial AI tagging remains on.')
    moveFocus(advance.disabled?el('triageReload'):advance)
    return status.textContent
  })
  function automatic(setting){
    advanceStatus(setting)
    el('autoTriage').hidden=!setting
    el('stopAutoTriage').hidden=!setting?.registered
    el('autoTriageState').textContent=el('autoTriageSummary').textContent=el('autoTriageScope').textContent=''
    if(!setting)return
    el('autoTriageState').textContent=!setting.registered?dgText('未登録'):
      !setting.enabled?dgText('登録失効'):setting.stopped?dgText('停止中'):
      setting.online?dgText('稼働中'):dgText('接続待ち')
    el('autoTriageSummary').textContent=setting.registered?
      setting.agent+' · '+dgText('分類待ち')+' '+setting.pending:
      dgText('自動起動には、管理権限を持つPOが担当AIの専用プロセスを登録する必要があります。')
    el('autoTriageScope').textContent=triageDisclosure()
  }
  el('stopAutoTriage').onclick=()=>run(async()=>{
    if(!snapshot?.automatic?.registered||!confirm(dgText('自動分類を解除しますか？待機中の依頼を破棄し、処理中の結果も反映しません。')))return
    const context=snapshot, project=selected, turn=version
    const result=await api('/'+project+'/tags/triage/automatic','POST',{
      action:'disable',revision:context.automatic.revision,policy:context.current.revision
    })
    if(project!==selected||turn!==version||snapshot!==context)return
    context.automatic=result
    automatic(result)
    status.textContent=dgText('初回タグの自動分類を解除しました。')
    moveFocus(el('triageReload'))
    await reloadTags()
  })
  function reset(){
    version++
    snapshot=null
    panel.open=false
    formBox.hidden=true
    status.textContent=''
    choices.replaceChildren()
    states.replaceChildren()
    enabled.checked=false
    el('triageBadge').textContent=''
    automatic(null)
  }
  function changed(){
    badge()
    el('triageFields').disabled=el('triageFields').hidden=!enabled.checked
    const missing=enabled.checked&&!picked().length
    el('triageSave').disabled=missing
    status.textContent=missing?dgText('有効にするには担当者を1人以上選んでください。'):''
  }
  function show(data){
    snapshot=data
    automatic(data.automatic)
    enabled.checked=data.current.enabled
    choices.replaceChildren()
    for(const candidate of data.candidates){
      const check=document.createElement('input')
      check.type='checkbox'
      check.value=candidate.key
      check.checked=data.current.targets.includes(check.value)
      const label=node('label','','triageChoice')
      label.append(check,node('span',candidate.agent?'AI':dgText('人間'),'triageKind'),node('span',candidate.name))
      choices.append(label)
    }
    if(!data.candidates.length)choices.append(node('p',dgText('候補がいません。メンバーの編集権限とAIの設定を確認してください。')))
    states.replaceChildren(new Option(dgText('指定しない'),''),...data.states.map(n=>new Option(dgState(n.label),n.id)))
    states.value=data.current.state||''
    formBox.hidden=false
    changed()
    if(data.current.enabled&&!picked().length)status.textContent=dgText('有効な担当者がいません。後任を設定するまで初回タグは保存できません。')
  }
  async function read(){
    const turn=++version, project=selected
    if(!panel.open||!project||!boardRoles.includes('manage'))return
    formBox.hidden=true
    snapshot=null
    status.textContent=dgText('確認中…')
    try{
      const data=await api('/'+project+'/tags/triage')
      if(version===turn&&selected===project&&panel.open)show(data)
    }catch{
      if(version===turn&&selected===project)status.textContent=dgText('設定を取得できません。閉じてから開き直してください。')
    }
  }
  panel.ontoggle=()=>{
    if(panel.open&&!snapshot)read()
    else if(!panel.open)version++
  }
  el('triageReload').onclick=()=>read()
  enabled.onchange=choices.onchange=states.onchange=changed
  form('tagTriageForm',async()=>{
    const project=selected, turn=version
    if(!snapshot||!project||el('triageSave').disabled)return
    if(snapshot.automatic?.registered&&badge()&&!confirm(dgText('この変更で自動分類の登録も解除されます。設定を保存しますか？')))return
    const {current,projectRevision,directory,flowRevision}=snapshot
    const data=await api('/'+project+'/tags/triage','PUT',{
      revision:current.revision,projectRevision,directory,flowRevision,enabled:enabled.checked,
      targets:enabled.checked?picked():[],state:enabled.checked&&states.value||null
    })
    if(project!==selected||turn!==version)return
    show(data)
    status.textContent=dgText('トリアージ設定を保存しました。')
    if(!el('clients').hidden)await loadMyAgents()
    await reloadTags()
    return dgText('トリアージ設定を保存しました。')
  })
  return {reset,read,badge}
})()
