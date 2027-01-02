'use strict'
const mcpPermissionLevels={read:'Read',write:'Write',manage:'Manage'}
let mcpPermissionRequest
let mcpPermissionChoices=[]
function resetMcpPermissions(){
  mcpPermissionRequest=null
  mcpPermissionChoices=[]
  el('mcpPermissionPanel').open=false
  el('mcpPermissionForm').reset()
  updateClientExpiry('mcpPermission',true)
  el('mcpPermissionProjects').replaceChildren()
  el('mcpPermissionPreview').replaceChildren()
  el('mcpPermissionLoadStatus').textContent=''
  el('mcpPermissionStatus').textContent=''
  el('mcpPermissionCount').textContent=''
  for(const id of ['retryMcpPermissions','mcpPermissionEditor','mcpPermissionFilterStatus','mcpPermissionReview'])el(id).hidden=true
  el('issueMcpPermissionClient').disabled=true
}
function selectedMcpPermissions(){
  return mcpPermissionChoices.filter(choice=>choice.include.checked).map(choice=>({
    ...choice,grants:choice.features.filter(({select})=>select.value)
  }))
}
function updateMcpPermissionSelection(){
  for(const choice of mcpPermissionChoices){
    if(choice.include.checked&&!choice.features.length){
      choice.features=choice.catalog.map(feature=>mcpPermissionFeature(choice.project,feature))
      choice.fields.append(...choice.features.map(({row})=>row))
    }
  }
  filterMcpPermissionFeatures()
  const chosen=selectedMcpPermissions()
  const unassigned=chosen.filter(({grants})=>!grants.length).length
  for(const {project,include,fields,features} of mcpPermissionChoices){
    include.disabled=project.id===selected||(!include.checked&&chosen.length>=16)
    fields.hidden=fields.disabled=!include.checked
    if(!include.checked)for(const {select} of features)select.value=''
  }
  el('issueMcpPermissionClient').disabled=!chosen.some(({project})=>project.id===selected)||chosen.length>16||unassigned>0
  el('mcpPermissionCount').textContent=dgText('選択中の権限 {count} 件')
    .replace('{count}',chosen.reduce((n,x)=>n+x.grants.length,0))
  const count=dgText('{count} / 16 件を選択').replace('{count}',chosen.length)
  const status=count+(unassigned?
    ' ／ '+dgText('権限未設定のプロジェクトが {count} 件あります。').replace('{count}',unassigned):'')
  if(status!==el('mcpPermissionStatus').textContent)el('mcpPermissionStatus').textContent=status
  el('mcpPermissionPreview').replaceChildren(...chosen.map(({project,grants})=>{
    const item=document.createElement('li')
    item.dataset.project=project.id
    const name=document.createElement('strong')
    name.textContent=project.name
    const id=document.createElement('code')
    id.textContent=project.id
    item.append(name,' ／ ',id)
    if(!grants.length){
      item.append(' ／ '+dgText('権限を選択してください。'))
      return item
    }
    const permissions=document.createElement('ul')
    for(const {name,select} of grants){
      const permission=document.createElement('li')
      permission.textContent=name+' ／ '+mcpPermissionLevels[select.value]
      permissions.append(permission)
    }
    item.append(permissions)
    return item
  }))
}
function normalizeMcpPermission(value){
  return value.trim().normalize('NFKC').toLocaleLowerCase(document.documentElement.lang)
}
function filterMcpPermissionFeatures(){
  const query=normalizeMcpPermission(el('mcpPermissionQuery').value)
  for(const {features,none,include} of mcpPermissionChoices){
    if(!include.checked)continue
    for(const {row,search} of features)row.hidden=!search.includes(query)
    none.hidden=features.some(({row})=>!row.hidden)
  }
}
function filterMcpPermissionProjects(){
  const normalize=normalizeMcpPermission
  const query=normalize(el('mcpPermissionFilter').value)
  let visible=false
  for(const {project,group} of mcpPermissionChoices){
    group.hidden=!normalize(project.name).includes(query)&&!normalize(project.id).includes(query)
    if(!group.hidden)visible=true
  }
  el('mcpPermissionFilterStatus').hidden=visible
}
function mcpPermissionFeature(project,feature){
  const english=document.documentElement.lang==='en'
  const name=english?feature.en:feature.ja
  const help=english?feature.helpEn:feature.helpJa
  const row=document.createElement('div')
  row.className='mcpPermissionFeature'
  const label=document.createElement('label')
  const select=document.createElement('select')
  select.id='mcp-permission-'+project.id+'-'+feature.id
  select.dataset.feature=feature.id
  label.htmlFor=select.id
  label.textContent=name
  select.append(new Option(dgText('許可なし'),''))
  for(const [level,text] of Object.entries(mcpPermissionLevels)){
    if(project.permissions[feature.id].includes(level))select.append(new Option(text,level))
  }
  select.onchange=updateMcpPermissionSelection
  row.append(label)
  if(help){
    const description=document.createElement('small')
    description.id=select.id+'-help'
    description.textContent=help
    select.setAttribute('aria-describedby',description.id)
    row.append(description)
  }
  row.append(select)
  return {feature:feature.id,name,select,row,search:normalizeMcpPermission([feature.id,feature.en,feature.ja].join(' '))}
}
function mcpPermissionChoice(project,catalog){
  const current=project.id===selected
  const group=document.createElement('fieldset')
  group.className='mcpPermissionChoice'
  group.dataset.project=project.id
  const legend=document.createElement('legend')
  legend.textContent=project.name+(current?' ／ '+dgText('表示中のプロジェクト'):'')
  const id=document.createElement('code')
  id.id='mcp-permission-project-'+project.id
  id.textContent=project.id
  group.setAttribute('aria-describedby',id.id)
  const label=document.createElement('label')
  label.className='mcpPermissionInclude'
  const include=document.createElement('input')
  include.type='checkbox'
  include.name='mcpPermissionProject'
  include.value=project.id
  include.defaultChecked=current
  include.onchange=updateMcpPermissionSelection
  label.append(include,dgText('対象に含める'))
  const fields=document.createElement('fieldset')
  fields.className='mcpPermissionFeatures'
  const title=document.createElement('legend')
  title.textContent=dgText('機能別の権限')
  const features=[]
  const none=document.createElement('p')
  none.className='mcpPermissionNone'
  none.setAttribute('role','status')
  none.textContent=dgText('一致する機能はありません。')
  fields.append(title,none)
  group.append(legend,id,label,fields)
  return {project,group,include,fields,features,catalog,none}
}
function mcpPermissionPanelActive(){
  return el('clients').open&&el('mcpPermissionPanel').open&&!el('mcpPermissionPanel').hidden
}
async function loadMcpPermissions(){
  const request=mcpPermissionRequest={}, current=clientContext()
  const active=()=>current()&&mcpPermissionPanelActive()&&mcpPermissionRequest===request
  el('retryMcpPermissions').hidden=true
  el('mcpPermissionLoadStatus').textContent=dgText('対象プロジェクトを取得中…')
  try{
    const {features,projects}=await api(clientsPath()+'/mcp-permissions')
    if(!active())return
    const eligible=projects.map(project=>({
      project,catalog:features.filter(({id})=>project.permissions[id]?.some(level=>Object.hasOwn(mcpPermissionLevels,level)))
    })).filter(({catalog})=>catalog.length)
    if(!eligible.some(({project})=>project.id===selected)){
      el('mcpPermissionLoadStatus').textContent=dgText('表示中のプロジェクトに付与できる権限がありません。')
      return
    }
    eligible.sort(({project:a},{project:b})=>Number(b.id===selected)-Number(a.id===selected)||
      a.name.localeCompare(b.name,document.documentElement.lang)||a.id.localeCompare(b.id))
    mcpPermissionChoices=eligible.map(({project,catalog})=>mcpPermissionChoice(project,catalog))
    el('mcpPermissionProjects').replaceChildren(...mcpPermissionChoices.map(({group})=>group))
    filterMcpPermissionProjects()
    updateMcpPermissionSelection()
    el('mcpPermissionEditor').hidden=el('mcpPermissionReview').hidden=false
    if(document.activeElement===el('mcpPermissionLoadStatus'))el('mcpPermissionFilter').focus()
    el('mcpPermissionLoadStatus').textContent=''
  }catch{
    if(!active())return
    el('mcpPermissionLoadStatus').textContent=dgText('対象プロジェクトを取得できませんでした。')
    el('retryMcpPermissions').hidden=false
  }
}
el('mcpPermissionPanel').ontoggle=()=>{
  if(mcpPermissionPanelActive())loadMcpPermissions()
  else if(mcpPermissionRequest){
    forgetKey()
    resetMcpPermissions()
  }
}
el('retryMcpPermissions').onclick=()=>{
  el('mcpPermissionLoadStatus').focus()
  loadMcpPermissions()
}
el('mcpPermissionFilter').oninput=filterMcpPermissionProjects
el('mcpPermissionQuery').oninput=filterMcpPermissionFeatures
for(const id of ['mcpPermissionFilter','mcpPermissionQuery']){
  el(id).onkeydown=event=>{if(event.key==='Enter')event.preventDefault()}
}
el('reviewMcpSelection').onclick=()=>el('mcpPermissionReviewTitle').focus()
el('mcpPermissionNoExpiry').onchange=()=>updateClientExpiry('mcpPermission',true)
form('mcpPermissionForm',async()=>{
  const chosen=selectedMcpPermissions()
  if(!chosen.some(({project})=>project.id===selected)||chosen.length>16||chosen.some(({grants})=>!grants.length))
    throw Error(dgText('表示中のプロジェクトを含む1〜16件を対象にし、各プロジェクトで1つ以上の機能を許可してください。'))
  const projects=chosen.map(({project,grants})=>({
    project:project.id,scopes:grants.map(({feature,select})=>feature+':'+select.value)
  }))
  return issueClient(clientsPath()+'/mcp-permissions',{
    name:el('mcpPermissionName').value,...clientValidity('mcpPermission',true),projects
  },{panel:el('mcpPermissionPanel'),onIssued:()=>{
    el('mcpPermissionForm').reset()
    updateClientExpiry('mcpPermission',true)
    filterMcpPermissionProjects()
    updateMcpPermissionSelection()
  }})
})
