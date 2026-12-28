'use strict'
const quoteProviders={aws:'AWS',azure:'Azure',gcp:'Google Cloud'}
const quoteSamples=[['X','aws',2,10],['Y','azure',3,5],['Z','gcp',1,1]]
const quoteReasons={local:'手元での実行が必要',manual:'他社に固定しています',scope:'利用・転送条件に不一致',
  unverified:'実証未完了',policy:'購入・再試行条件に不一致',capability:'必要な機能が不足',gpu:'GPU 不足',
  capacity:'空き・割当枠なし',timing:'所要時間が不明',deadline:'期限超過',expired:'価格の有効期限外',
  basis:'為替・税区分が不一致',price:'料金情報が不足',ledger:'当月予算が不明',busy:'使用中または回収未確認',
  monthBoundary:'上限時間で翌月に入るため保留（日本時間）',trialCap:'1試行の予算超過',monthlyCap:'月予算超過'}
const quoteMoney=value=>value==null?'算出不可':value.toLocaleString('ja-JP',{maximumFractionDigits:8})+' 円'
const quoteDate=value=>new Date(value).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo'})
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
    const label=group.label+' ／ '+(region||'4地域から最安')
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
  const minutes=duration('Minutes','想定（分 / 回）','共通時間')
  const upper=duration('Upper','上限（分 / 回）','想定と同じ')
  el('timingFields').append(field)
  return {id,minutes,upper}
})
const quotePriorities=[1,2,3].map(n=>{
  const label=node('label','第'+n+'優先')
  const select=document.createElement('select')
  select.id='priority'+n
  select.append(new Option('指定なし',''))
  for(const id of referenceLabels.keys())select.append(new Option(priorityLabel(id),id))
  label.append(select)
  el('priorityFields').append(label)
  return select
})
function validateTiming(){
  for(const {minutes,upper} of timingInputs){
    const expected=minutes.valueAsNumber||el('referenceForm').elements.minutes.valueAsNumber
    upper.setCustomValidity(upper.valueAsNumber<expected?'上限は想定時間以上にしてください。':'')
  }
  const seen=new Set()
  for(const select of quotePriorities){
    select.setCustomValidity(select.value && seen.has(select.value)?'同じ会社・地域は一度だけ指定できます。':'')
    seen.add(select.value)
  }
}
function showSelectionHint(){
  const provider=referenceSelection.value.split('-')[0]
  for(const name of ['awsIp','awsTransfer','azureTransfer']){
    const field=el('referenceForm').elements.namedItem(name)
    field.required=!provider || name.startsWith(provider)
    field.placeholder=field.required?'':'空欄なら参考額を省略'
  }
  el('referenceHint').textContent=referenceSelection.value?
    '指定範囲で選べない場合は選定を停止します。他社の費用は価格差を見たい場合に入力してください。':
    '各社の転送費を含む総額で比較します。'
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
    for(const [field,title,value,max] of [['Rate','分単価（円）',rate,10000],['Time','所要時間（分）',minutes,30],
      ['Extra','追加費用（円 / 回）',0,10000],['Video','動画転送・保管（円 / 回）',0,10000],['Free','空きあり',true]]){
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
  if(availableVms===0)reasons.push('空き不足')
  if(quotaVms===0)reasons.push('割当枠不足')
  const count=n=>n==null?'未確認':n+' 台'
  const box=node('div','','capacityNotice')
  const region=scope.region==='test'?'仮想地域':scope.region
  box.append(node('strong',quoteProviders[scope.provider]+' ／ '+region+' の'+reasons.join('・')+'で再見積'),
    node('p',scope.sku+'　空き '+count(availableVms)+' ／ 割当枠の残り '+count(quotaVms)),
    node('p','独立監視の観測時点 '+quoteDate(observed)+'（日本時間）'),
    node('p','この試算だけでは予約先は変わりません。'),
    button('観測対象の見積を開く',()=>openQuote(refresh)))
  return box
}
function trialConfirmation(saved,offer){
  const {confirmation:c,deadline,heldYen,issueNumber}=saved
  const approved=c.action==='withdraw'
  const title=approved?'模擬送信を確認済み':'模擬送信の確認待ち'
  const box=node('div','','capacityNotice')
  const s=offer.scope
  box.append(node('strong',title+'　課題 #'+issueNumber+' ・ 第'+c.issueRevision+'版'),
    node('p',[quoteProviders[s.provider],s.account,s.region,s.sku,s.image].join(' ／ ')),
    node('p','確保額 '+quoteMoney(heldYen)+' ・ 送信期限 '+quoteDate(deadline)+'（日本時間）'),
    node('p','試行 '+c.attempt+' ・ 再見積 '+c.refresh),
    node('p','この試行と再見積だけが対象です。実際のVM起動や課金は許可されません。'))
  if(trialOperator){
    const act=button(approved?'確認を撤回する':'この条件で模擬送信を認める',()=>run(async()=>{
      const next=await api(trialPath()+'/confirmation','POST',c)
      renderQuote(next.quote,next)
      return approved?'確認を撤回しました。':'確認を記録しました。送信には独立監視の再照会が必要です。'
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
    const label=action?'操作期限':'単価・為替の期限'
    status.textContent=(expired?'期限切れ　':label+'　')+quoteDate(limit)+'（日本時間）'+
      (expired?(action?'　新しい見積を作成してください。':'　金額は保存時点の単価・為替に基づきます。'):'')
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
    showError('保存時の選定範囲や優先順を再現できないため、入力内容を変更しませんでした。',document.activeElement)
    return
  }
  if(referenceDraft&&!confirm('入力中の試算条件を破棄して、保存時の条件に置き換えますか？'))return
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
  notice.textContent=quoteDate(q.at)+'（日本時間）の条件をコピーしました。為替と当月の使用・予約額を入力してください。制限時間は新しい試算時点から数えます。'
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
  const money=value=>basis && value!=null?(value>0&&value<0.01?'0.01 円未満':value.toLocaleString('ja-JP',{maximumFractionDigits:2})+' 円'):quoteMoney(value)
  const selection=basis?.assumptions.selection
  const inScope=r=>!selection||selection===r.scope.provider||selection===r.scope.provider+"-"+r.scope.region
  const heading=node('h3',best?(selection?'指定範囲で選定':demand.manual?'指定した候補':q.incomplete?'取得できた範囲で最安':'最安候補')+
    '　'+quoteProviders[best.scope.provider]+(basis?' ／ '+best.scope.region+' ／ '+best.scope.sku:'')+'　'+money(best.totalYen):selection?'指定範囲で選べる候補がありません':'選定できる候補がありません')
  heading.tabIndex=-1
  const grid=node('div','','quoteGrid')
  out.replaceChildren(node('p','保存済みの試算　・　外部送信なし'),heading,node('p',quoteDate(q.at)+' 保存時点（日本時間） ・ '+demand.count+' 回 ・ '+
    (demand.gpu?'GPU 必須':'GPU 任意')+' ・ 完了期限 '+quoteDate(demand.deadline)),grid)
  const remaining=Math.max(0,Math.floor((Date.parse(demand.deadline)-Date.parse(q.at))/1000))
  const timeLeft=Math.floor(remaining/60)+'分'+remaining%60+'秒'
  if(basis && previous)grid.before(node('p','再比較時の残り時間 '+timeLeft+' ／ 為替・予算・完了期限は元の試算のままです。','quoteNotice'))
  if(basis && !el('referenceForm').hidden){
    const refresh=button('同じ期限で単価を再比較',()=>run(async()=>{
      const updated=await api('/'+selected+'/cloud/reference-quotes/'+q.id+'/refresh','POST',{})
      renderQuote(updated)
      return '配置済みの料金表で再比較し、別の見積として保存しました。'
    }))
    refresh.type='button'
    const copy=button('条件をコピーして新規試算',()=>copyReference(q))
    copy.type='button'
    grid.before(node('p','再比較は元の為替・予算・完了期限を維持します。新規試算では為替と当月の使用額を入力し直します。'),refresh,copy)
  }
  if(basis && best)grid.before(billingPanel(q,best,saved.billing))
  if(q.capacityBasis)grid.before(capacityNotice(q.capacityBasis))
  else if(saved.confirmation && best)grid.before(trialConfirmation(saved,best))
  else if(saved.monitoredRefresh)grid.before(node('p','監視付き予約の再見積です。この見積では新規予約や送信の確認はできません。','quoteNotice'))
  else if(best && !basis && !trialState)offerTrial(q,grid)
  if(trialState)grid.before(node('p','試験予算　'+(trialLabels[trialState]||'使用済み')+' ・ この見積は再予約できません。','quoteNotice'))
  if(best)showPriceDeadline(out,heading,q,best,saved)
  rows.sort((a,b)=>Number(inScope(b))-Number(inScope(a)) || Number(b===best)-Number(a===best) ||
    Number(!!a.excluded)-Number(!!b.excluded) || (a.totalYen??Infinity)-(b.totalYen??Infinity))
  if(basis){
    const a=basis.assumptions
    if(a.deadlineMinutes!=null){
      const duration=best? ' ／ 選定候補の上限 '+best.upperSeconds/60+'分 × '+demand.count+'回 ＝ '+best.upperSeconds*demand.count/60+'分':''
      grid.before(node('p','全試行の制限時間 '+a.deadlineMinutes+'分'+duration,'quoteNotice'))
    }
    if(selection){
      grid.before(node('p','選定範囲　'+referenceLabels.get(selection)))
      const outside=rows.find(r=>r.excluded==='manual')
      if(best && outside && outside.totalYen<best.totalYen)
        grid.before(node('p','指定範囲外の '+quoteProviders[outside.scope.provider]+' ／ '+outside.scope.region+' ／ '+outside.scope.sku+
          ' より総額で '+money(best.totalYen-outside.totalYen)+' 高くなります。','scopeDifference'))
      if(!best)grid.before(node('p','指定範囲外への切り替えは行いません。','scopeDifference'))
    }
    const used=rows.filter(r=>r.totalYen!=null).length
    const ties=best?rows.filter(r=>!r.excluded && r.totalYen===best.totalYen):[]
    if(a.priority?.length)grid.before(node('p','同額・同時間の優先順　'+a.priority.map(priorityLabel).join(' → ')))
    if(ties.length>1){
      const fastest=ties.filter(r=>r.seconds===best.seconds)
      const ranked=fastest.filter(r=>r.priority===best.priority)
      const reason=fastest.length===1?'最短の想定時間':ranked.length===1?'設定した優先順':'同時間・同順位の識別子順'
      grid.before(node('p','最安は同額で '+ties.length+' 件。'+reason+'で選定しました。'))
    }
    if(best && best.seconds!==best.upperSeconds)
      grid.before(node('p','想定 '+best.seconds/60+' 分 → 上限 '+best.upperSeconds/60+' 分 / 回　上限総額 '+money(best.upperYen),'quoteNotice'))
    grid.before(node('p','公開単価による参考試算 ・ '+used+' 候補で算出。実機の利用可否は未確認です。','quoteNotice'),
      node('p','入力した仮定　1 USD = '+a.yenPerUsd+' 円 ・ 税率 '+a.taxPercent+'% 込み ・ ディスクと IP は各回 '+basis.resourceHours+' 時間分'))
    if(a.aiPerTrial){
      const charges=Object.entries(quoteProviders).map(([key,label])=>
        label+' '+(a.aiPerTrial[key]==null?'未入力（対象外）':a.aiPerTrial[key]+' USD'))
      grid.before(node('p','AI 利用料 / 回　'+charges.join(' ・ '),'quoteNotice'))
    }
    const missing=Object.entries(basis.catalogStates).filter(([key,state])=>['invalid','unconfigured'].includes(state))
    if(a.gcpTransfer==null && ['available','partial'].includes(basis.catalogStates.gcp))
      grid.before(node('p','Google Cloud は転送費未入力のため比較対象外です。'))
    if(missing.length)grid.before(node('p',missing.map(([key])=>quoteProviders[key]).join('、')+' の料金表を確認できません。'))
  }
  for(const r of rows){
    const chosen=r===best
    const card=node('article','',chosen?'quoteBest':'')
    card.append(node('h4',(quoteProviders[r.scope.provider]||r.scope.provider)+' ／ '+(r.scope.region==='test'?'仮想地域':r.scope.region)+(basis?' ／ '+r.scope.sku:'')),
      node('strong',r.excluded==='manual'&&!basis?'比較対象外':money(r.totalYen)),node('p',chosen?(selection?'指定範囲で選定':basis?'比較上の最安':'選定'):basis && r.excluded==='manual'?'指定範囲外（参考）':r.excluded?quoteReasons[r.excluded]||r.excluded:basis && best && r.totalYen===best.totalYen?'同額で最安':'比較対象'))
    if(r.excluded==='monthBoundary')
      card.append(node('p','上限 '+r.upperSeconds+'秒 × '+demand.count+'回。試行回数を減らすか、翌月の予算で再見積してください。'))
    if(basis && (previous||basis.assumptions.deadlineMinutes!=null) && r.excluded==='deadline')
      card.append(node('p','上限 '+r.upperSeconds/60+'分 × '+demand.count+'回 ＝ '+r.upperSeconds*demand.count/60+'分（'+(previous?'残り '+timeLeft:'制限 '+basis.assumptions.deadlineMinutes+'分')+'）'))
    if(basis && r.upperYen!=null && r.seconds!==r.upperSeconds)
      card.append(node('p','上限 '+r.upperSeconds/60+' 分 / 回　総額 '+money(r.upperYen)))
    if(r.requiredYen!=null && (chosen || r.excluded==='monthlyCap' || r.excluded==='trialCap'))
      card.append(node('p','必要な予算 '+money(r.requiredYen)+'（1回ごとに円単位で切り上げ）'))
    const detail=node('details','')
    const rate=r.rate, meter=basis?.meters[r.id]
    detail.append(node('summary','算定根拠'),node('p',r.scope.sku+' ・ '+r.scope.image+' ・ '+(r.scope.purchase==='onDemand'?'通常料金':r.scope.purchase)),
      node('p',(r.timingSource==='measured'?(r.timingAttempt?'模擬試行の送信から回収確認まで':'旧見積の申告値（根拠未確認）'):'仮定')+' '+r.seconds+' 秒 / 回、上限 '+r.upperSeconds+' 秒 / 回'),
      node('p','課金 '+(r.billedSeconds??'未算出')+' 秒 / 回 ・ '+rate.currency+' '+(meter?meter.hourly+' / 時間':(rate.computePerMinute??'不明')+' / 分')+
        ' ・ Windows '+(rate.windowsIncluded?'込み':'別料金 '+(rate.windowsPerMinute??'不明')+' / 分')),
      node('p',(basis?'動画・通信転送 ':'動画転送 ')+(rate.videoTransfer??'不明')+' ・ 保管 '+(rate.videoStorage??'不明')+
        (basis?(basis.assumptions.aiPerTrial?' ・ その他 ':' ・ その他（AI 等） '):' ・ ソフトウェア ')+(rate.software??'不明')+' ・ ディスク '+(rate.diskImage??'不明')+
        ' ・ IP '+(rate.ipTransfer??'不明')+(basis&&!basis.assumptions.aiPerTrial?'':' ・ AI '+(rate.ai??'不明'))+'（'+rate.currency+' / 回）'),
      node('p','上限時間での総額 '+quoteMoney(r.upperYen)),
      node('p',(rate.source==='synthetic'?'模擬単価':rate.source)+' ・ '+(rate.tax==='included'?'税込':'税別')+' ・ 換算 '+(q.input.yenPerUnit?.[rate.currency]??'不明')+
        ' 円 / '+rate.currency+' ・ 単価期限 '+quoteDate(rate.expires)))
    if(r.timingAttempt)detail.append(node('p','参照した模擬試行 '+r.timingAttempt))
    if(meter)detail.append(node('p','公開単価の取得 '+quoteDate(rate.asOf)),
      node('p','ディスク '+meter.disk.usd+(r.scope.provider==='aws'?' USD / GB 月':r.scope.provider==='gcp'?' USD / GiB 月':' USD / 月')+' ・ '+basis.monthHours+' 時間換算 ・ '+meter.disk.reference),
      node('p',meter.ip?'IP 公開単価 '+meter.ip.usd+' USD / 時間 ・ '+meter.ip.reference:'IP は入力した仮定'))
    if(meter?.components){
      for(const [key,label] of [['cpu','CPU × 2'],['ram','メモリ × 8 GiB'],['windows','Windows × 2 vCPU']]){
        const part=meter.components[key]
        detail.append(node('p',label+'　単価 '+part.usd+' USD / 時間 ・ '+part.reference))
      }
    }
    card.append(detail)
    grid.append(card)
  }
  const known=ledger&&[ledger.settled,ledger.pending,ledger.reserved].every(v=>v!=null)
  out.append(node('p','月予算の残り（今回分を引く前） '+(known?quoteMoney(3000-ledger.settled-ledger.pending-ledger.reserved):'不明')+
    (basis?' ・ 回収状態は未照合':' ・ 前回の回収 '+(ledger?.cleanupConfirmed?'確認済み':'未確認'))+
    (saved.billing?' ・ 明細照合は予算に未算入':' ・ 実請求との差は未測定')))
  if(lastQuote && lastQuote.id!==q.id)
    out.append(button('直近の試算に戻る',()=>openQuote(lastQuote.id)))
  if(previous)out.append(button('再見積の元を開く',()=>openQuote(previous)))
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
    if(!before)box.replaceChildren(node('h3','保存履歴　'+history.total+' 件（新しい順）'))
    else box.lastElementChild.remove()
    let first
    for(const item of history.items){
      const label=(item.selection?referenceLabels.get(item.selection)+' に限定　':'')+quoteDate(item.at)+'　'+item.count+' 回　'+(item.selected?
        (quoteProviders[item.provider]||item.selected)+' ／ '+quoteMoney(item.totalYen):'候補なし')
      const link=button((item.monitorRequote?'監視による再見積　':'')+label,()=>openQuote(item.id))
      first??=link
      box.append(link)
    }
    if(history.next)box.append(button('さらに前の見積',()=>quoteHistory(history.next)))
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
    return '模擬見積を保存しました。'
  })
}
function publicRateGroups(catalog){
  const groups=new Map()
  for(const {sku,region,usdPerHour,until,reference} of catalog.rows){
    if(!groups.has(sku))groups.set(sku,[])
    const combined=catalog.provider==='gcp'
    groups.get(sku).push({region,amount:usdPerHour,unit:'時間',until,combined,reference:combined?null:reference})
  }
  const components={
    azure:[['E10','E10 LRS ディスク','月'],['IPv4','標準固定 IPv4','時間']],
    gcp:[['cpu','CPU','vCPU 時間'],['ram','メモリ','GiB 時間'],['windows','Windows ライセンス','vCPU 時間'],
         ['disk','標準永続ディスク','GiB 月'],['ip','外部 IPv4','時間']]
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
  return [missing?'欠測 '+missing+' 件':'',expired?'期限切れ '+expired+' 件':''].filter(Boolean).join(' ・ ')
}
el('readRates').onclick=()=>run(async()=>{
  const box=el('rateCatalogs')
  box.replaceChildren()
  const data=await api('/'+selected+'/cloud/rates')
  const states={available:'取得済み',partial:'一部欠測・期限切れ',expired:'期限切れ・過去の単価',
    unconfigured:'未取得',invalid:'料金表の形式・日時を確認してください'}
  const title=node('h3','公開単価の照合　'+quoteDate(data.at)+'（日本時間）')
  title.tabIndex=-1
  box.append(title,node('p','各社のサイズ別に単価が安い地域から表示します。利用可能な地域・空き状況は未確認です。'))
  const grid=node('div','','quoteGrid')
  for(const c of data.catalogs){
    const card=node('article','')
    const groups=publicRateGroups(c)
    const at=Date.parse(data.at)
    const detail=rateWarnings([...groups.values()].flat().filter(r=>!r.combined),at)
    card.append(node('h4',quoteProviders[c.provider]),node('strong',detail||states[c.state]))
    if(c.retrieved)card.append(node('p','取得 '+quoteDate(c.retrieved)),node('p','参照期限 '+quoteDate(c.expires)))
    if(c.provider==='gcp' && c.rows.length)
      card.append(node('p','VM 単価は 2 vCPU・メモリ 8 GiB・Windows 2 vCPU 分の合計です。ディスクと外部 IPv4 は別途加算します。'))
    for(const [label,rows] of groups){
      const group=node('details','')
      const warning=c.state==='partial'?(rows[0]?.combined?'一部試算不可':rateWarnings(rows,at)):''
      const summary=node('summary',warning?label+'　'+warning:label)
      // Native focus scrolling can leave just the edge of a summary in view.
      summary.onfocus=()=>requestAnimationFrame(()=>{
        if(document.activeElement===summary && summary.matches(':focus-visible'))
          summary.scrollIntoView({block:'nearest',behavior:'instant'})
      })
      group.append(summary)
      for(const r of rows){
        const amount=r.amount==null?(r.combined?'試算不可':'欠測'):r.amount+' USD / '+r.unit
        const line=node('div','','rateLine')
        line.append(node('span',r.region),node('b',amount))
        if(!r.combined && r.until && Date.parse(r.until)<=at)line.append(node('small','期限切れ'))
        if(r.reference)line.append(node('small','料金 ID　'+r.reference))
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
  el('commonCostLabel').textContent=split?'共通のその他費用（AI を除く）':'共通のその他費用（AI 等）'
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
    return '公開単価と入力した仮定を保存しました。'
  })
}
