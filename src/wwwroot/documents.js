'use strict'
const documentPages={specDoc:'requirements',basicDoc:'basic',detailDoc:'detailed'}
const documentTitles={requirements:dgText('要件定義書'),basic:dgText('基本設計書'),detailed:dgText('詳細設計書')}
const documentHints={
  requirements:dgText('目的、利用者の要求、制約、受入れ基準を記録します。'),
  basic:dgText('画面、機能、データの構成と外部インタフェースを記録します。'),
  detailed:dgText('処理手順、データ項目、例外処理、テスト条件を記録します。')
}
const impactLabels={affected:dgText('影響あり'),none:dgText('影響なし'),uncertain:dgText('要確認')}
const docDialog=el('docDialog')
let documentLoad=0,documentReader,linkedReader,documentBusy=false,documentDirty=false
function resetDocuments(){
  documentLoad++
  linkedReader?.clearMarkdown()
  gitBooks.clear()
  documentReader?.clearMarkdown()
  documentReader=null
  for(const id of Object.keys(documentPages))el(id).replaceChildren()
  closeDocumentDialog()
}
function closeDocumentDialog(){
  docDialog.close()
  el('docInputs').oninput=null
  el('docInputs').replaceChildren()
  el('docError').textContent=''
  el('docForm').onsubmit=null
  documentDirty=false
}
function leaveDocumentDialog(){
  if(!docDialog.open)return true
  if(documentBusy||documentDirty&&!confirm(dgText('編集中の内容を破棄しますか？')))return false
  closeDocumentDialog()
  return true
}
el('closeDoc').onclick=el('cancelDoc').onclick=leaveDocumentDialog
docDialog.oncancel=e=>{e.preventDefault();leaveDocumentDialog()}
el('docForm').oninput=e=>{if(!e.target.closest('.docTrace'))documentDirty=true}
window.addEventListener('beforeunload',e=>{if(documentDirty||documentBusy){e.preventDefault();e.returnValue=''}})

let taskLoad=0
function resetDocumentTask(){
  taskLoad++
  document.querySelector('.documentTask')?.remove()
}
async function showDocumentTask(){
  resetDocumentTask()
  if(page!=='decisions'||choiceDetail)return
  const generation=taskLoad
  const task=node('div','','documentTask line')
  const info=el(usesReader('decisions')?'viewHint':'decisionError')
  info.after(task)
  try{
    const data=await api(docPath()+'/pending')
    if(generation!==taskLoad||!task.isConnected)return
    if(!data.pending){
      if(documentOnly())task.textContent=dgText('審議中の文書はありません。')
      return
    }
    const state=data.git&&!data.git.valid?dgText('Git の照合待ち'):!data.analyzed?dgText('影響分析待ち'):
      data.uncertain?dgText('要確認・承認保留'):!data.waiting.length?(data.git?.integrated?dgText('現行版への反映待ち'):dgText('Git 統合の確認待ち')):
      data.waiting.join('・').toUpperCase()+dgText(' 承認待ち')
    const id=Object.keys(documentPages).find(k=>documentPages[k]===data.origin)
    const link=node('a',dgText('変更案を確認'))
    link.href=projectPath(id)+'#history'
    task.append(node('strong',dgText('文書の発議 ')+data.number+'　'+state),
      node('span',data.changed.map(k=>documentTitles[k]).join(' ・ ')),link)
  }catch{
    if(generation===taskLoad)task.textContent=dgText('文書の発議を取得できません。各文書で確認してください。')
  }
}
function documentOnly(){
  return !dutyRoles.some(r=>['read','write','run','approve','audit','manage','legislate'].includes(r))
}

const docPath=()=>'/'+selected+'/documents'
function documentRevision(number){
  return dgText('第{n}版').replace('{n}',number)
}
function documentState(c){
  if(c.status!=='pending')return {approved:dgText('承認済み'),rejected:dgText('却下'),withdrawn:dgText('取り下げ'),superseded:dgText('差し替え済み')}[c.status]
  if(!c.analysis)return dgText('影響分析待ち')
  if(c.analysis.items.some(x=>x.impact==='uncertain'))return dgText('要確認・承認保留')
  if(c.git&&['pm','po'].every(r=>c.approvals.some(a=>a.valid&&a.role===r)))return dgText('Git 統合の確認待ち')
  return ['pm','po'].filter(role=>!c.approvals.some(a=>a.role===role&&a.valid)).join('・').toUpperCase()+dgText(' 承認待ち')
}
function documentButton(label,fn,cls=''){
  const b=button(label,fn,cls)
  b.type='button'
  return b
}
function isDocumentHistory(id){
  return documentPages[id]&&route().id===id&&location.hash==='#history'
}
function setDocumentHistory(show){
  history.replaceState(null,'',projectPath(page)+(show?'#history':''))
}
function openProposal(number){
  setDocumentHistory(true)
  return openDocuments(page,number,true)
}
async function openDocuments(id,number,focusTab=false){
  const generation=++documentLoad,project=selected
  linkedReader?.clearMarkdown()
  gitBooks.clear()
  documentReader?.clearMarkdown()
  const host=el(id)
  const title=node('h2',documentTitles[documentPages[id]])
  title.tabIndex=-1
  const header=node('div','','line')
  const refresh=documentButton(dgText('最新の状態に更新'),()=>openDocuments(id,null,true))
  header.append(title,refresh)
  const status=node('p',dgText('文書を読み込み中…'),'docMessage')
  status.setAttribute('role','status')
  host.replaceChildren(header,status)
  try{
    const data=await api(docPath()+(number?'?number='+number:''))
    if(generation!==documentLoad||project!==selected||page!==id)return
    renderDocuments(data)
    if(focusTab)moveFocus(host.querySelector('.docTabs [aria-selected=true]'))
    const ref=passageTarget(id),kind=documentPages[id]
    if(!ref||number!=null)return
    const version=data.current.find(x=>x.kind===kind)
    if(ref.version===version.source&&ref.version>0){
      if(!version.chapters&&ref.chapter!==0)status.textContent=dgText('指定された章が見つかりません。')
      return
    }
    const prior=ref.version&&ref.version<=data.latest?await api(docPath()+'?number='+ref.version):null
    if(generation!==documentLoad||project!==selected||page!==id)return
    if(!passageTarget(id))return
    const c=prior?.change,edit=c?.changes.find(x=>x.kind===kind)
    if(c?.status!=='approved'||!edit||!edit.chapters&&ref.chapter!==0){
      status.textContent=dgText('指定された承認版が見つかりません。現行版を表示しています。')
      return
    }
    const old=node('article','','docSheet')
    old.append(node('h3',dgText('リンク先の旧版 ／ 発議 ')+c.number),documentButton(dgText('現行版へ戻る'),()=>{
      history.replaceState(null,'',projectPath(id))
      return openDocuments(id)
    }))
    host.querySelector('.docCurrent').prepend(old)
    if(edit.chapters)gitBooks.reader(old,edit.chapters,documentTitles[kind]+dgText('の旧版'),c.number)
    else{
      const view=node('div','','docBody')
      old.append(view)
      linkedReader=createMarkdown(true,{host:view,fullText:true,text:edit.body,title:documentTitles[kind]+dgText('の旧版'),scope:passageScope(id,c.number)})
      linkedReader.mountMarkdown([])
    }
  }catch(error){
    if(generation===documentLoad)status.textContent=dgText('取得できません。権限や接続を確認し、再読み込みしてください。')
  }
}
function documentTabs(host,kind,past){
  const list=node('div','','docTabs')
  list.setAttribute('role','tablist')
  list.setAttribute('aria-label',documentTitles[kind])
  const panels=[node('div','','docCurrent'),node('div','','docProposals')]
  const tabs=[dgText('現行版'),dgText('発議履歴')].map((label,i)=>{
    const panel=panels[i],tab=documentButton(label,()=>select(i))
    tab.id=host.id+(i?'HistoryTab':'CurrentTab')
    panel.id=tab.id+'Panel'
    panel.tabIndex=0
    panel.setAttribute('role','tabpanel')
    panel.setAttribute('aria-labelledby',tab.id)
    tab.setAttribute('role','tab')
    tab.setAttribute('aria-controls',panel.id)
    tab.onkeydown=e=>{
      const next={ArrowRight:1-i,ArrowLeft:1-i,Home:0,End:1}[e.key]
      if(next===undefined)return
      e.preventDefault()
      select(next)
    }
    list.append(tab)
    return tab
  })
  function display(index){
    tabs.forEach((tab,i)=>{
      tab.setAttribute('aria-selected',i===index)
      tab.tabIndex=i===index?0:-1
      panels[i].hidden=i!==index
    })
  }
  function select(index){
    if(panels[index].hidden){
      setDocumentHistory(index===1)
      // An older proposal cannot tell us whether the latest one still blocks editing.
      if(!index&&past)return openDocuments(page,null,true)
      display(index)
    }
    tabs[index].focus()
  }
  display(isDocumentHistory(page)?1:0)
  host.append(list,...panels)
  return panels
}
function renderDocuments(data,message=''){
  linkedReader?.clearMarkdown()
  gitBooks.clear()
  documentReader?.clearMarkdown()
  const host=el(page),kind=documentPages[page],c=data.change
  const active=data.current.find(item=>item.kind===kind)
  const past=c&&c.number!==data.latest,pending=c?.status==='pending'
  const canPropose=data.canPropose&&!dutyRoles.includes('audit')
  const status=host.querySelector('.docMessage')
  status.textContent=message
  while(status.nextSibling)status.nextSibling.remove()
  if(data.git)host.append(gitBooks.status(data,canPropose&&!past&&!pending))
  const [live,proposals]=documentTabs(host,kind,past)
  const current=node('article','','docSheet')
  const head=node('div','','line docHead')
  head.append(node('span',active.revision?documentRevision(active.revision):dgText('未作成'),'charterVersion'))
  if(active.chapters)head.append(documentButton(dgText('目次へ'),()=>moveFocus(current.querySelector('.gitToc [aria-current=page]')),'gitJump'))
  if(active.source)head.append(documentButton(dgText('発議 ')+active.source+dgText(' を見る'),()=>openProposal(active.source)))
  if(canPropose&&!pending&&!past&&!data.git?.current)head.append(documentButton(active.revision?dgText('修正を発議'):dgText('初版を発議'),()=>composeDocuments(data,false),'primary'))
  current.append(head)
  if(pending)current.append(documentButton(dgText('発議 ')+c.number+'　'+documentState(c),()=>host.querySelector('.docTabs button:last-child').click(),'docPending'))
  if(data.git?.current)current.append(gitBooks.pin(data.git.current,true))
  attachExplanation(current,data.current,null,dgText('現行版の要求対応表'),Math.max(...data.current.map(v=>v.source)))
  if(active.chapters)gitBooks.reader(current,active.chapters,documentTitles[kind]+dgText('の現行版'),active.source)
  else if(active.revision){
    const view=node('div','','docBody')
    current.append(view)
    documentReader=createMarkdown(true,{host:view,fullText:true,text:active.body,title:documentTitles[kind]+dgText('の現行版'),scope:passageScope(page,active.source)})
    documentReader.mountMarkdown([])
    const raw=node('details')
    raw.append(node('summary',dgText('原文を見る')),node('pre',active.body))
    current.append(raw)
  }else{
    current.append(node('p',documentHints[kind],'docIntro'))
    if(!pending)current.append(node('p',dgText('初版は影響分析の後、PM と PO がそれぞれ承認すると公開されます。'),'docMuted'))
  }
  live.append(current)
  if(c){
    const nav=node('div','','line docHistory')
    const older=documentButton(dgText('前の発議'),()=>openProposal(c.number-1))
    older.disabled=c.number<=1
    const newer=documentButton(dgText('次の発議'),()=>openProposal(c.number+1))
    newer.disabled=!past
    nav.append(node('strong',dgText('発議履歴　')+c.number+' / '+data.latest),older,newer)
    if(past)nav.append(documentButton(dgText('最新に戻る'),()=>openProposal()))
    proposals.append(nav,changeView(data))
  }else proposals.append(node('p',dgText('発議履歴はありません。'),'docMuted'))
  if(data.missing.length||!data.agent||data.stopped){
    const msg=[]
    if(!data.agent)msg.push(dgText('影響分析AIが未登録です。'))
    if(data.stopped)msg.push(dgText('AIの受付が停止中です。'))
    if(data.missing.length)msg.push(data.missing.join('・').toUpperCase()+dgText(' が未割当です。'))
    const note=node('aside',msg.join(' ')+dgText(' 発議は保存できます。'),'docAlert')
    if(dutyRoles.includes('manage'))note.append(documentButton(dgText('メンバーで設定'),()=>showPage('admin','push',true)))
    host.insertBefore(note,status.nextSibling)
  }
}
function changeView(data){
  const c=data.change,pending=c.status==='pending',before=c.before||data.current
  const panel=node('article','','docSheet docChange')
  const head=node('div','','line docHead')
  const state=pending&&c.git&&!data.git.match.valid?dgText('Git の照合待ち'):
    pending&&c.git&&data.git.match.integrated&&c.approvals.filter(a=>a.valid).length===2?dgText('現行版への反映待ち'):documentState(c)
  head.append(node('h3',dgText('発議 ')+c.number+'　'+documentTitles[c.origin]),node('strong',state,'docState'))
  panel.append(head,node('p',c.reason,'docReason'),node('small',c.authorName+dgText(' が発議　')+localDate(c.created)))
  if(c.git)gitBooks.review(panel,data)
  attachExplanation(panel,before,c.changes,dgText('発議 ')+c.number+dgText(' の要求対応表'),c.number)
  if(c.closureReason)panel.append(node('p',c.closedBy+'（'+c.closedRole.toUpperCase()+dgText('）が却下　')+c.closureReason,'docAlert'))
  if(c.analysis)panel.append(node('h4',dgText('影響範囲と改訂内容')),node('small',dgText('分析担当　')+c.analysis.agent+' ／ '+localDate(c.analysis.at)+dgText('　AIの提案は自動反映されません。')))
  else if(pending&&(!c.git||data.git.match.valid))panel.append(node('p',dgText('専用AIの分析が届くまで承認できません。「最新の状態に更新」で確認してください。'),'docMuted'))
  for(const old of before){
    const edit=c.changes.find(x=>x.kind===old.kind)
    const result=c.analysis?.items.find(x=>x.kind===old.kind)
    const section=node('section','','docReview')
    const line=node('div','','line')
    line.append(node('strong',documentTitles[old.kind]),node('span',edit?
      (old.revision?documentRevision(old.revision)+' → '+documentRevision(old.revision+1):dgText('初版')):dgText('変更なし'),'docTag'))
    if(result)line.append(node('b',impactLabels[result.impact],'docImpact '+result.impact))
    section.append(line)
    if(result){
      section.append(node('p',dgText('根拠　')+result.evidence),node('p',dgText('対応案　')+result.recommendation))
      if(!edit&&result.impact==='affected')section.append(node('small',dgText('この文書は改訂対象に含まれていません。関連する修正が必要か確認してください。'),'docCaution'))
    }
    if(edit?.chapters)gitBooks.compare(section,old,edit)
    else if(edit){
      const details=node('details'),grid=node('div','','docCompare')
      details.append(node('summary',dgText('変更前と変更案を比較')),grid)
      compareDocumentText(grid,old.body,edit.body)
      section.append(details)
    }
    panel.append(section)
  }
  if(c.analysis?.items.some(x=>x.impact==='uncertain')&&pending)
    panel.append(node('p',dgText('分析で判断できない項目があります。内容を補って再発議してください。'),'docAlert'))
  if(pending||c.approvals.length)panel.append(node('h4',dgText('変更案全体の承認')))
  for(const role of ['pm','po']){
    const a=c.approvals.find(x=>x.role===role)
    if(!pending&&!a)continue
    const line=node('div','','line docVote')
    line.append(node('strong',dutyTitles[role]),node('span',a?(a.valid?dgText('承認済み'):dgText('承認失効'))+'　'+a.name+' ／ '+localDate(a.at):dgText('未承認')))
    if(pending&&data.roles.includes(role)&&dutyRoles.includes(role)){
      if(!a?.valid){
        const approve=documentButton(role.toUpperCase()+dgText(' として承認'),()=>decideDocuments(c,'approve',role),'primary')
        approve.disabled=!c.analysis||c.analysis.items.some(x=>x.impact==='uncertain')||!!c.git&&!data.git.match.valid
        line.append(approve)
      }
      line.append(documentButton(role.toUpperCase()+dgText(' として却下'),()=>decideDocuments(c,'reject',role)))
    }
    panel.append(line)
  }
  if(pending&&data.canPropose&&c.mine){
    const actions=node('div','','line docEdit')
    if(!c.git)actions.append(documentButton(dgText('案を修正して再発議'),()=>composeDocuments(data,true)))
    else if(data.git.feed?.fresh)actions.append(documentButton(dgText('Git から再発議'),()=>gitBooks.compose(data,true)))
    actions.append(documentButton(dgText('取り下げる'),()=>decideDocuments(c,'withdraw')))
    panel.append(actions)
  }
  return panel
}

function compareDocumentText(grid,old,next){
  const a=old?old.split('\n'):[],b=next.split('\n')
  const limit=Math.min(a.length,b.length)
  let start=0,end=0
  while(start<limit&&a[start]===b[start])start++
  while(start+end<limit&&a.at(-1-end)===b.at(-1-end))end++
  for(const [label,lines] of [[dgText('変更前'),a],[dgText('変更案'),b]]){
    const cell=node('div'),text=node('pre')
    text.tabIndex=0
    text.setAttribute('aria-label',label)
    const changed=lines.slice(start,lines.length-end)
    const mark=node('mark',changed.length?changed.join('\n'):dgText('（該当行なし）'))
    if(start)text.append(lines.slice(0,start).join('\n')+'\n')
    text.append(mark)
    if(end)text.append('\n'+lines.slice(-end).join('\n'))
    cell.append(node('strong',label+'　'+(lines.length?dgText('差分開始 ')+(start+1)+dgText('行目'):dgText('未作成'))),text)
    grid.append(cell)
    // Keep the full context available even when a long common preamble precedes the edit.
    const details=grid.closest('details')
    details.addEventListener('toggle',()=>{
      if(details.open)text.scrollTop=Math.max(0,mark.offsetTop-text.offsetTop-42)
    })
  }
}

function documentForm(title,hint,submit,request,onSuccess){
  const host=el('docInputs'),project=selected,id=page,generation=documentLoad
  el('docDialogHeading').textContent=title
  el('docGuidance').textContent=hint
  el('sendDoc').textContent=submit
  el('sendDoc').disabled=false
  el('docForm').onsubmit=async e=>{
    e.preventDefault()
    if(documentBusy||generation!==documentLoad||project!==selected)return
    documentBusy=docDialog.inert=true
    el('docError').textContent=''
    try{
      const data=await request()
      if(generation!==documentLoad||project!==selected||page!==id)return
      closeDocumentDialog()
      if(onSuccess)return onSuccess(data)
      setDocumentHistory(true)
      renderDocuments(data,dgText('発議 ')+data.change.number+dgText(' を記録しました。')+documentState(data.change))
      moveFocus(el(page).querySelector('.docMessage'))
    }catch(error){
      if(generation===documentLoad)el('docError').textContent=error.constructor===Error?error.message:
        dgText('結果が不明です。内容を控え、再送前に最新の状態を確認してください。')
    }finally{documentBusy=docDialog.inert=false}
  }
  host.replaceChildren()
  docDialog.showModal()
  docDialog.scrollTop=0
  return host
}
function documentArea(title,text,limit,rows){
  const label=node('label',title),input=node('textarea')
  input.rows=rows
  input.maxLength=limit
  input.value=text
  input.required=true
  label.append(input)
  return label
}
function composeDocuments(data,replace,draftReason=''){
  const c=data.change,origin=replace?c.origin:documentPages[page],fields=[]
  const reason=documentArea(dgText('変更の理由'),replace?c.reason:draftReason,500,2)
  const content=documentForm(documentTitles[origin]+dgText('の')+(replace?dgText('再発議'):dgText('発議')),
    dgText('関連文書も同じ案に含められます。3文書と提案内容を専用AIに渡し、PM と PO が一式を承認します。')+
    (replace?dgText(' 以前の分析と承認は引き継ぎません。'):''),dgText('発議して影響分析を依頼'),()=>{
      const changes=fields.filter(x=>x.box.checked).map(x=>({kind:x.kind,body:x.input.value}))
      if(changes.some(x=>!x.body.trim()||x.body===data.current.find(v=>v.kind===x.kind).body))
        throw Error(dgText('対象の文書を変更してください。修正しない関連文書はチェックを外してください。'))
      return api(docPath(),'POST',{origin,latest:data.latest,reason:reason.lastChild.value,changes,replace:replace?c.id:null})
    })
  content.append(reason,node('small',dgText('本文は Markdown またはプレーンテキストで各48,000文字以内。')))
  reason.lastChild.placeholder=dgText('例　利用状況の変化を受け、上限を20件から30件へ。従来の仕様どおりに動かない場合は不具合として記録します。')
  content.append(node('p',dgText('送信前に、3文書と理由に認証情報・個人情報やAIに渡せない内容が含まれていないか確認してください。'),'docMuted'))
  for(const current of [...data.current].sort((a,b)=>Number(b.kind===origin)-Number(a.kind===origin))){
    const kind=current.kind,edit=replace?c.changes.find(x=>x.kind===kind):null
    const field=node('div','','docField'),toggle=node('label'),box=node('input')
    box.type='checkbox'
    box.checked=!!edit||kind===origin
    box.disabled=kind===origin
    box.dataset.kind=kind
    toggle.append(box,documentTitles[kind]+(kind===origin?dgText('（起点）'):dgText('も変更する')))
    const label=documentArea(documentTitles[kind]+dgText('の変更案'),edit?.body??current.body,48000,9)
    const input=label.lastChild
    const sync=()=>{label.hidden=input.disabled=!box.checked}
    box.onchange=sync
    sync()
    field.append(toggle)
    const impact=replace&&c.analysis?.items.find(x=>x.kind===kind)
    if(impact)field.append(node('p',dgText('AIの対応案　')+impact.recommendation,'docMuted'))
    field.append(label)
    content.append(field)
    fields.push({kind,box,input})
  }
  documentTrace.editor(content,data.current,fields)
  reason.lastChild.focus()
}
function decideDocuments(c,action,role){
  const reject=action==='reject'
  const reason=reject?documentArea(dgText('却下の理由'),'',500,3):null
  const label=action==='withdraw'?dgText('取り下げる'):role.toUpperCase()+dgText(' として')+(reject?dgText('却下'):dgText('承認'))
  const host=documentForm(dgText('発議 ')+c.number+dgText(' を')+label,
    action==='approve'?(c.git?dgText('両役がこのコミットを承認し、統合先の全章が一致したときに改版します。'):
      dgText('両役の承認が揃うと、次の文書をまとめて改版します。')):dgText('現行版は変わりません。'),label,()=>
      api(docPath()+'/decisions','POST',{action,role,requestId:c.id,reason:reason?.lastChild.value}))
  host.append(node('strong',c.changes.map(x=>documentTitles[x.kind]).join(' ・ ')),node('p',c.reason))
  if(c.git)host.append(gitBooks.pin(c.git))
  if(reason){host.append(reason);reason.lastChild.focus()}
}
