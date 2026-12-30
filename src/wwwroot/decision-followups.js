'use strict'
const decisionFollowups=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const states={
    queued:['AIの受付待ち','Queued for AI'],
    claimed:['送信前の確認中','Checking permission'],
    planning:['AIが作業内容を整理中','Planning'],
    tagging:['初回タグ待ち','Waiting for initial tags'],
    reported:['着手・初動計画を登録済み','Started · plan recorded'],
    held:['保留','On hold'],
    unnecessary:['後続作業なし','No follow-up needed'],
    cancelled:['自動処理を取消済み','Automation cancelled']
  }
  const reasons={
    revoked:['担当経路または権限が変わりました。','The assignment path or permissions changed.'],
    stopped:['自動処理が停止されました。','Automation was stopped.'],
    expired:['許可の有効期限が切れました。','Authorization expired.'],
    changed:['対象の版、権限または課題が変わりました。','The source revision, access or issue changed.'],
    failed:['AIから有効な結果を取得できませんでした。','The AI did not return a valid result.'],
    interrupted:['送信結果を確認できませんでした。','The outcome of the request is unknown.'],
    unsafe:['安全検査を通過しませんでした。','The safety check did not pass.'],
    uncertain:['AIが次の作業を特定できませんでした。','The AI could not identify a clear next step.']
  }

  function permission(host,info,action){
    const offer=info?.offers?.find(o=>o.action===action)
    if(!offer){
      if(info?.offers)host.append(node('p',t('この内容・権限・設定では自動起票を利用できません。決定だけ確定できます。',
        'Automatic follow-up is unavailable for this content, role or configuration. You can still confirm the decision.'),'followupMuted'))
      return ()=>undefined
    }
    const panel=node('div','','followupConsent')
    const label=node('label'),check=document.createElement('input')
    check.type='checkbox'
    check.autocomplete='off'
    check.className='allowFollowup'
    label.append(check,node('strong',t('この決定だけ、AIによる後続課題の起票と着手を許可する',
      'Allow AI to create and start a follow-up issue for this decision only')))
    const preview=node('dl','','followupPreview')
    const choice=offer.input.kind==='choice'
    const path=offer.first===offer.builder?offer.builder:offer.first+' → '+offer.builder
    for(const [key,value] of [
      [choice?t('議題','Question'):t('対象版','Versions'),offer.input.subject],
      [choice?t('選定内容','Selection'):t('発議理由','Proposal reason'),offer.input.result]
    ])preview.append(node('dt',key),node('dd',value))
    panel.append(label,node('p',t('確定時に決定の種類と次の2項目を既存契約のCodexへ1回送信します。文書や元の課題の本文は送りません。',
      'On confirmation, only these two fields and the decision type go to Codex once under the existing subscription. Document and source issue bodies stay private.')),
      preview,node('p',t('担当経路　','Assignment　')+path,'followupPath'),
      node('p',t('プロジェクト内に作業課題を最大1件起票し、初回タグ付け後に着手して計画と検証方法を記録します。公開・コード変更・完了は行いません。',
        'Creates at most one members-only task. After initial tagging, the AI starts it and records a plan and checks. No publishing, code changes or issue closure.')))
    if(offer.autoTags)panel.append(node('p',t('新しい課題の件名・本文・種別とタグ候補は、設定済みの初回タグ分類にも使います。',
      'The existing tagging AI also receives the new title, description, type and tag candidates.')))
    host.append(panel)
    return ()=>check.checked?{allow:true,preview:offer.preview}:undefined
  }

  function link(text,url){
    const a=node('a',text)
    a.href=url
    return a
  }
  function render(job,{source=false,task=true,cancel=false}={}){
    const row=node('div','','followupRow')
    row.dataset.state=job.state
    if(job.request)row.dataset.request=job.request
    if(source&&job.canVisit){
      const docs=job.kind==='documents'
      const path={requirements:'specDoc',basic:'basicDoc',detailed:'detailDoc'}[job.document]||'specDoc'
      row.append(link((docs?t('文書発議 #','Proposal #'):t('意思決定 #','Decision #'))+job.source,
        docs?projectPath(path)+'#history/'+job.source:projectPath('decisions',job.source)))
    }
    const status=node('strong',t(...(states[job.state]||states.held)),'followupState')
    row.append(status,node('span',job.builder,'followupAgent'))
    if(task&&job.number)row.append(link(t('課題 #','Issue #')+job.number+' →',projectPath('issues')+'/'+job.number+'/timeline'))
    if(job.updated)row.append(node('small',localDate(job.updated)))
    if(cancel&&job.canCancel){
      const project=selected
      const stop=button(t('自動処理を取り消す','Cancel automation'),()=>run(async()=>{
        if(selected!==project||!row.isConnected||!confirm(t('この決定の自動処理を取り消しますか？ 送信済みの情報と作成済みの課題は残り、再送は行いません。',
          'Cancel this follow-up? Data already sent and issues already created will remain. It will not be retried.')))return
        const result=await api('/'+project+'/decision-followups/'+job.request+'/cancel','POST',{})
        if(selected!==project)return
        if(page==='decisions')await refreshDashboard()
        else if(row.isConnected)row.replaceWith(render(result))
        return t('後続作業の自動処理を取り消しました。','Follow-up cancelled.')
      }))
      stop.type='button'
      row.append(stop)
    }
    if(job.state==='held'){
      const why=reasons[job.reason]
      row.append(node('p',(why?t(...why)+' ':'')+t('自動再送はありません。決定と課題を確認して手動で引き継いでください。',
        'No automatic retry. Check the decision and issue before continuing manually.'),'followupHint'))
    }else if(job.state==='tagging')row.append(node('p',t('初回タグが付くまでは未対応のままです。','This issue stays open until it has initial tags.'),'followupHint'))
    if(job.expires)row.append(node('small',t('期限　','Expires　')+localDate(job.expires),'followupHint'))
    return row
  }
  function history(jobs){
    const host=el('decisionFollowups')
    host.replaceChildren()
    host.hidden=!jobs?.length
    if(host.hidden)return
    const active=jobs.filter(j=>j.canCancel)
    const completed=jobs.filter(j=>!j.canCancel)
    host.append(node('h3',t('許可した後続作業','Authorized follow-ups')))
    for(const job of active)host.append(render(job,{source:true,cancel:true}))
    if(completed.length){
      const past=node('details')
      past.append(node('summary',t('処理履歴','Recent activity')+' ('+completed.length+')'))
      for(const job of completed)past.append(render(job,{source:true}))
      host.append(past)
    }
  }
  function timeline(job){
    const box=el('followupOrigin')
    const key=JSON.stringify([selected,job])
    if(box.dataset.key===key)return
    box.dataset.key=key
    box.hidden=!job
    box.replaceChildren()
    if(job)box.append(node('strong',t('決定から作成した後続課題','Created from a decision')),render(job,{source:true,task:false}))
  }
  return {permission,render,history,timeline}
})()
