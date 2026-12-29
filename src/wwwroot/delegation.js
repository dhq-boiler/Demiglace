'use strict'
function resetDelegation(show=false){
  el('delegationPanel').hidden=!show
  el('delegationPanel').open=false
  el('delegationBody').replaceChildren()
  el('policyStatus').textContent=''
}
const delegationModes={auto:dgText('自律実行可'),ask:dgText('人の承認待ち'),deny:dgText('禁止')}
function policyElement(parent,tag,text){
  const node=document.createElement(tag)
  node.textContent=text
  parent.append(node)
  return node
}
async function loadDelegation(method='GET',body,consent=false){
  const id=current.id, url=issueRoot()+'/'+id+'/delegation'
  const data=await api(url+(consent?'/decision':''),method,body)
  if(current?.id!==id||url!==issueRoot()+'/'+id+'/delegation')return
  const root=el('delegationBody'), add=policyElement
  root.replaceChildren()
  el('policyStatus').textContent=(data.stopped?dgText('緊急停止中 ／ '):'')+dgText('課題 v')+data.revision+dgText(' ／ 監督責任者　')+(data.responsible||dgText('未割当'))
  const assignment=add(root,'section','')
  await showAssignment(assignment,url.slice(0,-'delegation'.length)+'assignment',data)
  const w=data.order
  if(w){
    const box=add(root,'section','')
    add(box,'h4',workStates[w.state]+dgText(' ／ 試行 ')+w.attempts+' / '+w.maxAttempts)
    if(w.stopReason){
      add(box,'p',(stopLabels[w.stopReason]||w.stopReason)+dgText('。未実施の作業と証拠を照合し、停止を確認してから新しい版で再計画してください。'))
    }
    if(data.pending){
      add(box,'p',dgText('次の1回に人の承認が必要です。承認後に実装担当が再取得できます。'))
      add(box,'p',dgText('許可 ')+w.allowed.join('、')+dgText(' ／ 除外 ')+(w.denied.join('、')||dgText('なし')))
      add(box,'p',dgText('上限 ')+w.maxYen+dgText('円・')+w.maxTokens+dgText('トークン ／ 期限 ')+new Date(w.deadline).toLocaleString(dgPreferences.locale))
      if(data.mayApprove){
        const reason=add(add(box,'label',dgText('判断理由')),'input','')
        reason.maxLength=500
        for(const allow of [true,false]){
          const button=add(box,'button',allow?dgText('この試行を承認'):dgText('却下して中止'))
          button.type='button'
          button.onclick=()=>run(async()=>{
            if(!reason.value.trim())throw Error(dgText('理由を入力してください。'))
            if(current?.id===id)await loadDelegation('POST',{order:w.id,version:w.version,revision:data.revision,
              stamp:data.stamp,allow,reason:reason.value},true)
          })
        }
      }
    }
    if(!['submitted','cancelled'].includes(w.state))for(const task of w.tasks.slice(w.done))add(box,'p',dgText('未実施　')+task)
  }
  for(const rule of data.rules){
    const group=add(root,'details','')
    add(group,'summary',rule.label+' ／ '+delegationModes[rule.mode])
    add(group,'p',rule.reason)
    if(rule.locked)continue
    for(const project of [true,false]){
      const line=add(group,'div','')
      line.className='line'
      const value=project?rule.project:rule.local
      const label=add(line,'label',project?dgText('プロジェクト全体'):dgText('この課題'))
      if(!data.manage){add(label,'span',delegationModes[value]);continue}
      const input=add(label,'select','')
      for(const [key,name] of Object.entries(delegationModes)){
        const option=new Option(name,key)
        option.disabled=!project && Object.keys(delegationModes).indexOf(key)<Object.keys(delegationModes).indexOf(rule.project)
        input.add(option)
      }
      input.value=value
      const button=add(line,'button',project?dgText('全体に適用'):dgText('課題に適用'))
      button.type='button'
      button.disabled=true
      input.onchange=()=>{button.disabled=input.value===value}
      button.onclick=()=>run(async()=>{
        if(current?.id!==id)return
        await loadDelegation('PUT',{revision:data.revision,projectRevision:data.stamp.project,localRevision:data.stamp.local,
          project,rule:{operation:rule.operation,environment:rule.environment,mode:input.value}})
        moveFocus(el('policyRefresh'))
        return dgText('委任条件を更新しました。')
      })
    }
  }
  if(data.history?.length){
    const names={queued:dgText('受付'),held:dgText('保留'),approved:dgText('着手承認'),started:dgText('着手'),reported:dgText('報告'),handoff:dgText('担当変更'),project:dgText('全体設定'),issue:dgText('課題設定'),approve:dgText('承認'),reject:dgText('却下'),deny:dgText('禁止'),hold:dgText('保留'),allow:dgText('許可'),resume:dgText('承認後の着手')}
    add(root,'h4',dgText('判断履歴（古い順）'))
    for(const h of data.history){
      const rule=data.rules.find(x=>h.reason.startsWith(x.operation+' / '))
      add(root,'p',new Date(h.at).toLocaleString(dgPreferences.locale)+'　'+(h.by||dgText('失効'))+'　'+names[h.action]+'　'+
        (rule?rule.label+' ／ '+delegationModes[h.reason.split(' / ')[2]]:h.reason))
    }
  }
  if(!matchMedia('(prefers-reduced-motion: reduce)').matches)root.animate([{opacity:0.5},{opacity:1}],{duration:130})
}
el('policyRefresh').onclick=()=>run(()=>loadDelegation())
el('delegationPanel').ontoggle=()=>{if(el('delegationPanel').open&&current)run(()=>loadDelegation())}
