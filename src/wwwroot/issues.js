'use strict'
let dirty = false
let issueAgents=[],assignmentGuide,listAssignment
let current, refs=[], candidates=[], writable=false
let needsInitialTags=false, initialTagJob=null, issueTagRevision=0, loadedReport=''
const reportValues=()=>JSON.stringify([...new FormData(el('report'))])
const fields = el('report').elements
const issueRoot = () => '/'+selected+'/issues'
el('report').oninput = ()=>{dirty = true}
function discardDraft(){
  return !(dirty || recipeDirty || el('note').value || el('file').value) ||
    confirm(dgText('未保存の課題、手順案、実測、コメント、添付を破棄して画面を切り替えますか？'))
}
window.addEventListener('beforeunload',event=>{
  if(decisionDraft() || billDirty || dirty || recipeDirty || el('note').value || el('file').value){
    event.preventDefault()
    event.returnValue = true
  }
})
function clearIssues(){
  listGeneration++
  reloadList=false
  listStamp=null
  observeIssues()
  issueLanguage.reset()
  postScope.reset()
  resetTimelineActions()
  clearMarkdown()
  timelineGeneration++
  clearTimeout(timelineTimer)
  el('timelineStatus').textContent=''
  releaseComments();timelineImages.disconnect()
  delete el('entries').dataset.path
  el('rechecks').replaceChildren()
  el('rechecks').hidden=true
  resetIssueTools()
  resetDelegation()
  resetWork()
  resetGit()
  window.resetWorkThreads?.()
  handoffDesk.reset()
  linkedIncidents()
  clearRecipe()
  initProtection()
  clearBoard()
  resetTags()
  dirty = false
  current = null
  refs = []
  assignmentGuide=listAssignment=null
  el('issueHandoff').hidden=true
  el('issueRoutes').replaceChildren()
  candidates = []
  issueAgents=[]
  el("myIssueAgents").replaceChildren()
  el('issues').hidden = el('reportTop').hidden = el('report').hidden = el('activity').hidden = true
  for(const id of ['report','addNote','addFile']) el(id).reset()
  for(const id of ['entries','issueInfo','issueHeading']) el(id).replaceChildren()
  for(const name of ['assignee','parent']) fields.namedItem(name).replaceChildren()
}
async function initIssues(roles){
  boardRoles = roles
  el('issues').hidden = !roles.some(r=>['read','write','run','approve'].includes(r))
  writable = roles.includes('write')
  const desk=issueDesk(roles)
  el('issues').querySelector('h2').textContent=desk.title
  el('statusFilter').value=desk.state
  el('pullQueue').hidden=!writable&&!roles.includes('approve')
  if(writable)await initGit()
  el('kitSamples').hidden=el('fixtureRecipe').hidden=el('recipeNew').hidden=!writable
  for(const id of ['newIssue','quickSave','saveIssue']) el(id).hidden = !writable
  el('fields').disabled = !writable
  if(!el('issues').hidden){ await loadRefs(); await loadInbox() }
  else if(roles.includes('manage'))await reloadTags()
}
let listStamp,listGeneration=0,watchTimer,watchController,reloadList=false
function observeIssues(stamp=listStamp,delay=0){
  clearTimeout(watchTimer)
  watchController?.abort()
  listStamp=stamp
  if(!stamp||(page!=='issues'&&!issueLanguage.watching())||document.hidden||!token||!selected)return
  watchTimer=setTimeout(checkIssues,delay)
}
async function checkIssues(){
  if(busy||document.querySelector('dialog[open]'))return observeIssues(listStamp,500)
  const control=watchController=new AbortController()
  const project=selected,session=token,summary=usesReader('issues'),generation=readerGeneration
  const report=issueLanguage.watching()?current:null
  const valid=()=>!control.signal.aborted&&session===token&&selected===project&&!document.hidden&&
    (report?current===report&&issueLanguage.watching():page==='issues')
  const since=report?issueLanguage.stamp():!reloadList&&listStamp
  let retry=100
  try{
    // Recheck access even when the last translation read failed and we have no current version.
    const marker=since||'00000000-0000-0000-0000-000000000000'
    const response=await fetch('/api/projects'+issueRoot()+'/updates?since='+encodeURIComponent(marker)+'&summary='+summary,{
      headers:{Authorization:'Session '+session},cache:'no-store',signal:AbortSignal.any([control.signal,AbortSignal.timeout(10000)])
    })
    if(!valid())return
    if([401,403,404].includes(response.status)){logout(true);return}
    if(!response.ok)throw new Error()
    const changed=await response.json()
    if((!changed&&since)||!valid()||busy)return
    if(report){
      const data=await issueLanguage.read(report.id)
      if(valid()&&!busy)issueLanguage.display(data)
    }else if(summary){
      const data=await api('/'+project+'/views/issues?page='+readerPage)
      if(!valid()||generation!==readerGeneration||busy)return
      renderView('issues',data)
      el('viewMore').hidden=!data.more
      el('viewPage').textContent=readerPage||data.more?(readerPage+1)+dgText(' ページ'):''
      listStamp=data.listStamp
      reloadList=false
    }else await loadRefs({live:valid})
  }catch{
    if(valid()){
      issueLanguage.unavailable()
      reloadList=true
    }
    retry=3000
  }
  finally{if(valid())observeIssues(listStamp,retry)}
}
for(const event of ['online','pageshow'])window.addEventListener(event,()=>observeIssues())
document.addEventListener('visibilitychange',()=>observeIssues())
window.addEventListener('pagehide',()=>{clearTimeout(watchTimer);watchController?.abort()})

async function loadRefs({live,counts}={}){
  const generation=++listGeneration,root=issueRoot(),session=token
  const currentPage=()=>generation===listGeneration&&session===token&&issueRoot()===root&&
    (!live||(live()&&!busy&&!document.querySelector('dialog[open]')))
  let first
  const all = []
  const titles={}
  const pages=25
  for(let page = 0;;page+=pages){
    const data = await api(root+'?page='+page+'&pages='+pages)
    if(!currentPage())return
    if(!page)first=data
    else if(data.listStamp!==first.listStamp){
      if(live)return
      throw Error(dgText('接続を確認して、最新の情報に更新してください。'))
    }
    all.push(...data.items)
    Object.assign(titles,data.translatedTitles)
    if(!data.more) break
  }
  const restore=counts?{counts}:live&&rememberBoard()
  if(!live||first.flow.revision!==issueFlow.revision||first.flow.reviewStages?.revision!==issueFlow.reviewStages?.revision)
    applyIssueFlow(first.flow,first.viewer)
  listAssignment={requirement:first.requirement,handoffRevision:first.handoffRevision}
  postScope.init(first.guest)
  candidates=first.candidates
  issueAgents=first.agents||[]
  refs = all.reverse()
  issueLanguage.setList(first,titles)
  displayTags(first.tags)
  drawBoard(restore)
  reloadList=false
  observeIssues(first.listStamp)
}
function showEntries(entries){
  evidenceOptions=entries.filter(e=>e.kind && !e.unavailable)
  if(page==='comments')loadTimeline()
}
let timelineGeneration=0,timelineTimer
const eventLabels={changeRequest:dgText('プルリクエスト'),authorize:dgText('承認'),step:dgText('状態を変更'),created:dgText('課題を登録'),edit:dgText('課題を編集'),tags:dgText('タグを変更'),progress:dgText('進捗を更新'),governance:dgText('担当を分掌'),
  pullObserved:dgText('PRの状態を照合'),pullOrder:dgText('PRの統合順を変更'),pullClaim:dgText('PRを担当'),pullStop:dgText('PRの作業を停止'),pullPaths:dgText('PRの変更予定を更新'),
  comment:dgText('コメント'),attachment:dgText('添付'),recheck:dgText('要件適合チェックを依頼'),rechecked:dgText('要件適合チェックの結果'),cancelled:dgText('要件適合チェックを取消'),
  published:dgText('再現手順を公開'),manual:dgText('手動試行を記録'),resolved:dgText('改善を解決'),finding:dgText('正式な司法判定'),
  order:dgText('作業を委託'),claimed:dgText('作業を開始'),submitted:dgText('成果物を提出'),
  decision:dgText('意思決定を依頼'),decided:dgText('意思決定が確定'),proposal:dgText('要件を提案'),vote:dgText('要件に投票')}
function timelineRow(event,files){
  const item=node('li','','eventRow')
  item.dataset.kind=event.kind
  item.tabIndex=-1
  const when=node('time',new Date(event.at).toLocaleString(dgPreferences.locale))
  when.dateTime=event.at
  const header=node('div','','line')
  const action=event.handoff?handoffDesk.caption:event.record?recordDesk.label(event.kind):eventLabels[event.kind]||actions[event.kind]||event.kind
  header.append(node('strong',event.stateChanged?eventLabels.step:action))
  if(event.stateChanged&&event.kind!=='step')header.append(node('span',action))
  if(event.aiCompletionRevision){
    const badge=node('span',dgText('AI担当の作業完了で自動遷移'),'completionBadge')
    badge.title=dgText('自動遷移の設定 第{n}版').replace('{n}',event.aiCompletionRevision)
    header.append(badge)
  }
  header.append(node('span',event.stateChanged&&event.actor==='司法AI'?dgText('司法AI'):event.actor||dgText('旧メンバー')),when)
  if(event.kind==='comment')postScope.badge(header,event.entry?.id)
  item.append(header)
  if(event.record){recordDesk.pointer(item,event.record);return item}
  if(event.handoff){handoffDesk.pointer(item,event);return item}
  if(event.kind==='comment'&&event.entry?.markdown){
    const host=node('div',event.text,'commentView')
    host.comment={host,text:event.text,files}
    item.append(host)
    commentViews.observe(host)
  }else if(event.kind==='tags'&&event.tagDelta)timelineTagDelta(item,event.tagDelta)
  else if(event.stateChanged){
    const [transition,...details]=event.text.split('\n')
    item.append(node('p',[transition.split(' → ').map(dgState).join(' → '),...details.map(dgText)].join('\n')))
  }else item.append(node('p',event.text))
  if(event.pullHistory){
    const h=event.pullHistory,details=node('details','','pullHistory')
    details.append(node('summary',dgText('操作元 #')+h.issueNumber+dgText(' 第')+h.issueRevision+dgText('版 ／ コミットを確認')))
    for(const [label,branch,sha] of [[dgText('統合先'),h.target,h.baseSha],[dgText('提案側'),h.head,h.headSha],[dgText('統合実績'),'',h.mergedCommit],[dgText('統合後のツリー'),'',h.mergedTree]]){
      if(!sha)continue
      const row=node('div',label+'　')
      row.append(node('bdi',branch),node('code',sha))
      details.append(row)
    }
    item.append(details)
  }
  const e=event.entry
  if(e?.kind){
    item.append(node('small',(e.kind==='normal'?dgText('通常'):dgText('機密')+kinds[e.kind])+' ／ '+e.id+' ／ '+
      (e.unavailable?dgText('配信停止 ／ ')+e.unavailable:expiryText(e))))
    if(!e.unavailable)timelineAttachment(item,e)
  }
  if(event.changes?.length)timelineDiff(item,event.changes)
  if(event.canCancel){
    item.append(button(dgText('依頼をキャンセル'),()=>run(()=>timelineReview('cancel',event.sequence))))
  }
  if(event.kind==='changeRequest'){
    if(dutyAccess(dutyRoles).pulls)item.append(prDesk.link(event.sequence,dgText('PR を開く')))
    return item
  }
  if(event.destination&&allowedPages().some(([id])=>id===event.destination)){
    const link=node('a',event.destination==='decisions'?dgText('意思決定を開く'):dgText('要件審議を開く'))
    link.href=projectPath(event.destination,event.decisionNumber)
    item.append(link)
  }
  if(event.sequence)item.append(button(event.kind==='rechecked'?dgText('要件適合チェックの報告を開く'):dgText('依頼を開く'),()=>run(async()=>{
    await refreshRechecks(event.sequence)
    showPage('reportTop')
    moveFocus(el('rechecks'))
  })))
  return item
}
async function loadTimeline(auto=false){
  clearTimeout(timelineTimer)
  if(!current||page!=='comments')return
  const generation=++timelineGeneration
  const path=issueRoot()+'/'+current.id+'/timeline'
  const list=el('entries'),status=el('timelineStatus')
  if(list.dataset.path!==path){
    releaseComments();timelineImages.disconnect()
    list.replaceChildren()
    list.dataset.path=path
    decisionFollowups.timeline(null)
    status.textContent=dgText('履歴を読み込み中…')
  }
  const valid=()=>generation===timelineGeneration&&page==='comments'&&current&&path===issueRoot()+'/'+current.id+'/timeline'
  try{
    if(!auto||(!busy&&!document.hidden)){
      const data=await api(path)
      if(!valid())return
      syncTimelineActions(data)
      decisionFollowups.timeline(data.followup)
      const rows=data.items
      const files=rows.filter(e=>e.entry?.kind).map(e=>e.entry)
      {
        const first=rows.findIndex((e,i)=>list.children[i]?.timelineKey!==JSON.stringify(e))
        const keep=first<0?rows.length:first
        while(list.childElementCount>keep){
          releaseComment(list.lastElementChild)
          timelineImages.unobserve(list.lastElementChild)
          list.lastElementChild.remove()
        }
        for(const event of rows.slice(keep)){
          const item=timelineRow(event,files)
          item.timelineKey=JSON.stringify(event)
          list.append(item)
        }
        status.textContent=rows.length+dgText('件 ／ 古い順・最新は一番下')
      }
    }
  }catch{
    if(!valid())return
    releaseComments();timelineImages.disconnect()
    syncTimelineActions(null)
    decisionFollowups.timeline(null)
    list.replaceChildren()
    status.textContent=dgText('履歴を取得できません。権限と接続を確認し、履歴を更新してください。')
  }
  if(valid())timelineTimer=setTimeout(()=>loadTimeline(true),20000)
}
el('refreshTimeline').onclick=()=>loadTimeline()
el('lastTimeline').onclick=()=>moveFocus(el('entries').lastElementChild||el('note'))
function ownerValue(owner,agent){
  return agent?'ai:'+owner+':'+agent:owner||''
}
function populateAssignees(value){
  const select=fields.namedItem('assignee')
  const people=node('optgroup'),agents=node('optgroup')
  people.label=dgText('人間')
  agents.label=dgText('AIエージェント')
  const guide=assigneeChoices(value)
  for(const m of candidates)if(!guide||guide.has(m.id))people.append(new Option(dgText('人間　')+m.name,m.id))
  el('myIssueAgents').replaceChildren()
  for(const a of issueAgents){
    const id=ownerValue(a.owner,a.name)
    if(!guide||guide.has(id)){
      const mode=guide&&id!==(current&&ownerValue(current.fields.assignee,current.fields.agentName))?
        handoffMode(assignmentGuide,fields.namedItem('type').value,current?.state||'open',id):''
      agents.append(new Option('AI　'+a.name+dgText('（責任者 ')+a.account+'）'+(mode?' ／ '+mode:''),id))
    }
    if(!a.mine)continue
    const remove=button(a.name+dgText(' の登録を解除'),()=>run(async()=>{
      if(!confirm(dgText('登録を解除しますか？ 既存の課題には担当履歴が残ります。連携キーは失効しません。')))return
      await api('/'+selected+'/issue-agents','POST',{name:a.name,remove:true})
      issueAgents=issueAgents.filter(x=>x!==a)
      const previous=select.value
      populateAssignees(previous===id?'':previous)
      if(previous===id)dirty=true
      return dgText('AIの登録を解除しました。課題の担当変更は保存時に反映します。')
    }))
    remove.type='button'
    el('myIssueAgents').append(remove)
  }
  const empty=new Option(dgText('未割り当て'),'')
  select.required=!!(current&&current.state!=='open'&&assignmentGuide?.requirement?.enabled)
  empty.disabled=select.required||!!guide&&!guide.has('')
  if(select.required&&!value)empty.textContent=dgText('担当を選んでください')
  select.replaceChildren(empty,people,agents)
  select.value=value
  if(value&&guide&&!guide.has(value)&&!select.value){
    const label=current&&ownerValue(current.fields.assignee,current.fields.agentName)===value?
      assignmentLabel({...current.fields,assigneeName:persistedAssignee}):dgText('選択した担当')
    select.add(new Option(label+dgText('（候補外・再選択）'),value,false,true))
  }
  select.setCustomValidity(guide&&!guide.has(value)?dgText('憲章で許可された担当を選び直してください。'):'')
}
el('registerIssueAgent').onclick=()=>run(async()=>{
  const name=el('issueAgentName').value.trim()
  if(!/^[a-z][a-z0-9_-]{0,31}$/.test(name))throw Error(dgText('エージェント名の形式を確認してください。'))
  const added=await api('/'+selected+'/issue-agents','POST',{name})
  issueAgents.push({...added,mine:true})
  populateAssignees(ownerValue(added.owner,added.name))
  dirty=true
  el('issueAgentName').value=''
  moveFocus(fields.namedItem('assignee'))
  return dgText('AIを登録しました。課題を保存すると担当が反映されます。')
})
async function openReport(id,keepActivity=false,scroll=true){
  const project=selected,session=token
  const [detail,guide,copy]=await Promise.all([id?api(issueRoot()+'/'+id+'?withMinutes=true'):null,
    api('/'+selected+'/assignee-flow'),issueLanguage.read(id).catch(()=>null)])
  if(selected!==project||token!==session)return
  if(guide.flowRevision!==issueFlow.revision)await loadRefs()
  if(selected!==project||token!==session)return
  if(guide.flowRevision!==issueFlow.revision)throw new Error(dgText('状態の構成が変わりました。課題を開き直してください。'))
  assignmentGuide=guide
  persistedAssignee=detail?.assigneeName
  if(!id || current?.id!==id){
    resetTimelineActions()
    clearRecipe()
    for(const group of el('report').querySelectorAll('.fieldGroup'))group.open=false
  }
  if(detail && current?.id===id && current.revision!==detail.item.revision)clearPreview()
  current = detail?.item
  window.resetWorkThreads?.(detail?.minutes)
  handoffDesk.bind(current)
  linkedIncidents(detail)
  issueTagRevision=detail?.tagRevision||0
  needsInitialTags=!!detail?.needsInitialTags
  initialTagJob=detail?.initialTriage
  resetIssueTools(!!current)
  resetDelegation(!!current)
  resetWork(!!current && boardRoles.includes('manage'))
  const locked=approvalLocked(current?.state)
  el('fields').disabled=!writable||locked
  for(const key of ['quickSave','saveIssue'])el(key).hidden=!writable||locked
  const f = current?.fields
  dirty = false
  el('report').reset()
  chooseTags(f?.tags||[])
  if(!keepActivity) for(const name of ['addNote','addFile']) closeComposer(name)
  el('reportTop').hidden = el('report').hidden = false
  el('activity').hidden = !id
  el('issueInfo').textContent = id ? dgText('報告者 ')+current.reporterName+' ／ '+new Date(current.created).toLocaleString(dgPreferences.locale)+dgText(' ／ 更新版 ')+current.revision+
    (issueTagRevision?dgText(' ／ タグ更新 ')+issueTagRevision+dgText('回'):'') :
    dgText('件名だけで保存できます。コメントと添付は保存後に追加できます。')
  const assignee = fields.namedItem('assignee')
  const type = fields.namedItem('type')
  el('issueAgents').hidden=!writable||locked
  assignee.disabled=type.disabled=!!current?.reviewTransfer
  const owner=ownerValue(f?.assignee,f?.agentName)
  if(f)type.value=f.type
  populateAssignees(owner)
  showIssueRoutes()
  if(owner&&!assignee.value){
    const label=assignmentLabel({...f,assigneeName:detail.assigneeName})
    assignee.add(new Option(label+(writable&&!assignee.disabled?dgText('（再割り当てが必要）'):''),owner,false,true))
  }
  fields.namedItem('parent').replaceChildren(new Option(dgText('なし'),''),
    ...refs.filter(x=>x.id!==id).map(x=>new Option('#'+x.number+'　'+x.title,x.id)))
  if(id){
    for(const [name,value] of Object.entries(f)){
      if(['tags','assignee','agentName'].includes(name))continue
      fields.namedItem(name).value = name==='dependencies' ?
        (value||[]).map(dep=>refs.find(r=>r.id===dep)?.number).join(', ') : value ?? ''
    }
    showEntries(detail.entries)
  }
  postScope.bind()
  mountMarkdown(detail?.entries||[])
  issueLanguage.display(copy)
  if(issuePages.includes(page))observeIssues()
  loadedReport=reportValues()
  drawGit(detail?.gitHub)
  prDesk.issue(current)
  showWorkflow(current)
  await refreshRechecks()
  if(id && !playConfig) await openPlayback()
  else if(id && playConfig.latest>=2)await loadRegressions()
  if(scroll){
    showPage('reportTop',location.pathname.endsWith('/issues/new')?'replace':'push')
    moveFocus(id?el('issueHeading'):fields.namedItem('title'))
  }
}
el('loadIssues').onclick = async()=>{
  // The list is inert during run(), so a replaced card cannot regain focus until it finishes.
  const board=rememberBoard(),project=selected
  let refreshed=false
  await run(async()=>{
    await loadRefs({counts:board.counts})
    await loadInbox()
    refreshed=true
    if(!refs.length)return dgText('まだ課題がありません。')
    if(current&&dirty){
      const ref=refs.find(x=>x.id===current.id)
      if(ref?.revision!==current.revision || (ref?.tagRevision||0)!==issueTagRevision)
        return dgText('編集中の課題に新しい版があります。入力を控えてから詳細を開き直してください。')
    }
  })
  if(refreshed&&page==='issues'&&project===selected)board.restore()
}
el('newIssue').onclick = ()=>run(async()=>{if(discardDraft()){await loadRefs();await openReport()}})
form('report',async()=>{
  const images=await markdownImages()
  const tags=checkedTags()
  const tagsOnly=current && !images.length && reportValues()===loadedReport
  const originalTagRevision=issueTagRevision
  const saved=tagsOnly ? await api(issueRoot()+'/'+current.id+'/tags','PUT',
    {revision:current.revision,tagRevision:issueTagRevision,catalogRevision:tagRevision,tags}) :
    await saveReport(images,tags)
  await loadRefs()
  const back=timelineEdit===saved.id
  timelineEdit=null
  await openReport(saved.id,true,!back)
  if(back){
    showPage('comments')
    await loadTimeline()
    moveFocus(el('entries').lastElementChild)
  }
  await loadInbox()
  if(tagsOnly && originalTagRevision===saved.tagRevision)return dgText('課題 #')+saved.number+dgText(' に変更はありません。')
  return dgText('課題 #')+saved.number+(tagsOnly?dgText(' のタグを保存しました。課題版は変わりません。'):dgText(' を保存しました。'))
})
async function saveReport(images,tags){
  const f = Object.fromEntries(new FormData(el('report')))
  if(current?.reviewTransfer){
    f.assignee=ownerValue(current.fields.assignee,current.fields.agentName)
    f.type=current.fields.type
  }
  f.agentName=''
  if(f.assignee==null)throw new Error(dgText('担当を選び直してください。'))
  if(f.assignee.startsWith('ai:'))[,f.assignee,f.agentName]=f.assignee.split(':')
  f.tags=tags
  for(const name of ['due','assignee','parent']) f[name] ||= null
  for(const name of ['estimateHours','remainingHours']) f[name]=f[name]===''?null:Number(f[name])
  f.dependencies = f.dependencies.trim() ? f.dependencies.trim().split(/[,、，\s]+/).map(number=>{
    const ref = refs.find(r=>String(r.number)===number)
    if(!ref) throw new Error(dgText('依存先の課題番号が見つかりません。課題一覧を更新してください。'))
    return ref.id
  }) : []
  if(new Set(f.dependencies).size!==f.dependencies.length) throw new Error(dgText('依存先の番号が重複しています。'))
  return api(issueRoot()+(current?'/'+current.id:''),current?'PUT':'POST',
    {revision:current?.revision||0,tagRevision:issueTagRevision,handoffRevision:assignmentGuide.current.revision,fields:f,replaceHours:true,images,...postScope.payload(false)})
}
async function append(path,body){
  const base = issueRoot()+'/'+current.id
  await api(base+path,'POST',body)
  if(body.audience==='public')await loadRefs()
  evidenceOptions=(await api(base)).entries.filter(e=>e.kind&&!e.unavailable)
  await loadTimeline()
  await refreshRechecks()
  moveFocus(el('entries').lastElementChild||el('note'))
}
form('addNote',async()=>{
  const text=el('note').value
  if(!text.trim())throw Error(dgText('コメントを入力してください。'))
  const images=await noteEditor.markdownImages()
  const scope=postScope.payload(true)
  await append('/comments',{text,markdown:true,images,...scope})
  closeComposer('addNote')
  return dgText('コメントを追加しました。')
})
function syncCategory(){
  const kind=el('kind').value
  el('category').disabled=['log','video'].includes(kind)
  el('category').value=el('category').disabled?kind:''
}
el('kind').onchange=syncCategory
el('addFile').onreset=()=>{el('category').disabled=false}
form('addFile',async()=>{
  const file = el('file').files[0]
  if(!file.size || file.size>1048576) throw new Error(dgText('空ファイル、または1 MiBを超えるファイルは添付できません。'))
  const data = await new Promise((resolve,reject)=>{
    const reader = new FileReader()
    reader.onload=()=>resolve(reader.result.split(',')[1])
    reader.onerror=reject
    reader.readAsDataURL(file)
  })
  await append('/attachments',{name:file.name,kind:el('kind').value,category:el('category').value||null,data})
  closeComposer('addFile')
  return dgText('添付しました。機密添付は閲覧許可がある場合のみ表示されます。')
})

for(const [control,format] of [['exportJson','json'],['exportMd','md']]){
  el(control).onclick=()=>run(async()=>{
    if(dirty) throw Error(dgText('編集中の課題を保存してから出力してください。'))
    const blob=await api(issueRoot()+'/'+current.id+'/export/'+format+'?revision='+current.revision,'GET',undefined,true)
    const link=document.createElement('a')
    link.href=URL.createObjectURL(blob)
    link.download='issue-'+current.number+'-v'+current.revision+'.'+format
    link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),30000)
    return dgText('課題 #')+current.number+dgText(' のダウンロードを開始しました。')
  })
}
