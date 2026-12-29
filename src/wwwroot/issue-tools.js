'use strict'
function resetIssueTools(show=false){
  for(const panel of document.querySelectorAll('details.issueTool')){
    panel.hidden=!show
    panel.open=false
    panel.lastElementChild.replaceChildren()
    panel.querySelector('[role=status]').textContent=''
    panel.sequence=(panel.sequence||0)+1
  }
}
function issueTool(panelId,route,render){
  const panel=el(panelId),root=panel.lastElementChild,status=panel.querySelector('[role=status]')
  panel.ontoggle=()=>{if(panel.open&&current)run(()=>refresh())}
  async function refresh(suffix='',body,method=body?'POST':'GET'){
    const url=issueRoot()+'/'+current.id+'/'+route,seq=++panel.sequence
    status.textContent=dgText('確認中…')
    try{
      const data=await api(url+suffix,method,body)
      if(seq!==panel.sequence||!current||url!==issueRoot()+'/'+current.id+'/'+route)return
      root.replaceChildren()
      const add=policyElement
      const button=(host,text,fn)=>{
        const b=add(host,'button',text)
        b.type='button'
        b.onclick=()=>run(async()=>{
          if(seq!==panel.sequence||b.disabled)return
          b.disabled=true
          try{await fn()}finally{b.disabled=false}
        })
        return b
      }
      status.textContent=''
      render({data,root,status,refresh,button,add})
      button(root,dgText('最新の状態に更新'),()=>refresh())
    }catch(e){
      if(panel.sequence===seq){
        panel.sequence--
        status.textContent=dgText('未確認。権限・版と入力を確認してから開き直してください。')
      }
      throw e
    }
  }
}
function toolField(host,label,options,value=''){
  const wrap=policyElement(host,'label',label)
  const input=policyElement(wrap,options?'select':'textarea','')
  if(options)for(const [key,name] of Object.entries(options))input.add(new Option(name,key))
  else input.maxLength=500
  if(value)input.value=value
  return input
}
