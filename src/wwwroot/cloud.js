'use strict'
const quoteProviders={aws:'AWS',azure:'Azure',gcp:'Google Cloud'}
const quoteSamples=[['X','aws',2,10],['Y','azure',3,5],['Z','gcp',1,1]]
const quoteReasons={local:dgText('手元での実行が必要'),manual:dgText('他社に固定しています'),scope:dgText('利用・転送条件に不一致'),
  unverified:dgText('実証未完了'),policy:dgText('購入・再試行条件に不一致'),capability:dgText('必要な機能が不足'),gpu:dgText('GPU 不足'),
  initiallyIneligible:dgText('初回見積で対象外'),machineChanged:dgText('初回見積から機種構成が変更されています'),
  capacity:dgText('空き・割当枠なし'),timing:dgText('所要時間が不明'),deadline:dgText('期限超過'),expired:dgText('価格の有効期限外'),
  basis:dgText('為替・税区分が不一致'),price:dgText('料金情報が不足'),ledger:dgText('当月予算が不明'),busy:dgText('使用中または回収未確認'),
  monthBoundary:dgText('上限時間で翌月に入るため保留（日本時間）'),trialCap:dgText('1試行の予算超過'),monthlyCap:dgText('月予算超過')}
const quoteMoney=value=>value==null?dgText('算出不可'):value.toLocaleString(dgPreferences.locale,{maximumFractionDigits:8})+dgText(' 円')
const quoteDate=value=>new Date(value).toLocaleString(dgPreferences.locale,{timeZone:'Asia/Tokyo'})
const quotePath=()=>'/'+selected+'/cloud/quotes'
const referenceSelection=el('referenceSelection')
const referenceLabels=new Map()
for(const [provider,regions] of Object.entries({
  aws:['ap-northeast-1','ap-northeast-3','us-east-1','us-west-2'],
  azure:['japaneast','japanwest','eastus','westus2'],
  gcp:['asia-northeast1','asia-northeast2','us-east1','us-west1']
})){
  const group=document.createElement('optgroup')
  group.label=quoteProviders[provider]
  for(const region of ['',...regions]){
    const id=region?provider+'-'+region:provider
    const label=group.label+' ／ '+(region||dgText('4地域から最安'))
    group.append(new Option(label,id))
    referenceLabels.set(id,label)
  }
  referenceSelection.append(group)
}
const priorityLabel=id=>quoteProviders[id]||referenceLabels.get(id)
const timingInputs=Object.entries(quoteProviders).map(([id,title])=>{
  const field=node('fieldset','')
  field.append(node('legend',title))
  function duration(key,label,placeholder){
    const wrap=node('label',label)
    const input=document.createElement('input')
    Object.assign(input,{id:id+key,type:'number',min:1,max:30,placeholder})
    wrap.append(input)
    field.append(wrap)
    return input
  }
  const minutes=duration('Minutes',dgText('想定（分 / 回）'),dgText('共通時間'))
  const upper=duration('Upper',dgText('上限（分 / 回）'),dgText('想定と同じ'))
  el('timingFields').append(field)
  return {id,minutes,upper}
})
const quotePriorities=[1,2,3].map(n=>{
  const label=node('label',dgText('第')+n+dgText('優先'))
  const select=document.createElement('select')
  select.id='priority'+n
  select.append(new Option(dgText('指定なし'),''))
  for(const id of referenceLabels.keys())select.append(new Option(priorityLabel(id),id))
  label.append(select)
  el('priorityFields').append(label)
  return select
})
function validateTiming(){
  for(const {minutes,upper} of timingInputs){
    const expected=minutes.valueAsNumber||el('referenceForm').elements.minutes.valueAsNumber
    upper.setCustomValidity(upper.valueAsNumber<expected?dgText('上限は想定時間以上にしてください。'):'')
  }
  const seen=new Set()
  for(const select of quotePriorities){
    select.setCustomValidity(select.value && seen.has(select.value)?dgText('同じ会社・地域は一度だけ指定できます。'):'')
    seen.add(select.value)
  }
}
function showSelectionHint(){
  const provider=referenceSelection.value.split('-')[0]
  for(const name of ['awsIp','awsTransfer','azureTransfer']){
    const field=el('referenceForm').elements.namedItem(name)
    field.required=!provider || name.startsWith(provider)
    field.placeholder=field.required?'':dgText('空欄なら参考額を省略')
  }
  el('referenceHint').textContent=referenceSelection.value?
    dgText('指定範囲で選べない場合は選定を停止します。他社の費用は価格差を見たい場合に入力してください。'):
    dgText('各社の転送費を含む総額で比較します。')
}
referenceSelection.onchange=showSelectionHint
let lastQuote
let quoteTimer
let referenceDraft=false
function initCloud(roles=[]){
  clearTimeout(quoteTimer)
  initTrials(roles)
  lastQuote=null
  const manage=roles.includes('manage')
  el('publicRates').open=false
  el('referenceForm').hidden=!manage
  referenceDraft=false
  el('referenceCopy').hidden=true
  el('referenceForm').reset()
  el('referenceTiming').open=false
  validateTiming()
  showSelectionHint()
  el('rateCatalogs').replaceChildren()
  el('cloud').hidden=!manage&&!roles.includes('audit')
  el('quoteForm').hidden=!manage
  for(const id of ['quoteArchive','quoteOutput']){
    el(id).hidden=true
    el(id).replaceChildren()
  }
  el('quoteInputs').replaceChildren()
  el('quoteSettings').open=false
  el('quoteForm').reset()
  if(!manage)return
  for(const [id,provider,rate,minutes] of quoteSamples){
    const card=node('fieldset','')
    card.append(node('legend',quoteProviders[provider]))
    for(const [field,title,value,max] of [['Rate',dgText('分単価（円）'),rate,10000],['Time',dgText('所要時間（分）'),minutes,30],
      ['Extra',dgText('追加費用（円 / 回）'),0,10000],['Video',dgText('動画転送・保管（円 / 回）'),0,10000],['Free',dgText('空きあり'),true]]){
      const label=node('label',title),input=document.createElement('input')
      input.id='quote'+field+id
      if(field==='Free'){
        input.type='checkbox'
        input.defaultChecked=true
        label.prepend(input)
      }else{
        Object.assign(input,{type:'number',defaultValue:String(value),required:true,max,
          min:field==='Time'?1:field==='Rate'?0.01:0,step:field==='Time'?1:0.01})
        label.append(input)
      }
      card.append(label)
    }
    el('quoteInputs').append(card)
  }
}
function quoteRequest(){
  const now=Date.now(),at=ms=>new Date(now+ms).toISOString()
  const demand={count:el('quoteCount').valueAsNumber,manual:el('quoteMode').value||null,
    gpu:el('quoteGpu').checked,cloudAllowed:true,windows:'test',architecture:'x64',
    cpu:2,memoryMiB:4096,debugger:true,deadline:at(4*3600000)}
  const offers=quoteSamples.map(([id,provider])=>{
    const number=key=>el('quote'+key+id).valueAsNumber
    const seconds=number('Time')*60
    return {scope:{id,provider,account:'demiglace-trial',region:'test',sku:'vm',image:'windows-test',purchase:'onDemand'},
      fit:{connected:true,approvedRegion:true,exportAllowed:true,licensed:true,tested:true,
        windows:'test',architecture:'x64',cpu:4,memoryMiB:4096,gpu:id!=='Z',debugger:true,
        interactive:true,capacity:el('quoteFree'+id).checked,quota:true},
      rate:{source:'synthetic',currency:'JPY',tax:'included',asOf:at(0),expires:at(720000),
        minimumSeconds:0,stepSeconds:60,computePerMinute:number('Rate'),windowsIncluded:true,
        software:number('Extra'),diskImage:0,ipTransfer:0,videoTransfer:number('Video'),videoStorage:0,retry:0,ai:0},
      timingSource:'assumption',seconds,upperSeconds:seconds,priority:1}
  })
  const ledger={month:at(9*3600000).slice(0,7)+'-01',settled:el('quoteUsed').valueAsNumber,pending:0,reserved:0,
    idle:true,cleanupConfirmed:el('quoteClear').checked}
  if(lastQuote){
    demand.deadline=lastQuote.input.demand.deadline
    if(JSON.stringify(lastQuote.input.demand,Object.keys(demand).sort())===
      JSON.stringify(demand,Object.keys(demand).sort()) && Date.parse(demand.deadline)>now)
      return {offers,demand,ledger,fxAt:at(0),yenPerUnit:{JPY:1},tax:'included',previous:lastQuote.id}
    demand.deadline=at(4*3600000)
  }
  return {offers,demand,ledger,fxAt:at(0),yenPerUnit:{JPY:1},tax:'included'}
}
function capacityNotice({observation,refresh}){
  const {scope,observed,availableVms,quotaVms}=observation
  const reasons=[]
  if(availableVms===0)reasons.push(dgText('空き不足'))
  if(quotaVms===0)reasons.push(dgText('割当枠不足'))
  const count=n=>n==null?dgText('未確認'):n===1?dgText('1 台'):n+dgText(' 台')
  const box=node('div','','capacityNotice')
  const region=scope.region==='test'?dgText('仮想地域'):scope.region
  box.append(node('strong',quoteProviders[scope.provider]+' ／ '+region+dgText(' の')+reasons.join('・')+dgText('で再見積')),
    node('p',scope.sku+dgText('　空き ')+count(availableVms)+dgText(' ／ 割当枠の残り ')+count(quotaVms)),
    node('p',dgText('独立監視の観測時点 ')+quoteDate(observed)+dgText('（日本時間）')),
    node('p',dgText('この試算だけでは予約先は変わりません。')),
    button(dgText('観測対象の見積を開く'),()=>openQuote(refresh)))
  return box
}
function trialConfirmation(saved,offer){
  const {confirmation:c,deadline,heldYen,issueNumber}=saved
  const approved=c.action==='withdraw'
  const title=approved?dgText('模擬送信を確認済み'):dgText('模擬送信の確認待ち')
  const box=node('div','','capacityNotice')
  const s=offer.scope
  box.append(node('strong',title+dgText('　課題 #')+issueNumber+dgText(' ・ 第')+c.issueRevision+dgText('版')),
    node('p',[quoteProviders[s.provider],s.account,s.region,s.sku,s.image].join(' ／ ')),
    node('p',dgText('確保額 ')+quoteMoney(heldYen)+dgText(' ・ 送信期限 ')+quoteDate(deadline)+dgText('（日本時間）')),
    node('p',dgText('試行 ')+c.attempt+dgText(' ・ 再見積 ')+c.refresh),
    node('p',dgText('この試行と再見積だけが対象です。実際のVM起動や課金は許可されません。')))
  if(trialOperator){
    const act=button(approved?dgText('確認を撤回する'):dgText('この条件で模擬送信を認める'),()=>run(async()=>{
      const next=await api(trialPath()+'/confirmation','POST',c)
      renderQuote(next.quote,next)
      return approved?dgText('確認を撤回しました。'):dgText('確認を記録しました。送信には独立監視の再照会が必要です。')
    }))
    if(!approved)act.classList.add('requiresFreshQuote')
    box.append(act)
  }
  return box
}
function quoteDeadline(q,best,saved,action){
  const freshness=15*60*1000
  const until=Math.min(Date.parse(best.rate.expires),Date.parse(q.input.fxAt)+freshness)
  if(!action)return until
  const [year,month]=q.input.ledger.month.split('-').map(Number)
  const nextMonth=Date.UTC(year,month,1,-9)
  return Math.min(until,Date.parse(q.at)+freshness,
    Math.min(Date.parse(q.input.demand.deadline),nextMonth)-best.upperSeconds*1000,
    saved.confirmation?Date.parse(saved.deadline):Infinity)
}
function showPriceDeadline(out,heading,q,best,saved){
  const status=node('p','','priceDeadline')
  status.setAttribute('role','status')
  heading.after(status)
  const action=out.querySelector('.requiresFreshQuote')
  const limit=quoteDeadline(q,best,saved,action)
  const update=()=>{
    if(!status.isConnected)return
    const remaining=limit-Date.now()
    const expired=!(remaining>0)
    status.classList.toggle('expired',expired)
    if(action)action.disabled=expired
    const label=action?dgText('操作期限'):dgText('単価・為替の期限')
    status.textContent=(expired?dgText('期限切れ　'):label+'　')+quoteDate(limit)+dgText('（日本時間）')+
      (expired?(action?dgText('　新しい見積を作成してください。'):dgText('　金額は保存時点の単価・為替に基づきます。')):'')
    if(!expired)quoteTimer=setTimeout(update,remaining+1)
  }
  update()
}
function copyReference(q){
  const form=el('referenceForm')
  if(form.hidden)return
  const a=q.publicBasis.assumptions
  const supported=id=>!id||referenceLabels.has(id)
  if(!supported(a.selection)||a.priority?.length>quotePriorities.length||a.priority?.some(id=>!supported(id))){
    showError(dgText('保存時の選定範囲や優先順を再現できないため、入力内容を変更しませんでした。'),document.activeElement)
    return
  }
  if(referenceDraft&&!confirm(dgText('入力中の試算条件を破棄して、保存時の条件に置き換えますか？')))return
  form.reset()
  for(const name of ['selection','minutes','count','deadlineMinutes','taxPercent','awsIp','awsTransfer','azureTransfer','gcpTransfer','videoStorage','other'])
    form.elements.namedItem(name).value=a[name]??''
  for(const {id,minutes,upper} of timingInputs){
    minutes.value=a.timing?.[id]?.minutes??''
    upper.value=a.timing?.[id]?.upperMinutes??''
    el(id+'Ai').value=a.aiPerTrial?.[id]??''
  }
  quotePriorities.forEach((field,i)=>field.value=a.priority?.[i]??'')
  el('splitAi').checked=!!a.aiPerTrial
  el('referenceTiming').open=!!(a.priority?.length||a.timing)
  syncAiFees()
  validateTiming()
  showSelectionHint()
  referenceDraft=true
  el('publicRates').open=true
  el('quoteOutput').hidden=true
  const notice=el('referenceCopy')
  notice.textContent=quoteDate(q.at)+dgText('（日本時間）の条件をコピーしました。為替と当月の使用・予約額を入力してください。制限時間は新しい試算時点から数えます。')
  notice.hidden=false
  form.elements.yenPerUsd.focus({preventScroll:true})
  notice.scrollIntoView({block:'start'})
}
function renderQuote(q,saved={}){
  clearTimeout(quoteTimer)
  const {trialState}=saved
  const out=el('quoteOutput'),{offers,demand,ledger,previous}=q.input
  out.dataset.quote=q.id
  const basis=q.publicBasis
  const rows=q.rows.map((row,i)=>({...row,...offers[i]}))
  const best=rows.find(r=>r.id===q.selected)
  const money=value=>basis && value!=null?(value>0&&value<0.01?dgText('0.01 円未満'):value.toLocaleString(dgPreferences.locale,{maximumFractionDigits:2})+dgText(' 円')):quoteMoney(value)
  const selection=basis?.assumptions.selection
  const inScope=r=>!selection||selection===r.scope.provider||selection===r.scope.provider+"-"+r.scope.region
  const heading=node('h3',best?(selection?dgText('指定範囲で選定'):demand.manual?dgText('指定した候補'):q.incomplete?dgText('取得できた範囲で最安'):dgText('最安候補'))+
    '　'+quoteProviders[best.scope.provider]+(basis?' ／ '+best.scope.region+' ／ '+best.scope.sku:'')+'　'+money(best.totalYen):selection?dgText('指定範囲で選べる候補がありません'):dgText('選定できる候補がありません'))
  heading.tabIndex=-1
  const grid=node('div','','quoteGrid')
  out.replaceChildren(node('p',dgText('保存済みの試算　・　外部送信なし')),heading,node('p',quoteDate(q.at)+dgText(' 保存時点（日本時間） ・ ')+demand.count+dgText(' 回 ・ ')+
    (demand.gpu?dgText('GPU 必須'):dgText('GPU 任意'))+dgText(' ・ 完了期限 ')+quoteDate(demand.deadline)),grid)
  const remaining=Math.max(0,Math.floor((Date.parse(demand.deadline)-Date.parse(q.at))/1000))
  const timeLeft=Math.floor(remaining/60)+dgText('分')+remaining%60+dgText('秒')
  if(basis && previous)grid.before(node('p',dgText('再比較時の残り時間 ')+timeLeft+dgText(' ／ 為替・予算・完了期限は元の試算のままです。'),'quoteNotice'))
  if(basis && !el('referenceForm').hidden){
    const refresh=button(dgText('同じ期限で単価を再比較'),()=>run(async()=>{
      const updated=await api('/'+selected+'/cloud/reference-quotes/'+q.id+'/refresh','POST',{})
      renderQuote(updated)
      return dgText('配置済みの料金表で再比較し、別の見積として保存しました。')
    }))
    refresh.type='button'
    const copy=button(dgText('条件をコピーして新規試算'),()=>copyReference(q))
    copy.type='button'
    grid.before(node('p',dgText('再比較は元の為替・予算・完了期限を維持します。新規試算では為替と当月の使用額を入力し直します。')),refresh,copy)
  }
  if(basis && best)grid.before(billingPanel(q,best,saved.billing))
  if(q.capacityBasis)grid.before(capacityNotice(q.capacityBasis))
  else if(saved.confirmation && best)grid.before(trialConfirmation(saved,best))
  else if(saved.monitoredRefresh)grid.before(node('p',dgText('監視付き予約の再見積です。この見積では新規予約や送信の確認はできません。'),'quoteNotice'))
  else if(best && !basis && !trialState)offerTrial(q,grid)
  if(trialState)grid.before(node('p',dgText('試験予算　')+(trialLabels[trialState]||dgText('使用済み'))+dgText(' ・ この見積は再予約できません。'),'quoteNotice'))
  if(best)showPriceDeadline(out,heading,q,best,saved)
  rows.sort((a,b)=>Number(inScope(b))-Number(inScope(a)) || Number(b===best)-Number(a===best) ||
    Number(!!a.excluded)-Number(!!b.excluded) || (a.totalYen??Infinity)-(b.totalYen??Infinity))
  if(basis){
    const a=basis.assumptions
    if(a.deadlineMinutes!=null){
      const duration=best? dgText(' ／ 選定候補の上限 ')+best.upperSeconds/60+dgText('分 × ')+demand.count+dgText('回 ＝ ')+best.upperSeconds*demand.count/60+dgText('分'):''
      grid.before(node('p',dgText('全試行の制限時間 ')+a.deadlineMinutes+dgText('分')+duration,'quoteNotice'))
    }
    if(selection){
      grid.before(node('p',dgText('選定範囲　')+referenceLabels.get(selection)))
      const outside=rows.find(r=>r.excluded==='manual')
      if(best && outside && outside.totalYen<best.totalYen)
        grid.before(node('p',dgText('指定範囲外の ')+quoteProviders[outside.scope.provider]+' ／ '+outside.scope.region+' ／ '+outside.scope.sku+
          dgText(' より総額で ')+money(best.totalYen-outside.totalYen)+dgText(' 高くなります。'),'scopeDifference'))
      if(!best)grid.before(node('p',dgText('指定範囲外への切り替えは行いません。'),'scopeDifference'))
    }
    const used=rows.filter(r=>r.totalYen!=null).length
    const ties=best?rows.filter(r=>!r.excluded && r.totalYen===best.totalYen):[]
    if(a.priority?.length)grid.before(node('p',dgText('同額・同時間の優先順　')+a.priority.map(priorityLabel).join(' → ')))
    if(ties.length>1){
      const fastest=ties.filter(r=>r.seconds===best.seconds)
      const ranked=fastest.filter(r=>r.priority===best.priority)
      const reason=fastest.length===1?dgText('最短の想定時間'):ranked.length===1?dgText('設定した優先順'):dgText('同時間・同順位の識別子順')
      grid.before(node('p',dgText('最安は同額で ')+ties.length+dgText(' 件。')+reason+dgText('で選定しました。')))
    }
    if(best && best.seconds!==best.upperSeconds)
      grid.before(node('p',dgText('想定 ')+best.seconds/60+dgText(' 分 → 上限 ')+best.upperSeconds/60+dgText(' 分 / 回　上限総額 ')+money(best.upperYen),'quoteNotice'))
    grid.before(node('p',dgText('公開単価による参考試算 ・ ')+used+dgText(' 候補で算出。実機の利用可否は未確認です。'),'quoteNotice'),
      node('p',dgText('入力した仮定　1 USD = ')+a.yenPerUsd+dgText(' 円 ・ 税率 ')+a.taxPercent+dgText('% 込み ・ ディスクと IP は各回 ')+basis.resourceHours+dgText(' 時間分')))
    if(a.aiPerTrial){
      const charges=Object.entries(quoteProviders).map(([key,label])=>
        label+' '+(a.aiPerTrial[key]==null?dgText('未入力（対象外）'):a.aiPerTrial[key]+' USD'))
      grid.before(node('p',dgText('AI 利用料 / 回　')+charges.join(' ・ '),'quoteNotice'))
    }
    const missing=Object.entries(basis.catalogStates).filter(([key,state])=>['invalid','unconfigured'].includes(state))
    if(a.gcpTransfer==null && ['available','partial'].includes(basis.catalogStates.gcp))
      grid.before(node('p',dgText('Google Cloud は転送費未入力のため比較対象外です。')))
    if(missing.length)grid.before(node('p',missing.map(([key])=>quoteProviders[key]).join('、')+dgText(' の料金表を確認できません。')))
  }
  for(const r of rows){
    const chosen=r===best
    const card=node('article','',chosen?'quoteBest':'')
    card.append(node('h4',(quoteProviders[r.scope.provider]||r.scope.provider)+' ／ '+(r.scope.region==='test'?dgText('仮想地域'):r.scope.region)+(basis?' ／ '+r.scope.sku:'')),
      node('strong',r.excluded==='manual'&&!basis?dgText('比較対象外'):money(r.totalYen)),node('p',chosen?(selection?dgText('指定範囲で選定'):basis?dgText('比較上の最安'):dgText('選定')):basis && r.excluded==='manual'?dgText('指定範囲外（参考）'):r.excluded?quoteReasons[r.excluded]||r.excluded:basis && best && r.totalYen===best.totalYen?dgText('同額で最安'):dgText('比較対象')))
    if(r.excluded==='monthBoundary')
      card.append(node('p',dgText('上限 ')+r.upperSeconds+dgText('秒 × ')+demand.count+dgText('回。試行回数を減らすか、翌月の予算で再見積してください。')))
    if(basis && (previous||basis.assumptions.deadlineMinutes!=null) && r.excluded==='deadline')
      card.append(node('p',dgText('上限 ')+r.upperSeconds/60+dgText('分 × ')+demand.count+dgText('回 ＝ ')+r.upperSeconds*demand.count/60+dgText('分（')+(previous?dgText('残り ')+timeLeft:dgText('制限 ')+basis.assumptions.deadlineMinutes+dgText('分'))+'）'))
    if(basis && r.upperYen!=null && r.seconds!==r.upperSeconds)
      card.append(node('p',dgText('上限 ')+r.upperSeconds/60+dgText(' 分 / 回　総額 ')+money(r.upperYen)))
    if(r.requiredYen!=null && (chosen || r.excluded==='monthlyCap' || r.excluded==='trialCap'))
      card.append(node('p',dgText('必要な予算 ')+money(r.requiredYen)+dgText('（1回ごとに円単位で切り上げ）')))
    const detail=node('details','')
    const rate=r.rate, meter=basis?.meters[r.id]
    detail.append(node('summary',dgText('算定根拠')),node('p',r.scope.sku+' ・ '+r.scope.image+' ・ '+(r.scope.purchase==='onDemand'?dgText('通常料金'):r.scope.purchase)),
      node('p',(r.timingSource==='measured'?(r.timingAttempt?dgText('模擬試行の送信から回収確認まで'):dgText('旧見積の申告値（根拠未確認）')):dgText('仮定'))+' '+r.seconds+dgText(' 秒 / 回、上限 ')+r.upperSeconds+dgText(' 秒 / 回')),
      node('p',dgText('見積上の課金時間 ')+(r.billedSeconds??dgText('未算出'))+dgText(' 秒 / 回 ・ ')+rate.currency+' '+(meter?meter.hourly+dgText(' / 時間'):(rate.computePerMinute??dgText('不明'))+dgText(' / 分'))+
        ' ・ Windows '+(rate.windowsIncluded?dgText('込み'):dgText('別料金 ')+(rate.windowsPerMinute??dgText('不明'))+dgText(' / 分'))),
      node('p',(basis?dgText('動画・通信転送 '):dgText('動画転送 '))+(rate.videoTransfer??dgText('不明'))+dgText(' ・ 保管 ')+(rate.videoStorage??dgText('不明'))+
        (basis?(basis.assumptions.aiPerTrial?dgText(' ・ その他 '):dgText(' ・ その他（AI 等） ')):dgText(' ・ ソフトウェア '))+(rate.software??dgText('不明'))+dgText(' ・ ディスク ')+(rate.diskImage??dgText('不明'))+
        ' ・ IP '+(rate.ipTransfer??dgText('不明'))+(basis&&!basis.assumptions.aiPerTrial?'':' ・ AI '+(rate.ai??dgText('不明')))+'（'+rate.currency+dgText(' / 回）')),
      node('p',dgText('上限時間での総額 ')+quoteMoney(r.upperYen)),
      node('p',(rate.source==='synthetic'?dgText('模擬単価'):rate.source)+' ・ '+(rate.tax==='included'?dgText('税込'):dgText('税別'))+dgText(' ・ 換算 ')+(q.input.yenPerUnit?.[rate.currency]??dgText('不明'))+
        dgText(' 円 / ')+rate.currency+dgText(' ・ 単価期限 ')+quoteDate(rate.expires)))
    if(r.timingAttempt)detail.append(node('p',dgText('参照した模擬試行 ')+r.timingAttempt))
    if(meter)detail.append(node('p',dgText('公開単価の取得 ')+quoteDate(rate.asOf)),
      node('p',dgText('ディスク ')+meter.disk.usd+(r.scope.provider==='aws'?dgText(' USD / GB 月'):r.scope.provider==='gcp'?dgText(' USD / GiB 月'):dgText(' USD / 月'))+' ・ '+basis.monthHours+dgText(' 時間換算 ・ ')+meter.disk.reference),
      node('p',meter.ip?dgText('IP 公開単価 ')+meter.ip.usd+dgText(' USD / 時間 ・ ')+meter.ip.reference:dgText('IP は入力した仮定')))
    if(meter?.components){
      for(const [key,label] of [['cpu','CPU × 2'],['ram',dgText('メモリ × 8 GiB')],['windows','Windows × 2 vCPU']]){
        const part=meter.components[key]
        detail.append(node('p',label+dgText('　単価 ')+part.usd+dgText(' USD / 時間 ・ ')+part.reference))
      }
    }
    card.append(detail)
    grid.append(card)
  }
  const known=ledger&&[ledger.settled,ledger.pending,ledger.reserved].every(v=>v!=null)
  out.append(node('p',dgText('月予算の残り（今回分を引く前） ')+(known?quoteMoney(3000-ledger.settled-ledger.pending-ledger.reserved):dgText('不明'))+
    (basis?dgText(' ・ 回収状態は未照合'):dgText(' ・ 前回の回収 ')+(ledger?.cleanupConfirmed?dgText('確認済み'):dgText('未確認')))+
    (saved.billing?dgText(' ・ 明細照合は予算に未算入'):dgText(' ・ 実請求との差は未測定'))))
  if(lastQuote && lastQuote.id!==q.id)
    out.append(button(dgText('直近の試算に戻る'),()=>openQuote(lastQuote.id)))
  if(previous)out.append(button(dgText('再見積の元を開く'),()=>openQuote(previous)))
  out.hidden=false
  nextFocus=heading
}
function openQuote(id,fromBudget=false){
  run(async()=>{
    const saved=await api(quotePath()+'/'+id+'?withTrial=true')
    if(fromBudget)showPage('cloud')
    el('quoteArchive').hidden=true
    renderQuote(saved.quote,saved)
  })
}
function quoteHistory(before){
  run(async()=>{
    const history=await api(quotePath()+(before?'?before='+before:''))
    const box=el('quoteArchive')
    if(!before)box.replaceChildren(node('h3',dgText('保存履歴　')+history.total+dgText(' 件（古い順）')))
    else box.querySelector('.earlierQuotes').remove()
    let first
    const links=[]
    for(const item of oldestFirst(history.items)){
      const label=(item.selection?referenceLabels.get(item.selection)+dgText(' に限定　'):'')+quoteDate(item.at)+'　'+item.count+dgText(' 回　')+(item.selected?
        (quoteProviders[item.provider]||item.selected)+' ／ '+quoteMoney(item.totalYen):dgText('候補なし'))
      const link=button((item.monitorRequote?dgText('監視による再見積　'):'')+label,()=>openQuote(item.id))
      first??=link
      links.push(link)
    }
    if(history.next)links.unshift(button(dgText('さらに前の見積'),()=>quoteHistory(history.next),'earlierQuotes'))
    box.firstChild.after(...links)
    box.hidden=false
    box.firstChild.tabIndex=-1
    nextFocus=before?first:box.firstChild
  })
}
el('quoteHistory').onclick=()=>{
  if(!el('quoteArchive').hidden)el('quoteArchive').hidden=true
  else quoteHistory()
}
el('quoteForm').onreset=()=>{lastQuote=null;el('quoteOutput').hidden=true}
el('quoteForm').oninput=()=>{el('quoteOutput').hidden=true}
el('quoteForm').addEventListener('invalid',()=>{el('quoteSettings').open=true},true)
el('quoteForm').onsubmit=e=>{
  e.preventDefault()
  run(async()=>{
    const result=await api(quotePath(),'POST',quoteRequest())
    lastQuote=result
    el('quoteArchive').hidden=true
    const detail=result.input.previous?await api(quotePath()+'/'+result.id+'?withTrial=true'):{}
    renderQuote(result,detail)
    return dgText('模擬見積を保存しました。')
  })
}
function publicRateGroups(catalog){
  const groups=new Map()
  for(const {sku,region,usdPerHour,until,reference} of catalog.rows){
    if(!groups.has(sku))groups.set(sku,[])
    const combined=catalog.provider==='gcp'
    groups.get(sku).push({region,amount:usdPerHour,unit:dgText(' USD / 時間'),until,combined,reference:combined?null:reference})
  }
  const components={
    azure:[['E10',dgText('E10 LRS ディスク'),dgText(' USD / 月')],['IPv4',dgText('標準固定 IPv4'),dgText(' USD / 時間')]],
    gcp:[['cpu','CPU',dgText(' USD / vCPU 時間')],['ram',dgText('メモリ'),dgText(' USD / GiB 時間')],['windows',dgText('Windows ライセンス'),dgText(' USD / vCPU 時間')],
         ['disk',dgText('標準永続ディスク'),dgText(' USD / GiB 月')],['ip',dgText('外部 IPv4'),dgText(' USD / 時間')]]
  }
  if(components[catalog.provider] && catalog.rows.length){
    const regions=[...new Set(catalog.rows.map(r=>r.region))].sort()
    for(const [key,label,unit] of components[catalog.provider]){
      const rates=regions.map(region=>{
        const rate=catalog.extras?.[region+'/'+key]
        return {region,amount:rate?.usd,unit,until:rate?.until,reference:rate?.reference}
      })
      groups.set(label,rates.sort((a,b)=>(a.amount??Infinity)-(b.amount??Infinity)))
    }
  }
  return groups
}
function rateWarnings(rows,at){
  const missing=rows.filter(r=>r.amount==null).length
  const expired=rows.filter(r=>r.until && Date.parse(r.until)<=at).length
  return [missing?dgText('欠測 {count} 件').replace('{count}',missing):'',
    expired?dgText('期限切れ {count} 件').replace('{count}',expired):''].filter(Boolean).join(' ・ ')
}
el('readRates').onclick=()=>run(async()=>{
  const box=el('rateCatalogs')
  box.replaceChildren()
  const data=await api('/'+selected+'/cloud/rates')
  const states={available:dgText('取得済み'),partial:dgText('一部欠測・期限切れ'),expired:dgText('期限切れ・過去の単価'),
    unconfigured:dgText('未取得'),invalid:dgText('料金表の形式・日時を確認してください')}
  const title=node('h3',dgText('公開単価の照合　')+quoteDate(data.at)+dgText('（日本時間）'))
  title.tabIndex=-1
  box.append(title,node('p',dgText('各社のサイズ別に単価が安い地域から表示します。利用可能な地域・空き状況は未確認です。')))
  const grid=node('div','','quoteGrid')
  for(const c of data.catalogs){
    const card=node('article','')
    const groups=publicRateGroups(c)
    const at=Date.parse(data.at)
    const detail=rateWarnings([...groups.values()].flat().filter(r=>!r.combined),at)
    card.append(node('h4',quoteProviders[c.provider]),node('strong',detail||states[c.state]))
    if(c.retrieved)card.append(node('p',dgText('取得 ')+quoteDate(c.retrieved)),node('p',dgText('参照期限 ')+quoteDate(c.expires)))
    if(c.provider==='gcp' && c.rows.length)
      card.append(node('p',dgText('VM 単価は 2 vCPU・メモリ 8 GiB・Windows 2 vCPU 分の合計です。ディスクと外部 IPv4 は別途加算します。')))
    for(const [label,rows] of groups){
      const group=node('details','')
      const warning=c.state==='partial'?(rows[0]?.combined?dgText('一部試算不可'):rateWarnings(rows,at)):''
      const summary=node('summary',warning?label+'　'+warning:label)
      // Native focus scrolling can leave just the edge of a summary in view.
      summary.onfocus=()=>requestAnimationFrame(()=>{
        if(document.activeElement===summary && summary.matches(':focus-visible'))
          summary.scrollIntoView({block:'nearest',behavior:'instant'})
      })
      group.append(summary)
      for(const r of rows){
        const amount=r.amount==null?(r.combined?dgText('試算不可'):dgText('欠測')):r.amount+r.unit
        const line=node('div','','rateLine')
        line.append(node('span',r.region),node('b',amount))
        if(!r.combined && r.until && Date.parse(r.until)<=at)line.append(node('small',dgText('期限切れ')))
        if(r.reference)line.append(node('small',dgText('料金 ID　')+r.reference))
        group.append(line)
      }
      card.append(group)
    }
    grid.append(card)
  }
  box.append(grid)
  nextFocus=title
})
el('referenceForm').oninput=()=>{referenceDraft=true;el('quoteOutput').hidden=true;validateTiming()}
el('referenceForm').addEventListener('invalid',e=>{
  if(el('referenceTiming').contains(e.target))el('referenceTiming').open=true
},true)
function syncAiFees(){
  const split=el('splitAi').checked
  el('aiFees').hidden=el('aiFees').disabled=!split
  el('commonCostLabel').textContent=split?dgText('共通のその他費用（AI を除く）'):dgText('共通のその他費用（AI 等）')
}
el('splitAi').onchange=syncAiFees
el('referenceForm').addEventListener('reset',()=>queueMicrotask(syncAiFees))
syncAiFees()
el('referenceForm').onsubmit=e=>{
  e.preventDefault()
  const input=Object.fromEntries(Array.from(new FormData(e.target),([k,v])=>[k,v===''?null:k==='selection'?v:Number(v)]))
  const timing={}
  for(const {id,minutes,upper} of timingInputs){
    if(minutes.value||upper.value)timing[id]={minutes:minutes.valueAsNumber||null,upperMinutes:upper.valueAsNumber||null}
  }
  if(Object.keys(timing).length)input.timing=timing
  if(el('splitAi').checked)input.aiPerTrial=Object.fromEntries(Object.keys(quoteProviders).map(key=>{
    const field=el(key+'Ai')
    return [key,field.value===''?null:field.valueAsNumber]
  }))
  const priority=quotePriorities.map(field=>field.value).filter(Boolean)
  if(priority.length)input.priority=priority
  run(async()=>{
    const result=await api('/'+selected+'/cloud/reference-quotes','POST',input)
    el('quoteArchive').hidden=true
    referenceDraft=false
    el('referenceCopy').hidden=true
    renderQuote(result)
    return dgText('公開単価と入力した仮定を保存しました。')
  })
}
