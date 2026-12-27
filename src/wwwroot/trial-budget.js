'use strict'
const trialPath=()=>'/'+selected+'/cloud/rehearsals'
const trialLabels={held:'予約中',submitted:'送信済み',unknown:'起動結果不明',blocked:'回収未確認',
  pending:'回収済み・精算待ち',settled:'精算済み',void:'取消済み'}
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
  const data=await api(trialPath()+'/history'+(before?'?before='+before:''))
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
  for(const item of data.items)box.append(trialCard(item,before,dispatchBlocked))
  const nav=node('div','','quoteChecks')
  if(before)nav.append(button('最新の試行に戻る',()=>run(()=>loadTrials())))
  if(data.next)nav.append(button('さらに前の試行',()=>run(()=>loadTrials(data.next))))
  box.append(nav)
  if(before)nextFocus=heading
}
function trialCard({trial:t,estimate,synthetic,confirmationTarget,lastInterruption},before,dispatchBlocked){
  const card=node('article',''),s=t.scope
  const title=node('h4',trialLabels[t.state]+'　'+(quoteProviders[s.provider]||s.provider)+' ／ '+s.region+'　'+t.attempt.slice(0,8))
  title.tabIndex=-1
  card.dataset.attempt=t.attempt
  card.append(title,node('p',quoteDate(t.heldAt)+' 予約 ・ 見積 '+quoteMoney(estimate)+' ・ 確保額 '+quoteMoney(t.heldYen)))
  if(t.state==='settled')card.append(node('strong','模擬実績 '+quoteMoney(t.actualYen)+' ／ 見積との差 '+quoteMoney(t.actualYen-estimate)))
  const open=(label,id)=>button(label,()=>openQuote(id,true))
  const detail=node('details','')
  detail.append(node('summary','模擬送信先と記録'),node('p',[s.account,s.region,s.sku,s.image,s.purchase].join(' ／ ')),
    node('p','試行 '+t.attempt+' ・ 版 '+t.revision))
  if(t.replaces)detail.append(node('p','切替前の試行 '+t.replaces))
  const quotes=node('div','','trialQuotes')
  if(t.initialQuote && t.initialQuote!==t.quote)quotes.append(open('初回の見積を見る',t.initialQuote))
  quotes.append(open(t.replaces?'切替時の見積を見る':'元の見積を見る',t.quote))
  if(t.refresh && t.submittedAt){
    detail.append(node('p','送信記録 '+quoteDate(t.submittedAt)+'（日本時間）'))
    quotes.append(open('送信時の見積を見る',t.refresh))
  }
  detail.append(quotes)
  card.append(detail)
  const active=['submitted','unknown','blocked'].includes(t.state)
  const expired=Date.parse(t.deadline)<=Date.now()
  if(active||t.state==='held')card.append(node('p',(expired?'期限超過 ・ ':'')+
    (active?'回収期限 ':'送信期限 ')+quoteDate(t.deadline)+(active?' ・ 回収を確認するまで新規予約は停止します。':''),expired?'trialStop':''))
  if(t.state==='blocked' && lastInterruption){
    const names={Vm:'VM',Disk:'ディスク',Address:'IPアドレス',NetworkInterface:'ネットワークインターフェース',Snapshot:'スナップショット',Unknown:'種類不明'}
    const reasons={'inventory-stale':'照会が60秒以上途絶','invalid-input':'照会結果が不完全','contradictory-inventory':'照会結果に矛盾','cleanup-failed':'回収に失敗'}
    const cause=reasons[lastInterruption.reason]||'再確認が必要'
    const kinds=(lastInterruption.remaining||[]).map(k=>names[k]).filter(Boolean)
    const warning=node('div','','trialStop trialInterruption')
    warning.append(node('strong','空確認をやり直す理由　'+cause),
      node('p',quoteDate(lastInterruption.at)+'（日本時間）'+(kinds.length?' ／ 報告された資源　'+kinds.join('・'):'')))
    card.append(warning)
  }
  if(t.monitorRun)card.append(node('p',t.confirmedAt?'独立監視で回収確認 ・ '+quoteDate(t.confirmedAt):
    active?'独立監視が30秒以上の間隔で残存資源なしを2回確認するまで、手動で実行枠を解放できません。':'独立監視付きの予約'))
  if(!expired && trialOperator && confirmationTarget && (!dispatchBlocked || confirmationTarget.confirmed)){
    const label=confirmationTarget.confirmed?'確認済みの再見積を開く':'模擬送信の条件を確認する'
    card.append(open(label,confirmationTarget.refresh))
  }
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
  }
  if(t.state==='held'){
    if(!expired && t.monitorRun)card.append(node('p','送信には独立監視による空きと割当枠の確認が必要です。専用の実行クライアントから送信してください。'))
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
