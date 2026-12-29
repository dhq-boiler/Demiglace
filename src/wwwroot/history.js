'use strict'
const resultNames={...verdictNames,cancelled:dgText('中止'),environment:dgText('環境不備・条件差'),pending:dgText('実行中')}
const historyUrls=new Set()
let runGroups=[],runPage=0
function closePair(){
  closeMovies(el('pairPlayback'))
  for(const url of historyUrls)URL.revokeObjectURL(url)
  historyUrls.clear()
  el('closePair').hidden=true
}
function resetHistory(){
  closePair()
  runGroups=[]
  el('runHistory').open=false
  el('runSource').value='auto'
  for(const id of ['runGroup','runRows','runPicks','runRate'])el(id).replaceChildren()
}
function markHistoryChanged(){
  if(el('runHistory').open)el('reloadRuns').textContent=dgText('最新の試行を反映')
}
function trialName(row){
  const id=row.pick.automated?dgText('第')+row.pick.number+dgText('群 ・ ')+row.attempt+dgText('回目'):dgText('手動 ')+row.pick.number
  return id+' ／ '+localDate(row.at)
}
function rate(rows){
  const counts=Object.fromEntries(Object.keys(resultNames).map(k=>[k,0]))
  for(const row of rows)counts[row.result]++
  const valid=counts.reproduced+counts.notReproduced
  return valid?counts.reproduced+' / '+valid+'（'+Number((100*counts.reproduced/valid).toFixed(1))+'%）':dgText('判定可能な試行なし')
}
function groupName(r){
  if(!r.pick.automated)return dgText('手動 ・ 申告した実測')
  const device=playConfig.devices.find(d=>d.id===r.device)
  return [r.device?(device?.name||dgText('端末'))+' · '+r.device.slice(0,8):dgText('内部ランナー'),
    r.agent?r.model+' · '+r.agent.slice(0,8):dgText('AIなし'),r.baseline?dgText('修正前 v')+r.baseline:''].filter(Boolean).join(' ／ ')
}
async function loadRuns(){
  closePair()
  runGroups=[]
  el('runGroup').replaceChildren()
  renderGroup()
  el('runRate').textContent=dgText('集計を取得中です。取得できないときは再度更新してください。')
  const manual=el('runSource').value==='manual'
  const groups=new Map()
  const path=queuePath()+'/history?manual='+manual
  let before
  do{
    const data=await api(path+(before?'&before='+before:''))
    for(const row of data.rows){
      const key=JSON.stringify([row.device,row.agent,row.baseline])
      if(!groups.has(key))groups.set(key,[])
      groups.get(key).push(row)
    }
    before=data.before
  }while(before)
  runGroups=[...groups.values()]
  const picker=el('runGroup')
  picker.replaceChildren(...runGroups.map((rows,i)=>new Option(groupName(rows[0])+' ・ '+rows.length+dgText(' 件'),i)))
  if(!runGroups.length)picker.add(new Option(dgText('試行なし'),''))
  picker.disabled=runGroups.length<2
  el('reloadRuns').textContent=dgText('集計を更新')
  renderGroup()
}
function selectedRuns(){return runGroups[Number(el('runGroup').value)]||[]}
function renderGroup(){
  closePair()
  const rows=selectedRuns(),r=playConfig.target.recipe
  const filters=el('runFilter')
  filters.replaceChildren(new Option(dgText('すべて（')+rows.length+'）',''))
  for(const [key,name] of Object.entries(resultNames)){
    const count=rows.filter(x=>x.result===key).length
    if(count)filters.add(new Option(name+'（'+count+'）',key))
  }
  const counts=Object.entries(resultNames).map(([k,v])=>v+' '+rows.filter(x=>x.result===k).length)
  el('runRate').replaceChildren(node('strong',dgText('再現率　')+rate(rows)),node('p',counts.join(' ／ ')),
    node('small',dgText('確定版 ')+playConfig.target.version+dgText(' ／ ビルド ')+r.environment.buildHash.slice(0,12)+
      dgText(' ／ データ ')+r.environment.fixtureHash.slice(0,12)+' ／ '+r.environment.machine+
      (r.environment.recording?dgText(' ／ 録画設定あり'):dgText(' ／ 録画設定なし'))+dgText(' ／ 再現と今回未再現のみで集計')))
  const picks=el('runPicks')
  picks.replaceChildren()
  for(const key of ['reproduced','notReproduced']){
    const select=node('select','')
    select.id='pick-'+key
    for(const row of rows.filter(r=>r.result===key))select.add(new Option(trialName(row),JSON.stringify(row.pick)))
    select.disabled=select.length===0
    if(select.disabled)select.add(new Option(dgText('該当なし'),''))
    select.onchange=closePair
    const label=node('label',key==='reproduced'?dgText('再現回'):dgText('正常回（今回未再現）'))
    label.append(select)
    picks.append(label)
  }
  el('compareRuns').disabled=!!picks.querySelector('select:disabled')
  renderRows(0)
}
function renderRows(page){
  runPage=page
  const key=el('runFilter').value,rows=selectedRuns()
  const list=rows.filter(r=>!key||r.result===key)
  const box=el('runRows')
  box.replaceChildren()
  const rates=new Map()
  for(const row of oldestFirst(list.slice(page*10,page*10+10))){
    const card=node('div','','line')
    card.append(node('strong',resultNames[row.result]),node('span',trialName(row)))
    const n=row.pick.number
    if(row.pick.automated){
      if(!rates.has(n)){
        const group=rows.filter(r=>r.pick.number===n)
        rates.set(n,dgText('群内 ')+group.length+dgText(' 件 ／ ')+rate(group))
      }
      card.append(node('small',rates.get(n)),button(dgText('試行群を開く'),()=>run(async()=>{
        await getQueue(n)
        moveFocus(el('batchInfo'))
      })))
    }
    if(row.result!=='pending')card.append(button(dgText('詳細を見る'),()=>run(()=>inspect([row.pick]))))
    for(const action of card.querySelectorAll('button'))
      action.setAttribute('aria-label',action.textContent+' ／ '+trialName(row)+' ／ '+resultNames[row.result])
    box.append(card)
  }
  el('previousRuns').disabled=page===0
  el('nextRuns').disabled=(page+1)*10>=list.length
}
async function inspect(picks){
  closePair()
  const box=el('pairPlayback'),panels=node('div','',picks.length===2?'compareGrid':'')
  const recipe=playConfig.target.recipe
  const results=[]
  for(const pick of picks){
    const row=selectedRuns().find(r=>r.pick.id===pick.id)
    const data=await api(queuePath()+'/inspect','POST',pick)
    results.push(data)
    const panel=node('section','')
    panel.append(node('strong',resultNames[row.result]+' ／ '+trialName(row)),node('small',dgText('実行 ')+pick.id))
    if(data.movie)panel.append(moviePanel(data.batch,data.movie))
    for(const log of data.logs)panel.append(evidencePanel(log,historyUrls))
    for(const reason of data.reasons)panel.append(node('p',reason))
    if(data.trace)panel.append(node('pre','Program.cs '+data.trace.line+dgText(' 行\n')+data.trace.frames.join('\n')))
    panels.append(panel)
  }
  if(results.length===2 && results.every(x=>x.movie?.available && x.movie.stepMs!=null)){
    box.append(button(dgText('両方の録画を手順1から再生'),()=>run(async()=>{
      const players=[]
      for(const [i,data] of results.entries()){
        const movie=panels.children[i].querySelector('.movie')
        let player=movie.querySelector('video')
        if(!player)player=await movie.openRecording(false)
        if(!player)return
        players.push(player)
      }
      for(const [i,player] of players.entries())player.currentTime=results[i].movie.stepMs/1000
      await Promise.all(players.map(player=>player.play()))
    })))
  }
  box.append(panels)
  for(const [i,step] of recipe.steps.entries()){
    const lines=node('div','',picks.length===2?'compareGrid':'')
    box.append(node('h4',dgText('手順 ')+(i+1)+' ／ '+step.target+dgText(' ・ 期待値 ')+step.expected),lines)
    for(const data of results){
      const o=data.observations?.find(x=>x.step===i+1)
      const line=node('div','')
      line.append(node('strong',dgText('実測 ')+(o?.actual||dgText('未取得'))),node('p',dgText('所要時間 ')+duration(o)))
      if(o?.missing)line.append(node('p',dgText('証跡を参照できません。')))
      if(o?.evidence)line.append(evidencePanel(o.evidence,historyUrls))
      lines.append(line)
    }
  }
  el('closePair').hidden=false
  moveFocus(box)
}
el('runHistory').ontoggle=()=>{if(el('runHistory').open)run(loadRuns);else closePair()}
el('reloadRuns').onclick=el('runSource').onchange=()=>run(loadRuns)
el('runGroup').onchange=renderGroup
el('runFilter').onchange=()=>renderRows(0)
el('previousRuns').onclick=()=>renderRows(runPage-1)
el('nextRuns').onclick=()=>renderRows(runPage+1)
el('compareRuns').onclick=()=>run(()=>inspect(['reproduced','notReproduced'].map(k=>JSON.parse(el('pick-'+k).value))))
el('closePair').onclick=closePair
