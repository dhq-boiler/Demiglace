'use strict'
;(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const title=t('サービスとSLA','Services & SLA')
  const action={
    schedule:t('作業を登録','Scheduled'),assign:t('担当を変更','Reassigned'),retire:t('作業を停止','Retired'),
    missed:t('未実施を記録','Missed'),succeeded:t('成功','Succeeded'),failed:t('失敗','Failed')
  }
  const status={
    pending:t('未実施','Pending'),future:t('次回を待機','Upcoming'),overdue:t('期限超過','Overdue'),
    retired:t('停止済み','Retired'),unknown:t('計測不能','Not measurable'),breach:t('目標超過','Target exceeded'),
    met:t('目標内','Met')
  }
  const stateBadge=(h,state)=>h.badge(status[state]||action[state],({met:'restored',succeeded:'restored',
    breach:'critical',failed:'critical',overdue:'major',missed:'major',unknown:'major',pending:'active'})[state]||'')
  function link(name,path){
    const a=node('a',name)
    a.href=projectPath('operations',path)
    a.onclick=navigateTo('operations',a.href)
    return a
  }
  const label=x=>x.service+' / '+x.environment
  const serviceLink=x=>link(label(x),'services-'+x.number)
  function drawer(parent,text,cls){
    const box=node('details','','opsCard opsDisclosure '+cls)
    box.append(node('summary',text))
    parent.append(box)
    return box
  }
  function numeric(h,form,label,key,min,max,value){
    const input=h.field(form,label,key,'number',{value})
    input.min=min
    input.max=max
    input.step=1
    return input
  }
  function localDate(time){
    if(!time)return ''
    const d=new Date(time)
    return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16)
  }
  function preserveInstant(value,original){
    if(!value)return null
    return original&&value===localDate(original)?original:new Date(value).toISOString()
  }
  async function afterSave(h,service,job){
    if(!h.valid())return
    const key='services-'+service
    await h.open(key)
    if(page!=='operations'||selected!==h.project||route().number!==key)return
    const heading=document.querySelector(job?'#opsRoutine-'+job+' h4':'.opsCurrent h3')
    if(heading){
      moveFocus(heading)
      setNotice(t('記録を保存しました。','Entry saved.'))
    }
  }
  function configForm(host,h,directory,service){
    const x=service?.settings
    const box=drawer(host,x?t('構成・SLAを改訂','Revise configuration and SLA'):t('サービスを登録','Register service'),'opsServiceEdit')
    const form=node('form','','opsForm')
    box.append(form)
    form.append(node('p',t('障害と同じサービス名・環境を使用します。登録後はこの2項目を固定し、改訂の時点から新しい構成を適用します。',
      'Use the exact service and environment from incidents. They stay fixed. New revisions apply from the time of saving.'),'opsWide'))
    h.field(form,t('サービス','Service'),'service','text',{value:x?.service,limit:90}).readOnly=!!x
    h.field(form,t('環境','Environment'),'environment','text',{value:x?.environment,limit:60}).readOnly=!!x
    h.field(form,t('運用チーム','Team'),'team','text',{value:x?.team,limit:70})
    h.field(form,t('稼働版','Running version'),'version','text',{value:x?.version,limit:100})
    const components=h.field(form,t('構成要素と版（1行ごとに 名前 = 版）','Components and versions (one name = version per line)'),
      'components','textarea',{wide:true,value:x?.components.map(c=>c.name+' = '+c.version).join('\n'),limit:6500,placeholder:'API = v2\nWorker = 4.1'})
    components.oninput=()=>components.setCustomValidity('')
    const others=directory.filter(d=>d.number!==service?.number)
    if(others.length){
      const group=node('fieldset','','opsWide opsDeps')
      group.append(node('legend',t('このサービスが依存する先','This service depends on')))
      for(const item of others){
        const field=node('label'),check=node('input')
        check.type='checkbox'
        check.value=item.number
        check.name='dependency'
        check.checked=x?.dependencies.includes(item.number)||false
        field.append(check,node('span',label(item)+' · '+item.version))
        group.append(field)
      }
      form.append(group)
    }
    h.field(form,t('構成台帳の原本（HTTPS・任意）','Configuration register (optional HTTPS link)'),'register','url',
      {optional:true,wide:true,limit:256,value:x?.register,placeholder:'https://inventory.example.org/services/gateway'})
    const goal=x?.target
    form.append(node('h4',t('SLA · 検知からの目標','SLA · targets from detection'),'opsWide'))
    numeric(h,form,t('初動まで（秒）','First response (seconds)'),'responseSeconds',1,31536000,goal?.responseSeconds)
    numeric(h,form,t('復旧確認まで（秒）','Confirmed recovery (seconds)'),'restoreSeconds',1,31536000,goal?.restoreSeconds)
    numeric(h,form,t('計測開始（UTC 時）','Window starts (UTC hour)'),'startHour',0,23,goal?.startHour??0)
    numeric(h,form,t('計測終了（UTC 時）','Window ends (UTC hour)'),'endHour',1,24,goal?.endHour??24)
    h.field(form,t('対象日','Count days'),'weekdays','select',{values:{daily:t('毎日','Daily'),week:t('月〜金','Mon–Fri')},
      value:goal?.weekdays?'week':'daily',wide:true})
    form.append(node('p',t('除外期間は任意です。設定する場合は端末の現地時刻で開始・終了と理由を指定します。',
      'To exclude a period, enter both times in your local time zone and give a reason.'),'opsWide'))
    h.field(form,t('除外開始','Exclude from'),'excludeFrom','datetime-local',{optional:true,value:localDate(goal?.excludeFrom)})
    h.field(form,t('除外終了','Exclude until'),'excludeTo','datetime-local',{optional:true,value:localDate(goal?.excludeTo)})
    h.field(form,t('除外理由','Exclusion reason'),'reason','text',{optional:true,wide:true,limit:240,value:goal?.reason})
    h.field(form,t('登録・改訂の根拠','Basis for the configuration'),'basis','text',{wide:true,limit:400})
    h.submit(form,h.version,async (f,requestId)=>{
      const rows=f.components.trim().split(/\r?\n/).map(line=>line.split('=').map(s=>s.trim()))
      if(rows.length>32||rows.some(parts=>parts.length!==2||parts.some(cell=>!cell))){
        components.setCustomValidity(t('1〜32行で、名前 = 版 を記入してください。','Use 1–32 lines in the form name = version.'))
        components.reportValidity()
        throw {status:400}
      }
      const settings={service:f.service,environment:f.environment,version:f.version,team:f.team,
        components:rows.map(([name,version])=>({name,version})),
        dependencies:new FormData(form).getAll('dependency').map(Number),register:f.register.trim()||null,
        target:{responseSeconds:+f.responseSeconds,restoreSeconds:+f.restoreSeconds,startHour:+f.startHour,endHour:+f.endHour,
          weekdays:f.weekdays==='week',excludeFrom:preserveInstant(f.excludeFrom,goal?.excludeFrom),
          excludeTo:preserveInstant(f.excludeTo,goal?.excludeTo),reason:f.reason.trim()||null}}
      const path='/services'+(service?'/'+service.number:'')
      const result=await h.api(path,'POST',{requestId,revision:service?.revision||0,settings,reason:f.basis})
      if(h.valid())return service?afterSave(h,service.number):h.navigate('services-'+result.number)
    },x?t('新しい版を保存','Save revision'):t('サービスを登録','Register service'))
  }
  function goals(host,h,service,directory){
    const x=service.settings,g=x.target
    const url=x.register?node('a',t('構成台帳を開く ↗','Open configuration register ↗')):null
    if(url){
      url.href=x.register
      url.rel='noopener noreferrer'
      url.referrerPolicy='no-referrer'
      url.target='_blank'
    }
    const deps=node('div','','opsLinks')
    for(const id of x.dependencies){
      const related=directory.find(y=>y.number===id)
      if(related)deps.append(serviceLink(related))
    }
    const secs=t('秒',' s')
    h.facts(host,[
      [t('運用チーム','Team'),x.team],[t('稼働版','Running version'),x.version],
      [t('構成要素','Components'),x.components.map(v=>v.name+' · '+v.version).join('\n')],
      [t('依存先','Dependencies'),deps.childElementCount?deps:t('なし','None')],
      [t('初動 / 復旧目標','Response / recovery'),g.responseSeconds+secs+' / '+g.restoreSeconds+secs],
      [t('計測時間帯','Measurement window'),(g.weekdays?t('月〜金','Mon–Fri'):t('毎日','Daily'))+' '+g.startHour+':00–'+g.endHour+':00 UTC'],
      [t('計測から除外','Exclusions'),g.excludeFrom?h.date(g.excludeFrom)+' – '+h.date(g.excludeTo)+' · '+g.reason:t('なし','None')],
      [t('構成台帳','External register'),url||t('未設定','Not set')],
      [t('適用開始','Effective from'),h.date(service.at)+' · '+service.actor],
      [t('根拠','Basis'),service.reason]
    ])
  }
  function dependencies(host,h,affected,directory){
    const group=node('section','','opsBody opsServiceImpact')
    group.append(node('h4',t('依存関係から見た影響先','Potentially affected services')))
    if(!affected.length)group.append(node('p',t('依存するサービスの登録なし','No dependent services registered')))
    for(const row of affected){
      const direct=row.distance===1,via=directory.find(x=>x.number===row.via)
      const line=node('div','','opsLine')
      line.append(serviceLink(row.service),node('span',row.service.version+' · '+row.service.team),
        h.badge(direct?t('直接','Direct'):t('経由 ','Via ')+(via?label(via):'#'+row.via),direct?'major':''))
      group.append(line)
    }
    host.append(group)
  }
  function result(h,item){
    const area=node('div','','opsMeasure')
    const secs=t('秒',' s')
    const labels=[t('初動','Response'),t('復旧確認','Recovery')]
    for(const [i,x] of [item.response,item.restore].entries()){
      const pair=node('div','','opsMetric')
      pair.append(node('strong',labels[i]),stateBadge(h,x.state))
      if(x.seconds!=null)pair.append(node('span',x.seconds+secs+' / '+x.target+secs))
      if(x.at)pair.append(node('small',h.date(x.at)))
      area.append(pair)
    }
    return area
  }
  function tasksForm(host,h,data){
    const box=drawer(host,t('定期作業を追加','Add recurring task'),'opsRoutineSetup')
    const form=node('form','','opsForm')
    box.append(form)
    h.field(form,t('作業名','Task name'),'name','text',{limit:90})
    h.field(form,t('担当者','Assignee'),'routineOwner','select',{values:h.owners(data.operators)})
    numeric(h,form,t('周期（時間）','Repeat every (hours)'),'everyHours',1,8784,24)
    h.field(form,t('初回期限（現地時刻）','First due (local time)'),'firstDue','datetime-local')
    h.field(form,t('実施手順・成功条件','Procedure and success criteria'),'procedure','textarea',{limit:1200,wide:true})
    form.append(node('p',t('周期は経過時間で数えます。遅れがあっても次の期限はずれません。作業は自動実行されません。',
      'Each deadline follows the original schedule in elapsed hours. Record the result here after performing the task.'),'opsWide'))
    h.submit(form,h.version,async (f,requestId)=>{
      const scheduled=await h.api('/services/'+data.service.number+'/routines','POST',{requestId,serviceRevision:data.service.revision,
        name:f.name,procedure:f.procedure,everyHours:+f.everyHours,firstDue:new Date(f.firstDue).toISOString(),owner:f.routineOwner})
      return afterSave(h,data.service.number,scheduled.number)
    },t('初回の期限を登録','Schedule first deadline'))
  }
  function logActions(parent,h,data,row){
    const job=row.job
    const panel=drawer(parent,t('結果を記録・担当を変更','Record outcome or manage task'),'opsRoutineEdit')
    const form=node('form','','opsForm')
    const choices={}
    if(row.mayReport){
      choices.succeeded=action.succeeded
      choices.failed=action.failed
      if(row.late)choices.missed=action.missed
    }
    const others=data.operators.filter(x=>x.id!==job.owner)
    if(row.mayManage){
      if(others.length)choices.assign=t('担当を変更','Change assignee')
      choices.retire=t('以後の予定を停止','Stop future cycles')
    }
    const field=(label,key,type,opts)=>{
      const control=h.field(form,label,key,type,opts)
      control.id+='-'+job.number
      return control
    }
    const method=field(t('処理','Action'),'outcome','select',{values:choices})
    const member=field(t('次の担当者','Next assignee'),'newOwner','select',{values:h.owners(others)})
    const hint=node('p','','opsWide opsHint')
    form.append(hint)
    field(t('実施内容・判断理由','Result or reason'),'result','textarea',{wide:true})
    const proof=field(t('確認できた事実','Verification evidence'),'proof','textarea',{optional:true})
    const file=field(t('案件内の添付ファイルID','Project attachment ID'),'file','text',{optional:true,limit:36})
    method.onchange=()=>{
      const hasEvidence=['succeeded','failed'].includes(method.value)
      member.disabled=member.parentNode.hidden=method.value!=='assign'
      proof.disabled=proof.parentNode.hidden=file.disabled=file.parentNode.hidden=!hasEvidence
      hint.textContent=hasEvidence?t('事実または添付IDを指定し、表示中の期限1回分を記録します。','Record this deadline with observed evidence or an attachment ID.'):
        method.value==='retire'?t('履歴を残して今後の予定を停止します。取り消しはできません。','Keep history and stop future cycles. This cannot be undone.'):
          method.value==='missed'?t('未実施の理由を残し、期限を1回分進めます。','Give the reason and advance one deadline.'):
            t('次の担当者に現在の期限を引き継ぎます。','Transfer the current deadline to the new assignee.')
    }
    method.onchange()
    h.submit(form,h.version,async(f,requestId)=>{
      if(f.proof!==undefined&&!f.proof.trim()&&!f.file.trim()){
        proof.focus()
        throw {status:400}
      }
      const input={requestId,revision:job.revision,action:f.outcome,result:f.result,owner:f.newOwner||null,
        proof:f.proof?.trim()||null,file:f.file?.trim()||null}
      await h.api('/services/'+data.service.number+'/routines/'+job.number,'POST',input)
      return afterSave(h,data.service.number,job.number)
    },t('記録を保存','Save entry'))
    panel.append(form)
  }
  function routine(host,h,data,row){
    const job=row.job
    const section=node('section','','opsCard opsJob')
    section.id='opsRoutine-'+job.number
    const header=node('div','','opsLine')
    header.append(node('h4',job.name),stateBadge(h,row.state))
    if(row.late)header.append(node('strong',t('超過 ','Behind ')+row.late+t('回',' cycle(s)')))
    if(job.lastResult)header.append(stateBadge(h,job.lastResult))
    section.append(header)
    h.facts(section,[
      [t('担当者','Assignee'),job.assignee+(row.assigned?'':t(' · 担当変更が必要',' · Reassign'))],
      [t('周期','Interval'),job.everyHours+t('時間',' h')],
      [row.state==='retired'?t('停止時の期限','Due when stopped'):t('期限','Due'),h.date(row.due)],
      [t('手順','Procedure'),job.procedure]
    ])
    if(row.mayManage||row.mayReport)logActions(section,h,data,row)
    const panel=drawer(section,t('履歴','History')+' · '+row.events.length,'opsRoutineLog')
    const events=node('ol','','opsEvents')
    for(const x of row.events){
      const li=node('li')
      li.append(node('strong',action[x.action]+' · '+t('構成','Config ')+'v'+x.serviceRevision),
        node('small',h.date(x.at)+' · '+x.actor+' → '+x.assignee),
        node('p',t('期限 ','Due ')+h.date(x.due)+(x.late?t(' · 期限超過',' · Late'):'')))
      if(x.restricted)li.append(node('p',t('この証跡は閲覧できません。','Restricted evidence.')))
      else{
        li.append(node('p',x.result))
        if(x.proof)li.append(node('p',x.proof))
        if(x.file)li.append(h.button(t('証跡を取得','Download evidence'),async()=>{
          try{
            const file=await api('/'+h.project+'/attachments/'+x.file,'GET',undefined,true)
            if(!h.valid())return
            const a=node('a')
            a.download='task-'+job.number+'-'+x.revision+'.bin'
            a.href=URL.createObjectURL(file)
            a.click()
            setTimeout(()=>URL.revokeObjectURL(a.href),1000)
          }catch{if(h.valid())setNotice(t('証跡を取得できません。','Evidence unavailable.'))}
        }))
      }
      events.append(li)
    }
    panel.append(events)
    host.append(section)
  }
  function index(root,h,data){
    const head=node('div','','opsLine'),filters=node('div','','opsTools'),list=node('section','','opsBody opsDirectory')
    head.append(node('h3',title),h.button(t('現在の状況を確認','Refresh status'),()=>h.open('services')))
    root.replaceChildren(head,node('p',t('SLAの要確認件数には、過去30日または未復旧の障害で、目標超過・計測不能のものを含めます。',
      'SLA alerts include overdue, missed or unmeasurable targets on open incidents and detections in the last 30 days.'),'opsHint'))
    if(data.manage)configForm(root,h,data.summaries.map(s=>s.label))
    const teams=[...new Set(data.summaries.map(x=>x.label.team))].sort((a,b)=>a.localeCompare(b))
    const team=h.field(filters,t('チーム','Team'),'teamFilter','select',{optional:true,values:Object.fromEntries([
      ['',t('すべてのチーム','All teams')],...teams.map(v=>[v,v])
    ])})
    const scope=h.field(filters,t('表示','Show'),'taskFilter','select',{values:{
      all:t('すべて','All services'),mine:t('自分の定期作業','My recurring tasks'),attention:t('要確認','Needs attention')}})
    const total=node('p')
    total.setAttribute('role','status')
    const needs=x=>x.late>0||!x.assigned||['failed','missed'].includes(x.lastResult)
    const alert=x=>x.active||x.problems||x.tasks.some(needs)
    function draw(){
      const visible=data.summaries.filter(x=>(!team.value||x.label.team===team.value)&&
        (scope.value==='all'||(scope.value==='mine'?x.tasks.some(y=>y.mine):alert(x))))
      visible.sort((a,b)=>Number(!!alert(b))-Number(!!alert(a))||label(a.label).localeCompare(label(b.label)))
      list.replaceChildren()
      total.textContent=visible.length+t(' サービス · ',' services · ')+h.date(data.at)
      for(const row of visible){
        const group=node('section','','opsCard')
        const line=node('div','','opsLine')
        line.append(serviceLink(row.label),node('strong',row.label.team),node('span',row.label.version))
        const counts=node('div','','opsLine')
        counts.append(h.badge(t('未復旧 ','Unresolved ')+row.active,row.active?'major':''),
          h.badge(t('SLA 要確認 ','SLA alerts ')+row.problems,row.problems?'critical':''))
        group.append(line,counts)
        const jobs=row.tasks.filter(job=>scope.value!=='mine'||job.mine)
        if(!jobs.length)group.append(node('p',t('予定された作業はありません。','No scheduled work.')))
        for(const job of jobs){
          const task=node('div','','opsLine opsDirectoryTask')
          task.append(node('strong',job.name),node('span',job.assigned?job.assignee:t('担当変更が必要','Reassign')),
            node('span',h.date(job.due)),stateBadge(h,job.state))
          if(job.lastResult)task.append(stateBadge(h,job.lastResult))
          group.append(task)
        }
        list.append(group)
      }
      if(!visible.length)list.append(node('p',t('該当するサービスはありません。','No matching services.')))
    }
    team.onchange=scope.onchange=draw
    root.append(filters,total,list)
    draw()
  }
  function detail(root,h,data){
    const x=data.service,back=link(t('← サービス一覧','← All services'),'services')
    const line=node('div','','opsLine')
    line.append(back,h.button(t('再読み込み','Refresh'),()=>h.open('services-'+x.number)))
    const current=node('section','','opsCard opsCurrent')
    current.append(node('h3',label(x.settings)+' · '+t('構成','Configuration ')+'v'+x.revision))
    goals(current,h,x,data.directory)
    dependencies(current,h,data.impact,data.directory)
    root.replaceChildren(line,current)
    if(data.manage)configForm(root,h,data.directory,x)
    const history=drawer(root,t('構成・SLAの履歴','Configuration and SLA history')+' · '+data.history.length,'opsServiceHistory')
    for(const row of data.history){
      const card=drawer(history,'v'+row.revision+' · '+row.settings.version+' · '+h.date(row.at),'opsEdition')
      goals(card,h,row,data.directory)
    }
    root.append(node('h3',t('定期作業','Recurring tasks')))
    if(data.manage)tasksForm(root,h,data)
    if(!data.jobs.length)root.append(node('p',t('予定された作業はありません。','No scheduled work.')))
    for(const row of data.jobs)routine(root,h,data,row)
    root.append(node('h3',t('障害ごとのSLA','SLA by incident')),
      node('p',t('発生時点の構成を使い、不明なら検知時点を使います。検知から最初の対応開始・最初の復旧確認までを対象時間内で計測します。',
        'Use the configuration at occurrence, or at detection if occurrence is unknown. Count in-window time from detection to first response and first confirmed recovery.')))
    if(!data.incidents.length)root.append(node('p',t('障害記録はありません。','No incident records.')))
    for(const row of data.incidents){
      const card=node('section','','opsCard opsResult')
      const head=node('div','','opsLine')
      head.append(link('INC-'+row.incident,row.incident),node('span',h.date(row.detected)),
        node('span',row.configuration?t('構成','Configuration ')+'v'+row.configuration:t('構成不明','Configuration unknown')))
      card.append(head,result(h,row))
      root.append(card)
    }
  }
  operationsDesk.register('services',title,async (root,h,n)=>{
    const data=await h.api('/services'+(n?'/'+n:''))
    if(h.valid())n?detail(root,h,data):index(root,h,data)
  })
  operationsDesk.extend((root,record,h)=>{
    const section=drawer(root,t('障害当時の構成とSLA','Configuration and SLA at incident time'),'opsAsOf')
    const content=node('div','','opsBody')
    section.append(content)
    let sequence=0
    section.ontoggle=async()=>{
      const current=++sequence
      content.replaceChildren()
      if(!section.open)return
      content.append(node('p',t('確認中…','Loading…')))
      try{
        const data=await h.api('/incidents/'+record.item.number+'/services')
        if(!h.valid()||current!==sequence)return
        content.replaceChildren(node('p',(data.byDetection?t('検知時点（発生時刻不明） ','Detected (occurrence unknown) '):t('発生時点 ','Occurred '))+h.date(data.when)))
        if(data.entry){
          const row=data.entry
          content.append(node('strong',label(row.settings)+' · '+t('構成','Configuration ')+'v'+row.revision))
          if(record.item.version&&row.settings.version!==record.item.version)
            content.append(node('p',t('障害記録と台帳の稼働版が異なります。','Incident and inventory versions differ.'),'opsHint'))
          goals(content,h,row,data.dependencies)
          dependencies(content,h,data.impact,data.impact.map(x=>x.service))
        }else content.append(node('p',t('この時点で有効な構成がないため、SLAは計測できません。','No configuration was effective at that time. SLA unavailable.')))
        content.append(result(h,data.measured))
        if(data.current)content.append(link(t('現在の構成と作業を確認','Open current configuration and tasks'),'services-'+data.current.number))
      }catch(e){if(h.valid()&&current===sequence)content.replaceChildren(node('p',h.failure(e)))}
    }
  })
})()
