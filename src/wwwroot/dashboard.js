'use strict'
let dashboard=null, dashboardRoles=[], decisionLimit=5
const decisionNames={vote:'要件の審議',appeal:'異議の審議',reconsider:'再審議',resolve:'改善の確認',blocked:'委託の停止'}
const decisionReasons={approval_invalid:'承認が無効です',requirements_changed:'要件が改版されました',
  no_finding:'司法の判定待ち',policy_changed:'テスト方針が変わりました',submission_changed:'再提出・再検証が必要です',
  missing_plan:'テスト計画がありません',submission_mismatch:'成果物と判定対象が一致しません',
  criteria_met:'必須テストをすべて達成',criteria_failed:'必須テストに未達があります',
  missing_evidence:'証拠が不足しています',evidence_changed:'証拠を再確認してください',
  appealed:'異議を審議中です',delegation_invalid:'担当の委任が失効しました',artifact_unavailable:'成果物を確認できません',
  unverified_disclosure:'実装の初回開示を確認できません',disclosure_mismatch:'テスト計画の固定順を確認してください'}
const decisionExplanation=code=>Object.hasOwn(decisionReasons,code)?decisionReasons[code]:
  Object.hasOwn(stopLabels,code)?stopLabels[code]:code
const decisionMoney=n=>n==null?'未測定':n.toLocaleString('ja-JP')+'円'
const decisionDate=t=>new Date(t).toLocaleString('ja-JP',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'})
const decisionDraft=()=>[...el('decisionRows').querySelectorAll('textarea')].some(t=>t.value.trim())
function leaveDecision(){
  return !decisionDraft()||confirm('入力中の結論を破棄しますか？')
}
function resetDashboard(){
  choiceDetail=null
  dashboard=null
  dashboardRoles=[]
  decisionLimit=5
  el('decisions').hidden=true
  el('decisionMine').checked=false
  el('decisionError').hidden=true
  for(const detail of el('decisions').querySelectorAll('details'))detail.open=false
  clearDecisionData()
}
function clearDecisionData(){
  el('wordmarkRequest').replaceChildren()
  el('wordmarkRequest').hidden=true
  el('decisionBody').hidden=true
  for(const id of ['decisionTime','decisionRows','decisionStats','decisionCoverage','waitingCount','lateCount',
    'coverageValue','coverageRatio','decisionCost'])el(id).replaceChildren()
  el('coverageBar').removeAttribute('value')
}
async function initDashboard(roles){
  if(!roles.some(r=>r==='manage'||r==='legislate'))return
  dashboardRoles=roles
  el('decisions').hidden=false
  await refreshDashboard()
}
async function refreshDashboard(){
  if(el('decisions').hidden)return
  try{
    const data=await api('/'+selected+'/dashboard')
    for(const x of data.items){
      if(['vote','appeal','reconsider'].includes(x.kind)&&!dashboardRoles.includes('legislate'))x.actionable=false
      if(x.kind==='resolve'&&!dashboardRoles.includes('manage'))x.actionable=false
    }
    const editing=new Set([...el('decisionRows').querySelectorAll('textarea')].filter(t=>t.value).map(t=>t.closest('article').dataset.request))
    const visible=data.items.filter(x=>!el('decisionMine').checked||x.actionable)
    visible.forEach((x,i)=>{if(editing.has(x.id))decisionLimit=Math.max(decisionLimit,i+1)})
    dashboard=data
    el('decisionTime').textContent=decisionDate(data.asOf)+' 時点'
    el('decisionError').hidden=true
    el('decisionBody').hidden=false
    const late=data.items.filter(x=>x.due&&Date.parse(x.due)<Date.parse(data.asOf)).length
    if(choiceDetail?.pending&&!data.items.some(x=>x.number===choiceDetail.sequence))choiceDetail=null
    if(choiceDetail?.choice&&data.wordmark?.choice.id===choiceDetail.choice.id)choiceDetail=data.wordmark
    showWordmark(choiceDetail?.choice?choiceDetail:data.wordmark)
    el('waitingCount').textContent=(data.items.length+Number(wordmarkPending(data.wordmark)))+'件'
    el('decisionMine').closest('.decisionOrder').hidden=!data.items.length
    el('lateCount').textContent=late?'期限超過 '+late+'件':'期限超過なし'
    el('coverageValue').textContent=data.percent==null?'未測定':data.percent+'%'
    el('coverageRatio').textContent=data.required?data.satisfied+' / '+data.required+'件が合格':'承認済み要件なし'
    el('coverageBar').hidden=data.percent==null
    if(data.percent!=null)el('coverageBar').value=data.percent
    el('decisionCost').textContent=decisionMoney(data.yen)
    const seconds=data.elapsedSeconds
    const elapsed=seconds==null?'未測定':seconds<60?seconds+'秒':Math.floor(seconds/60)+'分 '+Math.floor(seconds%60)+'秒'
    const stats=el('decisionStats')
    stats.replaceChildren()
    for(const [label,value] of [['未実施',data.untested+'件'],['判定不能',data.inconclusive+'件'],
      ['不合格',data.failed+'件'],['再審議',data.reconsider+'件'],['差し戻し',data.returns+'回'],
      ['人の介入',data.interventions+'回'],['手戻り',data.rework+'回'],['所要時間',elapsed]]){
      const group=node('div','')
      group.append(node('dt',label),node('dd',value))
      stats.append(group)
    }
    const coverage=el('decisionCoverage')
    coverage.replaceChildren()
    if(!data.required)coverage.append(node('p','要件が承認されると、ここで合格の根拠を確認できます。'))
    for(const c of data.coverage){
      const box=node('article','')
      box.append(node('strong',c.status+'　'+c.title+'　v'+c.revision),
        node('p',c.linked?'課題の合格 '+c.passed+' / '+c.linked+'件':'関連課題が未設定です。'))
      const nav=node('div','','line')
      if(dashboardRoles.includes('legislate'))nav.append(decisionBillButton(c.id))
      box.append(nav)
      for(const issue of dutyAccess(dashboardRoles).issues?c.issues:[]){
        const line=node('div','','line decisionEvidence')
        line.append(decisionIssueButton(issue.id,'課題 #'+issue.number),
          node('span',issue.status+' ／ '+decisionExplanation(issue.reason)))
        if(issue.finding){
          const detail=node('details','')
          detail.append(node('summary','判定ID'),node('code',issue.finding))
          line.append(detail)
        }
        box.append(line)
      }
      coverage.append(box)
    }
    showDecisions()
  }catch(error){
    dashboard=null
    clearDecisionData()
    if(!token)throw error
    el('decisionError').hidden=false
    el('decisionError').textContent='集計できませんでした。権限と接続を確認して、判断待ちを更新してください。'
  }
}
function decisionBillButton(id){
  return button('要件審議を開く',()=>run(()=>openBill(id)))
}
function decisionIssueButton(id,label){
  return button(label,()=>run(async()=>{
    if(!discardDraft())return
    await loadRefs()
    await openReport(id)
  }))
}
function resolutionForm(x){
  const form=node('form','')
  const reason=node('textarea','')
  reason.maxLength=1000
  reason.required=true
  const label=node('label',x.kind==='appeal'?'審議の結論と理由':'解決の根拠')
  label.append(reason)
  const save=node('button','解決を記録')
  save.type='submit'
  form.append(label,save)
  form.onsubmit=event=>{
    event.preventDefault()
    run(async()=>{
      if(!reason.value.trim())throw Error('理由を入力してください。')
      const body={reason:reason.value.trim()}
      if(x.kind!=='appeal')body.finding=x.finding
      await api('/'+selected+'/issues/'+x.issue+'/improvements/'+x.id+'/resolve','POST',body)
      reason.value=''
      await refreshDashboard()
      moveFocus(el('decisionHeading'))
      return '解決の記録を保存しました。'
    })
  }
  return form
}
function showDecisions(){
  const list=el('decisionRows')
  const drafts=new Map([...list.querySelectorAll('textarea')].map(t=>[t.closest('article').dataset.request,t.value]))
  list.replaceChildren()
  const rows=dashboard.items.filter(x=>choiceDetail?.pending?x.number===choiceDetail.sequence:!el('decisionMine').checked||x.actionable)
  if(!rows.length&&!wordmarkPending(dashboard.wordmark))list.append(node('p',dashboard.items.length?'現在の役割で対応できる案件はありません。':'現在、判断待ちはありません。','decisionEmpty'))
  for(const x of rows.slice(0,decisionLimit)){
    const card=node('article','','decisionCard')
    card.dataset.request=x.id
    const late=x.due&&Date.parse(x.due)<Date.parse(dashboard.asOf)
    const top=node('div','','decisionMeta')
    const detail=node('a',choiceDetail?.pending?'← 意思決定一覧':'意思決定 #'+x.number+' の詳細')
    detail.href=projectPath('decisions',choiceDetail?.pending?null:x.number)
    top.append(detail)
    top.append(node('strong',decisionNames[x.kind]),node('span',x.due?
      (late?'期限超過　':'期限　')+decisionDate(x.due):'期限未設定',late?'decisionLate':''))
    const heading=node('h3',x.title+(x.revision?'　v'+x.revision:''))
    const explanation=x.kind==='appeal'?x.basis:decisionExplanation(x.basis)
    const nav=node('div','','line')
    if(x.kind==='vote'&&x.actionable)nav.append(decisionBillButton(x.id))
    if(x.issue&&dashboardRoles.some(r=>['read','write','run','approve'].includes(r)))nav.append(decisionIssueButton(x.issue,'課題を開く'))
    if(x.kind==='reconsider'&&dashboardRoles.includes('legislate')&&!x.actionable)
      nav.append(button('審議一覧へ',()=>showPage('chamber','push',true)))
    card.append(top,heading,node('p',explanation),node('p',x.impact+' ／ 推定費用 '+decisionMoney(x.yen),'decisionImpact'),
      node('p',x.options),nav)
    if(x.finding){
      const evidence=node('details','')
      evidence.append(node('summary','判定ID'),node('code',x.finding))
      card.append(evidence)
    }
    if(x.actionable&&['appeal','resolve','reconsider'].includes(x.kind)){
      const details=node('details','')
      details.append(node('summary',x.kind==='appeal'?'審議の結論を記録':'解決の根拠を記録'),resolutionForm(x))
      if(drafts.get(x.id)){
        details.open=true
        details.querySelector('textarea').value=drafts.get(x.id)
      }
      card.append(details)
    }
    list.append(card)
  }
  el('moreDecisions').hidden=rows.length<=decisionLimit
}
el('decisionMine').onchange=()=>{
  if(!leaveDecision()){el('decisionMine').checked=!el('decisionMine').checked;return}
  for(const t of el('decisionRows').querySelectorAll('textarea'))t.value=''
  decisionLimit=5
  showDecisions()
}
el('moreDecisions').onclick=()=>{
  const index=decisionLimit
  decisionLimit+=5
  showDecisions()
  moveFocus(el('decisionRows').children[index].querySelector('h3'))
}
el('decisionRefresh').onclick=()=>run(async()=>{
  showDocumentTask()
  await refreshDashboard()
  if(dashboard)return '判断待ちを更新しました。'
})

const wordmarkPending=w=>!!w&&!w.stale&&!w.choice.option
function showWordmark(w){
  const box=el('wordmarkRequest')
  const draft=box.dataset.request===w?.choice.id?box.querySelector('input:checked')?.value:null
  box.replaceChildren()
  box.hidden=!w
  if(!w)return
  const c=w.choice
  box.dataset.request=c.id
  const options=c.prompt?c.prompt.options.map((entry,i)=>['choice'+(i+1),entry.label,entry.description]):[['playfairdisplay','Playfair Display'],['cormorantgaramond','Cormorant Garamond Italic'],
    ['bodonimoda','Bodoni Moda'],['parisienne','Parisienne']]
  const heading=node('h3','#'+c.number+'　'+(c.prompt?.title||'Demiglace のロゴ書体'))
  heading.tabIndex=-1
  const detail=node('a','意思決定 #'+w.sequence+' の詳細')
  detail.href=projectPath('decisions',w===choiceDetail?null:w.sequence)
  if(w===choiceDetail)detail.textContent='← 意思決定一覧'
  detail.className='choiceLink'
  box.append(detail)
  box.append(heading,node('small',c.name+' 宛て ／ 課題 第'+c.revision+'版 ／ '+decisionDate(c.requested)))
  if(c.prompt)box.append(node('p',c.prompt.guidance))
  if(c.option){
    box.append(node('p','選定済み　'+options.find(([id])=>id===c.option)?.[1]+' ／ '+decisionDate(c.decided)))
    return
  }
  if(w.stale){box.append(node('p','課題の版が変わりました。最新の内容で選択を依頼してください。'));return}
  const group=node('fieldset')
  group.append(node('legend',c.prompt?'候補を1つ選んでください。':'採用する書体を1つ選んでください。下段はメニューでの表示例です。'))
  const grid=node('div','','markGrid')
  const save=button('選択を確定',()=>run(async()=>{
    const option=grid.querySelector('input:checked')?.value
    if(!option||box.dataset.request!==c.id)return
    await api('/'+selected+'/wordmark/choice','POST',{request:c.id,option})
    await refreshDashboard()
    moveFocus(box.querySelector('h3')||el('decisionHeading'))
    return c.prompt?'選択を記録しました。':'書体の選択を記録しました。'
  }),'primary')
  save.type='button'
  save.disabled=true
  for(const [index,[id,title,description]] of options.entries()){
    const card=node('label','','markOption '+id)
    const radio=document.createElement('input')
    radio.type='radio'
    radio.name='wordmark'
    radio.value=id
    const caption=String.fromCharCode(65+index)+'　'+title
    radio.setAttribute('aria-label',caption)
    const choose=()=>{save.disabled=false;save.textContent=caption+' に確定'}
    radio.onchange=choose
    if(draft===id){radio.checked=true;choose()}
    if(c.prompt){
      const note=node('span',description,'choiceDescription')
      note.id='choiceNote'+index
      radio.setAttribute('aria-describedby',note.id)
      card.append(radio,node('span',caption),note)
      grid.append(card)
      continue
    }
    const sample=node('span','Demiglace','markSample')
    const menu=node('span','Demiglace','markMenu')
    const icon=document.createElement('img')
    icon.src='/demiglace-128.png'
    icon.alt=''
    menu.prepend(icon)
    card.append(radio,node('span',caption),sample,menu)
    grid.append(card)
  }
  group.append(grid)
  box.append(group,node('p',c.prompt?'確定後は変更できません。システムへの反映は別途行います。':'確定後は変更できません。選定結果を記録し、ロゴの変更は別途行います。'),save)
}
