'use strict'
const projectHistory=el('projectHistory')
let memberView=false
let historyRequest=0,nameVersion,previousName,olderNames

function resetProjectHistory(){
  historyRequest++
  memberView=false
  el("historyFilter").hidden=true
  resetLogoSettings()
  projectHistory.close()
  el('projectEvents').replaceChildren()
  el('projectHistoryStatus').textContent=el('nextProjectName').value=''
  el('projectRename').hidden=el('olderProjectEvents').hidden=true
  previousName=nameVersion=olderNames=null
  projectHistory.inert=false
}
function updateNameButton(){
  const value=el('nextProjectName').value.trim()
  el('submitProjectName').disabled=!value||value===previousName
}
async function loadProjectHistory({edit=false,save=false,older=false}={}){
  const project=selected,request=++historyRequest
  const members=memberView
  el('historyLabel').textContent=(members?'メンバーの変更履歴':'プロジェクト名の履歴')+'（古い順）'
  el('nameHistory').setAttribute('aria-pressed',String(!members))
  el('memberHistory').setAttribute('aria-pressed',String(members))
  if(!older&&!save){
    el('projectEvents').replaceChildren()
    el('olderProjectEvents').hidden=true
  }
  if(!older)el('lastProjectEvent').hidden=true
  const status=el('projectHistoryStatus')
  const events=el('projectEvents')
  const input=el('nextProjectName')
  status.textContent=save?'保存中…':'確認中…'
  projectHistory.inert=true
  try{
    const data=save
      ?await api('/'+project+'/name','PUT',{name:input.value,revision:nameVersion})
      :await api('/'+project+'/timeline'+(members?'/members':'')+(older?'?before='+olderNames:''))
    if(request!==historyRequest||project!==selected)return
    if(!older&&!members){
      nameVersion=data.revision
      previousName=input.value=data.name
      el('heading').textContent=data.name
      const row=el('projects').querySelector('[data-project="'+project+'"] span')
      if(row)row.textContent=data.name+' ／ '+row.dataset.profile
      el('projectRename').hidden=!edit
      events.replaceChildren()
      updateNameButton()
    }
    const rows=[]
    for(const event of data.events){
      const item=node('li','')
      item.tabIndex=-1
      rows.push(item)
      if(members){
        const actions={'display-name':'表示名を変更',create:'管理者として参加',invite:'招待',accept:'参加を承諾',change:'権限・期限を変更',revoke:'参加・招待を失効'}
        const describe=g=>g?(g.displayName||g.name)+' ／ '+(g.pending?'招待中 ／ ':'')+roles(g)+(g.until?'':' ／ 無期限'):'未所属'
        item.append(node('small',new Date(event.at).toLocaleString('ja-JP')+' ／ 操作者 '+event.actor),
          node('strong',event.target+' ／ '+actions[event.action]),
          node('div','変更前　'+describe(event.previous)),node('div','変更後　'+describe(event.grant)))
      }else{
        item.append(node('small',new Date(event.at).toLocaleString('ja-JP')+' ／ '+event.actor),
          node('strong',event.previous===null?'プロジェクトを作成':'プロジェクト名を変更'))
        if(event.previous!==null)item.append(node('div','変更前　'+event.previous))
        item.append(node('div',(event.previous===null?'':'変更後　')+event.name))
      }
      item.dataset.revision=event.revision
      olderNames=event.revision
    }
    events.prepend(...oldestFirst(rows))
    el('lastProjectEvent').hidden=events.children.length<2
    el('olderProjectEvents').hidden=!data.more
    status.textContent=save?'プロジェクト名を保存しました。':''
    projectHistory.inert=false
    if(older)events.firstElementChild?.focus()
    else if(edit)input.focus()
    else if(!el('historyFilter').hidden)el(members?'memberHistory':'nameHistory').focus()
    else el('closeProjectHistory').focus()
  }catch(error){
    if(request===historyRequest)status.textContent=error.message
  }finally{
    if(request===historyRequest)projectHistory.inert=false
  }
}
function openProjectHistory(edit,members=false){
  resetProjectHistory()
  el('projectHistoryTitle').textContent=edit?'プロジェクト設定':'プロジェクトのタイムライン'
  el('historyFilter').hidden=edit||!dutyRoles.some(role=>['manage','audit'].includes(role))
  memberView=members&&!el('historyFilter').hidden
  projectHistory.showModal()
  if(edit)openLogoSettings()
  loadProjectHistory({edit})
}
el('showMemberEvents').onclick=()=>openProjectHistory(false,true)
for(const [id,view] of [['nameHistory',false],['memberHistory',true]]){
  el(id).onclick=()=>{
    if(projectHistory.inert||el('historyFilter').hidden)return
    memberView=view
    loadProjectHistory()
  }
}
el('renameProject').onclick=()=>openProjectHistory(dutyRoles.includes('manage'))
el('openProjectTimeline').onclick=()=>openProjectHistory(false)
el('lastProjectEvent').onclick=()=>moveFocus(el('projectEvents').lastElementChild)
el('olderProjectEvents').onclick=()=>loadProjectHistory({older:true})
el('nextProjectName').oninput=updateNameButton
el('projectRename').onsubmit=event=>{
  event.preventDefault()
  if(!projectHistory.inert&&!el('submitProjectName').disabled)loadProjectHistory({save:true,edit:true})
}
function leaveProjectHistory(){
  if(projectHistory.inert||logoSaving)return
  if(logoDraft&&!confirm("保存していないロゴを破棄しますか？"))return
  if(!el('projectRename').hidden&&previousName!==el('nextProjectName').value&&!confirm('編集中の名前を破棄しますか？'))return
  resetProjectHistory()
}
el('closeProjectHistory').onclick=leaveProjectHistory
projectHistory.oncancel=event=>{event.preventDefault();leaveProjectHistory()}
