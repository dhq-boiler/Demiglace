'use strict'
const trialPath=()=>'/'+selected+'/cloud/rehearsals'
const trialLabels={held:'予約中',submitted:'送信済み',unknown:'起動結果不明',blocked:'回収未確認',
  pending:'回収済み・精算待ち',settled:'精算済み',void:'取消済み'}
let trialOperator=false,trialFrozen=false,trialDeadlineTimer
function initTrials(roles){
  clearTimeout(trialDeadlineTimer)
  trialFrozen=false
  trialOperator=roles.includes('manage') && roles.includes('run')
  el('trialBudget').hidden=!roles.includes('manage')&&!roles.includes('audit')
  el('trialSummary').replaceChildren()
  el('budgetHistory').replaceChildren()
}
el('trialReload').onclick=()=>run(()=>loadTrials())
function enterTrialBudget(){
  el('trialSummary').replaceChildren(node('p','試験予算を取得中…'))
  el('budgetHistory').replaceChildren()
  queueMicrotask(()=>run(()=>loadTrials()))
}
function offerTrial(q,grid){
  if(!trialOperator || q.input.demand.count!==1 || !q.input.offers.every(o=>o.rate.source==='synthetic'))return
  const l=q.input.ledger
  if(!l || l.reserved || l.pending || l.settled)return
  const attempt=crypto.randomUUID()
  const hold=button('模擬予約する',()=>run(async()=>{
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
  bar.append(hold,node('p','共通の試験予算を確保します。外部送信・課金なし。'))
  grid.before(bar)
}
async function loadTrials(before){
  const box=el('budgetHistory'),summary=el('trialSummary')
  const requested=performance.now()
  const data=await api(trialPath()+'/history?withRecovery=true'+(before?'&before='+before:''))
  const clock={asOf:Date.parse(data.asOf),received:performance.now()}
  clearTimeout(trialDeadlineTimer)
  const {balance,month,busy,own,dispatchBlocked}=data.summary
  trialFrozen=dispatchBlocked===true
  if(page==='trialBudget')describeDuty(page)
  const amounts=node('div','','trialTotals')
  for(const [label,value] of [['残り',balance.remaining],['予約中',balance.reserved],['精算待ち',balance.pending],['精算済み',balance.settled]]){
    const item=node('div',label)
    item.append(node('strong',quoteMoney(value)))
    amounts.append(item)
  }
  const reason=dispatchBlocked?'送信履歴と保管庫が一致しないか、照合記録を読み取れません。予約と手動操作を停止中です。管理者が復元元を確認してください。':busy?(own?'新規予約を停止中 ・ '+trialLabels[own.state]+' ／ '+own.attempt.slice(0,8):
    '他のプロジェクトが実行枠を使用中です。'):(balance.remaining<=0?'今月の予算を使い切りました。':'実行枠は空いています。')
  summary.replaceChildren(node('h3',month.slice(0,7)+'　全プロジェクト共通 ・ 月 3,000 円'),amounts,
    node('p',reason,dispatchBlocked||busy||balance.remaining<=0?'trialStop':''))
  const heading=node('h3','このプロジェクトの試行　'+data.total+' 件（予約が新しい順）')
  heading.tabIndex=-1
  box.replaceChildren(heading)
  if(!data.total)box.append(node('p','クラウド見積で1回分の模擬見積を作成すると、ここで予約状況を確認できます。'))
  for(const item of data.items)box.append(trialCard(item,before,dispatchBlocked,requested,clock))
  const nav=node('div','','quoteChecks')
  if(before)nav.append(button('最新の試行に戻る',()=>run(()=>loadTrials())))
  if(data.next)nav.append(button('さらに前の試行',()=>run(()=>loadTrials(data.next))))
  box.append(nav)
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
  for(const [label,value] of [['作成',c.canCreate],['照会',c.canInspect],['削除',c.canDelete]])
    add(label+'権限',value==null?'未確認':value?'あり':'なし',value!==true)
  for(const [label,value] of [['空き台数',r.availableVms],['割当枠の残り',r.quotaVms]])
    add(label,value==null?'未確認':value+' 台',!(value>0))
  const seconds=v=>v==null?'未確認':v+' 秒'
  add('作業時間',seconds(c.workSeconds),!(c.workSeconds>0))
  add('回収時間',seconds(c.recoverySeconds),!(c.recoverySeconds>=r.minRecoverySeconds))
  add('上限時間',seconds(r.upperSeconds))
  return facts
}
function observationReason(r){
  const c=r.checks||{}
  if(r.reason==='permission'){
    const missing=['作成','照会','削除'].filter((_,i)=>[c.canCreate,c.canInspect,c.canDelete][i]===false)
    return missing.join('・')+'権限なし'
  }
  if(r.reason==='recovery-window'){
    if(c.workSeconds<1)return '作業時間が不正'
    if(c.recoverySeconds<r.minRecoverySeconds)return '回収に最低 '+r.minRecoverySeconds+' 秒必要'
    return '作業と回収で '+(c.workSeconds+c.recoverySeconds)+' 秒（上限 '+r.upperSeconds+' 秒）'
  }
  return {capacity:'空き台数なし',quota:'割当枠の残りなし',ready:'観測時点で条件を充足',
    unknown:'未確認の項目あり'}[r.reason]||'応答待ち'
}
function trialObservation(t,r,requested,dispatchBlocked,confirmation){
  const panel=node('div','','trialObservation')
  const title=node('strong','独立監視 ・ '+observationReason(r))
  panel.append(title)
  if(r.observed){
    panel.append(node('p',quoteDate(r.observed)+'（日本時間）の観測'),observationFacts(r))
  }
  const history=r.state==='history'
  const actions=node('div','','trialQuotes')
  const info=node('p','','observationHint')
  if(!history){
    info.setAttribute('role','status')
    panel.append(info)
  }
  if(confirmation)actions.append(confirmation)
  else if(t.refresh!==r.refresh)actions.append(button('観測対象の見積を開く',()=>openQuote(r.refresh,true)))
  if(r.requote)actions.append(button('代替見積を開く',()=>openQuote(r.requote,true)))
  const shortage=r.reason==='capacity'||r.reason==='quota'
  const valid=()=>requested+r.remainingMs-performance.now()
  let create
  if(shortage && r.observationId && !r.requote && trialOperator && !dispatchBlocked){
    create=button('代替見積を作成',()=>run(async()=>{
      if(valid()<=0)throw Error('観測の有効期限が切れました。独立監視で再照会してください。')
      const quote=await api(trialPath()+'/'+t.attempt+'/capacity-quote','POST',
        {refresh:r.refresh,observationId:r.observationId})
      showPage('cloud')
      el('quoteArchive').hidden=true
      renderQuote(quote,{})
      return '代替見積を保存しました。予約先と確保額は変わりません。'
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
    info.textContent=r.state==='restarted'?'Web再起動前の記録です。独立監視で再照会してください。':
      stale?'観測の有効期限が切れました。独立監視で再照会してください。':
      r.state==='checking'?'照会中です。「最新に更新」で結果を確認してください。':
      r.reason==='ready'?'送信時に確認記録と有効期限を再検査します。':
      shortage && r.manual?'手動指定のため、別の候補には切り替えません。':
      shortage?'代替見積を作成しても、予約先と確保額は変わりません。':
      '模擬送信を保留中です。条件を見直し、独立監視で再照会してください。'
    if(!stale)setTimeout(()=>{if(panel.isConnected)update()},left+1)
  }
  update()
  return panel
}
function recoveryRecord(warnings){
  const log=node('div','','recoveryLog')
  const list=node('ol','')
  for(const w of warnings){
    const row=node('li','')
    const at=node('time',quoteDate(w.at))
    at.dateTime=w.at
    row.append(at,node('span',w.label))
    list.append(row)
  }
  log.append(node('strong','警告の初回記録（日本時間）'),list)
  return log
}
function trialTiming(t,warnings,clock,active,canAct){
  const panel=node('div','','trialTiming')
  const title=node('strong','')
  title.setAttribute('role','status')
  const hint=node('p','')
  panel.append(title,hint)
  const closed=Boolean(t.confirmedAt)
  const exceeded=warnings.some(w=>w.reason==='deadline')
  const limit=Date.parse(t.deadline)
  if(closed){
    panel.classList.add('recovered')
    title.textContent='独立監視で回収確認'+(exceeded?' ・ 期限超過の記録あり':'')
    hint.className='trialMeta'
    hint.append(node('span','回収確認 '+quoteDate(t.confirmedAt)))
    if(t.submittedAt)hint.append(node('span','回収期限 '+quoteDate(t.deadline)))
  }else if(active&&!t.submittedAt){
    panel.classList.add('attention')
    title.textContent='送信時刻が未確認'
    hint.textContent='回収期限を確定できません。送信履歴と残存資源を確認してください。'
  }else{
    const deadline=node('time',(active?'回収期限 ':'送信期限 ')+quoteDate(t.deadline))
    deadline.dateTime=t.deadline
    title.after(deadline)
    const expired=exceeded||limit<=clock.asOf
    const needsCheck=active && (t.state==='blocked'||t.state==='unknown')
    const update=()=>{
      const left=limit-clock.asOf-(performance.now()-clock.received)
      const reached=!(left>0)
      panel.classList.toggle('attention',expired||reached||needsCheck)
      title.textContent=expired?(active?'回収期限を超過':'送信期限を超過'):
        reached?'最新の状態を確認してください':
        !active?'送信前':needsCheck?'回収状況の確認が必要':'回収確認待ち'
      hint.textContent=!expired && reached?
        '表示中に期限を迎えました。「最新に更新」で状態を確認してください。':
        active?'回収を確認するまで新規予約は停止します。':
        expired?(canAct?'予約を取り消し、新しい見積を作成してください。':'この予約は送信できません。'):''
      hint.hidden=!hint.textContent
      if(!expired&&!reached)trialDeadlineTimer=setTimeout(()=>{
        if(panel.isConnected){
          update()
          if(!active)panel.closest('article').querySelectorAll('.beforeDispatch').forEach(b=>b.disabled=true)
        }
      },left+1)
    }
    update()
  }
  if(active&&warnings.length)panel.append(recoveryRecord(warnings))
  return panel
}
function trialCard({trial:t,estimate,synthetic,confirmationTarget,lastInterruption,readiness,recoveryWarnings},before,dispatchBlocked,requested,clock){
  const card=node('article',''),s=t.scope
  const title=node('h4',trialLabels[t.state]+'　'+(quoteProviders[s.provider]||s.provider)+' ／ '+s.region)
  title.append(node('span',t.attempt.slice(0,8),'trialShortId'))
  title.tabIndex=-1
  card.dataset.attempt=t.attempt
  const amounts=node('p','','trialMeta')
  amounts.append(node('span',quoteDate(t.heldAt)+' 予約'),node('span','見積 '+quoteMoney(estimate)),node('span','確保額 '+quoteMoney(t.heldYen)))
  card.append(title,amounts)
  if(t.state==='settled'){
    const actual=node('strong','','trialMeta')
    actual.append(node('span','模擬実績 '+quoteMoney(t.actualYen)),node('span','見積との差 '+quoteMoney(t.actualYen-estimate)))
    card.append(actual)
  }
  const open=(label,id)=>button(label,()=>openQuote(id,true))
  const active=['submitted','unknown','blocked'].includes(t.state)
  const warnings=recoveryWarnings||[]
  const expired=!(Date.parse(t.deadline)>clock.asOf)
  if(active||t.state==='held'||t.confirmedAt)card.append(trialTiming(t,warnings,clock,active,trialOperator&&!dispatchBlocked))
  if(t.monitorRun&&t.submittedAt&&!recoveryWarnings)
    card.append(node('p','この試行は監視の登録記録を参照できないため、警告履歴を照合できません。','trialStop'))
  const detail=node('details','')
  const archive=!active&&warnings.length
  detail.append(node('summary','模擬送信先と記録'+(archive?' ・ 警告 '+warnings.length+' 件':'')),node('p',[s.account,s.region,s.sku,s.image,s.purchase].join(' ／ ')),
    node('p','試行 '+t.attempt+' ・ 版 '+t.revision))
  if(t.replaces)detail.append(node('p','切替前の試行 '+t.replaces))
  const quotes=node('div','','trialQuotes')
  if(t.initialQuote && t.initialQuote!==t.quote)quotes.append(open('初回の見積を見る',t.initialQuote))
  quotes.append(open(t.replaces?'切替時の見積を見る':'元の見積を見る',t.quote))
  if(t.refresh && t.submittedAt){
    detail.append(node('p','送信記録 '+quoteDate(t.submittedAt)+'（日本時間）'))
    quotes.append(open('送信時の見積を見る',t.refresh))
  }
  if(archive)detail.append(recoveryRecord(warnings))
  detail.append(quotes)
  card.append(detail)
  if(t.state==='blocked' && lastInterruption){
    const names={Vm:'VM',Disk:'ディスク',Address:'IPアドレス',NetworkInterface:'ネットワークインタフェース',Snapshot:'スナップショット',Unknown:'種類不明'}
    const reasons={'inventory-stale':'照会が60秒以上途絶','invalid-input':'照会結果が不完全','contradictory-inventory':'照会結果に矛盾','cleanup-failed':'回収に失敗','creation-unknown':'VMの起動結果が不明'}
    const cause=reasons[lastInterruption.reason]||'再確認が必要'
    const kinds=(lastInterruption.remaining||[]).map(k=>names[k]).filter(Boolean)
    const warning=node('div','','trialStop trialInterruption')
    warning.append(node('strong','空確認をやり直す理由　'+cause),
      node('p',quoteDate(lastInterruption.at)+'（日本時間）'+(kinds.length?' ／ 報告された資源　'+kinds.join('・'):'')))
    card.append(warning)
  }
  const confirmation=!expired && trialOperator && confirmationTarget && (!dispatchBlocked || confirmationTarget.confirmed)
    ? open(confirmationTarget.confirmed?'確認済みの再見積を開く':'模擬送信の条件を確認する',confirmationTarget.refresh)
    : null
  if(confirmation&&!confirmationTarget.confirmed)confirmation.classList.add('beforeDispatch')
  const sameQuote=confirmation && readiness?.refresh===confirmationTarget.refresh
  if(readiness){
    const parent=readiness.state==='history'?detail:card
    parent.append(trialObservation(t,readiness,requested,dispatchBlocked,sameQuote?confirmation:null))
  }
  if(t.monitorRun && !t.confirmedAt && (active||!readiness))card.append(node('p',
    active?'独立監視が30秒以上の間隔で残存資源なしを2回確認するまで、手動で実行枠を解放できません。':
    t.state==='held'?'独立監視の照会待ちです。':'独立監視付きの予約'))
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
        if(!request.offers.every(o=>o.rate.source==='synthetic'))throw Error('模擬単価のみ再計算できます。')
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
    if(action==='submit')controls.lastElementChild.classList.add('beforeDispatch')
  }
  if(t.state==='held'){
    if(!expired && t.monitorRun)card.append(node('p','模擬送信は専用の実行クライアントで行います。送信前に権限、作業・回収時間、空きと割当枠を確認します。'))
    else if(!expired && synthetic)action('同じ模擬単価で再計算して送信を記録','submit')
    action('予約を取り消す','void')
  }
  if(t.state==='submitted')action('起動結果が不明','unknown')
  if(['submitted','unknown'].includes(t.state))action('回収未確認を記録','blocked')
  if(active && !t.monitorRun)action('模擬回収を確認','released')
  if(t.state==='pending'){
    const label=node('label','模擬実績（円）')
    const input=Object.assign(document.createElement('input'),{type:'number',min:0,max:1000000000,step:'0.00000001',required:true})
    label.append(input)
    controls.append(label)
    action('精算を確定','settle',input)
  }
  if(controls.childElementCount)card.append(controls)
  return card
}
