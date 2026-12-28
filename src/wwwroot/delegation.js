'use strict'
function resetDelegation(show=false){
  el('delegationPanel').hidden=!show
  el('delegationPanel').open=false
  el('delegationBody').replaceChildren()
  el('policyStatus').textContent=''
}
const delegationModes={auto:'自律実行可',ask:'人の承認待ち',deny:'禁止'}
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
  el('policyStatus').textContent=(data.stopped?'緊急停止中 ／ ':'')+'課題 v'+data.revision+' ／ 監督責任者　'+(data.responsible||'未割当')
  const assignment=add(root,'section','')
  await showAssignment(assignment,url.slice(0,-'delegation'.length)+'assignment',data)
  const w=data.order
  if(w){
    const box=add(root,'section','')
    add(box,'h4',workStates[w.state]+' ／ 試行 '+w.attempts+' / '+w.maxAttempts)
    if(w.stopReason){
      add(box,'p',(stopLabels[w.stopReason]||w.stopReason)+'。未実施の作業と証拠を照合し、停止を確認してから新しい版で再計画してください。')
    }
    if(data.pending){
      add(box,'p','次の1回に人の承認が必要です。承認後に実装担当が再取得できます。')
      add(box,'p','許可 '+w.allowed.join('、')+' ／ 除外 '+(w.denied.join('、')||'なし'))
      add(box,'p','上限 '+w.maxYen+'円・'+w.maxTokens+'トークン ／ 期限 '+new Date(w.deadline).toLocaleString('ja-JP'))
      if(data.mayApprove){
        const reason=add(add(box,'label','判断理由'),'input','')
        reason.maxLength=500
        for(const allow of [true,false]){
          const button=add(box,'button',allow?'この試行を承認':'却下して中止')
          button.type='button'
          button.onclick=()=>run(async()=>{
            if(!reason.value.trim())throw Error('理由を入力してください。')
            if(current?.id===id)await loadDelegation('POST',{order:w.id,version:w.version,revision:data.revision,
              stamp:data.stamp,allow,reason:reason.value},true)
          })
        }
      }
    }
    if(!['submitted','cancelled'].includes(w.state))for(const task of w.tasks.slice(w.done))add(box,'p','未実施　'+task)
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
      const label=add(line,'label',project?'プロジェクト全体':'この課題')
      if(!data.manage){add(label,'span',delegationModes[value]);continue}
      const input=add(label,'select','')
      for(const [key,name] of Object.entries(delegationModes)){
        const option=new Option(name,key)
        option.disabled=!project && Object.keys(delegationModes).indexOf(key)<Object.keys(delegationModes).indexOf(rule.project)
        input.add(option)
      }
      input.value=value
      const button=add(line,'button',project?'全体に適用':'課題に適用')
      button.type='button'
      button.disabled=true
      input.onchange=()=>{button.disabled=input.value===value}
      button.onclick=()=>run(async()=>{
        if(current?.id!==id)return
        await loadDelegation('PUT',{revision:data.revision,projectRevision:data.stamp.project,localRevision:data.stamp.local,
          project,rule:{operation:rule.operation,environment:rule.environment,mode:input.value}})
        moveFocus(el('policyRefresh'))
        return '委任条件を更新しました。'
      })
    }
  }
  if(data.history?.length){
    const names={queued:'受付',held:'保留',approved:'着手承認',started:'着手',reported:'報告',handoff:'担当変更',project:'全体設定',issue:'課題設定',approve:'承認',reject:'却下',deny:'禁止',hold:'保留',allow:'許可',resume:'承認後の着手'}
    add(root,'h4','判断履歴（古い順）')
    for(const h of data.history){
      const rule=data.rules.find(x=>h.reason.startsWith(x.operation+' / '))
      add(root,'p',new Date(h.at).toLocaleString('ja-JP')+'　'+(h.by||'失効')+'　'+names[h.action]+'　'+
        (rule?rule.label+' ／ '+delegationModes[h.reason.split(' / ')[2]]:h.reason))
    }
  }
  if(!matchMedia('(prefers-reduced-motion: reduce)').matches)root.animate([{opacity:0.5},{opacity:1}],{duration:130})
}
el('policyRefresh').onclick=()=>run(()=>loadDelegation())
el('delegationPanel').ontoggle=()=>{if(el('delegationPanel').open&&current)run(()=>loadDelegation())}
