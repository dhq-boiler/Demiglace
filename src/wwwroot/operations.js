'use strict'
const operationsDesk=(()=>{
  const panels=new Map(),extensions=[]
  let cleanup=[]
  function clearPanel(){for(const release of cleanup)release();cleanup=[]}
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const name=t('運用管理','Operations')
  const description=write=>write?t('障害の記録・対応と復旧確認','Record, respond to and confirm incidents'):
    t('影響・復旧状況・残作業の確認','Review impact, recovery and outstanding work')
  const state={reported:t('検知','Detected'),active:t('対応中','Responding'),mitigated:t('暫定復旧','Mitigated'),restored:t('復旧確認済み','Recovery confirmed')}
  const severity={critical:t('重大','Critical'),major:t('高','Major'),minor:t('軽微','Minor')}
  const actions={'work-create':t('課題を起票','Issue created'),'work-link':t('課題を関連付け','Issue linked'),
    'work-remove':t('課題の関連を解除','Issue unlinked'),manual:t('手順書を参照','Cited a runbook'),detect:t('障害を検知','Detected'),respond:t('対応開始','Start response'),mitigate:t('暫定復旧','Record mitigation'),
    confirm:t('復旧を確認','Confirm recovery'),relapse:t('再発','Record recurrence'),settle:t('残作業の確認を終了','Finish follow-up'),
    assign:t('担当交代','Hand over'),note:t('調査記録','Investigation note')}
  const filters={all:t('すべて','All'),active:t('未復旧','Unresolved'),pending:t('復旧後の残作業','Follow-up due'),closed:t('復旧・確認終了','Resolved')}
  const kind=x=>x.state!=='restored'?'active':x.followUp?'pending':'closed'
  const date=x=>x?new Date(x).toLocaleString(document.documentElement.lang,{dateStyle:'medium',timeStyle:'short'}):t('不明','Unknown')
  const localTime=()=>{const d=new Date();return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16)}
  const issueLink=n=>{const a=node('a','#'+n);a.href='/projects/'+selected+'/issues/'+n;return a}
  const button=(label,handler,primary=false)=>{
    const b=node('button',label,primary?'primary':'secondary')
    b.type='button'
    b.addEventListener('click',handler)
    return b
  }
  function field(parent,label,key,type='text',opts={}){
    const wrap=node('label','','opsField'+(opts.wide?' opsWide':''))
    const control=node(type==='textarea'||type==='select'?type:'input')
    if(control.tagName==='INPUT')control.type=type
    control.name=key
    control.id='ops-'+key
    control.required=!opts.optional
    if(type==='select'){
      for(const [id,value] of Object.entries(opts.values))control.add(new Option(value,id))
    }else if(type!=='datetime-local')control.maxLength=opts.limit||700
    if(opts.value!=null)control.value=opts.value
    if(opts.placeholder)control.placeholder=opts.placeholder
    wrap.append(node('span',label),control)
    parent.append(wrap)
    return control
  }
  function facts(parent,values){
    const list=node('dl','','opsFacts')
    for(const [label,value] of values){
      const pair=node('div'),def=node('dd')
      if(value instanceof Node)def.append(value)
      else def.textContent=value
      pair.append(node('dt',label),def)
      list.append(pair)
    }
    parent.append(list)
  }
  const badge=(s,cls)=>node('span',s,'opsBadge '+cls)
  const owners=people=>Object.fromEntries(people.map(x=>[x.id,x.name]))
  const area=()=>el('operations')
  let generation=0,project=null,filter='all',query='',owner='all'
  function reset(){
    clearPanel()
    generation++
    project=null
    filter='all'
    owner='all'
    query=''
    area().replaceChildren()
  }
  const valid=version=>version===generation&&project===selected&&page==='operations'&&!el('home').hidden
  function navigate(n){
    if(busy)return
    history.pushState(null,'',projectPath('operations',n))
    showPage('operations','replace',true)
  }
  function failure(e){
    return ({403:t('操作権限を確認してください。','Check your access.'),404:t('対象または証跡を確認できません。','Record or evidence unavailable.'),
      409:t('記録か担当者が変わりました。内容を控えてから再読み込みしてください。','Record or owner changed. Copy your notes and reload.'),
      422:t('連絡先・内部URL・認証情報を除いてください。','Remove contact, address or credential information.'),
      400:t('入力内容と時刻を確認してください。','Check the fields and timestamps.')})[e.status]||t('通信を確認して再試行してください。','Check your connection and retry.')
  }
  function submit(form,version,send,label){
    const row=node('div','','opsLine opsWide'),b=node('button',label,'primary'),status=node('span')
    b.type='submit'
    status.setAttribute('role','alert')
    row.append(b,status)
    form.append(row)
    let last=null,requestId=null
    form.onsubmit=async e=>{
      e.preventDefault()
      if(b.disabled||!valid(version))return
      const data=Object.fromEntries(new FormData(form))
      const signature=JSON.stringify(data)
      if(last!==signature){requestId=crypto.randomUUID();last=signature}
      b.disabled=true
      status.textContent=t('保存中…','Saving…')
      try{await send(data,requestId)}
      catch(err){
        if(valid(version)){status.textContent=failure(err);b.disabled=false}
      }
    }
  }
  function attachment(form){
    const more=node('details','','opsWide')
    more.append(node('summary',t('既存の証跡を参照（任意）','Reference existing evidence (optional)')))
    field(more,t('この案件の添付ファイルID','Attachment ID in this project'),'evidence','text',{limit:36,optional:true})
    form.append(more)
  }
  function newIncident(parent,data,version){
    const wrap=node('section','','opsCard')
    const head=node('div','','opsLine')
    const title=node('h3',t('インシデントを登録','Report incident'))
    title.tabIndex=-1
    head.append(title,button(t('一覧に戻る','Back to list'),()=>open()))
    const form=node('form','','opsForm')
    field(form,t('サービス','Service'),'service','text',{limit:90})
    field(form,t('環境','Environment'),'environment','text',{limit:60})
    field(form,t('検知日時（現地時刻）','Detected (local time)'),'detected','datetime-local',{value:localTime()})
    field(form,t('発生日時（不明なら空欄）','Started (blank if unknown)'),'occurred','datetime-local',{optional:true})
    field(form,t('重大度','Severity'),'severity','select',{values:severity,value:'major'})
    field(form,t('対応担当','Responder'),'owner','select',{values:owners(data.operators),value:data.viewer})
    field(form,t('影響範囲','Scope'),'scope','textarea')
    field(form,t('利用者への影響','User impact'),'impact','textarea')
    field(form,t('発生版（任意）','Affected version (optional)'),'version','text',{optional:true,limit:100,wide:true})
    field(form,t('検知の根拠（秘密・連絡先は記載不可）','Detection evidence (omit secrets and contacts)'),'basis','textarea',{wide:true})
    attachment(form)
    submit(form,version,async (f,requestId)=>{
      const result=await api('/'+project+'/operations/incidents','POST',{...f,requestId,version:f.version.trim()||null,
        evidence:f.evidence.trim()||null,detected:new Date(f.detected).toISOString(),occurred:f.occurred?new Date(f.occurred).toISOString():null})
      if(valid(version))navigate(result.item.number)
    },t('登録して対応記録を開く','Create and open response'))
    wrap.append(head,form)
    parent.replaceChildren(wrap)
    moveFocus(title)
  }
  function index(parent,data,version){
    const top=node('div','','opsLine')
    top.append(node('h3',t('インシデント','Incidents')))
    const reload=button(t('最新の状態に更新','Refresh'),()=>open())
    top.append(reload)
    if(data.write)top.append(button(t('障害を登録','Report incident'),()=>newIncident(parent,data,version),true))
    const totals=node('div','','opsTotals'),tools=node('div','','opsTools'),results=node('div','','opsResults')
    const search=field(tools,t('サービス、環境、影響範囲、担当','Service, environment, scope or owner'),'search','search',{value:query,optional:true})
    const who=field(tools,t('表示する担当','Owner'),'filter','select',{values:{all:t('全員','Everyone'),mine:t('自分の担当','Assigned to me')},value:owner})
    const empty=node('p','','opsEmpty')
    empty.setAttribute('role','status')
    function draw(){
      for(const b of totals.children)b.setAttribute('aria-pressed',String(b.dataset.key===filter))
      const rows=data.items.filter(x=>(owner==='all'||x.mine)&&(filter==='all'||kind(x)===filter)&&
        ('INC-'+x.number+' '+x.service+' '+x.environment+' '+x.scope+' '+x.assignee).toLowerCase().includes(query.trim().toLowerCase()))
      empty.textContent=rows.length?t('検知日時の新しい順　'+rows.length+'件',rows.length+' incidents · Last detected first'):
        data.items.length?t('該当する障害はありません。','No matching incidents.'):t('インシデントはまだありません。','No incidents yet.')
      results.replaceChildren()
      for(const r of rows.sort((a,b)=>Date.parse(b.detected)-Date.parse(a.detected)||b.number-a.number)){
        const card=node('a','','opsIncident')
        card.href=projectPath('operations',r.number)
        card.onclick=navigateTo('operations',card.href)
        const core=node('div')
        core.append(node('strong',r.service+' · '+r.environment),node('span',r.scope),node('small','INC-'+r.number+' · '+date(r.detected)))
        const right=node('div')
        right.append(badge(state[r.state],r.state),node('span',r.assignee))
        if(!r.assigned)right.append(node('small',t('再割り当てが必要','Reassign owner')))
        if(kind(r)==='pending')right.append(node('small',filters.pending))
        card.append(badge(severity[r.severity],r.severity),core,right)
        results.append(card)
      }
    }
    for(const [key,label] of Object.entries(filters)){
      const count=data.items.filter(x=>key==='all'||kind(x)===key).length
      const b=button(label,()=>{filter=key;draw()})
      b.append(node('strong',count))
      b.dataset.key=key
      totals.append(b)
    }
    search.oninput=()=>{query=search.value;draw()}
    who.onchange=()=>{owner=who.value;draw()}
    parent.append(top,totals,tools,empty,results)
    draw()
  }
  function respond(parent,data,version){
    const x=data.item
    const form=node('form','','opsForm opsCard')
    form.append(node('h4',t('対応を記録','Update incident'),'opsWide'))
    const act=field(form,t('操作','Action'),'action','select',{values:Object.fromEntries(data.actions.map(a=>[a,actions[a]]))})
    if(x.state==='restored')act.value='note'
    const members=data.operators.filter(o=>o.id!==x.owner)
    const person=field(form,t('新しい担当','Next responder'),'owner','select',{values:owners(members)})
    const hint=node('p','','opsWide')
    hint.setAttribute('role','status')
    form.append(hint)
    const reason=field(form,t('実施内容と根拠','Action taken and evidence'),'basis','textarea',{wide:true})
    const refresh=()=>{
      person.disabled=person.closest('label').hidden=act.value!=='assign'
      hint.textContent=act.value==='assign'&&!members.length?t('ほかに担当可能なメンバーがいません。','No other eligible member.'):
        act.value==='settle'?t('原因調査と恒久対策の確認内容を残してください。関連する開発課題の状態は変わりません。','Record the follow-up checks. Linked issues retain their own status.'):
        act.value==='confirm'?t('復旧後の調査・恒久対策は残ります。','Investigation and corrective work remain open.'):
        t('秘密や個人情報は記載しないでください。','Omit credentials and personal data.')
    }
    act.onchange=refresh
    refresh()
    attachment(form)
    submit(form,version,async(f,requestId)=>{
      const result=await api('/'+project+'/operations/incidents/'+x.number,'POST',
        {...f,evidence:f.evidence.trim()||null,requestId,revision:x.revision})
      if(valid(version)){
        await open(result.item.number)
        const last=area().querySelector('.opsEvents li:last-child')
        if(last){last.tabIndex=-1;moveFocus(last)}
      }
    },t('記録する','Save update'))
    reason.required=true
    parent.append(form)
  }
  function show(parent,data,version){
    const x=data.item
    const header=node('div','','opsLine')
    header.append(button(t('← インシデント一覧','← All incidents'),()=>navigate()),node('small','INC-'+x.number+' · v'+x.revision))
    const main=node('section','','opsCard')
    const line=node('div','','opsLine')
    line.append(node('h3',x.service+' · '+x.environment),badge(severity[x.severity],x.severity),badge(state[x.state],x.state))
    main.append(line)
    const release=node('span',x.version||t('未記録','Unknown'))
    if(data.published)release.append(document.createTextNode(t('　公開版の課題 ',' · Release issue ')),issueLink(data.published.issue))
    else if(x.version)release.append(document.createTextNode(t('（台帳との照合なし）',' (unlinked)')))
    facts(main,[[t('検知','Detected'),date(x.detected)],[t('発生','Started'),date(x.occurred)],
      [t('担当','Responder'),x.assignee+(data.assigned?'':t('（再割り当てが必要）',' (reassignment required)'))],
      [t('発生版','Affected version'),release],[t('影響範囲','Scope'),x.scope],[t('利用者への影響','User impact'),x.impact]])
    if(kind(x)==='pending')main.append(node('p',t('復旧後の残作業あり。原因調査と恒久対策を確認してください。','Follow-up due. Check the investigation and permanent fix.'),'opsHint'))
    const timeline=node('section','','opsCard')
    timeline.append(node('h3',t('対応履歴','Response history')))
    const list=node('ol','','opsEvents')
    for(const e of data.steps){
      const item=node('li')
      const label=['assign','note','settle','relapse','manual','work-create','work-link','work-remove'].includes(e.action)?actions[e.action]+' · '+state[e.state]:state[e.state]
      const by=t('記録者 ','Recorded by ')+e.author
      const responsible=e.assignee===e.author?'':' · '+t('担当 ','Responder ')+e.assignee
      item.append(node('strong',label),node('small',date(e.at)+' · '+by+responsible),node('p',e.basis))
      if(e.file)item.append(button(t('証跡を取得','Download evidence'),async()=>{
        try{
          const file=await api('/'+project+'/attachments/'+e.file,'GET',undefined,true)
          if(!valid(version))return
          const a=node('a')
          a.download='incident-'+x.number+'-'+e.revision+'.bin'
          a.href=URL.createObjectURL(file)
          a.click()
          setTimeout(()=>URL.revokeObjectURL(a.href),1000)
        }catch{if(valid(version))setNotice(t('証跡を取得できません。','Evidence unavailable.'))}
      }))
      list.append(item)
    }
    timeline.append(list)
    parent.append(header,main,timeline)
    for(const add of extensions)add(parent,data,helpers(version))
    if(data.actions.length)respond(parent,data,version)
  }
  function helpers(version){
    return {t,field,facts,button,badge,date,submit,failure,issueLink,owners,valid:()=>valid(version),
      api:(path,method='GET',data)=>api('/'+project+'/operations'+path,method,data),
      clean:fn=>cleanup.push(fn),navigate,open,version,project}
  }
  async function open(number){
    clearPanel()
    const version=++generation
    project=selected
    const heading=node('h2',name)
    heading.id='opsHeading'
    const body=node('div','','opsBody')
    const msg=node('p',t('記録を確認中…','Loading records…'))
    msg.setAttribute('role','status')
    body.append(msg)
    const tabs=node('nav','','opsTabs')
    tabs.setAttribute('aria-label',name)
    const tab=String(number||'').split('-')
    const active=panels.has(tab[0])?tab[0]:''
    for(const [key,label] of [['',t('インシデント','Incidents')],...Array.from(panels,([k,v])=>[k,v.label])]){
      const link=node('a',label)
      link.href=projectPath('operations',key)
      if(key===active)link.setAttribute('aria-current','page')
      link.onclick=navigateTo('operations',link.href)
      tabs.append(link)
    }
    area().replaceChildren(heading,tabs,body)
    try{
      if(active){
        await panels.get(active).load(body,helpers(version),Number(tab[1])||null)
        return
      }
      const data=await api('/'+project+'/operations/incidents'+(number?'/'+number:''))
      if(!valid(version))return
      body.replaceChildren()
      if(number)show(body,data,version)
      else index(body,data,version)
    }catch(e){
      if(valid(version))body.replaceChildren(node('p',failure(e)),button(t('再読み込み','Reload'),()=>open(number)))
    }
  }
  return {name,description,reset,open,register:(key,label,load)=>panels.set(key,{label,load}),extend:add=>extensions.push(add)}
})()
