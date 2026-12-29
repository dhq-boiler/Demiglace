'use strict'
const participationNames={pending:dgText('申請中'),approved:dgText('承認済み・参加確認待ち'),joined:dgText('参加中'),returned:dgText('差し戻し'),
  rejected:dgText('却下'),withdrawn:dgText('取り下げ'),revoked:dgText('取消済み'),expired:dgText('期限切れ'),invalid:dgText('無効・再申請が必要'),ended:dgText('参加終了・権限変更済み')}
function resetOwnerAccess(){
  el('poAccess').hidden=true
  for(const id of ['joinDesk','publishDesk'])el(id).open=false
  for(const id of ['intakeView','publishView'])el(id).replaceChildren()
}
function resetParticipation(){
  resetOwnerAccess()
  el('myApplications').open=false
  el('applicationsView').replaceChildren()
}
function accessField(host,name,type='text',max=0){
  const label=node('label',name,'accessField')
  const field=node(type==='textarea'?'textarea':type==='select'?'select':'input')
  if(field.tagName==='INPUT')field.type=type
  if(max)field.maxLength=max
  if(type==='textarea')field.rows=3
  label.append(field)
  host.append(label)
  return field
}
function accessChecks(host,title,options,names){
  const group=node('fieldset','','accessChecks')
  group.append(node('legend',title))
  for(const key of options){
    const label=node('label',''),check=node('input')
    check.type='checkbox'
    check.value=key
    label.append(check,names[key])
    group.append(label)
  }
  host.append(group)
  return ()=>Array.from(group.querySelectorAll('input:checked'),input=>input.value)
}
function accessExpiry(host,title,limit){
  const input=accessField(host,title,'datetime-local')
  if(limit)host.append(node('small',dgText('POの権限期限　')+localDate(limit)))
  return ()=>{
    const time=Date.parse(input.value)
    if(!Number.isFinite(time)||time<=Date.now()||limit&&time>Date.parse(limit))throw Error(dgText('未来の日時を権限の有効期間内で指定してください。'))
    return new Date(time).toISOString()
  }
}
function accessPanel(id,label){
  const panel=node('section','','accessCard')
  panel.id=id
  panel.append(node('h4',label))
  return panel
}
function accessActions(host,...buttons){
  const line=node('div','','line')
  line.append(...buttons)
  host.append(line)
}
function applicationEditor(root,data){
  const form=accessPanel('applyForAccess',dgText('参加を申請する'))
  const code=accessField(form,dgText('受付コード'),'text',36)
  code.autocomplete='off'
  const purpose=accessField(form,dgText('参加の目的'),'textarea',500)
  const requested=accessChecks(form,dgText('希望する役割（監査は単独）'),data.roles,labels)
  form.append(node('small',dgText('申請だけでは参加できません。承認された役割と期限を確認してから参加してください。')))
  form.append(button(dgText('申請を送信'),()=>run(async()=>{
    if(!form.isConnected)return
    if(!code.value.trim()||!purpose.value.trim()||!requested().length)throw Error(dgText('受付コード、目的、希望する役割を入力してください。'))
    await api('/join-requests','POST',{code:code.value.trim(),roles:requested(),purpose:purpose.value.trim()})
    await showApplications(false)
    return dgText('参加を申請しました。')
  }),'primary'))
  root.append(form)
}
function intakeEditor(root,data,project){
  const {code,revision}=data.gate
  const gate=accessPanel('joinGate',code?dgText('参加申請を受付中'):dgText('参加申請は停止中'))
  if(code){
    const field=accessField(gate,dgText('共有用の受付コード'))
    field.readOnly=true
    field.value=code
    field.onclick=()=>field.select()
    gate.append(node('small',dgText('ログイン済みの方に共有してください。コードだけで閲覧や参加はできません。')))
  }
  gate.append(button(code?dgText('受付を停止'):dgText('受付を開始'),()=>run(async()=>{
    if(!gate.isConnected||selected!==project)return
    if(code&&!confirm(dgText('受付を停止し、現在のコードと参加前の申請・承認を無効にします。参加済みの権限は維持します。')))return
    await api('/'+project+'/join-gate','PUT',{revision,open:!code})
    await showApplications(true)
    return code?dgText('受付を停止しました。'):dgText('受付コードを発行しました。')
  }),code?'danger':'primary'))
  root.append(gate)
}
function applicationCard(r,owner,data,project,offset){
  const box=accessPanel('join-'+r.id,(r.project||r.account)+'　'+participationNames[r.state])
  box.append(node('p',r.purpose),node('small',dgText('希望　')+r.requested.map(k=>labels[k]).join('・')))
  if(r.offer)box.append(node('strong',dgText('承認内容　')+roles(r.offer)))
  const log=node('ol','','accessEvents')
  for(const e of r.events)log.append(node('li',localDate(e.at)+'　'+e.actor+'　'+participationNames[e.action]+(e.reason?' ／ '+e.reason:'')))
  box.append(log)
  if(!owner){
    const act=action=>run(async()=>{
      if(!box.isConnected)return
      if(!confirm(action==='joined'?dgText('承認された権限と期限で「')+r.project+dgText('」に参加しますか？'):dgText('申請を取り下げますか？')))return
      await api('/join-requests/'+r.id+'/'+action,'POST',{revision:r.revision})
      if(action==='joined'){
        await refresh()
        return dgText('参加しました。参加先からプロジェクトを開けます。')
      }
      await showApplications(false,offset)
      return dgText('申請を取り下げました。')
    })
    if(['pending','approved'].includes(r.state)){
      const buttons=[button(dgText('申請を取り下げる'),()=>act('withdrawn'))]
      if(r.state==='approved')buttons.unshift(button(dgText('内容を確認して参加'),()=>act('joined'),'primary'))
      accessActions(box,...buttons)
    }
    return box
  }
  if(!['pending','approved','joined'].includes(r.state))return box
  let selectedRoles,permissions,expiry
  if(r.state==='pending'){
    const allow=r.requested.filter(k=>data.roles.includes(k))
    if(allow.length){
      selectedRoles=accessChecks(box,dgText('許可する役割'),allow,labels)
      if(data.sensitive.length&&!allow.includes('audit'))permissions=accessChecks(box,dgText('閲覧を許可する機密区分'),data.sensitive,kinds)
      expiry=accessExpiry(box,dgText('参加期限'),data.until)
    }else box.append(node('p',dgText('付与できる役割がありません。希望内容を確認してください。')))
  }
  const reason=accessField(box,dgText('判断理由'),'textarea',500)
  const decide=action=>run(async()=>{
    if(!box.isConnected||selected!==project)return
    const input={revision:r.revision,action,reason:reason.value.trim()}
    if(!input.reason)throw Error(dgText('判断理由を入力してください。'))
    if(action==='approved'){
      input.roles=selectedRoles()
      if(!input.roles.length)throw Error(dgText('許可する役割を選択してください。'))
      input.sensitive=permissions?.()||[]
      input.until=expiry()
      if(!confirm(r.account+dgText(' の申請を承認しますか？\n')+roles(input)))return
    }
    if(action==='revoked'&&!confirm(r.account+dgText(' の承認または参加権限を取り消しますか？')))return
    await api('/'+project+'/join-requests/'+r.id,'POST',input)
    await showApplications(true,offset)
    return dgText('参加申請を更新しました。')
  })
  if(r.state==='pending'){
    const buttons=[button(dgText('差し戻す'),()=>decide('returned')),button(dgText('却下する'),()=>decide('rejected'),'danger')]
    if(selectedRoles)buttons.unshift(button(dgText('承認する'),()=>decide('approved'),'primary'))
    accessActions(box,...buttons)
  }else accessActions(box,button(dgText('承認・権限を取り消す'),()=>decide('revoked'),'danger'))
  return box
}
async function showApplications(owner,offset=0){
  const project=selected
  const root=el(owner?'intakeView':'applicationsView')
  const data=await api((owner?'/'+project:'')+'/join-requests?offset='+offset)
  if(project!==selected||!token||owner&&el('poAccess').hidden)return
  root.replaceChildren()
  if(owner)intakeEditor(root,data,project)
  else applicationEditor(root,data)
  root.append(node('h4',data.items.length?dgText('申請履歴（新しい順）'):dgText('申請履歴はありません')))
  for(const item of data.items)root.append(applicationCard(item,owner,data,project,offset))
  const buttons=[]
  if(offset)buttons.push(button(dgText('新しい申請'),()=>run(()=>showApplications(owner,offset-25))))
  if(data.more)buttons.push(button(dgText('以前の申請'),()=>run(()=>showApplications(owner,offset+25))))
  if(buttons.length)accessActions(root,...buttons)
}
async function showPublication(){
  const project=selected,root=el('publishView'),path='/'+project+'/publication'
  const data=await api(path)
  if(selected!==project||el('poAccess').hidden)return
  const card=accessPanel('publicStatus',data.live?dgText('公開中'):dgText('非公開'))
  root.replaceChildren(card)
  if(data.workspace){
    if(data.canRead)card.append(button(document.documentElement.lang==='en'?'Project visibility':'プロジェクトの公開範囲',()=>guestAdmin.open()))
    return
  }
  card.append(node('p',data.changed?dgText('最終更新　')+localDate(data.changed)+dgText(' ／ 第')+data.revision+dgText('版'):dgText('公開されたことはありません。')))
  if(data.live){
    const link=node('a',dgText('公開ページを開く'))
    link.href=data.link
    link.target='_blank'
    link.rel='noreferrer'
    card.append(link,node('small',dgText('公開期限　')+localDate(data.until)))
  }
  if(data.canStop)card.append(button(dgText('公開を停止'),()=>run(async()=>{
    if(!card.isConnected||selected!==project||!confirm(dgText('現在の公開URLを無効にしますか？')))return
    await api(path+'/stop','POST',{revision:data.revision})
    await showPublication()
    return dgText('公開を停止しました。')
  }),'danger'))
  const form=accessPanel('preparePage',data.live?dgText('新しい公開版を作成'):dgText('公開版を作成'))
  root.append(form)
  form.append(node('p',dgText('ここで入力する文章と選んだ項目だけを掲載します。更新するとURLが変わります。機密情報や個人情報を含めないでください。')))
  const heading=accessField(form,dgText('公開用の見出し'),'text',80)
  const summary=accessField(form,dgText('公開用の概要'),'textarea',1600)
  const expiry=accessExpiry(form,dgText('公開期限'),data.limit)
  const choices=new Map()
  const preview=node('div','','publicPreview')
  const clear=()=>preview.replaceChildren()
  form.oninput=clear
  if(data.canRead){
    const select=accessField(form,dgText('掲載する課題と版（任意・20件まで）'),'select')
    const list=node('div','','publicChoices')
    select.add(new Option(dgText('課題を選択'),''))
    const items=[]
    for(let offset=0;;offset+=25){
      const batch=await api('/'+project+'/issues?page='+offset+'&pages=25')
      if(!form.isConnected||selected!==project)return
      items.push(...batch.items)
      if(!batch.more)break
    }
    for(const ref of items.reverse())select.add(new Option('#'+ref.number+dgText(' 第')+ref.revision+dgText('版　')+ref.title,ref.id))
    const add=button(dgText('掲載項目を選ぶ'),()=>{
      const item=items.find(i=>i.id===select.value)
      if(!item||choices.has(item.id)||choices.size>=20)return
      const row=node('div','','publicChoice')
      const checks=accessChecks(row,'#'+item.number+dgText(' 第')+item.revision+dgText('版　')+item.title,['title','state'],{title:dgText('件名'),state:dgText('状態')})
      choices.set(item.id,()=>({issue:item.id,revision:item.revision,title:checks().includes('title'),state:checks().includes('state')}))
      const option=select.selectedOptions[0]
      option.disabled=true
      select.value=''
      row.append(button(dgText('除外'),()=>{
        option.disabled=false
        choices.delete(item.id)
        row.remove()
        clear()
        add.disabled=false
        select.focus()
      }))
      list.append(row)
      clear()
      add.disabled=choices.size>=20
      row.querySelector('input').focus()
    })
    form.append(add,list)
  }
  form.append(button(dgText('匿名表示をプレビュー'),()=>run(async()=>{
    if(!form.isConnected||selected!==project)return
    clear()
    const items=Array.from(choices.values(),read=>read())
    if(!heading.value.trim()||!summary.value.trim()||items.some(i=>!i.title&&!i.state))
      throw Error(dgText('公開用の見出しと概要を入力し、追加した課題の掲載項目を選んでください。'))
    const result=await api(path+'/preview','POST',{revision:data.revision,heading:heading.value.trim(),summary:summary.value.trim(),until:expiry(),items})
    if(!form.isConnected||selected!==project)return
    const frame=node('iframe')
    frame.title=dgText('匿名閲覧者に表示される内容')
    frame.setAttribute('sandbox','')
    frame.srcdoc=result.html
    const label=node('label',''),checked=node('input')
    checked.type='checkbox'
    label.append(checked,dgText('掲載内容と公開期限を確認しました'))
    const publish=button(data.live?dgText('この内容で公開を更新'):dgText('この内容で公開'),()=>run(async()=>{
      if(!publish.isConnected||selected!==project||!checked.checked||!confirm(dgText('この内容をログインなしで閲覧できるようにしますか？')))return
      await api(path+'/publish','POST',{revision:data.revision,preview:result.id})
      await showPublication()
      return dgText('確認した版を公開しました。')
    }),'primary')
    publish.disabled=true
    checked.onchange=()=>publish.disabled=!checked.checked
    preview.append(node('h4',dgText('公開前の確認')),frame,label,publish)
    moveFocus(preview.querySelector('h4'))
    return dgText('プレビューは15分間有効です。まだ公開していません。')
  })))
  root.append(preview)
}
for(const [section,reload,load] of [
  ['myApplications','reloadApplications',()=>showApplications(false)],
  ['joinDesk','reloadIntake',()=>showApplications(true)],
  ['publishDesk','reloadPublic',()=>showPublication()]
]){
  el(section).ontoggle=()=>{if(el(section).open)run(load)}
  el(reload).onclick=()=>run(load)
}
