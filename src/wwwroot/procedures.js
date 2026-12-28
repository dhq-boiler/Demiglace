'use strict'
issueTool('procedurePanel','procedures',({root,data,status,add,button,refresh})=>{
  const {revision,latest,history,live,checks,manage,mapped,stopped}=data
  const labels={approved:'承認済み',running:'実行中',cancelled:'失効',pass:'試験合格',fail:'試験不合格',inconclusive:'判定保留'}
  status.textContent=stopped?'緊急停止中':mapped?'課題 v'+revision+' ／ 合成試験のみ。AI利用、課題完了の許可は含みません。':'判定保留。受入条件の対応を確認してください。'
  for(const item of history){
    const box=add(root,'article','')
    const state=item.report?.outcome||item.state
    const usable=item===history.at(-1)&&live
    add(box,'h4','課題 v'+item.pin.revision+'　'+labels[state]+(usable||item.report?'':'（期限切れ・旧版）'))
    add(box,'p','対象 '+item.pin.target+' ／ 手順 '+item.pin.procedure)
    if(item.report?.reason)add(box,'p',item.report.reason)
    for(const f of item.report?.findings||[])add(box,'p',f.key+'　'+labels[f.status]+'　'+f.evidence)
    if(manage&&usable&&['approved','running'].includes(state)){
      add(box,'code','課題 '+item.issue+' ／ 実行 '+item.id)
      button(box,'実行許可を取り消す',async()=>{
        await api(issueRoot()+'/'+current.id+'/procedures/'+item.id+'/cancel','POST',{})
        await refresh()
      })
    }
  }
  if(!manage||stopped||!mapped||current.resolution||live&&['approved','running'].includes(history.at(-1)?.state))return
  const group=add(root,'fieldset','')
  add(group,'legend','今回だけ許可する受入条件')
  for(const check of checks)add(group,'p',check.key+'　'+check.label)
  function sha(label){
    const input=add(add(group,'label',label),'input','')
    input.maxLength=40
    input.placeholder='40桁のコミットID'
    return input
  }
  const target=sha('製品の対象版'),procedure=sha('手順の承認版')
  add(group,'p','Gitの .demiglace/verification.json と試験コードを確認し、1時間以内に専用ランナーで実行してください。')
  button(group,'確認した手順を1回だけ承認',()=>{
    if(![target,procedure].every(i=>/^[0-9a-f]{40}$/.test(i.value)))throw Error('コミットIDを小文字の40桁で指定してください。')
    return refresh('',{revision,latest,target:target.value,procedure:procedure.value})
  })
})
