'use strict'
const chamberState={pending:dgText('決定待ち'),approved:dgText('承認'),rejected:dgText('否決'),superseded:dgText('旧版')}
const votesByName={yes:dgText('賛成'),no:dgText('反対'),hold:dgText('保留'),object:dgText('異議')}
let chamberData, currentBill, billDirty=false
const chamberPath=()=>'/'+selected+'/requirements'
function leaveBill(){return !billDirty || confirm(dgText('入力中の提案・投票を破棄しますか？'))}
function resetChamber(){
  chamberData=currentBill=null
  billDirty=false
  for(const id of ['chamber','billDetail','proposal','ballot']) el(id).hidden=true
  for(const id of ['billList','billDetail','electors']) el(id).replaceChildren()
  el('billInfo').textContent=''
  for(const id of ['proposal','ballot']) el(id).reset()
}
async function loadChamber(page=0){
  const data=await api(chamberPath()+'?page='+page)
  resetChamber()
  chamberData=data
  chamberData.me=data.voters.find(v=>v.name===el('user').textContent)?.id
  el('chamber').hidden=false
  const rules=data.rules
  const minimum=Math.max(rules.quorum,rules.requiredYes)
  const available=data.voters.length-(rules.separateAuthor?1:0)
  el('billRules').textContent=rules.revision?dgText('憲法 第')+rules.revision+dgText('版 ／ 定足数 ')+rules.quorum+dgText('人以上・必要賛成 ')+rules.requiredYes+dgText('票以上')+(rules.separateAuthor?dgText(' ／ 提案者は投票不可'):''):''
  el('billNew').disabled=available<minimum
  el('billInfo').textContent=available<minimum?dgText('提案には「要件審議」の参加者が')+minimum+dgText('人以上必要です。'):
    data.items.length?dgText('提案の古い順 ／ ')+(page+1)+dgText('ページ'):dgText('まだ提案はありません。')
  for(const item of oldestFirst(data.items))
    row('billList',chamberState[item.status]+'　'+item.title+'　v'+item.revision,
      button(dgText('審議を開く'),()=>run(()=>openBill(item.id))))
  el('billPrev').hidden=!page
  el('billNext').hidden=!data.more
}
function drawBill(b){
  billDirty=false
  currentBill=b
  const view=el('billDetail')
  view.hidden=false
  view.replaceChildren()
  el('proposal').hidden=true
  const show=(tag,text)=>{
    const node=document.createElement(tag)
    node.textContent=text
    view.append(node)
    return node
  }
  const title=show('h3',b.title+'　v'+b.revision)
  if(b.charterRevision)view.append(button(dgText('適用した憲法 第')+b.charterRevision+dgText('版'),()=>openConstitution(b.charterRevision)))
  show('strong',chamberState[b.status]+' ／ '+b.basis)
  show('p',b.authorName+'　'+new Date(b.created).toLocaleString(dgPreferences.locale)+dgText('\n提案理由　')+b.reason)
  show('p',b.body)
  show('h4',dgText('受入れ基準'))
  show('p',b.acceptance)
  const details=show('details','')
  const summary=document.createElement('summary')
  summary.textContent=dgText('要件IDと版の照合')
  details.append(summary,document.createTextNode(b.id+' ／ SHA-256 '+b.contentDigest))
  if(b.issues.length)show('p',dgText('関連課題　')+b.issues.join('、'))
  show('h4',dgText('有効票 ／ 定足数 ')+(b.quorum??dgText('未設定'))+dgText('人・必要賛成 ')+(b.requiredYes??dgText('未設定'))+dgText('票'))
  show('p',dgText('賛成 ')+b.yes+dgText('　反対 ')+b.no+dgText('　保留 ')+b.hold+dgText('　異議 ')+b.objections)
  for(const person of b.electors){
    const vote=b.ballots.find(v=>v.voter===person.id)
    show('p',person.name+(b.vetoes.includes(person.id)?dgText('（拒否権あり）'):'')+
      (b.invalid.includes(person.id)?dgText('［失効］'):'')+'　'+(vote?
        votesByName[vote.choice]+'　'+new Date(vote.at).toLocaleString(dgPreferences.locale)+'\n'+vote.reason:dgText('未投票')))
  }
  const nav=show('div','')
  nav.className='line'
  if(b.revision>1)nav.append(button(dgText('前の版'),()=>run(()=>openBill(b.id,b.revision-1))))
  if(b.status==='superseded')nav.append(button(dgText('現行版'),()=>run(()=>openBill(b.id))))
  else nav.append(button(dgText('改正を提案'),()=>editBill(b)))
  el('ballot').reset()
  el('ballot').hidden=b.status==='superseded'||!b.voters.includes(chamberData.me)||
    b.invalid.includes(chamberData.me)||b.ballots.some(v=>v.voter===chamberData.me)
  showPage('chamber')
  moveFocus(title)
}
async function openBill(id,revision){
  if(!leaveBill())return
  drawBill(await api(chamberPath()+'/'+id+(revision?'?revision='+revision:'')))
}
function editBill(b){
  if(!leaveBill())return
  currentBill=b
  billDirty=false
  el('ballot').hidden=el('billDetail').hidden=true
  const form=el('proposal')
  form.reset()
  form.hidden=false
  el('billMode').textContent=b?dgText('改正案 ／ v')+(b.revision+1):dgText('新しい要件')
  if(b){
    for(const key of ['title','body','acceptance','quorum','requiredYes'])form.elements[key].value=b[key]
    form.elements.issues.value=b.issues.join('\n')
    form.elements.conflict.checked=b.conflict
  }
  const legend=document.createElement('legend')
  const rules=chamberData.rules
  for(const key of ['quorum','requiredYes']){
    const field=form.elements[key]
    field.min=rules[key]
    field.value=Math.max(rules[key],Number(field.value))
  }
  legend.textContent=dgText('議決対象者を')+Math.max(rules.quorum,rules.requiredYes)+dgText('人以上選択')
  el('electors').replaceChildren(legend)
  for(const person of chamberData.voters){
    if(chamberData.rules.separateAuthor&&person.id===chamberData.me)continue
    const group=document.createElement('div')
    group.className='line'
    for(const [key,text] of [['voters',person.name],['vetoes',dgText('拒否権')]]){
      const label=document.createElement('label'), box=document.createElement('input')
      box.type='checkbox'
      box.name=key
      box.value=person.id
      box.checked=b?b[key].includes(person.id):key==='voters'
      box.setAttribute('aria-label',key==='voters'?text:person.name+dgText(' の拒否権'))
      label.append(box,text)
      group.append(label)
    }
    el('electors').append(group)
  }
  moveFocus(form.elements.title)
}
el('billNew').onclick=()=>editBill(null)
el('billCancel').onclick=()=>{
  if(!leaveBill())return
  billDirty=false
  if(currentBill)drawBill(currentBill)
  else {el('proposal').hidden=true; moveFocus(el('billNew'))}
}
for(const [id,offset] of [['billPrev',-1],['billNext',1],['billRefresh',0]])
  el(id).onclick=()=>run(async()=>{
    if(!leaveBill())return
    await loadChamber(offset?chamberData.page+offset:0)
    moveFocus(el('chamberHeading'))
  })
for(const id of ['proposal','ballot'])el(id).oninput=()=>{billDirty=true}
async function saveBill(path,method,body){
  const saved=await api(chamberPath()+path,method,body)
  drawBill(saved)
  try {await loadChamber();drawBill(saved);await refreshDashboard()}
  catch {return dgText('記録済みです。一覧は「最新の要件」で再取得してください。')}
  return dgText('記録しました。')+chamberState[saved.status]+' ／ '+saved.basis
}
form('proposal',()=>{
  const data=new FormData(el('proposal'))
  const body=Object.fromEntries(data)
  body.voters=data.getAll('voters')
  body.vetoes=data.getAll('vetoes')
  body.quorum=Number(body.quorum)
  body.requiredYes=Number(body.requiredYes)
  body.conflict=data.has('conflict')
  body.issues=body.issues.trim().split(/[\s,、]+/).filter(Boolean)
  body.revision=currentBill?.revision||0
  if(body.vetoes.some(id=>!body.voters.includes(id)))throw Error(dgText('拒否権者を議決対象者に含めてください。'))
  return saveBill(currentBill?'/'+currentBill.id:'',currentBill?'PUT':'POST',body)
})
form('ballot',()=>saveBill('/'+currentBill.id+'/votes','POST',
  {...Object.fromEntries(new FormData(el('ballot'))),revision:currentBill.revision}))

