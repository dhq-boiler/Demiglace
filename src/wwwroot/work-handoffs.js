'use strict'
const handoffDesk=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const caption=t('作業の引き継ぎ','Work handoffs')
  const launch=el('openHandoffs')
  launch.textContent=caption
  launch.onclick=()=>open()
  const names={
    achieved:t('達成したこと','What changed'),artifact:t('成果物','Artifact'),version:t('成果物の版・コミット','Version or commit'),
    outcome:t('試験の判定','Test status'),test:t('試験結果と根拠','Test result and evidence'),
    remaining:t('未解決事項','Open issues'),next:t('次の一手','Next step'),
    pending:t('人の判断待ち','Awaiting a human decision'),decision:t('意思決定記録の番号','Decision record number'),
    section:t('根拠となる文書・章','Source section'),from:t('引き継ぎ元','From'),to:t('引き継ぎ先','To'),
    previous:t('前の記録の番号','Predecessor')
  }
  const books={charter:t('プロジェクト憲章','Project charter'),requirements:t('要件定義書','Requirements'),
    basic:t('基本設計書','Basic design'),detailed:t('詳細設計書','Detailed design')}
  const outcomes={pass:t('合格','Passed'),fail:t('不合格','Failed'),untested:t('未検証','Not verified')}
  const decisionStatus={confirmed:t('本人が確認済み','Confirmed'),unconfirmed:t('本人未確認','Unconfirmed'),
    superseded:t('訂正済み','Superseded')}
  const optional=t('（任意）',' (optional)')
  const action=(text,fn,style='')=>{
    const b=button(text,fn,style)
    b.type='button'
    return b
  }
  const sectionName=c=>[books[c.kind]||c.kind,'v'+c.revision,t('章 ','Chapter ')+c.chapter,
    c.line?'L'+c.line:'',c.heading].filter(Boolean).join(' · ')
  let dialog,unsaved=false
  function reset(){
    if(dialog){dialog.close();dialog.remove();dialog=null}
    unsaved=false
    launch.hidden=true
  }
  function bind(issue){
    reset()
    launch.hidden=!issue
  }
  window.addEventListener('beforeunload',e=>{
    if(unsaved){e.preventDefault();e.returnValue=true}
  })
  function open(target){
    if(!current||dialog)return
    const base=issueRoot()+'/'+current.id+'/handoffs',item=current,project=selected
    const modal=node('dialog','','handoffDesk')
    dialog=modal
    const valid=()=>dialog===modal&&current?.id===item.id&&selected===project
    const status=node('p','','handoffStatus'),bar=node('header','','line')
    const heading=node('h3','#'+item.number+'　'+caption)
    heading.id='handoffHeading'
    const dismiss=()=>{
      if(unsaved&&!confirm(t('未保存の入力を破棄しますか？','Discard unsaved input?')))return
      modal.close()
    }
    bar.append(heading,action(t('閉じる','Close'),dismiss))
    status.setAttribute('role','status')
    modal.setAttribute('aria-labelledby',heading.id)
    const nav=node('div','','line'),content=node('div')
    modal.append(bar,node('small',t('メンバー限定。担当、状態、権限、審査結果は変わりません。','Members only. Assignment, status, permissions and review results stay unchanged.')),status,nav,content)
    document.body.append(modal)
    modal.oncancel=e=>{e.preventDefault();dismiss()}
    modal.onclose=()=>{
      modal.remove()
      if(dialog===modal){dialog=null;unsaved=false}
    }
    function problem(e){
      if(!valid())return
      if(e.status===403||e.status===404){
        nav.replaceChildren()
        content.replaceChildren()
        unsaved=false
        status.textContent=t('課題と閲覧・編集権限を確認してください。','Check the issue and your permissions.')
        return
      }
      status.textContent=e.status===409?t('課題・出典・下書きが更新されました。再読み込みして確認してください。','Your issue, source or draft changed. Reload and review it.'):
        [400,422].includes(e.status)?t('入力と出典を確認し、秘密情報や操作命令を除いてください。','Check the entries and sources. Remove secrets and operational instructions.'):
        t('通信できません。再度お試しください。','Connection failed. Try again.')
    }
    let serial=0,threadLabels=new Map()
    const fetchThreads=async ids=>{
      if(!ids.length)return
      try{
        const adapter=await import('/thread-t3.js')
        for(const thread of await Promise.all(ids.map(adapter.decode)))if(thread)threadLabels.set(thread.id,thread)
      }catch{}
    }
    const label=id=>threadLabels.get(id)?.label||id
    const details=(entry,focus)=>{
      const n=entry.note
      const panel=node('details','','handoffEntry')
      panel.dataset.number=entry.number
      const head=node('summary','H'+entry.number+' · '+n.artifact+' · '+n.version)
      const meta=node('small',entry.author+' · '+new Date(entry.at).toLocaleString(dgPreferences.locale)+' · #'+item.number+' v'+n.revision)
      panel.append(head,meta)
      const list=node('dl')
      const add=(key,value)=>{
        if(!value)return
        const dd=node('dd')
        dd.append(value)
        list.append(node('dt',names[key]),dd)
      }
      add('achieved',n.achieved)
      add('test',outcomes[n.outcome]+' · '+n.test)
      add('remaining',n.remaining)
      add('pending',n.pending)
      add('next',n.next)
      if(entry.decision){
        const d=entry.decision
        const link=node('a','#'+d.number+' · '+d.title+' · '+decisionStatus[d.status])
        link.href=projectPath('records',d.number)
        add('decision',link)
      }
      if(entry.document)add('section',sectionName(entry.document)+(entry.currentDocument?'':t('（旧版）',' (older version)')))
      if(n.previous)add('previous',action('H'+n.previous,()=>load(n.previous)))
      for(const key of ['from','to'])if(n[key]){
        const thread=threadLabels.get(n[key])
        add(key,thread?workThreadRow(thread):node('code',n[key]))
      }
      panel.append(list)
      panel.open=focus
      return panel
    }
    const back=()=>action(t('記録一覧','All handoffs'),()=>{
      if(!unsaved||confirm(t('未保存の入力を破棄しますか？','Discard unsaved input?')))load()
    })
    async function load(pick=null,message=''){
      const stamp=++serial
      unsaved=false
      status.textContent=t('確認中…','Loading…')
      content.replaceChildren()
      nav.replaceChildren()
      try{
        const result=await api(base+(pick?'?number='+pick:''))
        const threadIds=new Set([...result.threads,...result.items.flatMap(x=>[x.note.from,x.note.to]).filter(Boolean)])
        await fetchThreads([...threadIds])
        if(!valid()||stamp!==serial)return
        status.textContent=message||(!result.total?t('まだ引き継ぎ記録はありません。','No handoffs yet.'):'')
        if(pick)nav.append(back())
        const start=action(t('着手情報','Starting brief'),()=>{
          const run=++serial
          drawStartingBrief({base:issueRoot()+'/'+item.id+'/work-context',nav,content,status,
            valid:()=>valid()&&serial===run,back,open:load})
        })
        start.id='showStartingBrief'
        const graph=action(t('成果物の関連図','Artifact map'),()=>{
          const run=++serial
          drawArtifacts({base:issueRoot()+'/'+item.id+'/artifacts',nav,content,status,
            valid:()=>valid()&&serial===run,back})
        })
        graph.id='showArtifacts'
        nav.append(start,graph)
        if(result.write){
          const draft=result.draft?.note
          nav.append(action(draft?t('下書きを再開','Resume draft'):t('引き継ぎを書く','Write handoff'),()=>edit(result),'primary'))
        }
        if(result.next){
          let next=result.next
          const earlier=action(t('前の記録を表示','Show earlier records'),async()=>{
            earlier.disabled=true
            try{
              const page=await api(base+'?before='+next)
              if(!valid()||stamp!==serial)return
              await fetchThreads([...new Set(page.items.flatMap(x=>[x.note.from,x.note.to]).filter(Boolean))])
              if(!valid()||stamp!==serial)return
              const rows=page.items.map(id=>details(id,false))
              content.prepend(...rows)
              next=page.next
              if(!next)earlier.remove()
              if(rows.length)moveFocus(rows[0].querySelector('summary'))
            }catch(e){problem(e)}
            finally{earlier.disabled=false}
          })
          nav.append(earlier)
        }
        for(const row of result.items)content.append(details(row,row.number===(pick||result.total)))
        modal.scrollTop=0
      }catch(e){
        if(valid()&&stamp===serial){
          nav.replaceChildren(action(t('再読み込み','Reload'),()=>load(pick)))
          problem(e)
        }
      }
    }
    function edit(result){
      ++serial
      const draft=result.draft?.note||{}
      const form=node('form','','handoffForm'),inputs={}
      let version=result.draft?.version||0,request=null
      nav.replaceChildren(back())
      status.textContent=draft.revision&&result.revision!==draft.revision?
        t('課題が改版されました。下書きを最新の内容と照合してください。','Issue changed. Check your draft against the latest version.'):
        t('出典と作業要点を記録します。会話全文や秘密情報は記入しないでください。','Save a concise account with sources. Omit transcripts and secrets.')
      const add=(name,control,required,wide=false)=>{
        inputs[name]=control
        control.name=name
        control.required=required
        const field=node('label',names[name]+(required?'':optional),wide?'wide':'')
        field.append(control)
        form.append(field)
        if(draft[name]!=null)control.value=draft[name]
        return control
      }
      const select=(key,choices,required=false)=>{
        const control=node('select')
        control.append(new Option('—',''))
        for(const [value,label] of choices)control.append(new Option(label,value))
        if(draft[key]&&!Array.from(control.options).some(o=>o.value===draft[key]))
          control.append(new Option(t('保存済み','Saved')+' · '+draft[key],draft[key]))
        return add(key,control,required)
      }
      const number=key=>{
        const el=node('input')
        el.type='number'
        el.min='1'
        el.max='2147483647'
        return add(key,el,false)
      }
      const text=(key,max,paragraph=true,required=true)=>{
        const field=node(paragraph?'textarea':'input')
        field.maxLength=max
        if(paragraph)field.rows=3
        return add(key,field,required,paragraph)
      }
      text('achieved',1500)
      text('artifact',180,false)
      text('version',120,false)
      select('outcome',Object.entries(outcomes),true)
      number('previous').max=Math.max(result.total,1)
      text('test',1500)
      text('remaining',1500)
      text('pending',1000,true,false)
      text('next',1000)
      const threads=result.threads.map(id=>[id,label(id)])
      select('from',threads)
      select('to',threads)
      number('decision')
      const source=select('section',[])
      const tools=node('div','','line wide')
      const search=node('input')
      search.type='search'
      search.placeholder=t('見出しで検索','Find a heading')
      search.setAttribute('aria-label',search.placeholder)
      let query=0,cursor,filter
      async function sections(reset){
        const id=++query
        if(reset){cursor=0;filter=search.value}
        try{
          const part=await api(base+'/sections?after='+cursor+'&filter='+encodeURIComponent(filter))
          if(!valid()||!form.isConnected||id!==query)return
          const keep=source.value
          if(reset)for(const opt of Array.from(source.options))if(opt.value&&keep!==opt.value)opt.remove()
          for(const c of part.items){
            const found=Array.from(source.options).find(o=>o.value===c.key)
            if(found)found.textContent=sectionName(c)
            else source.append(new Option(sectionName(c),c.key))
          }
          cursor=part.next
          more.hidden=!cursor
          if(!part.items.length&&filter)status.textContent=t('該当する章がありません。','No matching section.')
        }catch(e){if(form.isConnected)problem(e)}
      }
      const more=action(t('章をさらに表示','More sections'),()=>sections(false))
      more.hidden=true
      tools.append(search,action(t('章を検索','Search sections'),()=>sections(true)),more)
      search.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();sections(true)}}
      form.append(tools)
      const controls=node('div','','line wide')
      const save=action(t('自分の下書きを保存','Save private draft'),()=>submit(false))
      save.id='saveHandoffDraft'
      const record=node('button',t('引き継ぎを記録','Record handoff'),'primary')
      record.type='submit'
      controls.append(save,record)
      if(result.draft?.note)controls.append(action(t('下書きを削除','Delete draft'),()=>{
        if(confirm(t('自分の下書きを削除しますか？','Delete your draft?')))submit(false,true)
      }))
      form.append(controls)
      form.oninput=e=>{if(e.target!==search){unsaved=true;request=null}}
      form.onsubmit=e=>{e.preventDefault();submit(true)}
      async function submit(final,clear=false){
        const note=clear?null:{revision:result.revision}
        if(note)for(const [key,input] of Object.entries(inputs)){
          const value=input.value.trim()
          note[key]=!value?null:input.type==='number'?Number(value):value
        }
        const payload={draftVersion:version,note}
        const signature=JSON.stringify([final,payload])
        if(request?.signature!==signature)request={signature,id:crypto.randomUUID()}
        const buttons=Array.from(modal.querySelectorAll('input,select,textarea,button'))
        const old=buttons.map(x=>x.disabled)
        buttons.forEach(x=>x.disabled=true)
        status.textContent=t('保存中…','Saving…')
        try{
          const res=await api(base+(final?'':'/draft'),final?'POST':'PUT',{...payload,requestId:request.id})
          if(!valid()||!form.isConnected)return
          unsaved=false
          request=null
          if(final||clear){
            await load(null,final?t('引き継ぎを記録しました。','Handoff recorded.'):t('下書きを削除しました。','Draft deleted.'))
            if(final&&valid()&&page==='comments')loadTimeline()
          }else{
            version=res.version
            status.textContent=t('自分だけが見える下書きを保存しました。','Private draft saved.')
          }
        }catch(e){if(valid()&&form.isConnected)problem(e)}
        finally{buttons.forEach((x,i)=>x.disabled=old[i])}
      }
      content.replaceChildren(form)
      sections(true)
      inputs.achieved.focus()
    }
    modal.showModal()
    load(target)
  }
  function pointer(row,e){
    row.append(action(caption+' H'+e.handoff+' · '+e.text,()=>open(e.handoff)))
  }
  return {bind,reset,pointer,caption}
})()
