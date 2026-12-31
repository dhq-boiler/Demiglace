'use strict'
;(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const title=t('監視通知','Monitoring')
  const kinds={
    register:t('連携元を登録','Source registered'),rotate:t('鍵を再発行','Key replaced'),
    pause:t('受信停止','Paused'),resume:t('受信再開','Resumed'),opened:t('障害を登録','New incident'),
    grouped:t('同じ障害に集約','Grouped'),recurrence:t('復旧後の再発','Recurrence'),
    historical:t('過去の通知','Historical signal'),recovered:t('復旧通知・人の確認が必要','Recovery signal · human confirmation required'),
    unavailable:t('取得失敗','Acquisition failed')
  }
  const levels={minor:t('軽微','Minor'),major:t('高','Major'),critical:t('重大','Critical')}
  function reference(ev){
    const a=node('a',t('監視元で開く ↗','Open in monitor ↗'))
    a.href=ev.reference
    a.target='_blank'
    a.rel='noopener noreferrer'
    a.referrerPolicy='no-referrer'
    return a
  }
  function history(parent,h,data,incident){
    const entries=node('ol','','opsEvents opsReceipts')
    const controls=node('div','','opsLine')
    parent.append(controls,entries)
    function insert(chunk){
      const group=document.createDocumentFragment()
      for(const row of chunk.entries){
        const source=chunk.sources.find(x=>x.number===row.source)
        const item=node('li','','opsCard'),line=node('div','','opsLine')
        line.append(node('strong',kinds[row.action]))
        if(row.delayed)line.append(h.badge(t('15分超の遅延','Over 15 min late'),'major'))
        if(row.reordered)line.append(h.badge(t('順序逆転','Out of order'),'major'))
        if(row.incident&&!incident){
          const link=node('a','INC-'+row.incident)
          link.href=projectPath('operations',row.incident)
          link.onclick=navigateTo('operations',link.href)
          line.append(link)
        }
        item.append(line,node('p',source.name+' · '+source.service+' / '+source.environment+' · v'+row.revision))
        const ev=row.event
        if(ev)h.facts(item,[
          [t('シグナル','Signal'),ev.signal+' · '+levels[ev.severity]],
          [t('イベントID','Event ID'),ev.eventId],[t('検知','Detected'),h.date(ev.detected)],
          [t('原本','Source'),reference(ev)]
        ])
        item.append(node('small',h.date(row.at)+' · '+row.author))
        group.append(item)
      }
      entries.prepend(group)
      controls.replaceChildren()
      if(chunk.before){
        const earlier=h.button(t('以前の履歴','Earlier events'),async()=>{
          earlier.disabled=true
          try{
            const next=await h.api('/alerts?before='+chunk.before+(incident?'&incident='+incident:''))
            if(h.valid()&&entries.isConnected){
              const anchor=entries.firstChild
              insert(next)
              if(anchor?.previousElementSibling){
                anchor.previousElementSibling.tabIndex=-1
                anchor.previousElementSibling.focus()
              }
            }
          }catch(e){if(h.valid()){controls.replaceChildren(node('p',h.failure(e)));entries.replaceChildren()}}
        })
        controls.append(earlier)
      }
    }
    insert(data)
    if(!data.entries.length)parent.append(node('p',t('受信履歴はありません。','No events yet.')))
  }
  function showKey(root,h,result){
    if(!h.valid())return
    if(!result.token)return h.open('alerts')
    const card=node('section','','opsCard opsSecret')
    card.append(node('h3',t('連携用の鍵を発行しました','Source credential issued')),
      node('p',t('今回だけ表示します。秘密管理システムへ保管してください。紛失時は再発行してください。',
        'Visible once. Store the key in a secrets manager. Replace it if lost.')))
    h.facts(card,[[t('通知先','Endpoint'),location.origin+'/api/projects/'+h.project+'/operations/alerts/'+result.number+'/events']])
    const token=h.field(card,t('送信専用の鍵','Ingestion key'),'monitorKey','text')
    token.readOnly=true
    token.autocomplete='off'
    token.spellcheck=false
    token.value=result.token
    h.clean(()=>{token.value=''})
    card.append(h.button(t('鍵の表示を終了','Dismiss key'),()=>h.open('alerts'),true))
    root.replaceChildren(card)
    token.focus()
    token.select()
  }

  function register(root,h,data){
    const section=node('details','','opsCard opsMonitorAdd'),form=node('form','','opsForm')
    section.append(node('summary',t('連携元を登録','Register source')),form)
    form.append(node('p',t('転送する項目は識別子・時刻・重要度・状態と原本への参照のみ。生ログや認証用URLは使えません。',
      'Send identifiers, time, severity, status and a reference. No raw logs or sign-in links.'),'opsWide'))
    h.field(form,t('連携元名','Source name'),'name','text',{limit:70})
    h.field(form,t('障害の担当者','Responder'),'owner','select',{values:h.owners(data.operators)})
    h.field(form,t('サービス','Service'),'service','text',{limit:90})
    h.field(form,t('環境','Environment'),'environment','text',{limit:60})
    h.field(form,t('原本URLの接頭辞（HTTPS、末尾に /）','Reference prefix (HTTPS, end with /)'),
      'prefix','url',{wide:true,limit:192,placeholder:'https://alerts.example.org/events/'})
    h.submit(form,h.version,async (fields,requestId)=>{
      const result=await h.api('/alerts','POST',{...fields,requestId})
      showKey(root,h,result)
    },t('登録して鍵を発行','Register and issue key'))
    root.append(section)
  }
  function sourceCard(root,h,data,source){
    const card=node('section','','opsCard opsMonitor')
    const head=node('div','','opsLine')
    head.append(node('h4','#'+source.number+' '+source.name),
      !source.enabled?h.badge(t('受信停止','Paused'),'major'):source.valid?h.badge(t('受信可能','Enabled'),'restored'):
      h.badge(t('鍵の再発行が必要','Key replacement required'),'critical'))
    card.append(head)
    h.facts(card,[
      [t('サービス / 環境','Service / environment'),source.service+' / '+source.environment],
      [t('担当者','Responder'),source.owner||t('権限なし','Unavailable')],
      [t('原本URLの接頭辞','Reference prefix'),source.prefix],
      [t('設定版','Revision'),'v'+source.revision]
    ])
    if(data.manage){
      const change=node('details'),form=node('form','','opsForm')
      change.append(node('summary',t('連携を管理','Manage source')),form)
      const options={}
      if(source.enabled)options.pause=t('受信を停止','Pause')
      else if(source.valid)options.resume=t('受信を再開','Resume')
      options.rotate=t('鍵を再発行・担当を指定','Replace key and set responder')
      const action=h.field(form,t('変更内容','Change'),'action','select',{values:options})
      const owner=h.field(form,t('新しい担当者','New responder'),'owner','select',{values:{'':t('選択してください','Select a responder'),...h.owners(data.operators)}})
      action.id+='-'+source.number
      owner.id+='-'+source.number
      const prompt=node('p','','opsHint opsWide')
      form.append(prompt)
      action.onchange=()=>{
        owner.disabled=owner.parentNode.hidden=action.value!=='rotate'
        prompt.textContent=action.value==='rotate'?t('以前の鍵は失効します。受信停止中は再開するまで通知を拒否します。','The old key expires. Paused sources stay paused.'):
          action.value==='pause'?t('停止中の通知は受け付けません。','Events will be rejected while paused.'):
            t('現在の鍵で受信を再開します。','Resume ingestion using the current key.')
      }
      action.onchange()
      h.submit(form,h.version,async values=>{
        const result=await h.api('/alerts/'+source.number,'POST',{...values,revision:source.revision})
        showKey(root,h,result)
      },t('変更を反映','Apply change'))
      card.append(change)
    }
    root.append(card)
  }

  operationsDesk.register('alerts',title,async (root,h)=>{
    const data=await h.api('/alerts')
    if(!h.valid())return
    const header=node('div','','opsLine')
    header.append(node('h3',title),h.button(t('履歴を更新','Refresh history'),()=>h.open('alerts')))
    root.replaceChildren(header,node('p',t('同一シグナルの5分以内の連続通知を集約します。復旧は担当者が確認してください。',
      'Repeated signals within five minutes are grouped. A responder must confirm recovery.'),'opsHint'))
    if(data.manage)register(root,h,data)
    for(const source of data.sources)sourceCard(root,h,data,source)
    root.append(node('h3',t('受信と設定の履歴','Events and settings')))
    history(root,h,data)
  })
  operationsDesk.extend((root,record,h)=>{
    const section=node('details','','opsCard opsSignals')
    const content=node('div','','opsBody')
    section.append(node('summary',title),content)
    root.append(section)
    let seq=0
    section.ontoggle=async()=>{
      const run=++seq
      content.replaceChildren()
      if(!section.open)return
      content.append(node('p',t('確認中…','Loading…')))
      try{
        const id=record.item.number
        const data=await h.api('/alerts?incident='+id)
        if(!h.valid()||run!==seq)return
        content.replaceChildren()
        history(content,h,data,id)
      }catch(e){if(h.valid()&&run===seq)content.replaceChildren(node('p',h.failure(e)))}
    }
  })
})()
