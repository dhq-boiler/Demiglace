'use strict'
const submitPreference='demiglace.submitMode'
const shortcutDialog=el('shortcutDialog')
const submitForms=['create','proposal','tagForm','report','recipeForm','trialForm','addNote',
  'referenceForm','quoteForm','policyForm','agentPolicy','edit','flowNodeForm','edgeForm','projectRename']
let submitMode='standard'

function applySubmitMode(mode){
  submitMode=['enter','ctrl'].includes(mode)?mode:'standard'
  const key=submitMode==='enter'?'Enter':submitMode==='ctrl'?'Control+Enter':''
  el('currentShortcut').textContent='　'+(key?key.replace('Control','Ctrl'):document.documentElement.lang==='en'?'Standard':'標準')
  for(const id of submitForms){
    for(const control of el(id).elements){
      if(control.type!=='submit')continue
      if(key)control.setAttribute('aria-keyshortcuts',key)
      else control.removeAttribute('aria-keyshortcuts')
    }
  }
}
try{applySubmitMode(localStorage.getItem(submitPreference))}catch{applySubmitMode('standard')}
el('openShortcuts').onclick=()=>{
  const current=shortcutDialog.querySelector('input[value="'+submitMode+'"]')
  current.checked=true
  shortcutDialog.showModal()
  current.focus()
}
el('closeShortcuts').onclick=()=>shortcutDialog.close()
el('applyShortcuts').onclick=()=>{
  applySubmitMode(shortcutDialog.querySelector('input:checked').value)
  shortcutDialog.close()
  try{
    localStorage.setItem(submitPreference,submitMode)
    setNotice(dgText('実行キーの設定を保存しました。'),el('openShortcuts'))
  }catch{
    showError(dgText('このブラウザには保存できないため、今回の画面だけに適用しました。'),el('openShortcuts'))
  }
}
function handleSubmitKey(event,form,multiline){
  if(submitMode==='standard'||event.key!=='Enter'||event.defaultPrevented||
    event.isComposing||event.keyCode===229||event.altKey||event.metaKey)return
  if(event.shiftKey||event.ctrlKey!==(submitMode==='ctrl')){
    if(!multiline)event.preventDefault()
    return
  }
  event.preventDefault()
  event.stopPropagation()
  if(event.repeat||busy||form.closest('[hidden],[inert]'))return
  const submit=Array.from(form.elements).find(control=>control.type==='submit'&&
    !control.matches(':disabled')&&control.getClientRects().length)
  if(submit)form.requestSubmit(submit)
}
document.addEventListener('keydown',event=>{
  const field=event.target
  if(!submitForms.includes(field.form?.id)||field.readOnly||field.disabled||
    !field.matches('textarea,input:not([type]),input:is([type=text],[type=url],[type=number],[type=email])'))return
  // The inline agent registration fields have their own action inside the issue form.
  if(submitMode!=='standard'&&field.closest('#issueAgents')){
    if(event.key==='Enter'&&!event.isComposing&&event.keyCode!==229)event.preventDefault()
    return
  }
  handleSubmitKey(event,field.form,field.tagName==='TEXTAREA')
})
