'use strict'
const projectHistory=el('projectHistory')
let historyRequest=0,nameVersion,previousName,olderNames

function resetProjectHistory(){
  historyRequest++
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
  const status=el('projectHistoryStatus')
  const events=el('projectEvents')
  const input=el('nextProjectName')
  status.textContent=save?'保存中…':'確認中…'
  projectHistory.inert=true
  try{
    const data=save
      ?await api('/'+project+'/name','PUT',{name:input.value,revision:nameVersion})
      :await api('/'+project+'/timeline'+(older?'?before='+olderNames:''))
    if(request!==historyRequest||project!==selected)return
    if(!older){
      nameVersion=data.revision
      previousName=input.value=data.name
      el('heading').textContent=data.name
      const row=el('projects').querySelector('[data-project="'+project+'"] span')
      if(row)row.textContent=data.name+' ／ '+row.dataset.profile
      el('projectRename').hidden=!edit
      events.replaceChildren()
      updateNameButton()
    }
    let first
    for(const event of data.events){
      const item=node('li','')
      item.tabIndex=-1
      first??=item
      item.append(node('small',new Date(event.at).toLocaleString('ja-JP')+' ／ '+event.actor),
        node('strong',event.previous===null?'プロジェクトを作成':'プロジェクト名を変更'))
      if(event.previous!==null)item.append(node('div','変更前　'+event.previous))
      item.append(node('div',(event.previous===null?'':'変更後　')+event.name))
      events.append(item)
      olderNames=event.revision
    }
    el('olderProjectEvents').hidden=!data.more
    status.textContent=save?'プロジェクト名を保存しました。':''
    projectHistory.inert=false
    if(older)first?.focus()
    else if(edit)input.focus()
    else el('closeProjectHistory').focus()
  }catch(error){
    if(request===historyRequest)status.textContent=error.message
  }finally{
    if(request===historyRequest)projectHistory.inert=false
  }
}
function openProjectHistory(edit){
  resetProjectHistory()
  el('projectHistoryTitle').textContent=edit?'プロジェクト設定':'プロジェクトのタイムライン'
  projectHistory.showModal()
  if(edit)openLogoSettings()
  loadProjectHistory({edit})
}
el('renameProject').onclick=()=>openProjectHistory(dutyRoles.includes('manage'))
el('openProjectTimeline').onclick=()=>openProjectHistory(false)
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
