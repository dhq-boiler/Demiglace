'use strict'
let tagMap=new Map(), tagRevision=0, editingTag=null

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
  tagRevision=0
  resetTagForm()
  el('tagManager').hidden=true
  el('manageTags').hidden=true
  for(const id of ['tagList','tagFilter','tagChoices'])el(id).replaceChildren()
}
function tagChip(tag,choice=false){
  const chip=node(choice?'label':'span','','tagChip')
  const dot=node('span','','tagDot')
  dot.style.backgroundColor=tag.color
  chip.append(dot,node('span',tag.label))
  return chip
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
  if(writable){
    for(const tag of tagMap.values()){
      const chip=tagChip(tag,true)
      const check=document.createElement('input')
      check.type='checkbox'
      check.value=tag.id
      check.checked=ids.includes(tag.id)
      chip.prepend(check)
      box.append(chip)
    }
  }else box.append(...tagBadges(ids).children)
  if(!box.childElementCount)box.append(node('span',writable?dgText('登録されたタグがありません。'):dgText('タグ未設定'),'tagEmpty'))
  if(boardRoles.includes('manage')){
    const manage=button(tagMap.size?dgText('タグ管理'):dgText('最初のタグを作成'),()=>openTagManager(true))
    manage.type='button'
    box.append(manage)
  }
  el('tagArea').hidden=false
  el('tagHeading').textContent=!writable?dgText('タグ'):current?dgText('タグ（タグだけの変更では課題版を維持）'):dgText('タグ（複数選択可）')
}
function displayTags(catalog){
  const filter=el('tagFilter').value
  if(tagRevision!==catalog.revision)resetTagForm()
  tagRevision=catalog.revision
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
el('tagReload').onclick=()=>run(reloadTags)
el('manageTags').onclick=()=>openTagManager(false)
