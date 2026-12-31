'use strict'
let recipeDirty=false, evidenceOptions=[], book, displayed, historyNumber
const recipePath = ()=>issueRoot()+'/'+current.id+'/recipes'
const envLabels={buildHash:dgText('Git SHA または配布物 SHA-256'),configuration:dgText('ビルド構成'),fixtureHash:dgText('テストデータ SHA-256'),
  os:dgText('OS と版'),language:dgText('言語'),dpi:'DPI',devices:dgText('依存機器'),tools:dgText('ツールと版'),ai:dgText('AI と版'),
  machine:dgText('端末・VM 構成'),process:dgText('プロセス'),window:dgText('ウィンドウ')}
const actionNames={open_fixture:dgText('テストデータを開く'),show_test_proposal:dgText('テスト提案を表示'),reject_preview:dgText('提案を却下'),invoke:dgText('要素を操作'),observe:dgText('状態を観測')}
const verdictNames={reproduced:dgText('再現'),notReproduced:dgText('今回未再現'),inconclusive:dgText('判定不能')}
const selectors={automationId:'AutomationId',role:dgText('役割'),name:dgText('名前')}
const canRun=()=>boardRoles.includes('run')
const kitHints={
  OriginalLayout:dgText('合成画面で保存失敗と発生行を確認します。専用ランナーで画面外描画を行い、デスクトップは録画しません。'),
  FixedLayout:dgText('合成画面で「無題」の保存を確認します。専用ランナーで画面外描画を行い、デスクトップは録画しません。'),
  Original:dgText('空のタイトルで保存に失敗する動作を再現します。'),
  Fixed:dgText('空のタイトルを「無題」として保存できるか確認します。'),
  OriginalTrace:dgText('空のタイトルで保存に失敗したときのメソッド名と行番号を記録します。診断対応の Windows Kit が必要です。'),
  FixedTrace:dgText('空のタイトルが「無題」で保存され、例外が発生しないことを確認します。診断対応の Windows Kit が必要です。'),
  Exit:dgText('保存時にアプリを異常終了させます。1回ずつ実行し、判定不能のまま終了までの映像を回収します。')
}
function showKitHint(){
  el('kitHint').replaceChildren(node('span',kitHints[el('kitVariant').value]))
}
el('kitVariant').onchange=showKitHint
function clearRecipe(){
  clearPlayback()
  recipeDirty=false
  evidenceOptions=[]
  book=displayed=null
  el('recipes').open=false
  el('kitVariant').value='Original'
  showKitHint()
  el('recipePanel').hidden=true
  for(const id of ['fixedEnv','actualEnv','recipeSteps','observations','trialHistory','recipeMeta','recipePick']) el(id).replaceChildren()
  el('recipeForm').reset()
  el('trialForm').reset()
}
function control(box,name,title,value,kind='text',required=true){
  const label=node('label',title)
  const select=typeof kind==='object'
  const input=document.createElement(select?'select':'input')
  input.name=name
  if(select){
    for(const [key,text] of Object.entries(kind)) input.add(new Option(text,key))
  }else input.type=kind
  if(kind==='checkbox'){
    input.checked=!!value
    label.prepend(input)
  }else{
    input.required=required
    input.value=value??''
    if(kind==='number') input.min=0
    if(kind==='text') input.maxLength=1000
    if(kind==='datetime-local') input.step=1
    label.append(input)
  }
  box.append(label)
  return input
}
function environment(box,data){
  box.replaceChildren()
  for(const [name,title] of Object.entries(envLabels)){
    const input=control(box,name,title,data[name],name==='dpi'?'number':'text')
    if(name==='buildHash') input.pattern='[a-f0-9]{40}|[a-f0-9]{64}'
    if(name==='fixtureHash') input.pattern='[a-f0-9]{64}'
    if(name.endsWith('Hash')) input.placeholder=dgText('小文字の16進数')
  }
  control(box,'recording',dgText('録画あり'),data.recording,'checkbox')
}
function values(box){
  return Object.fromEntries([...box.querySelectorAll('input,select')].map(x=>
    [x.name,x.type==='checkbox'?x.checked:x.type==='number'?Number(x.value):x.value]))
}
function addStep(s={}){
  const box=node('fieldset','','recipeGrid')
  box.append(node('legend',dgText('手順 ')+(el('recipeSteps').childElementCount+1)))
  control(box,'action',dgText('操作'),s.action??'observe',actionNames)
  control(box,'selector',dgText('識別方法'),s.selector??'automationId',selectors)
  control(box,'target',dgText('対象要素'),s.target)
  control(box,'ready',dgText('待機する状態'),s.ready)
  control(box,'expected',dgText('正常時の期待値'),s.expected)
  control(box,'symptom',dgText('不具合の特徴（該当手順のみ）'),s.symptom,'text',false)
  control(box,'timeoutSeconds',dgText('期限（秒）'),s.timeoutSeconds??30,'number').min=1
  control(box,'evidenceRequired',dgText('証跡が必須'),s.evidenceRequired,'checkbox')
  const remove=button(dgText('手順を外す'),()=>{
    if(el('recipeSteps').childElementCount===1) return
    box.remove()
    recipeDirty=true
    el('recipeSteps').querySelectorAll('legend').forEach((v,i)=>v.textContent=dgText('手順 ')+(i+1))
    el('addStep').disabled=false
  })
  remove.type='button'
  box.append(remove)
  el('recipeSteps').append(box)
  el('addStep').disabled=el('recipeSteps').childElementCount>=32
}
el('addStep').onclick=()=>{addStep();recipeDirty=true}
el('recipeForm').oninput=el('trialForm').oninput=()=>{recipeDirty=true}
function leaveRecipe(){return !recipeDirty||confirm(dgText('未保存の手順案・実測を破棄しますか？'))}
function drawRecipe(version,edit){
  displayed=version
  const recipe=version?.recipe??{environment:{dpi:96,recording:true},timeoutSeconds:180,minTrials:1,maxReproductions:0,steps:[{}]}
  const published=!!version?.approvedBy
  el('recipePanel').hidden=false
  el('recipePick').replaceChildren()
  if(book.draft) el('recipePick').add(new Option(dgText('手順案'),'draft'))
  for(let n=book.latest;n>0;n--) el('recipePick').add(new Option(dgText('確定版 ')+n,n))
  el('recipeOpen').disabled=!el('recipePick').length
  el('recipePick').value=published?version.version:'draft'
  if(el('recipePick').selectedIndex<0 && el('recipePick').length) el('recipePick').selectedIndex=0
  el('recipeCopy').hidden=!published||!writable||edit
  el('recipeInputs').disabled=!edit
  el('saveRecipe').hidden=!edit
  el('publishRecipe').hidden=published||!version||!canRun()
  el('manualPanel').hidden=!published||edit
  el('recipeMeta').textContent=edit?dgText('手順案 ／ 保存すると共有の下書きを更新します。')+(version&&!published?dgText(' 保存済み SHA-256 ')+version.digest:''):
    (published?dgText('確定版 ')+version.version+dgText(' ／ 確定者 ')+version.approvedBy:dgText('手順案'))+
    dgText(' ／ 作成者 ')+version.author+dgText(' ／ 課題の更新版 ')+version.issueRevision+' ／ SHA-256 '+version.digest
  environment(el('fixedEnv'),recipe.environment)
  el('recipeSteps').replaceChildren()
  const formFields=el('recipeForm').elements
  for(const key of ['timeoutSeconds','minTrials','maxReproductions','restore','capabilities','secretRef'])
    formFields.namedItem(key).value=recipe[key]??''
  el("safeRepeat").checked=!!recipe.safeRepeat
  recipe.steps.forEach(addStep)
  el('manualEntry').open=false
  el('manualEntry').hidden=!canRun()
  recipeDirty=false
}
async function selectRecipe(id){
  if(id==='draft') return drawRecipe(book.draft,writable)
  const version=await api(recipePath()+'/'+id)
  drawRecipe(version,false)
  initTrial()
  await openPlayback(version.version)
  await historyAt()
}
async function loadBook(){
  book=await api(recipePath())
  if(book.draft||book.latest) await selectRecipe(book.draft?'draft':book.latest)
  else if(writable) drawRecipe(null,true)
  else {el('recipePanel').hidden=true;return dgText('確定版や手順案はまだありません。')}
}
el('recipeLoad').onclick=()=>run(()=>leaveRecipe()?loadBook():null)
el('recipeOpen').onclick=()=>run(()=>leaveRecipe()?selectRecipe(el('recipePick').value):null)
el('recipeNew').onclick=()=>run(async()=>{
  if(!leaveRecipe()) return
  book=await api(recipePath())
  if(book.draft && !confirm(dgText('共有の手順案があります。新規入力を開始しますか？'))) return
  drawRecipe(null,true)
})
for(const id of ['fixtureRecipe','kitRecipe']) el(id).onclick=()=>run(async()=>{
  if(!leaveRecipe())return
  const variant=id==='kitRecipe'?el('kitVariant').value:null
  const label=variant?dgText('Windows 録画サンプル ／ ')+el('kitVariant').selectedOptions[0].textContent:el(id).textContent
  book=await api(recipePath())
  if(book.draft) throw Error(dgText('共有の手順案があります。別の課題でサンプルを開いてください。'))
  drawRecipe(null,true)
  const template=await api(recipePath()+'/fixture'+(variant?'?kit=1&variant='+encodeURIComponent(variant):''))
  if(variant && (template.restore!=='ResetFixture / '+variant.replace(/(Trace|Layout)$/,'') ||
      /(Trace|Layout)$/.test(variant)!==template.environment.tools.includes('Portable PDB') ||
      variant.endsWith('Layout')!==template.environment.tools.includes('WPF Offscreen')))
    throw Error(dgText('選択した版を取得できません。サーバの対応版を確認してください。'))
  drawRecipe({recipe:template,version:book.latest+1,digest:'',author:dgText('サンプル')},true)
  el('publishRecipe').hidden=true
  el('recipeMeta').textContent=label+dgText(' ／ 手順案を保存してから確定してください。')
  recipeDirty=true
})
el('recipeCopy').onclick=()=>{if(leaveRecipe()) {drawRecipe(displayed,true);recipeDirty=true}}
form('recipeForm',async()=>{
  if(!writable || el('recipeInputs').disabled) return
  const recipe={safeRepeat:el("safeRepeat").checked,environment:values(el('fixedEnv')),steps:[...el('recipeSteps').children].map(values)}
  for(const key of ['restore','capabilities','secretRef']) recipe[key]=el('recipeForm').elements.namedItem(key).value||null
  for(const key of ['timeoutSeconds','minTrials','maxReproductions']) recipe[key]=Number(el('recipeForm').querySelector('[name="'+key+'"]').value)
  if(!recipe.steps.some(s=>s.symptom.trim())) throw Error(dgText('少なくとも1つの手順に不具合の特徴を入力してください。'))
  if(recipe.steps.some(s=>s.symptom.trim()===s.expected.trim())) throw Error(dgText('正常時の期待値と不具合の特徴は異なる値を指定してください。'))
  if(recipe.maxReproductions>=recipe.minTrials) throw Error(dgText('許容再現数は必要な有効試行数より少なくしてください。'))
  book=await api(recipePath()+'/draft','PUT',{generation:book.generation,recipe})
  drawRecipe(book.draft,true)
  return dgText('手順案を保存しました。実行権限のある人が確定できます。')
})
el('publishRecipe').onclick=()=>run(async()=>{
  if(recipeDirty) throw Error(dgText('変更した内容を先に保存してください。'))
  if(!confirm(dgText('表示中の手順案を確定しますか？ 確定後の変更は別版になります。'))) return
  await api(recipePath()+'/publish','POST',{generation:book.generation})
  await loadBook()
  return dgText('手順を確定しました。端末の操作は開始していません。')
})
function initTrial(){
  el('trialForm').reset()
  environment(el('actualEnv'),displayed.recipe.environment)
  el('observations').replaceChildren()
  displayed.recipe.steps.forEach((s,index)=>{
    const box=node('fieldset','','recipeGrid')
    box.append(node('legend',dgText('手順 ')+(index+1)+' ／ '+s.target))
    box.append(node('small',dgText('期待値 ')+s.expected+(s.symptom?dgText(' ／ 不具合 ')+s.symptom:''),'wide'))
    control(box,'actual',dgText('実測（未取得は空欄）'),'','text',false)
    control(box,'matchCount',dgText('一致した要素数'),0,'number')
    control(box,'start',dgText('開始（現地時刻）'),'','datetime-local')
    control(box,'end',dgText('終了（現地時刻）'),'','datetime-local')
    control(box,'ready',dgText('待機条件が成立'),false,'checkbox')
    const choices={'':dgText('なし')}
    for(const e of evidenceOptions) choices[e.id]=e.text+' ／ '+e.id.slice(0,8)
    control(box,'evidence',s.evidenceRequired?dgText('証跡（必須）'):dgText('証跡'),'',choices,false)
    el('observations').append(box)
  })
}
el('trialStatus').onchange=()=>{
  el('observations').querySelectorAll('input[type=datetime-local]').forEach(input=>input.required=el('trialStatus').value==='completed')
}
const manualPath=()=>recipePath()+'/'+displayed.version+'/manual'
async function historyAt(n){
  const data=await api(manualPath()+(n?'?number='+n:''))
  historyNumber=data.number
  el('previousTrial').hidden=!n && data.total<2 || data.number===1
  el('nextTrial').hidden=!data.number||data.number>=data.total
  const box=el('trialHistory')
  box.textContent=dgText('記録はまだありません。')
  if(!data.total) return
  const {actor,result,input,recorded}=data.trial
  box.replaceChildren(node('strong',data.number+' / '+data.total+'　'+verdictNames[result.verdict]))
  box.append(actor+' ／ '+new Date(recorded).toLocaleString(dgPreferences.locale))
  for(const reason of result.reasons) box.append('\n'+reason)
  for(const key of result.differences){
    const id=key[0].toLowerCase()+key.slice(1)
    box.append('\n'+(envLabels[id]||dgText('録画'))+'　'+displayed.recipe.environment[id]+' → '+(input.environment[id]??dgText('未取得')))
  }
  for(const o of input.observations) box.append(dgText('\n手順 ')+o.step+dgText('　実測 ')+(o.actual||dgText('未取得'))+' ／ '+new Date(o.start).toLocaleString(dgPreferences.locale)+' 〜 '+new Date(o.end).toLocaleString(dgPreferences.locale)+(o.evidence?' ／ '+o.evidence:''))
}
el('previousTrial').onclick=()=>run(()=>historyAt(historyNumber-1))
el('nextTrial').onclick=()=>run(()=>historyAt(historyNumber+1))
form('trialForm',async()=>{
  const observations=[]
  for(const [index,box] of [...el('observations').children].entries()){
    const {matchCount,...o}=values(box)
    o.matches=matchCount
    if(!o.start&&!o.end&&!o.actual&&!o.evidence) continue
    if(!o.start||!o.end) throw Error(dgText('観測した手順の開始・終了を入力してください。'))
    observations.push({...o,step:index+1,start:new Date(o.start).toISOString(),end:new Date(o.end).toISOString(),evidence:o.evidence||null})
  }
  const input={environment:values(el('actualEnv')),status:el('trialStatus').value,restored:el('restored').checked,observations}
  const trial=await api(manualPath(),'POST',input)
  recipeDirty=false
  initTrial()
  el('manualEntry').open=false
  await historyAt()
  await refreshRegressions()
  moveFocus(el('trialHistory'))
  return dgText('手動記録の判定　')+verdictNames[trial.result.verdict]
})
