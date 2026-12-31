'use strict'
const linkedIncidents=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const roles={investigate:t('原因調査','Investigation'),correct:t('恒久対策','Permanent fix')}
  const actions={create:t('起票','Created'),link:t('関連付け','Linked'),remove:t('解除','Unlinked')}
  const phase={reported:t('検知','Detected'),active:t('対応中','Responding'),mitigated:t('暫定復旧','Mitigated'),
    restored:t('復旧確認済み','Recovery confirmed')}
  const review={pending:t('検証待ち','Queued'),running:t('検証中','Checking'),expired:t('期限切れ','Expired'),
    cancelled:t('取消し','Cancelled'),outdated:t('旧版','Outdated'),returned:t('差し戻し','Returned'),accepted:t('受入れ済み','Accepted'),
    answered:t('判定済み','Checked'),none:t('検証なし','No review'),pass:t('合格','Pass'),fail:t('不合格','Fail'),inconclusive:t('判定不能','Inconclusive')}
  function historyLog(rows){
    const history=node('details','','opsWorkHistory')
    history.append(node('summary',t('関連の履歴','Link history')+' · '+rows.length))
    const list=node('ol')
    for(const r of rows){
      const li=node('li')
      li.append(node('strong','INC-'+r.incident+' · #'+r.number+' · '+roles[r.role]+' · '+actions[r.action]),
        node('small',new Date(r.at).toLocaleString()+' · '+r.author),node('p',r.reason))
      list.append(li)
    }
    history.append(list)
    return history
  }
  let serial=0
  function bind(data){
    const host=el('incidentLinks'),id=data?.item?.id,proj=selected,gen=++serial
    host.replaceChildren()
    host.open=false
    host.hidden=!data?.hasIncidents
    host.ontoggle=null
    if(host.hidden)return
    const content=node('div','','opsBody')
    host.append(node('summary',t('関連する障害と調査記録','Incidents and investigation history')),content)
    host.ontoggle=async()=>{
      if(!host.open)return
      content.replaceChildren(node('p',t('読み込み中…','Loading…')))
      const live=()=>gen===serial&&proj===selected&&id===current?.id&&host.open
      try{
        const result=await api('/'+proj+'/operations/issues/'+id)
        if(!live())return
        content.replaceChildren()
        for(const x of result.items){
          const card=node('div','','opsWorkItem')
          const a=node('a','INC-'+x.number+'　'+x.service+' · '+x.environment+' · '+(x.version||t('発生版不明','Unknown version')))
          a.href=projectPath('operations',x.number)
          a.onclick=navigateTo('operations',a.href)
          card.append(a,node('span',roles[x.role]+' · '+phase[x.state]+' · '+x.assignee))
          card.append(node('p',t('再現条件　','Conditions · ')+(x.conditions||t('未記録','Unknown'))))
          card.append(node('small',t('障害の詳細で対応履歴と閲覧可能な証跡を確認できます。','Open the incident to review actions and available evidence.')))
          content.append(card)
        }
        if(!result.items.length)content.append(node('p',t('現在の関連はありません。','No active links.')))
        content.append(historyLog(result.history))
      }catch{if(live())content.replaceChildren(node('p',t('取得できません。開き直してください。','Close and reopen to retry.')))}
    }
  }
  function workItem(h,work,role){
    const box=node('div','','opsWorkItem')
    const target=h.issueLink(work.number)
    target.textContent+='　'+work.title
    const outcome=work.outcome?' · '+review[work.outcome]+' (v'+work.verifiedRevision+')':''
    const state=states[work.state]||work.label
    const due=work.remainingHours==null?t('未入力','Unknown'):work.remainingHours+'h'
    box.append(node('strong',roles[role]),target,h.badge(state,work.end?'restored':'active'),
      node('span',t('担当　','Assignee · ')+(work.assignee||t('未割当','Unassigned'))+
        (work.implementer?' ／ '+t('実装　','Implementation · ')+work.implementer:'')),
      node('span',t('残工数　','Remaining · ')+due+' ／ '+t('修正予定版　','Target · ')+(work.targetVersion||t('未定','Not set'))),
      node('span',t('要件適合チェック　','Requirements check · ')+(review[work.review]||work.review)+outcome))
    return box
  }
  function edit(h,host,ctx,row=null){
    const {data,path,item}=ctx
    const form=node('form','','opsForm')
    const prompt=t('条件や根拠はプロジェクト内だけに記録します。秘密・連絡先は含めないでください。','Conditions and reasons stay in this project. Omit credentials and contacts.')
    let subject=null,action,role,details,search
    if(row){
      form.append(node('strong',t('関連を解除　#','Unlink #')+row.work.number+' · '+roles[row.role],'opsWide'))
      subject=row.work
    }else{
      action=h.field(form,t('関連の作り方','Link method'),'workAction','select',{values:{link:t('既存の課題を選択','Link existing'),create:t('新しく起票','Create issue')}})
      role=h.field(form,t('目的','Purpose'),'workRole','select',{values:roles})
      search=node('div','','opsBody opsWide')
      const no=h.field(search,t('このプロジェクトの課題番号','Issue number in this project'),'workIssue','number')
      no.min=1
      const preview=node('div')
      const find=h.button(t('課題を確認','Check issue'),async()=>{
        if(!no.reportValidity())return
        const value=no.value
        const chosen=role.value
        subject=null
        find.disabled=true
        try{
          const w=await h.api(path+'?lookup='+encodeURIComponent(value))
          if(h.valid()&&no.value===value&&role.value===chosen&&action.value==='link'){
            subject=w
            preview.replaceChildren(workItem(h,w,chosen))
          }
        }catch(e){if(h.valid())preview.replaceChildren(node('span',h.failure(e)))}
        finally{find.disabled=false}
      })
      find.classList.add('opsLookup')
      no.oninput=role.onchange=()=>{subject=null;preview.replaceChildren()}
      search.append(find,preview)
      details=node('div','','opsBody opsWide')
      h.field(details,t('課題の件名','Issue title'),'workTitle','text',{limit:160})
      h.field(details,t('修正予定版（任意）','Target version (optional)'),'workTarget','text',{limit:100,optional:true})
      if(data.canPublish)h.field(details,t('課題の公開範囲','Issue visibility'),'workAudience','select',{values:{public:t('一般公開','Public'),project:t('プロジェクト内','Project only')}})
      else details.append(node('p',t('新しい課題はプロジェクト内に限定されます。','New issues stay in this project.')))
      const refresh=()=>{
        subject=null
        preview.replaceChildren()
        for(const [section,hidden] of [[search,action.value!=='link'],[details,action.value!=='create']]){
          section.hidden=hidden
          for(const control of section.querySelectorAll('input,select,button'))control.disabled=hidden
        }
      }
      action.onchange=refresh
      refresh()
      form.append(search,details)
      h.field(form,t('再現条件（任意）','Reproduction conditions (optional)'),'workSteps','textarea',{limit:1200,wide:true,optional:true})
    }
    form.append(node('small',prompt,'opsWide'))
    h.field(form,t('理由','Reason'),'workReason','textarea',{limit:500,wide:true})
    h.submit(form,h.version,async(f,requestId)=>{
      const input={requestId,revision:item.revision,action:row?'remove':f.workAction,role:row?row.role:f.workRole,
        reason:f.workReason,conditions:f.workSteps||null}
      if(input.action==='create'){
        Object.assign(input,{title:f.workTitle,targetVersion:f.workTarget||null,audience:f.workAudience||'project',guestRevision:data.guestRevision})
        if(input.audience==='public'&&!window.confirm(t('この件名の課題を一般公開します。障害情報・理由・再現条件は公開しません。','Publish this issue title? Incident details, reasons and conditions remain private.')+'\n'+input.title)){
          form.querySelector('button.primary').disabled=false
          form.querySelector('[role=alert]').textContent=t('起票を中止しました。','Creation cancelled.')
          return
        }
      }else if(subject)Object.assign(input,{issue:subject.id,issueRevision:subject.revision})
      else{
        form.querySelector('button.primary').disabled=false
        form.querySelector('[role=alert]').textContent=t('先に課題番号を確認してください。','Check the issue number first.')
        return
      }
      await h.api(path,'POST',input)
      if(h.valid())await h.open(item.number)
    },row?t('この関連を解除','Remove link'):t('保存して関連付ける','Save and link'))
    if(row)form.append(h.button(t('キャンセル','Cancel'),()=>edit(h,host,ctx)))
    host.replaceChildren(form)
    if(row)moveFocus(form.querySelector('textarea'))
  }
  operationsDesk.extend((parent,record,h)=>{
    const item=record.item,path='/incidents/'+item.number+'/work'
    const panel=node('details','','opsCard opsWork')
    const content=node('div','','opsBody')
    panel.append(node('summary',t('原因調査と恒久対策','Investigation and permanent fixes')),content)
    parent.append(panel)
    let loaded=false
    panel.ontoggle=async()=>{
      if(!panel.open||loaded||!h.valid())return
      loaded=true
      content.replaceChildren(node('p',t('照合中…','Checking…')))
      try{
        const data=await h.api(path)
        if(!h.valid())return
        if(item.revision!==data.revision)throw Object.assign(new Error(),{status:409})
        const ctx={data,path,item}
        content.replaceChildren()
        const editor=node('div')
        const count=data.items.filter(x=>!x.work.end).length
        if(!data.items.length)content.append(node('p',t('この障害に関連する開発課題はありません。','No development issues linked to this incident.')))
        else content.append(node('p',t('未完了の課題　','Unfinished issues · ')+count+
          t('件。課題の完了と運用担当の復旧確認は別々に記録します。','. Issue completion and operational recovery are tracked separately.'),'opsHint'))
        for(const row of [...data.items].sort((a,b)=>a.work.end-b.work.end)){
          const card=workItem(h,row.work,row.role)
          if(row.conditions)card.append(node('span',t('再現条件　','Conditions · ')+row.conditions))
          if(data.canEdit){
            const unlink=h.button(t('解除の理由を記入','Unlink with reason'),()=>edit(h,editor,ctx,row))
            unlink.setAttribute('aria-label',unlink.textContent+' · #'+row.work.number+' · '+roles[row.role])
            card.append(unlink)
          }
          content.append(card)
        }
        if(data.history.length)content.append(historyLog(data.history))
        if(data.canEdit){
          content.append(editor)
          edit(h,editor,ctx)
        }
      }catch(e){if(h.valid()){loaded=false;content.replaceChildren(node('p',h.failure(e)))}}
    }
  })
  return bind
})()
