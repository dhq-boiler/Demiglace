'use strict'
;(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const title=t('変更申請','Changes')
  const phases={requested:t('変更承認待ち','Awaiting approval'),approved:t('公開判断待ち','Awaiting go decision'),
    authorized:t('適用結果待ち','Awaiting application result'),applied:t('適用済み・確認待ち','Applied · needs confirmation'),
    failed:t('適用失敗・確認待ち','Failed · needs confirmation'),rolledBack:t('切り戻し・確認待ち','Rolled back · needs confirmation'),
    confirmed:t('適用確認済み','Application confirmed'),rollbackConfirmed:t('切り戻し確認済み','Rollback confirmed'),
    failureConfirmed:t('失敗後の確認済み','Failure checked'),deferred:t('見送り','Deferred')}
  const labels={request:t('変更を申請','Request change'),revise:t('改訂して再申請','Revise and resubmit'),
    approve:t('変更の承認を記録','Record change approval'),authorize:t('公開可の判断を記録','Record go decision'),
    apply:t('適用結果を記録','Record application'),fail:t('適用失敗を記録','Record failure'),
    rollback:t('切り戻し結果を記録','Record rollback'),defer:t('見送りを記録','Record deferral'),
    confirm:t('運用確認を記録','Record operations check')}
  const notes={verification:t('検証結果と根拠','Verification and evidence'),notify:t('周知先（チーム名）','Notify teams'),
    rollbackIf:t('切り戻し条件','Rollback conditions'),rollbackHow:t('切り戻し手順','Rollback steps'),check:t('運用時の確認箇所','What to check')}
  const checks={...notes,version:t('課題の予定版と不一致','Issue target differs'),
    build:t('同じ成果物のCI結果を選択','Choose a CI run for this artifact'),failed:t('選択したCIが未合格','CI has not passed'),
    issueChanged:t('課題の版が変更済み','Issue revision changed'),releaseChanged:t('公開版台帳が更新済み','Release ledger changed'),
    lostBuild:t('CIの照合が必要','Recheck CI access'),lostExplanation:t('説明元の文書が改版済み','Explanation source changed'),
    lostOperator:t('担当者の再確認が必要','Recheck responder'),lostApproval:t('承認者の権限が変更済み','Approval expired'),
    lostAuthorization:t('公開判断後にメンバー設定が変更済み','Project membership changed after authorization')}
  const tone=s=>['confirmed','rollbackConfirmed'].includes(s)?'restored':['failed','failureConfirmed','deferred'].includes(s)?'major':'active'
  const missing=t('未記入','Missing')
  const feature=t('記録専用です。ここでは配布・切り戻し・外部への通知は実行しません。','Records only. Deployment, rollback and team notifications happen outside Demiglace.')
  function link(number){
    const a=node('a','CHG-'+number)
    a.href=projectPath('operations','changes-'+number)
    a.onclick=navigateTo('operations',a.href)
    return a
  }
  function index(parent,h,data){
    const line=node('div','','opsLine')
    line.append(node('h3',title),h.button(t('更新','Refresh'),()=>h.open('changes')))
    if(data.canWrite)line.append(h.button(labels.request,()=>planForm(parent,h,data),true))
    parent.replaceChildren(line,node('p',feature,'opsHint'))
    if(!data.items.length){parent.append(node('p',t('変更申請はありません。','No changes yet.')));return}
    const tools=node('div','','opsTools')
    const search=h.field(tools,t('変更番号・サービス・環境・版','Number, service, environment or version'),'changeQuery','search',{optional:true})
    const filter=h.field(tools,t('状態','State'),'changeState','select',{values:{all:t('すべて','All'),...phases}})
    const list=node('div','','opsBody')
    const draw=()=>{
      list.replaceChildren()
      for(const x of data.items){
        if(filter.value!=='all'&&filter.value!==x.state)continue
        const name=x.service+' · '+x.environment+' · '+x.version
        if(!('CHG-'+x.number+' '+name).toLowerCase().includes(search.value.trim().toLowerCase()))continue
        const a=link(x.number)
        a.className='opsIncident opsChangeCard'
        const details=node('span')
        details.append(node('strong',name),node('small','#'+x.issue+' · '+h.date(x.scheduled)+' · '+(x.owner||missing)))
        a.append(details,h.badge(phases[x.state],tone(x.state)))
        list.append(a)
      }
      if(!list.childElementCount)list.append(node('p',t('条件に合う変更申請はありません。','No matching changes.')))
    }
    search.oninput=filter.onchange=draw
    parent.append(tools,list)
    draw()
  }
  function planForm(parent,h,data,record=null){
    const plan=record?.plan||{}
    const form=node('form','','opsForm')
    const exit=()=>record?h.open('changes-'+record.number):index(parent,h,data)
    const action=record?'revise':'request'
    const heading=node('h3',labels[action],'opsWide')
    heading.tabIndex=-1
    form.append(heading,node('p',feature,'opsWide opsHint'))
    const field=(name,label,type='text',opts={})=>h.field(form,label,name,type,{value:plan[name],...opts})
    field('service',t('サービス','Service'),'text',{limit:100})
    field('environment',t('対象環境','Environment'),'text',{limit:100})
    const issue=field('issue',t('対象の課題番号','Issue number'),'number')
    issue.min=1
    const tag=field('version',t('対象版','Target version'),'text',{limit:100})
    let ref=null,serial=0
    const source=node('div','','opsLine opsWide')
    const status=node('strong')
    status.setAttribute('role','status')
    const runs=node('div','','opsWide')
    const reset=()=>{
      serial++
      runs.replaceChildren()
      status.textContent=''
      ref=null
    }
    const lookup=h.button(t('課題・公開版・CIを照合','Check issue, release and CI'),async()=>{
      if(!issue.reportValidity()||!tag.reportValidity())return
      reset()
      const request=serial
      status.textContent=t('照合中…','Checking…')
      try{
        const r=await h.api('/changes/source/'+issue.value+'?version='+encodeURIComponent(tag.value.trim()))
        if(request!==serial||!h.valid())return
        ref=r
        status.textContent='#'+r.number+' · v'+r.revision+' · '+r.title+
          (r.targetVersion?' · '+t('課題の予定版 ','Issue target ')+r.targetVersion:'')
        if(r.release){
          const values={'':t('CIを選択','Choose a CI run')}
          for(const ci of r.runs)values[ci.id]=ci.run+' · '+ci.outcome+' · '+ci.passed+' / '+ci.failed+' · '+ci.commit.slice(0,10)
          h.field(runs,t('公開版台帳と一致 · 検証に使うCI','Release matched · CI evidence'),'build','select',
            {optional:true,values,value:plan.build||''})
        }else runs.append(node('small',t('公開版台帳との関連なし。検証結果と根拠を記入してください。','No ledger entry. Include verification evidence below.')))
      }catch(err){if(request===serial&&h.valid())status.textContent=h.failure(err)}
    })
    lookup.classList.add('opsSource')
    issue.oninput=tag.oninput=reset
    source.append(lookup,status)
    form.append(source,runs)
    field('owner',t('運用担当','Responder'),'select',{values:h.owners(data.operators),value:plan.owner||data.viewer})
    const time=plan.scheduled?new Date(plan.scheduled):null
    field('scheduled',t('実施予定（現地時刻）','Scheduled time (local)'),'datetime-local',
      {value:time?new Date(time.getTime()-time.getTimezoneOffset()*60000).toISOString().slice(0,16):''})
    field('reason',t('変更理由','Reason for change'),'textarea')
    field('impact',t('挙動の変化・影響','Change in behavior and impact'),'textarea')
    form.append(node('p',t('以下の5項目は申請後も追記できます。そろうまで承認できません。','You can complete these five fields later. All five are required for approval.'),'opsWide'))
    for(const [k,v] of Object.entries(notes))field(k,v,'textarea',{optional:true,wide:k==='check'})
    field('proposal',t('説明元の文書発議番号（任意）','Document proposal number (optional)'),'number',{optional:true}).min=1
    field('explanation',t('説明担当AIの回答番号（任意）','Code explanation number (optional)'),'number',{optional:true}).min=1
    form.append(node('small',t('説明を引用するときは現行承認版の発議番号と回答番号を両方入力します。','To cite an explanation, supply both numbers from the current approved proposal.'),'opsWide'))
    field('basis',t('今回の申請・改訂の根拠','Basis for this submission'),'textarea',{wide:true})
    h.submit(form,h.version,async(f,requestId)=>{
      if(!ref||!!f.proposal!==!!f.explanation){
        form.querySelector('button.primary').disabled=false
        form.querySelector('[role=alert]').textContent=!ref?t('課題・公開版・CIを照合してください。','Check the issue, release and CI first.'):
          t('発議番号と回答番号は両方必要です。','Enter both numbers.')
        moveFocus(!ref?lookup:form.elements.namedItem('proposal'))
        return
      }
      const {basis,...fields}=f
      const payload={...fields,issue:ref.number,issueRevision:ref.revision,scheduled:new Date(f.scheduled).toISOString(),
        build:f.build||null,proposal:Number(f.proposal)||null,explanation:Number(f.explanation)||null}
      const saved=await h.api('/changes'+(record?'/'+record.number:''),'POST',{
        requestId,action,plan:payload,basis,revision:record?.revision||0})
      if(h.valid())record?await h.open('changes-'+record.number):h.navigate('changes-'+saved.number)
    },labels[action])
    form.append(h.button(t('キャンセル','Cancel'),exit))
    parent.replaceChildren(form)
    moveFocus(heading)
  }
  function detail(parent,h,data,x){
    const plan=x.plan
    const line=node('div','','opsLine')
    line.append(h.button(t('← 変更申請一覧','← All changes'),()=>h.navigate('changes')),
      node('small','CHG-'+x.number+' · '+t('申請第','Edition ')+x.edition+t('版','')))
    const summary=node('section','','opsCard opsChange')
    const caption=node('div','','opsLine')
    caption.append(node('h3',plan.service+' · '+plan.environment+' · '+plan.version),h.badge(phases[x.state],tone(x.state)))
    const observed=x.steps.at(-1)?.observed
    const issue=h.issueLink(plan.issue)
    issue.textContent+=' · v'+plan.issueRevision+' · '+x.title
    summary.append(caption)
    h.facts(summary,[[t('申請した版','Requested version'),plan.version],
      [t('実際に確認した版','Observed version'),observed||t('未記録','Not recorded')],
      [t('関連課題（現在の件名）','Issue (current title)'),issue],[t('実施予定','Scheduled'),h.date(plan.scheduled)],
      [t('担当','Responder'),x.owner||missing],[t('変更理由','Reason'),plan.reason],[t('影響','Impact'),plan.impact],
      ...Object.entries(notes).map(([key,label])=>[label,plan[key]||missing])])
    parent.replaceChildren(line,summary)
    if(x.ledger||x.ci){
      const source=node('section','','opsCard')
      source.append(node('h4',t('公開版台帳とCI','Release and CI')))
      if(x.ledger)source.append(node('p',x.ledger.tag+' · '+h.date(x.ledger.at)),node('code',x.ledger.artifact))
      if(x.ci)source.append(node('p',x.ci.run+' · '+x.ci.outcome+' · '+x.ci.passed+' / '+x.ci.failed),
        node('code',x.ci.commit),node('code',x.ci.logDigest))
      parent.append(source)
    }
    const advice=node('section','','opsCard opsReadiness')
    advice.append(node('h4',t('リリース管理AI · 確認事項','Release assistant · checks')))
    if(x.issues.length){
      const list=node('ul')
      for(const reason of x.issues)list.append(node('li',checks[reason]||reason))
      advice.append(node('strong',x.stale?t('参照元か権限に変更あり。過去の判断は流用できません。','Source or permission changed. Prior decisions cannot be reused.'):
        t('確認が必要な項目','Items to review')),list)
    }else advice.append(node('p',t('必要な記録がそろっています。内容の妥当性は担当者が確認してください。','Required records present. A person must check their accuracy.')))
    const explain=node('section','','opsCard opsExplanation')
    explain.append(node('h4',t('運用への引き継ぎ','Operations handoff')))
    if(x.explanation){
      const e=x.explanation
      explain.append(node('strong',t('説明担当AI ','Explainer ')+e.agent+' · '+e.source),
        node('p',t('文書発議 ','Proposal ')+plan.proposal+' · '+t('回答 ','Answer ')+plan.explanation),node('p',e.summary))
      const list=node('ul')
      for(const s of e.steps)list.append(node('li','L'+s.line+'　'+s.text))
      explain.append(list)
      h.facts(explain,[[t('確認事項','Check'),e.question+'　'+e.answer+(e.testLine?' · test L'+e.testLine:'')],
        [t('反例','Counterexample'),e.counterexample],[t('限界','Limits'),e.limits]])
    }else explain.append(node('p',t('現行の説明担当AIの回答は関連付けられていません。','No current code explanation linked.')))
    if(x.explanation)explain.append(node('p',t('申請者が指定した説明です。対象の成果物と引用元を照合してください。','The requester linked this explanation. Compare the cited source with the intended build.'),'opsHint'))
    h.facts(explain,[[t('申請した挙動の変化','Expected change'),plan.impact],
      [t('運用時の確認箇所','Plan checks'),plan.check||missing],[t('切り戻し判断の目安','Rollback trigger'),plan.rollbackIf||missing]])
    parent.append(advice,explain)
    if(x.incidents.length){
      const incidents=node('section','','opsCard')
      incidents.append(node('h4',t('関連する障害','Related incidents')))
      for(const row of x.incidents){
        const a=node('a','INC-'+row.number+' · '+row.service+' · '+row.environment+' · '+(row.version||missing))
        a.href=projectPath('operations',row.number)
        a.onclick=navigateTo('operations',a.href)
        incidents.append(a)
      }
      parent.append(incidents)
    }
    if(x.actions.length){
      const form=node('form','','opsForm opsDecision')
      const values=Object.fromEntries(x.actions.filter(k=>k!=='revise').map(k=>[k,labels[k]]))
      const op=h.field(form,t('記録する判断・結果','Decision or result'),'action','select',{values:{'':t('選択してください','Choose an action'),...values}})
      const observed=h.field(form,t('実際に確認した版','Observed version'),'observed','text',{limit:100})
      const show=()=>{
        const needs=['apply','rollback','fail','confirm'].includes(op.value)
        observed.disabled=observed.parentElement.hidden=!needs
        observed.value=''
      }
      op.onchange=show
      show()
      h.field(form,t('理由・確認した根拠','Reason and evidence'),'basis','textarea',{wide:true})
      form.append(node('small',feature,'opsWide'))
      h.submit(form,h.version,async(f,requestId)=>{
        await h.api('/changes/'+x.number,'POST',{...f,requestId,revision:x.revision})
        if(h.valid())await h.open('changes-'+x.number)
      },t('記録を保存','Save record'))
      if(x.actions.includes('revise'))form.append(h.button(labels.revise,()=>planForm(parent,h,data,x)))
      parent.append(form)
    }
    const events=node('ol','','opsEvents opsDecisions')
    for(const step of x.steps){
      const row=node('li')
      row.append(node('strong',labels[step.action]+' · '+t('申請第','Edition ')+step.edition+t('版','')),
        node('small',h.date(step.at)+' · '+step.actor),node('p',step.basis))
      if(step.observed)row.append(node('p',t('確認した版　','Observed · ')+step.observed))
      if(step.plan){
        const v=step.plan,d=node('details')
        d.append(node('summary',v.service+' · '+v.environment+' · '+v.version))
        h.facts(d,[[t('課題','Issue'),'#'+v.issue+' · v'+v.issueRevision],[t('予定','Scheduled'),h.date(v.scheduled)],
          [t('理由','Reason'),v.reason],[t('影響','Impact'),v.impact],...Object.entries(notes).map(([k,label])=>[label,v[k]||missing])])
        row.append(d)
      }
      events.append(row)
    }
    parent.append(node('h3',t('申請と判断の履歴','Change history')),events)
  }
  operationsDesk.register('changes',title,async(parent,h,n)=>{
    const data=await h.api('/changes')
    if(!h.valid())return
    if(!n)return index(parent,h,data)
    const record=await h.api('/changes/'+n)
    if(h.valid())detail(parent,h,data,record)
  })
  operationsDesk.extend((parent,{item},h)=>{
    if(!item.version)return
    const links=node('details','','opsCard opsReleaseRefs')
    const body=node('div','','opsBody')
    links.append(node('summary',t('同じ対象版の変更申請','Changes for the same version')),body)
    links.ontoggle=async()=>{
      if(!links.open)return
      try{
        const records=await h.api('/changes')
        if(!h.valid()||!links.open)return
        body.replaceChildren()
        for(const row of records.items){
          if(row.service!==item.service||row.environment!==item.environment||row.version!==item.version)continue
          const a=link(row.number)
          a.textContent+=' · '+phases[row.state]+' · '+row.version
          body.append(a)
        }
        if(!body.childElementCount)body.append(node('p',t('該当する変更申請はありません。','No matching changes.')))
      }catch(e){if(h.valid())body.replaceChildren(node('p',h.failure(e)))}
    }
    parent.append(links)
  })
})()
