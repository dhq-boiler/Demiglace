'use strict'
const charterDialog=el('constitution')
const testNames={unit:dgText('ユニットテスト'),integration:dgText('統合テスト'),system:dgText('システム検証テスト'),regression:dgText('回帰テスト'),ux:dgText('ユーザビリティテスト'),
  accessibility:dgText('アクセシビリティテスト'),performance:dgText('性能テスト'),security:dgText('セキュリティテスト'),device:dgText('実機テスト')}
let charterData,amendmentOrigin=null,charterBusy=false
const canViewFlow=roles=>roles.some(r=>['manage','read','write','run','approve','audit'].includes(r))
const mandatoryTests=policy=>policy.mandatory.map(k=>testNames[k]).join('・')
let charterGeneration=0,charterLoaded=false,principlesReader,revisionReader
function renderPrinciples(host,text,title,revision){
  host.replaceChildren()
  if(!text){
    host.textContent=dgText('標準の議決条件と必須テストを適用しています。')
    return
  }
  const view=createMarkdown(true,{host,text,title,fullText:true,scope:passageScope('charter',revision)})
  view.mountMarkdown([])
  return view
}
function resetCharterPage(){
  principlesReader?.clearMarkdown()
  charterGeneration++
  charterLoaded=false
  el('charterRules').hidden=el('charterFlow').hidden=el('configureFlow').hidden=true
  el('handoffCharter').hidden=true
  el('handoffCharter').replaceChildren()
  el('charterTransitions').open=false
  for(const id of ['charterStatus','currentCharterVersion','currentPrinciples','charterTerms','currentFlowVersion',
    'flowCaptionText','charterGraph','charterEdges','charterCompletion'])el(id).replaceChildren()
}
function showCharterRules({document:d,policy,canEdit}){
  el('currentCharterVersion').textContent=d.revision?dgText('第')+d.revision+dgText('版'):dgText('未制定')
  el('editCurrentCharter').hidden=!canEdit||!dutyRoles.includes('manage')
  el('editCurrentCharter').textContent=d.revision?dgText('改正する'):dgText('制定する')
  principlesReader?.clearMarkdown()
  principlesReader=renderPrinciples(el('currentPrinciples'),d.principles,dgText('プロジェクト憲法の現行版'),d.revision)
  const terms=el('charterTerms')
  terms.replaceChildren()
  for(const [label,value] of [
    [dgText('議決条件'),dgText('定足数 ')+d.quorum+dgText('人以上 ／ 賛成 ')+d.requiredYes+dgText('票以上')+(d.separateAuthor?dgText(' ／ 提案者は投票不可'):'')],
    [dgText('必須テスト'),mandatoryTests(policy)],
    [dgText('PMOによる自動完了'),d.autoComplete?dgText('有効'):dgText('無効')],
    [dgText('通常課題の受入れ'),d.pmoAcceptance?dgText('有効'):dgText('無効')]
  ]){
    const term=node('div','')
    term.append(node('dt',label),node('dd',value))
    terms.append(term)
  }
  el('charterRules').hidden=false
}
const flowViewportObserver=new ResizeObserver(()=>{
  const viewport=el('charterViewport')
  const scrollable=viewport.scrollWidth>viewport.clientWidth
  el('flowScrollHint').hidden=!scrollable
  viewport.tabIndex=scrollable?0:-1
  if(scrollable)viewport.setAttribute('aria-describedby','flowScrollHint')
  else viewport.removeAttribute('aria-describedby')
})
flowViewportObserver.observe(el('charterViewport'))
flowViewportObserver.observe(el('charterGraph'))
function showCharterFlow(flow){
  flow=reviewDiagram(flow)
  el('currentFlowVersion').textContent=flow.revision?dgText('第')+flow.revision+dgText('版'):dgText('標準')
  el('flowCaptionText').textContent=dgText('通常課題に適用　状態 ')+flow.nodes.length+dgText(' 件・遷移 ')+flow.edges.length+dgText(' 件')
  renderFlowDiagram(flow,el('charterGraph'),el('charterEdges'))
  const summary=el('charterCompletion')
  const automatic=completionRoutes(flow)
  summary.hidden=!automatic.length
  summary.replaceChildren()
  if(automatic.length){
    summary.append(node('strong',dgText('AI担当の作業完了時')))
    const label=id=>dgState(flowNode(flow,id).label)
    for(const route of automatic)summary.append(node('span',label(route.from)+' → '+label(route.to),'completionBadge'))
  }
  el('configureFlow').hidden=!dutyRoles.includes('manage')
  el('charterFlow').hidden=false
  el('charterViewport').scrollLeft=0
}
async function loadCharterPage(){
  resetCharterPage()
  const generation=charterGeneration,project=selected
  charterLoaded=true
  el('charterStatus').textContent=dgText('現行のルールを確認中…')
  const requests=[api('/'+project+'/constitution')]
  if(canViewFlow(dutyRoles))requests.push(api('/'+project+'/issue-flow'),api('/'+project+'/assignee-flow'))
  const [rules,flow,handoffs]=await Promise.allSettled(requests)
  if(generation!==charterGeneration||project!==selected||page!=='charter')return
  const errors=[]
  if(rules.status==='fulfilled'){
    showCharterRules(rules.value)
    const ref=passageTarget('charter')
    if(ref&&(ref.chapter!==0||!ref.version||ref.version>rules.value.latest))errors.push(dgText('指定版'))
    else if(ref&&ref.version!==rules.value.latest)openConstitution(ref.version)
  }
  else errors.push(dgText('プロジェクト憲法'))
  if(flow?.status==='fulfilled')showCharterFlow(flow.value)
  else if(flow)errors.push(dgText('状態遷移図'))
  if(handoffs?.status==='rejected')errors.push(dgText('担当者ワークフロー'))
  else if(flow?.status==='fulfilled'&&handoffs?.status==='fulfilled'){
    if(flow.value.revision===handoffs.value.flowRevision)showHandoffs(handoffs.value,flow.value)
    else errors.push(dgText('同じ版の状態遷移図と担当者ワークフロー'))
  }
  el('charterStatus').textContent=errors.length?errors.join(dgText('と'))+dgText('を取得できません。再読み込みしてください。'):''
}
el('reloadCharter').onclick=loadCharterPage
function paintCharter(data){
  charterData=data
  el('charterTitle').textContent=dgText('プロジェクト憲法')
  el('backToAmendments').hidden=!amendmentOrigin
  const d=data.document, current=d.revision===data.latest
  el('charterEdit').hidden=true
  el('charterRead').hidden=false
  el('olderCharter').disabled=d.revision<=1
  el('newerCharter').disabled=current
  el('changeCharter').hidden=!data.canEdit||!current||!dutyRoles.includes('manage')
  el('changeCharter').textContent=d.revision?dgText('改正する'):dgText('制定する')
  el('charterVersion').textContent=d.revision?dgText('第')+d.revision+dgText('版')+(current?dgText('（現行）'):dgText('（旧版）')):dgText('未制定')
  el('charterMeta').textContent=d.revision?d.author+' ／ '+new Date(d.at).toLocaleString(dgPreferences.locale)+' ／ '+d.reason:dgText('標準の条件が適用されています。')
  const view=el('charterRead')
  revisionReader?.clearMarkdown()
  const principles=node('div','','charterBody')
  view.replaceChildren(node('h3',dgText('基本方針・禁止事項・品質基準')),principles,
    node('h3',dgText('要件の議決条件')),node('p',dgText('定足数 ')+d.quorum+dgText('人以上 ／ 必要賛成 ')+d.requiredYes+dgText('票以上')+(d.separateAuthor?dgText(' ／ 提案者は投票不可'):'')),
    node('h3',dgText('独立検証の必須テスト')),node('p',mandatoryTests(d.policy)),
    node('h3',dgText('PMOによる自動完了')),node('p',d.autoComplete?dgText('有効（正式合格・未解決事項なし・標準の完了経路）'):dgText('無効')),
    node('h3',dgText('通常課題の受入れ')),node('p',d.pmoAcceptance?dgText('PMOが依頼し、司法AIの全項目合格と証拠を確認して完了'):dgText('無効')))
  revisionReader=renderPrinciples(principles,d.principles,dgText('プロジェクト憲法 第')+d.revision+dgText('版'),d.revision)
  if(data.policy.revision!==d.policy.revision)view.append(node('p',dgText('現在の必須テスト　')+mandatoryTests(data.policy)))
}
async function charterRequest(version,body,edit=false){
  if(charterBusy)return
  charterBusy=true
  const project=selected
  el('charterMessage').textContent=dgText('確認中…')
  charterDialog.inert=true
  try{
    if(body){
      const check=await api('/'+project+'/constitution/check','POST',body)
      if(!charterDialog.open||project!==selected)return
      const why=check.alerts.map(x=>x.field+' '+x.line+dgText('行目　')+x.reason).join('\n')
      if(check.blocked){
        el('charterMessage').textContent=dgText('操作指示を検出したため保存を拒否しました。')+why
        return
      }
      if(check.alerts.length){
        if(!confirm(dgText('AIへの操作指示に見える記述があります。\n')+why+dgText('\n引用や禁止例など正当な記述であることを確認して保存しますか？'))){
          el('charterMessage').textContent=dgText('未保存です。該当箇所を確認してください。')
          return
        }
        body.confirmation=check.confirmation
      }
    }
    const data=await api('/'+project+'/constitution'+(version?'?revision='+version:''),body?'PUT':'GET',body)
    if(!charterDialog.open||project!==selected)return
    paintCharter(data)
    charterDialog.scrollTop=0
    if(edit&&!el('changeCharter').hidden)editCharter()
    if(page==='charter'&&data.document.revision===data.latest)showCharterRules(data)
    el('charterMessage').textContent=body?dgText('第')+data.latest+dgText('版を保存しました。'):''
  }catch(error){el('charterMessage').textContent=error.message}
  finally{
    charterBusy=false
    charterDialog.inert=false
    if(edit&&!el('charterEdit').hidden)el('principles').focus()
  }
}
function openConstitution(version,edit=false,origin=null){
  amendmentOrigin=origin
  charterData=null
  el('charterTitle').textContent=dgText('プロジェクト憲法')
  el('amendments').hidden=true
  el('charterDetail').hidden=false
  el('backToAmendments').hidden=!origin
  for(const id of ['charterEdit','charterRead','changeCharter'])el(id).hidden=true
  for(const id of ['charterVersion','charterMeta','charterRead'])el(id).replaceChildren()
  el('olderCharter').disabled=el('newerCharter').disabled=true
  if(!charterDialog.open)charterDialog.showModal()
  if(origin)el('backToAmendments').focus()
  charterRequest(version,undefined,edit)
}
el('editCurrentCharter').onclick=()=>openConstitution(null,true)
el('olderCharter').onclick=()=>charterRequest(charterData.document.revision-1)
el('newerCharter').onclick=()=>charterRequest(charterData.document.revision+1)
const canLeaveCharter=()=>!charterBusy&&(el('charterEdit').hidden||confirm(dgText('編集中の憲法を破棄しますか？')))
el('closeCharter').onclick=()=>{if(canLeaveCharter())charterDialog.close()}
charterDialog.oncancel=e=>{if(!canLeaveCharter())e.preventDefault()}
el('cancelCharter').onclick=()=>{paintCharter(charterData);el('charterMessage').textContent=''}
el('changeCharter').onclick=editCharter
function editCharter(){
  const {document:d,policy,canSetTests}=charterData
  el('charterTitle').textContent=d.revision?dgText('プロジェクト憲法の改正'):dgText('プロジェクト憲法の制定')
  el('backToAmendments').hidden=true
  el('charterRead').hidden=el('changeCharter').hidden=true
  el('olderCharter').disabled=true
  el('charterMessage').textContent=''
  el('charterEdit').hidden=false
  el('principles').value=d.principles
  el('minQuorum').value=d.quorum
  el('minYes').value=d.requiredYes
  el('separateAuthor').checked=d.separateAuthor
  el('pmoAutoComplete').checked=d.autoComplete
  el('pmoAcceptance').checked=d.pmoAcceptance
  el('charterReason').value=''
  el('testOptions').replaceChildren()
  for(const [id,title] of Object.entries(testNames)){
    const label=node('label',''),box=document.createElement('input')
    box.type='checkbox'
    box.value=id
    box.checked=policy.mandatory.includes(id)
    box.disabled=box.checked||!canSetTests||!dutyRoles.includes('environment')
    label.append(box,title)
    el('testOptions').append(label)
  }
  if(!charterBusy)el('principles').focus()
}
el('charterEdit').onsubmit=e=>{
  e.preventDefault()
  const mandatory=Array.from(el('testOptions').querySelectorAll(':checked'),x=>x.value).sort()
  if(mandatory.length>charterData.policy.mandatory.length&&!confirm(dgText('追加した必須テストは解除できません。確定しますか？')))return
  const principles=el('principles').value.trim(),reason=el('charterReason').value.trim()
  if(!principles||!reason){el('charterMessage').textContent=dgText('文書と理由を入力してください。');return}
  charterRequest(null,{revision:charterData.latest,principles,reason,quorum:Number(el('minQuorum').value),
    requiredYes:Number(el('minYes').value),separateAuthor:el('separateAuthor').checked,
    autoComplete:el('pmoAutoComplete').checked,pmoAcceptance:el('pmoAcceptance').checked,policyRevision:charterData.policy.revision,mandatory})
}
