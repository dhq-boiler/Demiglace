'use strict'
let amendmentRequest=0,amendmentLatest=0

function amendmentSummary(item){
  const a=item.previous,b=item.terms
  if(!a)return ['憲法を制定']
  const changes=item.textChanged?['本文を改正']:[]
  const enabled=v=>v?'有効':'無効'
  for(const [key,label,format] of [
    ['quorum','定足数',n=>n+'人'],
    ['requiredYes','必要賛成',n=>n+'票'],
    ['separateAuthor','提案者の投票',v=>v?'不可':'可'],
    ['autoComplete','PMOによる自動完了',enabled],
    ['pmoAcceptance','通常課題の受入れ',enabled]
  ]){
    if(a[key]!==b[key])changes.push(label+'　'+format(a[key])+' → '+format(b[key]))
  }
  const tests=b.mandatory.filter(k=>!a.mandatory.includes(k)).map(k=>testNames[k])
  if(tests.length)changes.push('必須テストの追加　'+tests.join('・'))
  if(!changes.length)changes.push('本文と適用条件に変更なし')
  return changes
}

function amendmentEntry(item,latest){
  const current=item.revision===latest,version='第'+item.revision+'版'
  const row=node('li','',current?'latestAmendment':'')
  const header=node('div','','line')
  header.append(node('strong',version))
  if(current)header.append(node('span','現行','charterVersion'))
  const open=button('この版を見る',()=>openConstitution(item.revision,false,open))
  open.setAttribute('aria-label','この版を見る（'+version+'）')
  header.append(open)
  const meta=node('div','','amendmentMeta')
  const stamp=node('time',new Date(item.at).toLocaleString('ja-JP'))
  stamp.dateTime=item.at
  meta.append(stamp,node('span',item.author))
  const diff=node('ul','','amendmentChanges')
  for(const change of amendmentSummary(item))diff.append(node('li',change))
  row.append(header,meta,node('p',item.reason),diff)
  return row
}

async function loadAmendments(before){
  const project=selected,ticket=++amendmentRequest
  const list=el('amendmentList'),state=el('historyState'),more=el('earlierAmendments')
  if(!before){list.replaceChildren();el('lastAmendment').hidden=true}
  state.textContent='改正履歴を読み込み中…'
  more.disabled=true
  more.hidden=!before
  const active=()=>ticket===amendmentRequest&&project===selected&&charterDialog.open&&!el('amendments').hidden
  try{
    const data=await api('/'+project+'/constitution/history'+(before?'?before='+before:''))
    if(!active())return
    if(before&&amendmentLatest!==data.latest)return loadAmendments()
    amendmentLatest=data.latest
    const rows=oldestFirst(data.items).map(item=>amendmentEntry(item,data.latest))
    list.prepend(...rows)
    el('lastAmendment').hidden=list.children.length<2
    state.textContent=data.latest?'古い順　'+list.children.length+' / '+data.latest+' 件':'まだ制定されていません。'
    more.hidden=!data.before
    more.textContent='以前の履歴を表示'
    more.onclick=()=>loadAmendments(data.before)
    if(before)rows[0]?.querySelector('button').focus()
  }catch{
    if(!active())return
    state.textContent='改正履歴を取得できません。接続や権限を確認してください。'
    more.hidden=false
    more.textContent='再読み込み'
    more.onclick=()=>loadAmendments(before)
  }finally{
    if(active())more.disabled=false
  }
}

function openAmendments(){
  const origin=amendmentOrigin
  amendmentOrigin=null
  amendmentRequest++
  el('charterTitle').textContent='プロジェクト憲法の改正履歴'
  el('charterMessage').textContent=''
  el('charterDetail').hidden=true
  el('amendments').hidden=false
  if(!charterDialog.open)charterDialog.showModal()
  if(origin&&charterData?.latest===amendmentLatest){
    origin.focus()
    origin.scrollIntoView({block:'nearest'})
  }else{
    charterDialog.scrollTop=0
    el('closeCharter').focus()
    loadAmendments()
  }
}
el('lastAmendment').onclick=()=>moveFocus(el('amendmentList').lastElementChild?.querySelector('button'))
el('openCharter').onclick=openAmendments
el('backToAmendments').onclick=openAmendments
charterDialog.addEventListener('close',()=>{
  if(charterDialog.open)return
  amendmentRequest++
  revisionReader?.clearMarkdown()
  amendmentOrigin=charterData=null
  el('amendmentList').replaceChildren()
  el('charterRead').replaceChildren()
})
