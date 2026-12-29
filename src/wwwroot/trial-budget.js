'use strict'
const trialPath=()=>'/'+selected+'/cloud/rehearsals'
const trialLabels={held:dgText('予約中'),submitted:dgText('送信済み'),unknown:dgText('起動結果不明'),blocked:dgText('回収未確認'),
  pending:dgText('回収済み・精算待ち'),settled:dgText('精算済み'),void:dgText('取消済み')}
let trialOperator=false,trialFrozen=false
function initTrials(roles){
  trialFrozen=false
  trialOperator=roles.includes('manage') && roles.includes('run')
  el('trialBudget').hidden=!roles.includes('manage')&&!roles.includes('audit')
  el('trialSummary').replaceChildren()
  el('budgetHistory').replaceChildren()
}
el('trialReload').onclick=()=>run(()=>loadTrials())
function enterTrialBudget(){
  el('trialSummary').replaceChildren(node('p',dgText('試験予算を取得中…')))
  el('budgetHistory').replaceChildren()
  queueMicrotask(()=>run(()=>loadTrials()))
}
function offerTrial(q,grid){
  if(!trialOperator || q.input.demand.count!==1 || !q.input.offers.every(o=>o.rate.source==='synthetic'))return
  const l=q.input.ledger
  if(!l || l.reserved || l.pending || l.settled)return
  const attempt=crypto.randomUUID()
  const hold=button(dgText('模擬予約する'),()=>run(async()=>{
    const summary=await api(trialPath())
    if(!summary.dispatchBlocked){
      const trial=await api(trialPath(),'POST',{attempt,quote:q.id})
      renderQuote(q,{trialState:trial.state})
    }
    showPage('trialBudget')
    await loadTrials()
    nextFocus=el('trialHeading')
  }))
  const bar=node('div','','quoteChecks')
  hold.classList.add('requiresFreshQuote')
  bar.append(hold,node('p',dgText('共通の試験予算を確保します。外部送信・課金なし。')))
  grid.before(bar)
}
async function loadTrials(before){
  const box=el('budgetHistory'),summary=el('trialSummary')
  const requested=performance.now()
  const data=await api(trialPath()+'/history'+(before?'?before='+before:''))
  const {balance,month,busy,own,dispatchBlocked}=data.summary
  trialFrozen=dispatchBlocked===true
  if(page==='trialBudget')describeDuty(page)
  const amounts=node('div','','trialTotals')
  for(const [label,value] of [[dgText('残り'),balance.remaining],[dgText('予約中'),balance.reserved],[dgText('精算待ち'),balance.pending],[dgText('精算済み'),balance.settled]]){
    const item=node('div',label)
    item.append(node('strong',quoteMoney(value)))
    amounts.append(item)
  }
  const reason=dispatchBlocked?dgText('送信履歴と保管庫が一致しないか、照合記録を読み取れません。予約と手動操作を停止中です。管理者が復元元を確認してください。'):busy?(own?dgText('新規予約を停止中 ・ ')+trialLabels[own.state]+' ／ '+own.attempt.slice(0,8):
    dgText('他のプロジェクトが実行枠を使用中です。')):(balance.remaining<=0?dgText('今月の予算を使い切りました。'):dgText('実行枠は空いています。'))
  summary.replaceChildren(node('h3',month.slice(0,7)+dgText('　全プロジェクト共通 ・ 月 3,000 円')),amounts,
    node('p',reason,dispatchBlocked||busy||balance.remaining<=0?'trialStop':''))
  const heading=node('h3',dgText('このプロジェクトの試行　')+data.total+dgText(' 件（予約が古い順）'))
  heading.tabIndex=-1
  box.replaceChildren(heading)
  if(!data.total)box.append(node('p',dgText('クラウド見積で1回分の模擬見積を作成すると、ここで予約状況を確認できます。')))
  const nav=node('div','','quoteChecks')
  if(before)nav.append(button(dgText('最新の試行に戻る'),()=>run(()=>loadTrials())))
  if(data.next)nav.append(button(dgText('さらに前の試行'),()=>run(()=>loadTrials(data.next))))
  box.append(nav)
  for(const item of oldestFirst(data.items))box.append(trialCard(item,before,dispatchBlocked,requested))
  if(before)nextFocus=heading
}
function observationFacts(r){
  const facts=node('dl','','trialFacts')
  const add=(label,text,warn=false)=>{
    const group=node('div','')
    group.append(node('dt',label),node('dd',text,warn?'attention':''))
    facts.append(group)
  }
  const c=r.checks||{}
  for(const [label,value] of [[dgText('作成'),c.canCreate],[dgText('照会'),c.canInspect],[dgText('削除'),c.canDelete]])
    add(label+dgText('権限'),value==null?dgText('未確認'):value?dgText('あり'):dgText('なし'),value!==true)
  for(const [label,value] of [[dgText('空き台数'),r.availableVms],[dgText('割当枠の残り'),r.quotaVms]])
    add(label,value==null?dgText('未確認'):value+dgText(' 台'),!(value>0))
  const seconds=v=>v==null?dgText('未確認'):v+dgText(' 秒')
  add(dgText('作業時間'),seconds(c.workSeconds),!(c.workSeconds>0))
  add(dgText('回収時間'),seconds(c.recoverySeconds),!(c.recoverySeconds>=r.minRecoverySeconds))
  add(dgText('上限時間'),seconds(r.upperSeconds))
  return facts
}
function observationReason(r){
  const c=r.checks||{}
  if(r.reason==='permission'){
    const missing=[dgText('作成'),dgText('照会'),dgText('削除')].filter((_,i)=>[c.canCreate,c.canInspect,c.canDelete][i]===false)
    return missing.join('・')+dgText('権限なし')
  }
  if(r.reason==='recovery-window'){
    if(c.workSeconds<1)return dgText('作業時間が不正')
    if(c.recoverySeconds<r.minRecoverySeconds)return dgText('回収に最低 ')+r.minRecoverySeconds+dgText(' 秒必要')
    return dgText('作業と回収で ')+(c.workSeconds+c.recoverySeconds)+dgText(' 秒（上限 ')+r.upperSeconds+dgText(' 秒）')
  }
  return {capacity:dgText('空き台数なし'),quota:dgText('割当枠の残りなし'),ready:dgText('観測時点で条件を充足'),
    unknown:dgText('未確認の項目あり')}[r.reason]||dgText('応答待ち')
}
function trialObservation(t,r,requested,dispatchBlocked,confirmation){
  const panel=node('div','','trialObservation')
  const title=node('strong',dgText('独立監視 ・ ')+observationReason(r))
  panel.append(title)
  if(r.observed){
    panel.append(node('p',quoteDate(r.observed)+dgText('（日本時間）の観測')),observationFacts(r))
  }
  const history=r.state==='history'
  const actions=node('div','','trialQuotes')
  const info=node('p','','observationHint')
  if(!history){
    info.setAttribute('role','status')
    panel.append(info)
  }
  if(confirmation)actions.append(confirmation)
  else if(t.refresh!==r.refresh)actions.append(button(dgText('観測対象の見積を開く'),()=>openQuote(r.refresh,true)))
  if(r.requote)actions.append(button(dgText('代替見積を開く'),()=>openQuote(r.requote,true)))
  const shortage=r.reason==='capacity'||r.reason==='quota'
  const valid=()=>requested+r.remainingMs-performance.now()
  let create
  if(shortage && r.observationId && !r.requote && trialOperator && !dispatchBlocked){
    create=button(dgText('代替見積を作成'),()=>run(async()=>{
      if(valid()<=0)throw Error(dgText('観測の有効期限が切れました。独立監視で再照会してください。'))
      const quote=await api(trialPath()+'/'+t.attempt+'/capacity-quote','POST',
        {refresh:r.refresh,observationId:r.observationId})
      showPage('cloud')
      el('quoteArchive').hidden=true
      renderQuote(quote,{})
      return dgText('代替見積を保存しました。予約先と確保額は変わりません。')
    }),'primary')
    actions.prepend(create)
  }
  if(actions.childElementCount)panel.append(actions)
  if(history)return panel
  const update=()=>{
    const left=valid()
    const stale=left<=0
    panel.classList.toggle('attention',stale||r.reason!=='ready')
    if(create)create.disabled=stale
    info.textContent=r.state==='restarted'?dgText('Web再起動前の記録です。独立監視で再照会してください。'):
      stale?dgText('観測の有効期限が切れました。独立監視で再照会してください。'):
      r.state==='checking'?dgText('照会中です。「最新に更新」で結果を確認してください。'):
      r.reason==='ready'?dgText('送信時に確認記録と有効期限を再検査します。'):
      shortage && r.manual?dgText('手動指定のため、別の候補には切り替えません。'):
      shortage?dgText('代替見積を作成しても、予約先と確保額は変わりません。'):
      dgText('模擬送信を保留中です。条件を見直し、独立監視で再照会してください。')
    if(!stale)setTimeout(()=>{if(panel.isConnected)update()},left+1)
  }
  update()
  return panel
}
function trialCard({trial:t,estimate,synthetic,confirmationTarget,lastInterruption,readiness},before,dispatchBlocked,requested){
  const card=node('article',''),s=t.scope
  const title=node('h4',trialLabels[t.state]+'　'+(quoteProviders[s.provider]||s.provider)+' ／ '+s.region+'　'+t.attempt.slice(0,8))
  title.tabIndex=-1
  card.dataset.attempt=t.attempt
  card.append(title,node('p',quoteDate(t.heldAt)+dgText(' 予約 ・ 見積 ')+quoteMoney(estimate)+dgText(' ・ 確保額 ')+quoteMoney(t.heldYen)))
  if(t.state==='settled')card.append(node('strong',dgText('模擬実績 ')+quoteMoney(t.actualYen)+dgText(' ／ 見積との差 ')+quoteMoney(t.actualYen-estimate)))
  const open=(label,id)=>button(label,()=>openQuote(id,true))
  const detail=node('details','')
  detail.append(node('summary',dgText('模擬送信先と記録')),node('p',[s.account,s.region,s.sku,s.image,s.purchase].join(' ／ ')),
    node('p',dgText('試行 ')+t.attempt+dgText(' ・ 版 ')+t.revision))
  if(t.replaces)detail.append(node('p',dgText('切替前の試行 ')+t.replaces))
  const quotes=node('div','','trialQuotes')
  if(t.initialQuote && t.initialQuote!==t.quote)quotes.append(open(dgText('初回の見積を見る'),t.initialQuote))
  quotes.append(open(t.replaces?dgText('切替時の見積を見る'):dgText('元の見積を見る'),t.quote))
  if(t.refresh && t.submittedAt){
    detail.append(node('p',dgText('送信記録 ')+quoteDate(t.submittedAt)+dgText('（日本時間）')))
    quotes.append(open(dgText('送信時の見積を見る'),t.refresh))
  }
  detail.append(quotes)
  card.append(detail)
  const active=['submitted','unknown','blocked'].includes(t.state)
  const expired=Date.parse(t.deadline)<=Date.now()
  if(active||t.state==='held')card.append(node('p',(expired?dgText('期限超過 ・ '):'')+
    (active?dgText('回収期限 '):dgText('送信期限 '))+quoteDate(t.deadline)+(active?dgText(' ・ 回収を確認するまで新規予約は停止します。'):''),expired?'trialStop':''))
  if(t.state==='blocked' && lastInterruption){
    const names={Vm:'VM',Disk:dgText('ディスク'),Address:dgText('IPアドレス'),NetworkInterface:dgText('ネットワークインタフェース'),Snapshot:dgText('スナップショット'),Unknown:dgText('種類不明')}
    const reasons={'inventory-stale':dgText('照会が60秒以上途絶'),'invalid-input':dgText('照会結果が不完全'),'contradictory-inventory':dgText('照会結果に矛盾'),'cleanup-failed':dgText('回収に失敗')}
    const cause=reasons[lastInterruption.reason]||dgText('再確認が必要')
    const kinds=(lastInterruption.remaining||[]).map(k=>names[k]).filter(Boolean)
    const warning=node('div','','trialStop trialInterruption')
    warning.append(node('strong',dgText('空確認をやり直す理由　')+cause),
      node('p',quoteDate(lastInterruption.at)+dgText('（日本時間）')+(kinds.length?dgText(' ／ 報告された資源　')+kinds.join('・'):'')))
    card.append(warning)
  }
  const confirmation=!expired && trialOperator && confirmationTarget && (!dispatchBlocked || confirmationTarget.confirmed)
    ? open(confirmationTarget.confirmed?dgText('確認済みの再見積を開く'):dgText('模擬送信の条件を確認する'),confirmationTarget.refresh)
    : null
  const sameQuote=confirmation && readiness?.refresh===confirmationTarget.refresh
  if(readiness){
    const parent=readiness.state==='history'?detail:card
    parent.append(trialObservation(t,readiness,requested,dispatchBlocked,sameQuote?confirmation:null))
  }
  if(t.monitorRun && (active||t.confirmedAt||!readiness))card.append(node('p',t.confirmedAt?dgText('独立監視で回収確認 ・ ')+quoteDate(t.confirmedAt):
    active?dgText('独立監視が30秒以上の間隔で残存資源なしを2回確認するまで、手動で実行枠を解放できません。'):
    t.state==='held'?dgText('独立監視の照会待ちです。'):dgText('独立監視付きの予約')))
  if(confirmation && !sameQuote)card.append(confirmation)
  if(!trialOperator||dispatchBlocked)return card
  const controls=node('div','','quoteChecks')
  function action(label,action,input){
    controls.append(button(label,()=>run(async()=>{
      const change={action,revision:t.revision}
      if(input){
        if(!input.reportValidity())return
        change.actualYen=input.valueAsNumber
      }
      if(action==='submit'){
        const {input:request}=await api(quotePath()+'/'+t.quote)
        if(!request.offers.every(o=>o.rate.source==='synthetic'))throw Error(dgText('模擬単価のみ再計算できます。'))
        const now=Date.now()
        request.previous=t.quote
        request.fxAt=new Date(now).toISOString()
        for(const o of request.offers){
          o.rate.asOf=request.fxAt
          o.rate.expires=new Date(now+720000).toISOString()
        }
        change.refresh=(await api(quotePath(),'POST',request)).id
      }
      await api(trialPath()+'/'+t.attempt,'POST',change)
      await loadTrials(before)
      nextFocus=el('budgetHistory').querySelector('[data-attempt="'+t.attempt+'"] h4')||el('trialHeading')
    })))
  }
  if(t.state==='held'){
    if(!expired && t.monitorRun)card.append(node('p',dgText('模擬送信は専用の実行クライアントで行います。送信前に権限、作業・回収時間、空きと割当枠を確認します。')))
    else if(!expired && synthetic)action(dgText('同じ模擬単価で再計算して送信を記録'),'submit')
    action(dgText('予約を取り消す'),'void')
  }
  if(t.state==='submitted')action(dgText('起動結果が不明'),'unknown')
  if(['submitted','unknown'].includes(t.state))action(dgText('回収未確認を記録'),'blocked')
  if(active && !t.monitorRun)action(dgText('模擬回収を確認'),'released')
  if(t.state==='pending'){
    const label=node('label',dgText('模擬実績（円）'))
    const input=Object.assign(document.createElement('input'),{type:'number',min:0,max:1000000000,step:'0.00000001',required:true})
    label.append(input)
    controls.append(label)
    action(dgText('精算を確定'),'settle',input)
  }
  if(controls.childElementCount)card.append(controls)
  return card
}
