'use strict'
let timelineEdit=null,timelineSnapshot=null
const timelinePlus=el('timelinePlus')
function timelinePopup(open){
  el('timelinePopup').hidden=!open
  timelinePlus.setAttribute('aria-expanded',String(open))
  if(open){
    el('timelinePopup').scrollIntoView({block:'nearest'})
    moveFocus(el('newComment'))
  }
}
function closeComposer(id){
  if(id==='addNote')noteEditor.clearMarkdown()
  el(id).reset()
  el(id).hidden=true
  el('timelineActions').hidden=!writable||!timelineSnapshot
}
function resetTimelineActions(){
  timelineEdit=null
  timelinePopup(false)
  syncTimelineActions(null)
  closeComposer('addNote')
  closeComposer('addFile')
}
function syncTimelineActions(data){
  timelineSnapshot=data
  el('timelineActions').hidden=!writable||!data||!el('addNote').hidden||!el('addFile').hidden
  el('newReview').disabled=!data?.canRequest
  el('editTicket').disabled=!!data?.governed||approvalLocked(current?.state)
  el('timelinePopup').querySelector('.reviewPermission')?.remove()
  el('timelineReviewHint').textContent=!data||data.canRequest?'':current?.reviewStage?.reviewer?dgText('人間がレビュー中です。'):
    data.assigneeBlocked?dgText('有効な担当者を設定してからレビューを依頼してください。'):
    data.transferBlocked?postScope.reason('外部AIへの送信は未承認'):data.stopped?dgText('緊急停止中のため依頼できません。'):
    data.governed?dgText('分掌済みのため担当者のみ操作できます。'):
    data.pending?dgText('依頼済みです。'):dgText('確認待ちになると依頼できます。')
  if(data?.transferBlocked&&!data.assigneeBlocked&&!data.canRequest&&!current?.reviewStage?.reviewer)postScope.reviewPermission(el('timelineReviewHint'),true,data.transferRestriction)
}
timelinePlus.onclick=()=>timelinePopup(el('timelinePopup').hidden)
document.addEventListener('click',e=>{
  if(!el('timelineActions').contains(e.target))timelinePopup(false)
})
el('timelineActions').onkeydown=e=>{
  if(e.key==='Escape'){timelinePopup(false);moveFocus(timelinePlus)}
}
el('timelineActions').onfocusout=e=>{
  if(e.relatedTarget&&!e.currentTarget.contains(e.relatedTarget))timelinePopup(false)
}
for(const [name,formId,control] of [['Comment','addNote','note'],['Attachment','addFile','file']]){
  el('new'+name).onclick=()=>{
    timelinePopup(false)
    el('timelineActions').hidden=true
    el(formId).hidden=false
    if(formId==='addNote'){postScope.note();noteEditor.mountMarkdown(evidenceOptions)}
    else moveFocus(el(control))
  }
  el(control==='note'?'cancelNote':'cancelFile').onclick=()=>{
    closeComposer(formId)
    moveFocus(timelinePlus)
  }
}
el('editTicket').onclick=()=>{
  timelinePopup(false)
  timelineEdit=current.id
  issueLanguage.original()
  showPage('reportTop')
  moveFocus(fields.namedItem('title'))
}
el('newReview').onclick=()=>{
  timelinePopup(false)
  run(()=>timelineReview('request'))
}
async function timelineReview(action,expected){
  const data=timelineSnapshot
  if(!data||current.revision!==data.revision||expected!=null&&expected!==data.sequence)
    throw Error(dgText('履歴が変わりました。課題を開き直してください。'))
  if(dirty||el('note').value||el('file').value)throw Error(dgText('編集中の内容を保存してから操作してください。'))
  const {revision,entries,sequence}=data
  const id=current.id
  const result=await api(issueRoot()+'/'+id+'/rechecks','POST',{action,revision,entries,sequence})
  if(current?.id!==id)return
  if(result.revision!==revision){
    await loadRefs()
    if(current?.id===id)await openReport(id,true,false)
  }
  await loadTimeline()
  await refreshRechecks()
  moveFocus(el('entries').lastElementChild)
  return action==='request'?dgText('要件適合チェックを依頼しました。'):dgText('依頼を取り消しました。')
}

function timelineAttachment(item,e){
  const path='/'+selected+'/attachments/'+e.id
  const link=node('a',dgText('ダウンロード　')+e.text)
  link.href='#'
  link.download=e.text
  link.onclick=event=>{
    event.preventDefault()
    run(async()=>{
      const blob=await api(path,'GET',undefined,true)
      const save=node('a','')
      save.href=URL.createObjectURL(blob)
      save.download=e.text
      save.click()
      setTimeout(()=>URL.revokeObjectURL(save.href),30000)
    })
  }
  item.append(link)
  if(!/\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(e.text))return
  const img=node('img','')
  img.alt=e.text
  img.className='timelineImage'
  img.hidden=true
  link.before(img)
  img.fetchPreview=async()=>{
    try{
      const data=await api(path,'GET',undefined,true)
      if(!img.isConnected)return
      const url=URL.createObjectURL(data)
      img.onload=()=>{URL.revokeObjectURL(url);img.hidden=false}
      img.onerror=()=>{URL.revokeObjectURL(url);img.remove()}
      img.src=url
    }catch{img.remove()}
  }
  timelineImages.observe(img.parentElement)
}
const timelineImages=new IntersectionObserver(entries=>{
  for(const row of entries)if(row.isIntersecting||!row.target.isConnected){
    timelineImages.unobserve(row.target)
    if(row.target.isConnected)row.target.querySelector('img')?.fetchPreview()
  }
},{rootMargin:'250px'})
const diffLabels={title:dgText('件名'),body:dgText('詳細'),type:dgText('種別'),priority:dgText('優先度'),assignee:dgText('担当者'),agentName:dgText('AI担当'),
  due:dgText('期限'),foundVersion:dgText('発見版'),targetVersion:dgText('対象版'),milestone:dgText('マイルストーン'),environment:dgText('環境'),
  expected:dgText('期待結果'),actual:dgText('実際の結果'),frequency:dgText('頻度'),steps:dgText('再現手順'),parent:dgText('親課題'),dependencies:dgText('依存先'),
  estimateHours:dgText('見積'),remainingHours:dgText('残')}
function timelineDiff(item,changes){
  function value(field,v){
    if(v==null)return ''
    if(Array.isArray(v))return v.map(x=>value(field,x)).join('、')
    if(field==='assignee')return candidates.find(c=>c.id===v)?.name||v
    if(['dependencies','parent'].includes(field))return '#'+(refs.find(r=>r.id===v)?.number||v)
    if(['type','priority'].includes(field))return Array.from(fields.namedItem(field).options).find(o=>o.value===v)?.text||v
    return String(v)
  }
  for(const {field,before,after} of changes){
    const left=value(field,before),right=value(field,after)
    if(left===right)continue
    const diff=node('div','','timelineDiff')
    diff.append(node('strong',diffLabels[field]||field))
    const a=left.split('\n'),b=right.split('\n')
    let start=0
    while(start<a.length&&start<b.length&&a[start]===b[start])start++
    while(a.length>start&&b.length>start&&a.at(-1)===b.at(-1)){a.pop();b.pop()}
    for(const [lines,tag,sign] of [[a,'del','- '],[b,'ins','+ ']]){
      if(lines.length>start)diff.append(node(tag,lines.slice(start).map(line=>sign+line).join('\n')))
    }
    item.append(diff)
  }
}
