'use strict'
let tagMap=new Map(), tagRevision=0, editingTag=null, canTriage, triageState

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
function chooseTags(ids){
  const box=el('tagChoices')
  box.replaceChildren()
  const first=canTriage!=null&&(!current||needsInitialTags)
  const locked=first&&(!current||!canTriage)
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
  }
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
