'use strict'
let dashboard=null, dashboardRoles=[], decisionLimit=5, dashboardLoad=0
const decisionNames={vote:dgText('要件の審議'),appeal:dgText('異議の審議'),reconsider:dgText('再審議'),resolve:dgText('改善の確認'),blocked:dgText('委託の停止')}
const decisionReasons={approval_invalid:dgText('承認が無効です'),requirements_changed:dgText('要件が改版されました'),
  no_finding:dgText('司法の判定待ち'),policy_changed:dgText('テスト方針が変わりました'),submission_changed:dgText('再提出・再検証が必要です'),
  missing_plan:dgText('テスト計画がありません'),submission_mismatch:dgText('成果物と判定対象が一致しません'),
  criteria_met:dgText('必須テストをすべて達成'),criteria_failed:dgText('必須テストに未達があります'),
  missing_evidence:dgText('証拠が不足しています'),evidence_changed:dgText('証拠を再確認してください'),
  appealed:dgText('異議を審議中です'),delegation_invalid:dgText('担当の委任が失効しました'),artifact_unavailable:dgText('成果物を確認できません'),
  unverified_disclosure:dgText('実装の初回開示を確認できません'),disclosure_mismatch:dgText('テスト計画の固定順を確認してください')}
const decisionExplanation=code=>Object.hasOwn(decisionReasons,code)?decisionReasons[code]:
  Object.hasOwn(stopLabels,code)?stopLabels[code]:code
const decisionMoney=n=>n==null?dgText('未測定'):n.toLocaleString(dgPreferences.locale)+dgText('円')
const decisionCount=n=>n===1?dgText('1件'):n+dgText('件')
const decisionDate=t=>new Date(t).toLocaleString(dgPreferences.locale,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'})
const decisionDraft=()=>[...el('decisionRows').querySelectorAll('textarea')].some(t=>t.value.trim())
function leaveDecision(){
  return !decisionDraft()||confirm(dgText('入力中の結論を破棄しますか？'))
}
function resetDashboard(){
  dashboardLoad++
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
  clearWaitingLink()
  decisionFollowups.history([])
  el('decisionHistory').hidden=true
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
  const project=selected,load=++dashboardLoad
  try{
    const data=await api('/'+project+'/dashboard')
    if(load!==dashboardLoad||selected!==project)return
    for(const x of data.items){
      if(['vote','appeal','reconsider'].includes(x.kind)&&!dashboardRoles.includes('legislate'))x.actionable=false
      if(x.kind==='resolve'&&!dashboardRoles.includes('manage'))x.actionable=false
    }
    const editing=new Set([...el('decisionRows').querySelectorAll('textarea')].filter(t=>t.value).map(t=>t.closest('article').dataset.request))
    const visible=data.items.filter(x=>!el('decisionMine').checked||x.actionable)
    visible.forEach((x,i)=>{if(editing.has(x.id))decisionLimit=Math.max(decisionLimit,i+1)})
    dashboard=data
    el('decisionTime').textContent=decisionDate(data.asOf)+dgText(' 時点')
    el('decisionError').hidden=true
    el('decisionBody').hidden=false
    if(choiceDetail?.pending&&!data.items.some(x=>x.number===choiceDetail.sequence))choiceDetail=null
    if(choiceDetail?.choice&&data.wordmark?.choice.id===choiceDetail.choice.id)choiceDetail=data.wordmark
    showWordmark(choiceDetail?.choice?choiceDetail:data.wordmark)
    decisionFollowups.history(data.followups)
    el('coverageValue').textContent=data.percent==null?dgText('未測定'):data.percent+'%'
    el('coverageRatio').textContent=data.required?data.satisfied+' / '+data.required+dgText('件が合格'):dgText('承認済み要件なし')
    el('coverageBar').hidden=data.percent==null
    if(data.percent!=null)el('coverageBar').value=data.percent
    el('decisionCost').textContent=decisionMoney(data.yen)
    const seconds=data.elapsedSeconds
    const elapsed=seconds==null?dgText('未測定'):seconds<60?seconds+dgText('秒'):Math.floor(seconds/60)+dgText('分 ')+Math.floor(seconds%60)+dgText('秒')
    const stats=el('decisionStats')
    stats.replaceChildren()
    for(const [label,value] of [[dgText('未実施'),data.untested+dgText('件')],[dgText('判定不能'),data.inconclusive+dgText('件')],
      [dgText('不合格'),data.failed+dgText('件')],[dgText('再審議'),data.reconsider+dgText('件')],[dgText('差し戻し'),data.returns+dgText('回')],
      [dgText('人の介入'),data.interventions+dgText('回')],[dgText('手戻り'),data.rework+dgText('回')],[dgText('所要時間'),elapsed]]){
      const group=node('div','')
      group.append(node('dt',label),node('dd',value))
      stats.append(group)
    }
    const coverage=el('decisionCoverage')
    coverage.replaceChildren()
    if(!data.required)coverage.append(node('p',dgText('要件が承認されると、ここで合格の根拠を確認できます。')))
    for(const c of data.coverage){
      const box=node('article','')
      box.append(node('strong',c.status+'　'+c.title+'　v'+c.revision),
        node('p',c.linked?dgText('課題の合格 ')+c.passed+' / '+c.linked+dgText('件'):dgText('関連課題が未設定です。')))
      const nav=node('div','','line')
      if(dashboardRoles.includes('legislate'))nav.append(decisionBillButton(c.id))
      box.append(nav)
      for(const issue of dutyAccess(dashboardRoles).issues?c.issues:[]){
        const line=node('div','','line decisionEvidence')
        line.append(decisionIssueButton(issue.id,dgText('課題 #')+issue.number),
          node('span',issue.status+' ／ '+decisionExplanation(issue.reason)))
        if(issue.finding){
          const detail=node('details','')
          detail.append(node('summary',dgText('判定ID')),node('code',issue.finding))
          line.append(detail)
        }
        box.append(line)
      }
      coverage.append(box)
    }
    showDecisions()
  }catch(error){
    if(load!==dashboardLoad||selected!==project)return
    dashboard=null
    clearDecisionData()
    if(!token)throw error
    el('decisionError').hidden=false
    el('decisionError').textContent=dgText('集計できませんでした。権限と接続を確認して、判断待ちを更新してください。')
    documentAlerts.render()
  }
}
function decisionBillButton(id){
  return button(dgText('要件審議を開く'),()=>run(()=>openBill(id)))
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
  const label=node('label',x.kind==='appeal'?dgText('審議の結論と理由'):dgText('解決の根拠'))
  label.append(reason)
  const save=node('button',dgText('解決を記録'))
  save.type='submit'
  form.append(label,save)
  form.onsubmit=event=>{
    event.preventDefault()
    run(async()=>{
      if(!reason.value.trim())throw Error(dgText('理由を入力してください。'))
      const body={reason:reason.value.trim()}
      if(x.kind!=='appeal')body.finding=x.finding
      await api('/'+selected+'/issues/'+x.issue+'/improvements/'+x.id+'/resolve','POST',body)
      reason.value=''
      await refreshDashboard()
      moveFocus(el('decisionHeading'))
      return dgText('解決の記録を保存しました。')
    })
  }
  return form
}
function clearWaitingLink(){
  const link=el('waitingLink')
  link.removeAttribute('href')
  link.onclick=null
  el('waitingAction').hidden=true
  el('waitingAction').textContent=''
}
function showWaitingSummary(proposal,failed){
  const mine=el('decisionMine').checked
  const rows=dashboard.items.filter(x=>!mine||x.actionable)
  const choice=wordmarkPending(dashboard.wordmark)?dashboard.wordmark:null
  const count=rows.length+Number(!!choice)+Number(!!proposal)
  const late=rows.filter(x=>x.due&&Date.parse(x.due)<Date.parse(dashboard.asOf)).length
  const link=el('waitingLink'),action=el('waitingAction')
  el('waitingLabel').textContent=mine?dgText('自分の判断待ち'):dgText('判断待ち')
  el('waitingCount').textContent=failed?'—':decisionCount(count)
  el('lateCount').textContent=failed?'':late?dgText('期限超過 ')+decisionCount(late):dgText('期限超過なし')
  if(failed||!count)return clearWaitingLink()
  action.hidden=false
  if(count>1){
    action.textContent=dgText('判断待ち一覧へ')+' ↓'
    link.href='#pendingDecisions'
    link.onclick=e=>{
      if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button>0)return
      e.preventDefault()
      const heading=el('pendingDecisions')
      if(moveFocus(heading))heading.scrollIntoView({block:'start'})
    }
  }else if(proposal){
    action.textContent=dgText('文書発議 第{n}号を開く').replace('{n}',proposal.number)+' →'
    link.href=proposal.href
    link.onclick=navigateTo(proposal.id,proposal.href)
  }else{
    const number=choice?choice.sequence:rows[0].number
    action.textContent=dgText('意思決定 #{n} を開く').replace('{n}',number)+' →'
    link.href=projectPath('decisions',number)
    link.onclick=null
  }
}
function showDecisions(){
  const list=el('decisionRows')
  const drafts=new Map([...list.querySelectorAll('textarea')].map(t=>[t.closest('article').dataset.request,t.value]))
  list.replaceChildren()
  const rows=dashboard.items.filter(x=>choiceDetail?.pending?x.number===choiceDetail.sequence:!el('decisionMine').checked||x.actionable)
  if(!rows.length&&!wordmarkPending(dashboard.wordmark))list.append(node('p',el('decisionMine').checked?dgText('現在の役割で対応できる案件はありません。'):dgText('現在、判断待ちはありません。'),'decisionEmpty'))
  for(const x of rows.slice(0,decisionLimit)){
    const card=node('article','','decisionCard')
    card.dataset.request=x.id
    const late=x.due&&Date.parse(x.due)<Date.parse(dashboard.asOf)
    const top=node('div','','decisionMeta')
    const detail=node('a',choiceDetail?.pending?dgText('← 意思決定一覧'):dgText('意思決定 #')+x.number+dgText(' の詳細'))
    detail.href=projectPath('decisions',choiceDetail?.pending?null:x.number)
    top.append(detail)
    top.append(node('strong',decisionNames[x.kind]),node('span',x.due?
      (late?dgText('期限超過　'):dgText('期限　'))+decisionDate(x.due):dgText('期限未設定'),late?'decisionLate':''))
    const heading=node('h3',x.title+(x.revision?'　v'+x.revision:''))
    const explanation=x.kind==='appeal'?x.basis:decisionExplanation(x.basis)
    const nav=node('div','','line')
    if(x.kind==='vote'&&x.actionable)nav.append(decisionBillButton(x.id))
    if(x.issue&&dashboardRoles.some(r=>['read','write','run','approve'].includes(r)))nav.append(decisionIssueButton(x.issue,dgText('課題を開く')))
    if(x.kind==='reconsider'&&dashboardRoles.includes('legislate')&&!x.actionable)
      nav.append(button(dgText('審議一覧へ'),()=>showPage('chamber','push',true)))
    card.append(top,heading,node('p',explanation),node('p',x.impact+dgText(' ／ 推定費用 ')+decisionMoney(x.yen),'decisionImpact'),
      node('p',x.options),nav)
    if(x.finding){
      const evidence=node('details','')
      evidence.append(node('summary',dgText('判定ID')),node('code',x.finding))
      card.append(evidence)
    }
    if(x.actionable&&['appeal','resolve','reconsider'].includes(x.kind)){
      const details=node('details','')
      details.append(node('summary',x.kind==='appeal'?dgText('審議の結論を記録'):dgText('解決の根拠を記録')),resolutionForm(x))
      if(drafts.get(x.id)){
        details.open=true
        details.querySelector('textarea').value=drafts.get(x.id)
      }
      card.append(details)
    }
    list.append(card)
  }
  el('moreDecisions').hidden=rows.length<=decisionLimit
  documentAlerts.render()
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
  const documentsLoaded=await documentAlerts.refresh()
  await refreshDashboard()
  if(dashboard&&documentsLoaded)return dgText('判断待ちを更新しました。')
})

const wordmarkPending=w=>!!w&&!w.stale&&!w.choice.option
function showWordmark(w){
  const box=el('wordmarkRequest')
  const draft=box.dataset.request===w?.choice.id?box.querySelector('input[type=radio]:checked')?.value:null
  const history=el('decisionHistory')
  const past=w&&!wordmarkPending(w)&&!choiceDetail
  history.hidden=!past
  if(past)history.append(box)
  else el('decisionRows').before(box)
  box.replaceChildren()
  box.hidden=!w
  if(!w)return
  const c=w.choice
  box.dataset.request=c.id
  const options=c.prompt?c.prompt.options.map((entry,i)=>['choice'+(i+1),entry.label,entry.description]):[['playfairdisplay','Playfair Display'],['cormorantgaramond','Cormorant Garamond Italic'],
    ['bodonimoda','Bodoni Moda'],['parisienne','Parisienne']]
  const heading=node('h3','#'+c.number+'　'+(c.prompt?.title||dgText('Demiglace のロゴ書体')))
  heading.tabIndex=-1
  const detail=node('a',dgText('意思決定 #')+w.sequence+dgText(' の詳細'))
  detail.href=projectPath('decisions',w===choiceDetail?null:w.sequence)
  if(w===choiceDetail)detail.textContent=dgText('← 意思決定一覧')
  detail.className='choiceLink'
  box.append(detail)
  box.append(heading,node('small',c.name+dgText(' 宛て ／ 課題 第')+c.revision+dgText('版 ／ ')+decisionDate(c.requested)))
  if(c.prompt&&!past)box.append(node('p',c.prompt.guidance))
  if(c.option){
    if(w.followup?.state&&w===choiceDetail)box.append(decisionFollowups.render(w.followup))
    box.append(node('p',dgText('選定済み　')+options.find(([id])=>id===c.option)?.[1]+' ／ '+decisionDate(c.decided)))
    return
  }
  if(w.stale){box.append(node('p',dgText('課題の版が変わりました。最新の内容で選択を依頼してください。')));return}
  const group=node('fieldset')
  group.append(node('legend',c.prompt?dgText('候補を1つ選んでください。'):dgText('採用する書体を1つ選んでください。下段はメニューでの表示例です。')))
  const grid=node('div','','markGrid'),scope=node('div')
  let permission=()=>undefined
  const save=button(dgText('選択を確定'),()=>run(async()=>{
    const option=grid.querySelector('input:checked')?.value
    if(!option||box.dataset.request!==c.id)return
    await api('/'+selected+'/wordmark/choice','POST',{request:c.id,option,followup:permission()})
    await refreshDashboard()
    moveFocus(box.querySelector('h3')||el('decisionHeading'))
    return c.prompt?dgText('選択を記録しました。'):dgText('書体の選択を記録しました。')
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
    const choose=()=>{
      save.disabled=false
      save.textContent=caption+dgText(' に確定')
      scope.replaceChildren()
      permission=decisionFollowups.permission(scope,w.followup,id)
    }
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
  box.append(group,node('p',c.prompt?dgText('確定後は変更できません。システムへの反映は別途行います。'):dgText('確定後は変更できません。選定結果を記録し、ロゴの変更は別途行います。')),scope,save)
}
