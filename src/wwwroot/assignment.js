'use strict'
async function showAssignment(root,url,data){
  const add=policyElement
  const job=await api(url)
  if(!root.isConnected)return
  const names={none:dgText('未受付'),queued:dgText('取得待ち'),approved:dgText('承認済み・取得待ち'),held:dgText('保留'),started:dgText('着手済み'),reported:dgText('報告済み')}
  add(root,'h4',dgText('担当AIの着手状況'))
  const reason=job.reason==='初回のタグ付け待ち'?dgText('初回のタグ付け待ち'):postScope.reason(job.reason)
  add(root,'p',(job.name||dgText('AI未指定'))+' ／ '+names[job.state]+(reason?' ／ '+reason:''))
  if(!data.manage)return
  const details=add(root,'details','')
  add(details,'summary',dgText('プロジェクトの担当表を設定'))
  add(details,'p',dgText('管理者が許可した種別と担当だけを受け付けます。「担当課題の自動着手専用」を付けたAIと、着手報告用の実行器が必要です。'))
  const path='/'+selected+'/assignment-routes'
  const {routes,directory,coordinators,candidates}=await api(path)
  if(!root.isConnected)return
  function choose(title,agents,value){
    const sel=add(add(details,'label',title),'select','')
    sel.add(new Option(dgText('割り当てない'),''))
    for(const a of agents){
      const opt=new Option(a.name+' ／ '+a.owner.slice(0,8),a.owner+'/'+a.name)
      opt.selected=a.name===value?.name&&a.owner===value.owner
      sel.add(opt)
    }
    return ()=>agents.find(a=>a.owner+'/'+a.name===sel.value)
  }
  const coordinator=choose(dgText('引き継ぎ元のPMO'),coordinators,routes.pmo)
  const targets=Object.entries(issueTypes).map(([key,name])=>[key,choose(name,candidates,routes.targets[key])])
  add(details,'p',dgText('対象の課題名・本文・期待結果が担当AIに渡ります。保存後の新規登録・担当変更が対象です。既存の課題は個別に確認してください。'))
  const save=add(details,'button',dgText('担当表を保存'))
  save.type='button'
  save.onclick=()=>run(async()=>{
    if(!root.isConnected)return
    const selectedTargets=targets.map(([k,get])=>[k,get()]).filter(([k,v])=>v)
    await api(path,'PUT',{revision:routes.revision,directory,pmo:coordinator()||null,targets:Object.fromEntries(selectedTargets)})
    await loadDelegation()
    return dgText('担当表を更新しました。')
  })
  if(job.canStart&&job.routes===routes.revision&&Object.keys(routes.targets).length){
    const button=add(root,'button',dgText('現在の版を確認して担当AIへの引き継ぎを許可'))
    button.type='button'
    button.onclick=()=>run(async()=>{
      if(!root.isConnected||!discardDraft())return
      const result=await api(url,'POST',{revision:job.revision,routes:job.routes,stamp:job.stamp})
      await openReport(current.id)
      return result.reason||dgText('担当設定を確認してください。')
    })
  }
}
