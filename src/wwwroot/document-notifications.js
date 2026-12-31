'use strict'
const documentAlerts=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const inboxLabel=t('自分宛ての文書発議を確認・既読にする','Review and mark document notifications as read')
  const noIssues=t('課題の通知はありません。','No issue notifications.')
  const failure=t('文書の通知を取得できません。再読み込みしてください。','Could not load document notifications. Refresh to try again.')
  const title=n=>t('文書発議 第'+n+'号','Document proposal '+n)
  const labels=roles=>roles.map(r=>r.toUpperCase()).join(t('・',' / '))
  const stage={
    analysis:t('影響分析待ち','Awaiting analysis'),uncertain:t('要確認・承認保留','Clarification needed'),
    gitCheck:t('Git の照合待ち','Check Git revision'),integration:t('Git 統合の確認待ち','Awaiting Git integration'),
    publish:t('現行版への反映待ち','Ready to apply'),approved:t('承認済み','Approved'),
    rejected:t('却下','Rejected'),withdrawn:t('取り下げ','Withdrawn'),superseded:t('差し替え済み','Superseded')
  }
  let data=null,failed=false,generation=0
  const approvers=x=>x.waiting.filter(r=>x.roles.includes(r)&&dutyRoles.includes(r))
  function mine(x){
    if(x.stage==='approval')return approvers(x).length>0
    if(x.stage==='publish')return !dutyRoles.includes('audit')
    return x.author
  }
  function guidance(x){
    const roles=labels(approvers(x))
    switch(x.stage){
      case 'approval':return roles?
        t(roles+' として分析結果と変更案を確認してください。','Review the changes and analysis as '+roles+'.'):
        t(labels(x.waiting)+' の判断を待っています。','Waiting for a decision from '+labels(x.waiting)+'.')
      case 'analysis':return t('分析結果が届くと承認できます。','Approval is available after the impact analysis.')
      case 'uncertain':return x.author?t('要確認の箇所を補って再発議してください。','Clarify the open questions and resubmit.'):
        t('発議者による修正が必要です。','The author needs to revise the proposal.')
      case 'gitCheck':return t('承認の前に Git の取得状態と対象の版を確認してください。','Check the Git connection and revision before approving.')
      case 'integration':return t('両者が承認済みです。Git の統合結果を確認してください。','Both roles approved. Check the Git integration.')
      case 'publish':return t('統合済みの内容と現行版への反映手順を確認してください。','Review the integrated changes before applying them.')
      default:return ''
    }
  }
  function destination(x){
    const id=Object.keys(documentPages).find(k=>documentPages[k]===x.origin)
    return {id,number:x.number,href:projectPath(id)+'#history/'+x.number}
  }
  function proposalLink(x,label,style){
    const link=node('a',label,style)
    const {id,href}=destination(x)
    link.href=href
    link.onclick=navigateTo(id,href)
    link.setAttribute('aria-label',label+' · '+title(x.number))
    return link
  }
  function card(x,decision=false){
    const item=node('article','',decision?'documentTask proposalCard':'proposalCard')
    item.dataset.proposal=x.number
    const meta=node('div','','proposalMeta')
    if(x.unread)meta.append(node('strong',t('未読','Unread'),'proposalUnread'))
    meta.append(node('span',title(x.number)),node('time',localDate(x.at)))
    meta.lastChild.dateTime=x.at
    const state=x.stage==='approval'?t(labels(x.waiting)+' 承認待ち','Awaiting '+labels(x.waiting)+' approval'):stage[x.stage]
    const line=node('div','','proposalMeta')
    line.append(node('strong',x.changed.map(k=>documentTitles[k]).join(t('・',', '))),node('span',state,'docState'))
    const info=node('div','','proposalInfo')
    info.append(meta,line)
    const hint=guidance(x)
    if(hint)info.append(node('p',hint))
    const link=proposalLink(x,hint?t('変更案を確認','Review proposal'):t('結果を見る','View outcome'))
    item.append(info,link)
    return item
  }
  function hideTask(){document.querySelector('.documentTask')?.remove()}
  function renderTask(){
    const old=document.querySelector('.documentTask')
    const reader=usesReader('decisions')
    const current=data?.task
    const visible=current&&(reader||!el('decisionMine').checked||mine(current))
    const empty=el('decisionRows').querySelector('.decisionEmpty')
    if(empty)empty.hidden=!!visible||failed
    if(page!=='decisions'||choiceDetail)return hideTask()
    const message=failed?failure:!current&&documentOnly()?dgText('審議中の文書はありません。'):''
    if(!visible&&!message)return hideTask()
    const key=JSON.stringify(visible?current:message)
    const anchor=reader?el('viewHint'):el('decisionBody').hidden?el('decisionError'):el('decisionMine').closest('.decisionOrder')
    if(old?.dataset.signal===key&&old.previousElementSibling===anchor)return
    const box=visible?card(current,true):node('p',message,'documentTask')
    box.dataset.signal=key
    const focused=old?.contains(document.activeElement)
    hideTask()
    anchor.after(box)
    if(focused)box.querySelector('a')?.focus({preventScroll:true})
  }
  function counts(){
    const issues=Number(el('inbox').dataset.unread)||0
    const unread=issues+(data?.unread||0)
    const badge=el('railNav').querySelector('.unread')
    const proposals=Number(!!data?.task)
    const total=proposals+(dashboard?dashboard.items.length+Number(wordmarkPending(dashboard.wordmark)):0)
    const documents=t('審議中の文書発議 '+proposals+'件','Pending document proposals: '+proposals)
    const summary=dashboard?dgText('判断待ち ')+decisionCount(total):documents
    const text=(target,value)=>{if(target&&target.textContent!==value)target.textContent=value}
    text(badge,failed?'!':unread?String(unread):'')
    if(badge)badge.title=failed?failure:t('未読 '+unread+'件',unread+' unread')
    text(el('bell'),failed?failure:dgText('通知　未読 ')+unread+dgText(' 件'))
    el('readAll').disabled=failed||unread===0
    workspaceDisplay.pending(failed||total>0)
    const pending=el('railNav').querySelector('.decisionBadge')
    text(pending,failed?'?':total?String(total):'')
    if(pending)pending.title=failed?failure:summary
    if(readerView==='decisions'&&documentOnly()){
      const hint=el('viewHint')
      if(!data?.task||failed)text(hint,failed?'':documents)
      else if(hint.firstElementChild?.getAttribute('href')!==destination(data.task).href)
        hint.replaceChildren(proposalLink(data.task,documents,'pendingProposal'))
    }
    if(readerView==='inbox'&&!dutyRoles.some(r=>r==='manage'||r==='audit'))
      text(el('viewHint'),failed?'':t('未読 '+unread+'件',unread+' unread'))
    const count=el('overviewLinks').querySelector('.proposalCount')
    text(count,failed?t('文書の件数不明','Document count unavailable'):summary)
    if(dashboard){
      const current=data?.task
      const visible=current&&(!el('decisionMine').checked||mine(current))
      showWaitingSummary(visible?destination(current):null,failed)
      el('decisionMine').closest('.decisionOrder').hidden=!total
    }
  }
  function renderInbox(){
    const reader=usesReader('inbox')
    const slot=el(reader?'readerNotices':'documentNotices')
    if(reader&&readerView!=='inbox')return
    const items=[...(data?.results||[])]
    if(data?.task&&(data.task.author||data.task.roles.length))items.push(data.task)
    const only=reader&&!dutyRoles.includes('manage')&&!dutyRoles.includes('audit')
    if(!items.length&&!only&&!failed){slot.hidden=true;slot.replaceChildren();return}
    const key=JSON.stringify([failed,items])
    if(!slot.hidden&&slot.dataset.signal===key)return
    const focused=slot.contains(document.activeElement)
    const proposal=focused?document.activeElement.closest('[data-proposal]')?.dataset.proposal:null
    slot.hidden=false
    slot.dataset.signal=key
    const head=node('div','','line')
    head.append(node('h3',t('文書の発議','Document proposals')))
    if(reader&&data?.unread)head.append(button(t('文書を既読にする','Mark proposals as read'),()=>run(()=>markRead(false))))
    slot.replaceChildren(head)
    if(failed)slot.append(node('p',failure,'docAlert'))
    else if(!items.length)slot.append(node('p',dgText('通知はありません。')))
    else{
      if(data.results.length)slot.append(node('small',t('直近20件の結果と、審議中の発議を古い順に表示します。','Up to 20 recent outcomes and the current proposal, oldest first.')))
      for(const x of items)slot.append(card(x))
    }
    if(focused)(slot.querySelector('[data-proposal="'+proposal+'"] a')||el(reader?'viewRefresh':'latest')).focus({preventScroll:true})
  }
  function render(){
    counts()
    renderTask()
    renderInbox()
  }
  function clear(){
    generation++
    clearWaitingLink()
    data=null
    failed=false
    hideTask()
    for(const id of ['readerNotices','documentNotices']){
      el(id).replaceChildren()
      el(id).hidden=true
    }
  }
  async function refresh(){
    if(!selected||!token||!dutyRoles.length)return
    const project=selected,version=++generation
    try{
      const next=await api(docPath()+'/notifications')
      if(version!==generation||selected!==project)return
      data=next
      failed=false
    }catch{
      if(version!==generation||selected!==project)return
      data=null
      failed=true
    }
    render()
    return !failed
  }
  async function markRead(withIssues){
    const project=selected,stamp=data?.stamp
    const path=withIssues?'/'+project+'/notifications/read':docPath()+'/notifications/read'
    try{
      await api(path,'POST',withIssues?{through:receipt,documentStamp:stamp}:{stamp})
    }catch(error){
      if(project===selected)await refresh()
      if(error.status===409)throw Error(t('通知が更新されました。新しい内容を確認してください。','Notifications changed. Check the updated list.'))
      if(error.status)throw Error(t('既読にできませんでした。権限と接続を確認してください。','Could not mark notifications as read. Check your permissions and connection.'))
      throw error
    }
    if(project!==selected)return
    await refresh()
    if(withIssues&&project===selected)await loadInbox()
    if(!withIssues)nextFocus=el('viewRefresh')
    return t('通知を既読にしました。','Notifications marked as read.')
  }
  function poll(){if(!document.hidden&&!busy&&!el('home').hidden)refresh()}
  setInterval(poll,30000)
  document.addEventListener('visibilitychange',poll)
  window.addEventListener('online',poll)
  return {inboxLabel,noIssues,counts,refresh,render,hideTask,clear,markRead}
})()
