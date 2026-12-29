'use strict'
const regressionPath=()=>recipePath()+'/regressions'
let regressionCases=[],regressionPage
function resetRegression(){
  regressionCases=[]
  regressionPage=null
  el('regressionPanel').open=false
  el('regressionPanel').hidden=el('regressionStatus').hidden=true
  el('regressionHash').value=''
  for(const id of ['regressionStatus','regressionCase','caseMeta','regressionList','resultTitle'])el(id).replaceChildren()
}
function showCase(){
  const c=regressionCases[el('regressionCase').selectedIndex]
  el('caseMeta').textContent=c.approvedBy+dgText(' が承認（')+localDate(c.approvedAt)+'） ／ '+c.registeredBy+dgText(' が固定　基準ビルド ')+c.buildHash
}
async function pinRegression(review){
  await api(regressionPath()+'/'+review,'POST')
  await loadRegressions()
  el('regressionCase').value=review
  showCase()
  el('regressionPanel').open=true
  moveFocus(el('regressionCase'))
  return dgText('承認 #')+review+dgText(' の修正後の手順を固定しました。')
}
async function inspectRegression(pick){
  await openPlayback(pick.version)
  el('runSource').value=pick.automated?'auto':'manual'
  el('runHistory').open=true
  await loadRuns()
  const index=runGroups.findIndex(rows=>rows.some(r=>r.pick.id===pick.id))
  if(index<0)throw Error(dgText('対象の試行が見つかりません。'))
  el('runGroup').value=index
  renderGroup()
  await inspect([pick])
  moveFocus(el('pairPlayback'))
}
function resultRow(r){
  const line=node('div','','line')
  line.append(node('strong',r.outcome==='reproduced'?dgText('再発候補'):resultNames[r.outcome]),
    node('span',dgText('承認 #')+r.review+' → v'+r.trial.version+' ／ '+r.buildHash.slice(0,12)),
    node('small',localDate(r.at)+' ／ '+r.actor+' ／ '+(r.trial.automated?dgText('自動'):dgText('手動'))),
    button(dgText('証跡を見る'),()=>run(()=>inspectRegression(r.trial))))
  line.querySelector('button').setAttribute('aria-label',dgText('証跡を見る ／ 承認 #')+r.review+' ／ v'+r.trial.version+' ／ '+localDate(r.at))
  return line
}
async function loadRegressions(before){
  const config=playConfig
  if(!config||config.latest<2)return
  const data=await api(regressionPath()+'?version='+config.target.version+(before?'&before='+before:''))
  if(config!==playConfig)return
  const {cases,results,total,candidate,target}=data
  if(!cases.length)return
  regressionCases=cases
  regressionPage=before
  const status=el('regressionStatus')
  status.replaceChildren()
  if(candidate)status.append(node('strong',dgText('直近の再発候補（発生履歴）')),resultRow(candidate))
  if(target){
    status.append(node('p',dgText('回帰テスト v')+target.version+dgText(' ／ 承認 #')+target.review+dgText(' と同じ条件。')+
      (config.fixture?dgText('再生または手動で検証できます。'):dgText('自動操作は未対応です。手動で実測を記録してください。'))))
    if(canRun())status.append(button(dgText('この版の手動記録を開く'),()=>run(async()=>{
      if(!leaveRecipe())return
      book=await api(recipePath())
      await selectRecipe(target.version)
      showPage('activity')
      el('recipes').open=el('manualEntry').open=true
      moveFocus(el('manualEntry').querySelector('summary'))
    })))
  }
  status.hidden=!status.childElementCount
  el('regressionPanel').hidden=false
  const select=el('regressionCase'),previous=select.value
  select.replaceChildren(...cases.map(c=>new Option(dgText('承認 #')+c.review+dgText(' ／ 手順 v')+c.version,c.review)))
  if(cases.some(c=>String(c.review)===previous))select.value=previous
  showCase()
  el('prepareBox').hidden=!canRun()||!boardRoles.includes('write')
  el('resultTitle').textContent=dgText('全テストケースの試行（古い順・全')+total+dgText('件）')
  el('regressionList').replaceChildren(...oldestFirst(results).map(resultRow))
  el('firstResults').hidden=!before
  el('pastResults').hidden=!data.before
  el('pastResults').onclick=()=>run(()=>loadRegressions(data.before))
}
async function refreshRegressions(){
  if(!regressionCases.length)return
  await loadRegressions(regressionPage)
  await loadInbox()
}
el('firstResults').onclick=()=>run(()=>loadRegressions())
el('regressionCase').onchange=showCase
el('prepareRegression').onclick=()=>run(async()=>{
  if(recipeDirty)throw Error(dgText('入力中の手順案・実測を先に保存してください。'))
  const c=regressionCases[el('regressionCase').selectedIndex]
  const buildHash=el('regressionHash').value.trim().toLowerCase()
  if(!/^[a-f0-9]{40}([a-f0-9]{24})?$/.test(buildHash)||buildHash===c.buildHash)
    throw Error(dgText('基準と異なるビルドのハッシュを16進数40桁または64桁で入力してください。'))
  const target=await api(regressionPath()+'/'+c.review+'/builds','POST',{buildHash})
  book=await api(recipePath())
  await selectRecipe(target.version)
  moveFocus(el('playVersion'))
  return dgText('回帰テスト v')+target.version+dgText(' を開きました。実行はまだ開始していません。')
})
