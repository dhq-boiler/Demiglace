'use strict'
const railItems = [
  ['projectHub',dgText('プロジェクト'),'M3 6h7l2 2h9v12H3zM3 11h18'],
  ['specDoc',dgText('要件定義書'),'M6 3h12v18H6zM9 8h6M9 12h3M9 16l2 2 4-4'],
  ['basicDoc',dgText('基本設計書'),'M3 4h18v16H3zM3 9h18M10 9v11'],
  ['detailDoc',dgText('詳細設計書'),'M5 3h14v18H5zM10 9l-3 3 3 3M14 9l3 3-3 3'],
  ['charter',dgText('プロジェクト憲章'),'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14'],
  ['records',recordDesk.name,'M5 3h14v18H5zM8 8h8M8 12h8M8 16h5'],
  ['decisions',dgText('意思決定'),'M3 3h7v8H3zM14 3h7v5h-7zM3 15h7v6H3zM14 12h7v9h-7z'],
  ['chamber',dgText('要件審議'),'M5 3h14v18H5zM9 8h6M9 12h6M9 16h3'],
  ['journal',dgText('システム監査'),'M12 2l9 4v6q-1 6-9 10-8-4-9-10V6zM8 12l3 3 5-6'],
  ['issues',dgText('課題一覧'),'M3 6l2 2 4-5M12 6h9M3 13l2 2 4-5M12 13h9M4 20h4M12 20h9'],
  ['operations',operationsDesk.name,'M3 5h18v14H3zM3 12h5l2-4 4 8 2-4h5'],
  ['pulls',dgText('プルリクエスト'),'M6 8v8M4 6a2 2 0 1 0 4 0 2 2 0 1 0-4 0M4 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0M16 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0M18 16V9q0-3-3-3h-3l3-3m-3 3 3 3'],
  ['tagManager',dgText('タグ管理'),'M3 3h9l9 9-9 9-9-9zM8 8h.1'],
  ['inbox',dgText('通知'),'M3 17h18l-2-3V9a7 7 0 00-14 0v5zM10 21h4'],
  ['reportTop',dgText('開いている課題'),'M5 3h14v18H5zM10 8l6 4-6 4z'],
  ['clients',dgText('連携キー'),'M14 13a6 6 0 10-3-3L3 18v3h4v-3h3zM16 7h.1'],
  ['devices',dgText('Windows 端末'),'M3 4h18v13H3zM12 17v4M8 21h8'],
  ['cloud',dgText('クラウド見積'),'M6 18a4 4 0 010-8 6 6 0 0112-1 4.5 4.5 0 010 9zM9 9l3 3 3-3M12 12v4M9 14h6'],
  ['trialBudget',dgText('試験予算'),'M3 5h18v15H3zM3 9h18M7 15h4'],
  ['protection',dgText('証跡の保護'),'M5 10h14v11H5zM8 10V7a4 4 0 018 0v3M12 14v3'],
  ['admin',dgText('メンバー'),'M12 8a4 4 0 11-8 0 4 4 0 018 0M2 21v-2a6 5 0 0112 0v2M16 5q6 3 0 6M17 15q5 1 5 6'],
  ['projectSettings',settingsDesk.labels.projectSettings,'M2 7h7M15 7h7M2 17h12M20 17h2M15 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0M20 17a3 3 0 1 1-6 0 3 3 0 1 1 6 0'],
  ['personalSettings',settingsDesk.labels.personalSettings,'M14 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M2 21v-1a6 6 0 0 1 6-6h2M13 17h3M20 17h2M20 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0']
]
const workspacePaths={
  ...Object.fromEntries(railItems.map(([id,,path])=>[id,path])),
  dashboard:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  books:'M3 4h4v16H3zM7 4h4v16H7zM13 5l4-1 5 15-4 1zM3 8h8M3 16h8',
  languages:'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20M12 2a4 10 0 0 0 0 20 4 10 0 0 0 0-20M3 9h18M3 15h18',
  agent:'M12 3v4M9 3h3M3 8h18v12H3zM1 13v3M23 13v3M8 12v2M16 12v2M10 17h4',
  light:'M12 8a4 4 0 1 1 0 8 4 4 0 1 1 0-8M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
  dark:'M20.6 14A9 9 0 0 1 10 3.4 9 9 0 1 0 20.6 14Z',
  system:'M3 4h18v13H3zM12 17v4M8 21h8',
  keyboard:'M2 5h20v14H2zM6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15h8',
  edit:'M4 15l12-12 5 5L9 20l-6 1zM13 6l5 5',
  menu:'M3 5h18M3 12h18M3 19h18',
  flow:'M3 3h6v6H3zM15 15h6v6h-6zM9 6h6q3 0 3 3v3m-3-3 3 3 3-3M3 15h6v6H3zM6 9v6',
  refresh:'M20 10a8 8 0 1 0-1 7M20 4v6h-6',
  list:'M4 5h1m4 0h11M4 12h1m4 0h11M4 19h1m4 0h11',
  board:'M3 4h4v12H3zM10 4h4v16h-4zM17 4h4v8h-4z',
  save:'M4 3h13l4 4v14H3V3zM8 3v6h8V3M8 21v-7h8v7',
  check:'M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0M8 12l3 3 5-6',
  play:'M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0M10 8.5l5 3.5-5 3.5z',
  timeline:'M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2',
  bug:'M8 8h8a2 2 0 0 1 2 2v5a6 6 0 0 1-12 0v-5a2 2 0 0 1 2-2M9 8V6a3 3 0 0 1 6 0v2M12 13v8M3 6l3 4m12 0 3-4M2 13h4m12 0h4M3 20l4-3m10 0 4 3',
  feature:'M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z',
  improvement:'M3 18l7-7 4 4 7-9M14 6h7v7',
  task:'M4 4h16v16H4zM8 12l3 3 5-6',
  next:'M9 5l7 7-7 7'
}
function workspaceIcon(key){
  const path=workspacePaths[key]
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
  svg.setAttribute('viewBox','0 0 24 24')
  svg.setAttribute('aria-hidden','true')
  const line=document.createElementNS(svg.namespaceURI,'path')
  line.setAttribute('d',path)
  svg.append(line)
  svg.setAttribute('class','workspaceIcon')
  svg.setAttribute('focusable','false')
  return svg
}
const actionIcons={
  openProjectTimeline:'timeline',
  menuToggle:'menu',projectOverview:'dashboard',openCharter:'timeline',manageTags:'tagManager',
  configureFlow:'flow',reloadCharter:'refresh',listView:'list',boardView:'board',newReview:'check',
  quickSave:'save',saveIssue:'save',refresh:'refresh',decisionRefresh:'refresh',loadIssues:'refresh',
  tagReload:'refresh',viewRefresh:'refresh',refreshTimeline:'refresh',refreshAudit:'refresh'
}
for(const [id,key] of Object.entries(actionIcons))el(id).prepend(workspaceIcon(key))
for(const [target,key] of Object.entries({issueInfo:'chamber',playVersion:'play',recipeSummary:'list',comments:'timeline'})){
  document.querySelector('#issueNav a[href="#'+target+'"]').prepend(workspaceIcon(key))
}
function closeMenu(){
  el('menuToggle').setAttribute('aria-expanded','false')
}
el('menuToggle').onclick=()=>{
  const menu=el('menuToggle')
  menu.setAttribute('aria-expanded',String(menu.getAttribute('aria-expanded')!=='true'))
}
document.addEventListener('focusin',e=>{
  if(!el('rail').contains(e.target))closeMenu()
})
document.addEventListener('keydown',e=>{
  if(e.key==='Escape' && el('menuToggle').getAttribute('aria-expanded')==='true'){
    closeMenu()
    el('menuToggle').focus()
  }
  if(e.key==='/' && !busy && !e.ctrlKey && !e.metaKey && !e.altKey &&
     !e.target.closest('input,select,textarea,[contenteditable],dialog') && !el('home').hidden && !el('issues').hidden){
    e.preventDefault()
    closeMenu()
    showPage('issues')
    moveFocus(el('query'))
  }
})
const issuePages=['reportTop','playback','activity','comments']
const shortcuts={query:'issues',issueHeading:'reportTop',issueInfo:'reportTop',playVersion:'playback',
  playStatus:'playback',compareSummary:'playback',recipeSummary:'activity',comments:'comments'}
let page='',deferredRoute=false
function allowedPages(){
  const access=dutyAccess(dutyRoles)
  return railItems.filter(([id])=>access[id] && !el('home').hidden && (usesReader(id)||!el(id).closest('[hidden]')))
}
const routes={operations:'operations',projectSettings:'settings',records:'decision-records',pulls:'pulls',specDoc:'requirements-spec',basicDoc:'basic-design',detailDoc:'detailed-design',issues:'issues',charter:'charter',decisions:'judges',chamber:'requirements',journal:'audit',tagManager:'tags',
  inbox:'notifications',clients:'clients',devices:'devices',cloud:'cloud',trialBudget:'budget',protection:'protection',admin:'members'}
const issueSections={reportTop:'',playback:'/playback',activity:'/recipes',comments:'/timeline'}
let choiceDetail=null
function projectPath(id,number){
  if(id==='personalSettings')return '/projects/preferences'
  if(!selected||id==='projectHub')return '/projects'
  const base='/projects/'+selected
  if(id==='overview')return base
  if(issuePages.includes(id))return base+'/issues/'+(current?.number||'new')+issueSections[id]
  if(id==='records')return base+'/decision-records'+(number?'/'+number:'')
  if(id==='operations')return base+'/operations'+(number?'/'+number:'')
  if(id==='pulls')return base+'/pulls'+(number?'/'+number:'')
  if(id==='decisions')return base+'/judges/'+(number||'')
  return base+'/'+routes[id]
}
function route(){
  const [,root,project,part,number,section]=location.pathname.split('/')
  const [legacy,key]=location.hash.slice(1).split('/')
  if(issuePages.includes(legacy)||railItems.some(([id])=>id===legacy))
    return {project,id:legacy,key}
  if(root!=='projects')return {}
  if(project==='preferences')return {id:'personalSettings'}
  if(!project)return {id:'projectHub'}
  if(!part)return {project,id:'overview'}
  if(part==='issues'&&number){
    const id=Object.keys(issueSections).find(k=>issueSections[k]===(section?'/'+section:''))
    return {project,id,number}
  }
  return {project,id:Object.keys(routes).find(k=>routes[k]===part),number}
}
function navigateTo(id,href){
  return event=>{
    if(event.defaultPrevented||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey||event.button>0)return
    event.preventDefault()
    if(busy)return
    if(href)history.pushState(null,'',href)
    showPage(id,href?'replace':'push',true)
  }
}
el('projectOverview').onclick=navigateTo('overview')
settingsDesk.initialize()
function drawOverview(){
  const links=el('overviewLinks')
  links.replaceChildren()
  for(const [key,label] of allowedPages()){
    const integrations=key==='clients'&&workspaceDisplay.highlightKeys()
    if(['projectHub','personalSettings','reportTop'].includes(key)||settingsDesk.nested.has(key)&&!integrations)continue
    const link=node('a','')
    link.href=projectPath(key)
    link.onclick=navigateTo(key)
    const caption=integrations?(document.documentElement.lang==='en'?'AI integrations':'AI連携'):label
    const help=integrations?(document.documentElement.lang==='en'?'Manage scoped keys for MCP and REST.':'MCP・REST で使う連携キーと権限を管理'):dutyAccess(dutyRoles)[key]
    link.append(workspaceIcon(key),node('strong',caption),node('span',help))
    if(key==='issues'&&!usesReader(key))link.append(node('b',refs.length+dgText('件')))
    if(key==='decisions')link.append(node('b','','proposalCount'))
    workspaceDisplay.mark(link,key)
    link.append(workspaceIcon('next'))
    links.append(link)
  }
  workspaceDisplay.offer(links)
  documentAlerts.counts()
}
function updateIssueTab(id){
  const section={reportTop:dgText('詳細'),playback:dgText('再現と検証'),activity:dgText('再現手順'),comments:dgText('タイムライン')}
  document.title=el('heading').textContent+' ｜ '+section[id]+' | '+el('issueHeading').textContent+' | Demiglace'
}
function showPage(id,mode='push',focus=false,invite=false){
  const allowed=allowedPages().map(([key])=>key)
  if(!allowed.length)return
  if(id==='overview'&&selected)drawOverview()
  else if(issuePages.includes(id) && allowed.includes('reportTop')){
    if(!current)id='reportTop'
  }else if(!allowed.includes(id)){
    const home=dutyRoles.length===1?dutyHome[dutyRoles[0]]:'issues'
    id=[home,'issues','decisions','chamber','journal','admin'].find(key=>allowed.includes(key))||allowed[0]
  }
  if(id!=='decisions'||mode==='push'){
    const previous=choiceDetail
    choiceDetail=null
    if(previous?.pending&&dashboard)showDecisions()
    if(previous&&!previous.pending)showWordmark(dashboard?.wordmark)
  }
  el('decisions').classList.toggle('choiceOnly',!!choiceDetail&&!choiceDetail.pending)
  el('decisions').classList.toggle('pendingOnly',!!choiceDetail?.pending)
  el('projectOverview').href=projectPath('overview')
  const changed=page!==id
  el('settingReturn').hidden=!settingsDesk.nested.has(id)
  el('settingReturn').href=projectPath('projectSettings')
  if(id==='projectSettings'&&(changed||focus||!el('settingGroups').childElementCount))settingsDesk.project(allowed,changed)
  if(changed && id==='tagManager')resetTagReturn()
  if(changed && ['clients','devices','inbox'].includes(page))el(page).open=false
  if(changed && page==='playback')el('playback').querySelectorAll('video').forEach(v=>v.pause())
  if(changed&&documentPages[page])resetDocuments()
  if(changed)recordDesk.reset()
  if(changed&&page==='operations')operationsDesk.reset()
  const opsRoute=id==='operations'&&mode==='replace'&&route().project===selected?route().number:null
  if(changed&&page==='pulls')prDesk.leave()
  const prRoute=id==='pulls'&&mode==='replace'&&route().project===selected?route().number:null
  const recordId=id==='records'&&mode==='replace'&&route().project===selected?route().number:null
  page=id
  if(id==='operations'&&(changed||focus||mode==='push'||!el(id).childElementCount))operationsDesk.open(opsRoute)
  if(id==='records'&&(changed||focus||mode==='push'||!el(id).childElementCount))recordDesk.open(recordId)
  if(changed)observeIssues()
  describeDuty(id)
  if(documentPages[id]&&(changed||focus||!el(id).childElementCount))
    openDocuments(id,mode==='replace'&&route().project===selected?linkedProposal(id):null)
  if(id==='charter'&&(changed||focus||!charterLoaded))loadCharterPage()
  if(id==='pulls'&&(changed||focus||mode==='push'))prDesk.open(prRoute)
  if(id==='trialBudget' && !busy && (changed || !el('trialSummary').childElementCount))enterTrialBudget()
  if(id==='cloud' && changed && !busy && !el('quoteOutput').hidden && el('quoteOutput').dataset.quote)
    queueMicrotask(()=>openQuote(el('quoteOutput').dataset.quote))
  const detail=issuePages.includes(id)
  const inspect=usesReader(id)
  if(id!=='decisions')documentAlerts.hideTask()
  if((id==='decisions'||id==='inbox'||id==='overview')&&(changed||focus)&&!inspect)documentAlerts.refresh()
  const managing=id==='admin'&&!inspect&&dutyRoles.includes('manage')
  if(managing&&(focus||changed||mode==='push')){
    showMemberGroup(false)
    edit(null,invite)
  }
  const inviting=managing&&!el('memberForm').hidden&&!el('name').readOnly
  const list=id==='issues'&&!inspect
  const hide=(target,off)=>target.classList.toggle('offPage',off)
  for(const child of el('panel').children){
    if(child.id)hide(child,child.id==='issues' ? !(list||detail||id==='inbox') : child.id!==id)
  }
  if(inspect){
    hide(el('viewReader'),false)
    el('viewReader').hidden=false
    if(readerView!==id)openReader(id)
  }else if(readerView)resetReader()
  hide(el('projectHub'),id!=='projectHub')
  hide(el('personalSettings'),id!=='personalSettings')
  hide(el('panel'),id==='personalSettings')
  hide(el('issues').firstElementChild,!list)
  for(const key of ['workspace','gitImport','pullQueue'])hide(el(key),!list)
  hide(el('issueTools'),!list && id!=='inbox')
  hide(el('inbox'),id!=='inbox')
  hide(el('reportTop'),!detail)
  for(const key of ['quickSave','translatedBody','workThreads','gitPanel','translationPanel','inspectionPanel','procedurePanel','effortPanel','drillPanel','delegationPanel','workPanel','report'])hide(el(key),id!=='reportTop')
  if(id!=='reportTop')el('workThreads').open=false
  hide(el('playback'),id!=='playback')
  el('playEmpty').hidden=id!=='playback'||!el('playback').hidden
  el('emptyPlayHint').textContent=writable?dgText('再現手順を作成し、確定するとここで再生・検証できます。'):dgText('編集担当者が手順を確定すると、ここで結果を確認できます。')
  hide(el('activity'),!['activity','comments'].includes(id))
  hide(el('recipes'),id!=='activity')
  hide(el('comments'),id!=='comments')
  if(id==='comments'&&changed)loadTimeline()
  if(id!=='comments'){clearTimeout(timelineTimer);timelinePopup(false)}
  hide(el('exports'),id!=='comments')
  for(const a of el('issueNav').querySelectorAll('a')){
    a.dataset.target??=a.hash.slice(1)
    const dest=shortcuts[a.dataset.target]
    a.href=projectPath(dest)
    hide(a,!current && ['playback','activity','comments'].includes(dest))
    a.removeAttribute('aria-current')
    if(dest===id)a.setAttribute('aria-current','page')
  }
  workspaceDisplay.issue(list,detail)
  const target=el(inspect?'viewReader':id)
  if((changed||focus) && target.tagName==='DETAILS')target.open=true
  if(id==='activity' && (changed||focus))el('recipes').open=true
  const menu=detail?'reportTop':settingsDesk.nested.has(id)?'projectSettings':id
  for(const link of el('railNav').querySelectorAll('a[data-page]')){
    link.href=projectPath(link.dataset.page)
    if(link.dataset.page!==menu)link.removeAttribute('aria-current')
    else{
      const group=link.closest('.documentGroup')
      if(group && (changed||focus||!link.hasAttribute('aria-current')))group.open=true
      link.setAttribute('aria-current','page')
    }
  }
  if(detail)updateIssueTab(id)
  else{
    const label=inviting?dgText('メンバーを招待'):id==='overview'?dgText('プロジェクトダッシュボード'):
      id==='issues'?issueDesk(dutyRoles).title:railItems.find(([key])=>key===id)[1]
    document.title=(selected&&!['projectHub','personalSettings'].includes(id)?el('heading').textContent+' ｜ ':'')+label+' | Demiglace'
  }
  const fragment=mode==='replace'&&(documentPages[id]||id==='charter')&&route().project===selected&&
    (passageTarget(id)||isDocumentHistory(id))?location.hash:''
  const language=new URLSearchParams(location.search).get('lang')===document.documentElement.lang?'?lang='+document.documentElement.lang:''
  const path=projectPath(id,id==='records'?recordId:id==='operations'?opsRoute:id==='pulls'?prRoute:choiceDetail?.sequence)+(inviting?'/invite':'')+language+fragment
  if(!deferredRoute&&location.pathname+location.search+location.hash!==path)history[mode+'State'](null,'',path)
  closeMenu()
  if(changed||focus)window.scrollTo(0,0)
  if(focus){
    const heading=inviting?el('mode'):detail?el('issueHeading'):target.querySelector('summary,h2,h3')||target
    if(!heading.matches('summary'))heading.tabIndex=-1
    moveFocus(heading)
  }
}
async function restorePage(){
  const {id,key,number,project}=route()
  if(!leaveDocumentDialog()){
    history.replaceState(null,'',projectPath(page))
    return
  }
  if(project&&project!==selected){
    if(!discardDraft()||!leaveBill()||!leaveDecision()){
      history.replaceState(null,'',projectPath(page,choiceDetail?.sequence))
      return
    }
    await refreshProject(project,'',true)
    if(selected!==project)return showPage('projectHub','replace')
  }
  const prior=choiceDetail
  choiceDetail=null
  if(prior?.pending&&dashboard)showDecisions()
  if(prior&&!prior.pending)showWordmark(dashboard?.wordmark)
  if(id==='decisions'&&number&&dashboard?.items.some(x=>x.number===number)){
    choiceDetail={pending:true,sequence:number}
    showDecisions()
  }else if(id==='decisions'&&number&&dutyRoles.includes('manage')&&!usesReader(id)&&!el('issues').hidden){
    try{
      choiceDetail=await api('/'+selected+'/wordmark/requests/'+number)
      showWordmark(choiceDetail)
    }catch(error){
      showPage('decisions','replace')
      throw error
    }
  }
  if(issuePages.includes(id) && !el('issues').hidden){
    const issue=refs.find(x=>number?String(x.number)===number:x.id===key)
    if(issue || ((number||key)==='new' && writable)){
      if(el('reportTop').hidden || current?.id!==issue?.id){
        if(!discardDraft()){history.replaceState(null,'',projectPath(page));return}
        await openReport(issue?.id,false,false)
      }
    }else return showPage('issues','replace')
  }
  showPage(id,'replace',true,id==='admin'&&number==='invite')
  if(page==='trialBudget')await loadTrials()
}
window.addEventListener('popstate',()=>{
  if(el('home').hidden||location.hash&&!passageTarget(route().id)&&!isDocumentHistory(route().id))return
  if(busy)deferredRoute=true
  else run(restorePage)
})
window.addEventListener('hashchange',()=>{
  if(el('home').hidden)return
  const id=location.hash.slice(1).split('/')[0]
  if(!issuePages.includes(id)&&!railItems.some(([key])=>key===id))return
  if(busy)deferredRoute=true
  else run(restorePage)
})
function updateNavigation(){
  if(sessionScreen.pending)return
  const nav=el('railNav')
  const visible=allowedPages()
  const signature=visible.length?String(systemAdmin)+visible.map(([id])=>id).join()+'|'+dutyRoles.join()+'|'+workspaceDisplay.signature():''
  if(nav.dataset.items!==signature){
    nav.dataset.items=signature
    nav.replaceChildren()
    let documents
    for(const [id,label] of visible){
      if(settingsDesk.nested.has(id))continue
      const link=document.createElement('a')
      link.dataset.page=id
      workspaceDisplay.mark(link,id)
      link.href=projectPath(id)
      link.append(workspaceIcon(id),id==='projectHub'?(systemAdmin?dgText('プロジェクト一覧'):dgText('参加先')):id==='issues'?issueDesk(dutyRoles).title:label)
      const action=dutyAccess(dutyRoles)[id]
      link.title=action
      if(action.startsWith(dgText('閲覧のみ')))link.append(node('small',dgText('閲覧'),'readBadge'))
      if(id==='inbox')link.append(node('span','','unread'))
      if(id==='decisions')link.append(node('span','','decisionBadge'))
      link.onclick=navigateTo(id)
      if(id==='charter'||id==='records'||documentPages[id]){
        if(!documents){
          const group=node('details','','documentGroup')
          const toggle=node('summary','')
          toggle.append(workspaceIcon('books'),dgText('ドキュメント'))
          documents=node('div','')
          group.append(toggle,documents)
          nav.append(group)
        }
        if(id==='charter')documents.prepend(link)
        else documents.append(link)
      }else nav.append(link)
    }
    workspaceDisplay.offer(nav)
  }
  if(!visible.length){
    page=''
    document.title=dgText('ログイン | Demiglace')
    return
  }
  updateUnread()
  if(deferredRoute){
    deferredRoute=false
    queueMicrotask(()=>run(restorePage))
  }else showPage(page,'replace')
}
el('openRecipes').onclick=()=>{
  showPage('activity')
  moveFocus(el('recipeSummary'))
}
for(const link of document.querySelectorAll('#issueNav a,#shortcuts a')){
  link.onclick=event=>{
    event.preventDefault()
    const key=link.dataset.target||link.hash.slice(1)
    if(busy||el('home').hidden)return
    showPage(shortcuts[key])
    if(page==='playback'&&!el('playEmpty').hidden)return moveFocus(el('emptyPlayTitle'))
    moveFocus(key==='comments'?el('comments').querySelector('h3'):el(key))
  }
}
function updateUnread(){
  documentAlerts.counts()
}
function updateStatePicks(selectedState){
  const box=el('statePicks')
  const counts={'':refs.length,unfinished:0}
  for(const item of refs){
    const state=shownState(item)
    counts[state]=(counts[state]||0)+1
    if(!isEnd(issueFlow,item.state))counts.unfinished++
  }
  for(const [state,label] of Object.entries({'':dgText('すべて'),...statusChoices()})){
    let pick=box.querySelector('[data-state="'+state+'"]')
    if(!pick){
      pick=button(label,()=>{
        el('statusFilter').value=state
        render()
      })
      pick.dataset.state=state
      pick.append(node('span',''))
      box.append(pick)
    }
    pick.lastChild.textContent=counts[state]||0
    pick.setAttribute('aria-pressed',String(state===selectedState))
  }
}
resumeSession()
