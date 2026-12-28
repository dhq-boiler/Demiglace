'use strict'
const charterDialog=el('constitution')
const testNames={unit:'ユニットテスト',integration:'統合テスト',system:'システム検証テスト',regression:'回帰テスト',ux:'ユーザビリティテスト',
  accessibility:'アクセシビリティテスト',performance:'性能テスト',security:'セキュリティテスト',device:'実機テスト'}
let charterData, charterBusy=false
const canViewFlow=roles=>roles.some(r=>['manage','read','write','run','approve','audit'].includes(r))
const mandatoryTests=policy=>policy.mandatory.map(k=>testNames[k]).join('・')
let charterGeneration=0,charterLoaded=false
function resetCharterPage(){
  charterGeneration++
  charterLoaded=false
  el('charterRules').hidden=el('charterFlow').hidden=el('configureFlow').hidden=true
  el('charterTransitions').open=false
  for(const id of ['charterStatus','currentCharterVersion','currentPrinciples','charterTerms','currentFlowVersion',
    'flowCaptionText','charterGraph','charterEdges'])el(id).replaceChildren()
}
function showCharterRules({document:d,policy}){
  el('currentCharterVersion').textContent=d.revision?'第'+d.revision+'版':'未制定'
  el('currentPrinciples').textContent=d.principles||'標準の議決条件と必須テストを適用しています。'
  const terms=el('charterTerms')
  terms.replaceChildren()
  for(const [label,value] of [
    ['議決条件','定足数 '+d.quorum+'人以上 ／ 賛成 '+d.requiredYes+'票以上'+(d.separateAuthor?' ／ 提案者は投票不可':'')],
    ['必須テスト',mandatoryTests(policy)],
    ['PMOによる自動完了',d.autoComplete?'有効':'無効'],
    ['通常課題の受入れ',d.pmoAcceptance?'有効':'無効']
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
  el('currentFlowVersion').textContent=flow.revision?'第'+flow.revision+'版':'標準'
  el('flowCaptionText').textContent='通常課題に適用　状態 '+flow.nodes.length+' 件・遷移 '+flow.edges.length+' 件'
  renderFlowDiagram(flow,el('charterGraph'),el('charterEdges'))
  el('configureFlow').hidden=!dutyRoles.includes('manage')
  el('charterFlow').hidden=false
  el('charterViewport').scrollLeft=0
}
async function loadCharterPage(){
  resetCharterPage()
  const generation=charterGeneration,project=selected
  charterLoaded=true
  el('charterStatus').textContent='現行のルールを確認中…'
  const requests=[api('/'+project+'/constitution')]
  if(canViewFlow(dutyRoles))requests.push(api('/'+project+'/issue-flow'))
  const [rules,flow]=await Promise.allSettled(requests)
  if(generation!==charterGeneration||project!==selected||page!=='charter')return
  const errors=[]
  if(rules.status==='fulfilled')showCharterRules(rules.value)
  else errors.push('プロジェクト憲法')
  if(flow?.status==='fulfilled')showCharterFlow(flow.value)
  else if(flow)errors.push('状態遷移図')
  el('charterStatus').textContent=errors.length?errors.join('と')+'を取得できません。再読み込みしてください。':''
}
el('reloadCharter').onclick=loadCharterPage
function paintCharter(data){
  charterData=data
  const d=data.document, current=d.revision===data.latest
  el('charterEdit').hidden=true
  el('charterRead').hidden=false
  el('olderCharter').disabled=d.revision<=1
  el('newerCharter').disabled=current
  el('changeCharter').hidden=!data.canEdit||!current||!dutyRoles.includes('manage')
  el('changeCharter').textContent=d.revision?'改正する':'制定する'
  el('charterVersion').textContent=d.revision?'第'+d.revision+'版'+(current?'（現行）':'（旧版）'):'未制定'
  el('charterMeta').textContent=d.revision?d.author+' ／ '+new Date(d.at).toLocaleString('ja-JP')+' ／ '+d.reason:'標準の条件が適用されています。'
  const view=el('charterRead')
  view.replaceChildren(node('h3','基本方針・禁止事項・品質基準'),node('p',d.principles||'原則文書はまだありません。'),
    node('h3','要件の議決条件'),node('p','定足数 '+d.quorum+'人以上 ／ 必要賛成 '+d.requiredYes+'票以上'+(d.separateAuthor?' ／ 提案者は投票不可':'')),
    node('h3','独立検証の必須テスト'),node('p',mandatoryTests(d.policy)),
    node('h3','PMOによる自動完了'),node('p',d.autoComplete?'有効（正式合格・未解決事項なし・標準の完了経路）':'無効'),
    node('h3','通常課題の受入れ'),node('p',d.pmoAcceptance?'PMOが依頼し、司法AIの全項目合格と証拠を確認して完了':'無効'))
  if(data.policy.revision!==d.policy.revision)view.append(node('p','現在の必須テスト　'+mandatoryTests(data.policy)))
}
async function charterRequest(version,body){
  if(charterBusy)return
  charterBusy=true
  const project=selected
  el('charterMessage').textContent='確認中…'
  charterDialog.inert=true
  try{
    const data=await api('/'+project+'/constitution'+(version?'?revision='+version:''),body?'PUT':'GET',body)
    if(!charterDialog.open||project!==selected)return
    paintCharter(data)
    if(page==='charter'&&data.document.revision===data.latest)showCharterRules(data)
    el('charterMessage').textContent=body?'第'+data.latest+'版を保存しました。':''
  }catch(error){el('charterMessage').textContent=error.message}
  finally{charterBusy=false;charterDialog.inert=false}
}
function openConstitution(version){
  charterData=null
  for(const id of ['charterEdit','charterRead','changeCharter'])el(id).hidden=true
  for(const id of ['charterVersion','charterMeta','charterRead'])el(id).replaceChildren()
  el('olderCharter').disabled=el('newerCharter').disabled=true
  charterDialog.showModal()
  charterRequest(version)
}
el('openCharter').onclick=()=>openConstitution()
el('olderCharter').onclick=()=>charterRequest(charterData.document.revision-1)
el('newerCharter').onclick=()=>charterRequest(charterData.document.revision+1)
const canLeaveCharter=()=>!charterBusy&&(el('charterEdit').hidden||confirm('編集中の憲法を破棄しますか？'))
el('closeCharter').onclick=()=>{if(canLeaveCharter())charterDialog.close()}
charterDialog.oncancel=e=>{if(!canLeaveCharter())e.preventDefault()}
el('cancelCharter').onclick=()=>{paintCharter(charterData);el('charterMessage').textContent=''}
el('changeCharter').onclick=()=>{
  const {document:d,policy,canSetTests}=charterData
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
  el('principles').focus()
}
el('charterEdit').onsubmit=e=>{
  e.preventDefault()
  const mandatory=Array.from(el('testOptions').querySelectorAll(':checked'),x=>x.value).sort()
  if(mandatory.length>charterData.policy.mandatory.length&&!confirm('追加した必須テストは解除できません。確定しますか？'))return
  const principles=el('principles').value.trim(),reason=el('charterReason').value.trim()
  if(!principles||!reason){el('charterMessage').textContent='文書と理由を入力してください。';return}
  charterRequest(null,{revision:charterData.latest,principles,reason,quorum:Number(el('minQuorum').value),
    requiredYes:Number(el('minYes').value),separateAuthor:el('separateAuthor').checked,
    autoComplete:el('pmoAutoComplete').checked,pmoAcceptance:el('pmoAcceptance').checked,policyRevision:charterData.policy.revision,mandatory})
}
