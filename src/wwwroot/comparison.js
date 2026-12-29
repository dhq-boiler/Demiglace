'use strict'
const comparisonPath=()=>recipePath()+'/comparisons'
const sides=['before','after']
const sideTitle={before:dgText('修正前'),after:dgText('修正後')}
const evidenceUrls=new Set()
let previewPair,reviewNumber
function clearPreview(){
  previewPair=null
  el('compareResult').hidden=true
  for(const url of evidenceUrls)URL.revokeObjectURL(url)
  evidenceUrls.clear()
  for(const id of ['candidate','changes','stepPairs'])el(id).replaceChildren()
  el('reviewReason').value=''
  el('reviewReason').setCustomValidity('')
}
function resetComparison(){
  clearPreview()
  el('comparison').open=false
  el('comparison').hidden=true
  el('picks').replaceChildren()
  el('reviewLog').replaceChildren()
}
function pickLabel(row){
  const p=row.pick
  return (p.automated?dgText('自動・群 '):dgText('手動 '))+p.number+' ／ '+verdictNames[row.verdict]+' ／ '+localDate(row.at)+' · '+p.id.slice(0,8)
}
async function choices(side,page=0){
  clearPreview()
  const box=el(side+'Trial'),version=el(side+'Version').value
  box.replaceChildren()
  el('previewPair').disabled=true
  const data=await api(comparisonPath()+'/choices?version='+version+'&page='+page)
  for(const row of data.items)box.add(new Option(pickLabel(row),JSON.stringify(row.pick)))
  if(!box.length)box.add(new Option(dgText('完了した試行なし'),''))
  el(side+'Older').disabled=!data.more
  el(side+'Newer').disabled=!page
  el(side+'Older').onclick=()=>run(()=>choices(side,page+1))
  el(side+'Newer').onclick=()=>run(()=>choices(side,page-1))
  el('previewPair').disabled=sides.some(s=>!el(s+'Trial')?.value)
}
async function openCompare(){
  const box=el('picks')
  box.replaceChildren()
  const after=Math.max(2,playConfig.target.version)
  for(const side of sides){
    const group=node('div','')
    const version=node('select',''),trial=node('select','')
    version.id=side+'Version'
    trial.id=side+'Trial'
    for(let n=playConfig.latest;n>0;n--)version.add(new Option(dgText('確定版 ')+n,n))
    version.value=side==='after'?after:shownBatch?.request.baseline||after-1
    version.onchange=()=>run(()=>choices(side))
    trial.onchange=clearPreview
    const label=node('label',sideTitle[side]+dgText('の手順版')),pick=node('label',sideTitle[side]+dgText('の試行'))
    label.append(version)
    pick.append(trial)
    const nav=node('div','','line')
    for(const [key,title] of [['Older',dgText('過去の試行')],['Newer',dgText('新しい試行')]]){
      const btn=node('button',title)
      btn.id=side+key
      btn.setAttribute('aria-label',sideTitle[side]+dgText('の')+title)
      nav.append(btn)
    }
    group.append(label,pick,nav)
    box.append(group)
  }
  for(const side of sides)await choices(side)
  await loadReviews()
}
el('comparison').ontoggle=()=>{
  if(el('comparison').open && !el('picks').children.length)run(openCompare)
}
el('refreshPicks').onclick=()=>run(openCompare)

function evidencePanel(file,urls=evidenceUrls){
  const box=node('div','')
  const show=button(dgText('証跡を表示　')+file.text,()=>run(async()=>{
    const blob=await api('/'+selected+'/attachments/'+file.id,'GET',undefined,true)
    const bytes=new Uint8Array(await blob.arrayBuffer())
    const header=Array.from(bytes.slice(0,4)).join(',')
    const type=header==='137,80,78,71'?'image/png':bytes[0]===255&&bytes[1]===216?'image/jpeg':
      header==='82,73,70,70' && new TextDecoder().decode(bytes.slice(8,12))==='WEBP'?'image/webp':null
    if(type){
      const img=node('img','')
      img.alt=file.text
      img.src=URL.createObjectURL(new Blob([bytes],{type}))
      urls.add(img.src)
      img.onerror=()=>box.replaceChildren(node('p',dgText('画像を表示できません。')))
      box.replaceChildren(img)
    }else if(file.kind==='video')box.replaceChildren(node('p',dgText('動画は実行履歴または添付から確認してください。')))
    else{
      try{
        const text=new TextDecoder('utf-8',{fatal:true}).decode(bytes)
        const log=node('pre',text)
        log.tabIndex=0
        box.replaceChildren(log)
      }catch{box.replaceChildren(node('p',dgText('UTF-8 テキスト以外のファイルは添付から確認してください。')))}
    }
    moveFocus(box.firstElementChild)
  }))
  box.append(show)
  return box
}
function duration(o){
  if(!o)return dgText('未取得')
  const ms=Date.parse(o.end)-Date.parse(o.start)
  return ms>=0 && !o.start.startsWith('0001')?ms+' ms':dgText('未取得')
}
function sidePanel(side,s,i){
  const panel=node('div','')
  panel.setAttribute('role','group')
  panel.setAttribute('aria-label',dgText('手順 ')+(i+1)+' '+sideTitle[side])
  const step=s.recipe.steps[i],o=s.observations?.[i]
  panel.append(node('strong',sideTitle[side]),node('p',step?actionNames[step.action]+' ／ '+step.target:dgText('手順なし')),
    node('p',dgText('期待値　')+(step?.expected??dgText('なし'))),node('p',dgText('実測　')+(o?.actual||dgText('未取得'))),
    node('small',dgText('所要時間 ')+duration(o)+(o?dgText(' ／ 一致 ')+o.matches+dgText(' 件 ／ ')+(o.ready?dgText('準備完了'):dgText('待機未成立')):'')))
  if(step)panel.append(node('small',dgText('待機条件 ')+step.ready+dgText(' ／ 制限 ')+step.timeoutSeconds+dgText('秒 ／ 不具合の特徴 ')+(step.symptom||dgText('なし'))))
  if(o?.missing)panel.append(node('p',dgText('証跡を参照できません。')))
  else if(o?.evidence){
    const evidence=evidencePanel(o.evidence)
    const show=evidence.querySelector('button')
    show.setAttribute('aria-label',show.textContent+dgText(' ／ 手順 ')+(i+1)+' '+sideTitle[side])
    panel.append(evidence)
  }
  else if(step?.evidenceRequired)panel.append(node('p',dgText('必須証跡なし')))
  if(!i && s.trace)panel.append(node('pre','Program.cs '+s.trace.line+dgText(' 行\n')+s.trace.frames.join('\n')))
  return panel
}
function renderComparison(data){
  const {before:a,after:b,blocks,passed,reproduced,excluded}=data
  const status=el('candidate'),list=el('stepPairs'),nav=el('changes')
  status.append(node('strong',blocks.length?dgText('承認できません'):dgText('修正確認候補')),
    node('p',dgText('修正後の期待値一致 ')+passed+' / '+(passed+reproduced)+dgText(' 有効試行 ／ 再現 ')+reproduced+dgText(' ／ 除外 ')+excluded),
    node('small',(b.pick.automated?dgText('選択群から過去に遡った連続完了群'):dgText('選択回を含む直近 ')+b.recipe.minTrials+dgText(' 回'))+
      dgText(' ／ 必要 ')+b.recipe.minTrials+dgText(' 回 ／ 再現許容 ')+b.recipe.maxReproductions+dgText(' 回')))
  status.firstElementChild.id='candidateTitle'
  for(const reason of blocks)status.append(node('p',reason))
  const settings=node('div','','compareGrid')
  const labels={...envLabels,recording:dgText('録画')}
  for(const side of sides){
    const s=data[side],other=side==='before'?b:a
    const panel=node('div','')
    panel.append(node('strong',sideTitle[side]+' v'+s.pick.version+' ／ '+verdictNames[s.verdict]),
      node('p',dgText('実行 ')+s.pick.id),node('p',dgText('初期状態 ')+(s.restored?dgText('復元済み'):dgText('未確認'))+' ／ '+(s.complete?dgText('完了'):dgText('未完了'))),
      node('p',dgText('端末 ')+(s.device||s.environment?.machine||dgText('未確認'))+' ／ AI '+(s.agent||s.environment?.ai||dgText('未確認'))))
    for(const [key,label] of Object.entries(labels)){
      const expected=s.recipe.environment[key],actual=s.environment?.[key]
      if(key==='buildHash'||expected!==other.recipe.environment[key]||actual!==other.environment?.[key]||actual!==expected)
        panel.append(node('p',label+'　'+expected+(expected!==actual?dgText(' → 実測 ')+(actual??dgText('未取得')):'')))
    }
    const fields={restore:dgText('復元条件'),capabilities:dgText('必要な能力'),timeoutSeconds:dgText('制限秒数'),minTrials:dgText('必要な有効試行数'),
      maxReproductions:dgText('再現許容数'),safeRepeat:dgText('連続実行')}
    for(const [key,label] of Object.entries(fields))
      if(s.recipe[key]!==other.recipe[key])panel.append(node('p',label+'　'+s.recipe[key]))
    for(const reason of s.reasons)panel.append(node('p',reason))
    settings.append(panel)
  }
  list.append(settings)
  const count=Math.max(a.recipe.steps.length,b.recipe.steps.length)
  for(let i=0;i<count;i++){
    const item=node('section',''),heading=node('h4',dgText('手順 ')+(i+1))
    heading.id='compare-step-'+i
    heading.tabIndex=-1
    const grid=node('div','','compareGrid')
    grid.append(sidePanel('before',a,i),sidePanel('after',b,i))
    item.append(heading,grid)
    list.append(item)
    const x=a.observations?.[i],y=b.observations?.[i]
    const changed=[]
    if(JSON.stringify(a.recipe.steps[i])!==JSON.stringify(b.recipe.steps[i]))changed.push(dgText('手順'))
    if(!x||!y||x.actual!==y.actual||x.ready!==y.ready||x.matches!==y.matches)changed.push(dgText('実測'))
    if(duration(x)!==duration(y))changed.push(dgText('時間'))
    if(x?.evidence?.id!==y?.evidence?.id||x?.missing||y?.missing)changed.push(dgText('証跡'))
    if(changed.length){
      const link=node('a',dgText('手順 ')+(i+1)+' ・ '+changed.join('、'))
      link.href='#'+heading.id
      nav.append(link)
    }
  }
  if(!nav.children.length)nav.textContent=dgText('手順ごとの差異なし')
  el('acceptFix').disabled=blocks.length>0
  el('reviewEntry').hidden=current.state!=='review'||!boardRoles.includes('approve')
  el('reviewHint').textContent=current.state!=='review'?dgText('判定できるのは確認待ちの課題です。'):
    !boardRoles.includes('approve')?dgText('判定には検証権限が必要です。'):dgText('判定すると実行ID・判定者・日時・理由を保存します。')
  el('compareResult').hidden=false
}
el('previewPair').onclick=()=>run(async()=>{
  clearPreview()
  const pair=Object.fromEntries(sides.map(s=>[s,JSON.parse(el(s+'Trial').value)]))
  const data=await api(comparisonPath()+'/preview','POST',pair)
  previewPair={pair,revision:current.revision}
  renderComparison(data)
  moveFocus(el('candidate'))
})
async function loadReviews(n){
  const data=await api(comparisonPath()+(n?'?number='+n:''))
  reviewNumber=data.number
  el('olderReview').disabled=!(reviewNumber>1)
  el('newerReview').disabled=!(reviewNumber<data.total)
  const box=el('reviewLog')
  box.textContent=dgText('判定はまだありません。')
  const rec=data.record
  if(!rec)return
  const {before,after}=rec.pair
  box.replaceChildren(node('strong',reviewNumber+' / '+data.total+'　'+(rec.action==='approve'?dgText('承認'):dgText('差し戻し'))),
    node('p',rec.name+' ／ '+localDate(rec.at)+dgText(' ／ 課題の更新版 ')+rec.revision),
    node('p',rec.reason),node('p',dgText('期待値一致 ')+rec.passed+dgText(' ／ 再現 ')+rec.reproduced+dgText(' ／ 除外 ')+rec.excluded),node('small','v'+before.version+'　'+before.id+' → v'+after.version+'　'+after.id))
  if(rec.action==='approve'&&boardRoles.includes('approve'))
    box.append(button(dgText('回帰テスト用に固定'),()=>run(()=>pinRegression(reviewNumber))))
}
el('olderReview').onclick=()=>run(()=>loadReviews(reviewNumber-1))
el('newerReview').onclick=()=>run(()=>loadReviews(reviewNumber+1))
function decide(action){
  const reason=el('reviewReason').value.trim()
  if(!reason){el('reviewReason').setCustomValidity(dgText('判定理由を入力してください。'));el('reviewReason').reportValidity();return}
  run(async()=>{
    if(dirty)throw Error(dgText('編集中の課題を先に保存してください。'))
    await api(comparisonPath(),'POST',{...previewPair,action,reason})
    clearPreview()
    await loadRefs()
    await openReport(current.id,true,false)
    await loadInbox()
    await loadReviews()
    moveFocus(el('reviewLog'))
    return action==='approve'?dgText('比較を承認し、課題を完了にしました。'):dgText('理由を記録し、対応中に戻しました。')
  })
}
el('reviewReason').oninput=()=>el('reviewReason').setCustomValidity('')
el('acceptFix').onclick=()=>decide('approve')
el('sendBack').onclick=()=>decide('return')
