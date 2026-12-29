'use strict'
const guestLocales=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const dialog=node('dialog','','localeDesk')
  const header=node('div','','line')
  const title=node('h2',t('公開コンテンツの翻訳','Public translations'))
  title.id='localeTitle'
  dialog.id='localeDesk'
  dialog.setAttribute('aria-labelledby',title.id)
  const body=node('div','','localeBody')
  const notice=node('p')
  notice.setAttribute('role','status')
  header.append(title,button(t('閉じる','Close'),()=>dialog.close()))
  dialog.append(header,notice,body)
  document.body.append(dialog)
  const open=el('guestLocales')
  open.textContent=t('公開翻訳','Translations')
  const kinds={charter:t('プロジェクト憲章','Charter'),requirements:t('要件定義書','Requirements'),
    basic:t('基本設計書','Basic design'),detailed:t('詳細設計書','Detailed design')}
  const status={queued:t('依頼済み','Queued'),running:t('翻訳中','Translating'),review:t('確認待ち','Review'),
    failed:t('失敗・原文を維持','Failed · original retained'),stale:t('依頼失効','Expired')}
  let project,generation=0,language='en',model
  function reset(){
    ++generation
    dialog.close()
    project=model=null
    body.replaceChildren()
    notice.textContent=''
  }
  dialog.onclose=()=>{if(!dialog.open)reset()}
  async function load(command,key){
    const version=++generation
    const url='/'+project+'/guest/locales/'+language
    const valid=()=>version===generation&&selected===project&&dialog.open
    body.replaceChildren()
    notice.textContent=t('確認中…','Loading…')
    try{
      const data=await api(url+(key?'?key='+encodeURIComponent(key):''),command?'POST':'GET',command??undefined)
      if(!valid())return
      notice.textContent=''
      if(key){
        if(data.version!==model.version||data.revision!==model.revision)throw new Error()
        compare(model.items.find(row=>row.key===key),data)
      }else{
        model=data
        list()
      }
      body.scrollTop=0
      body.querySelector('button:enabled')?.focus({preventScroll:true})
    }catch(error){
      if(!valid())return
      const capacity=error.status===413&&command?.action==='publish'
      notice.textContent=capacity?
        t('公開データの容量上限を超えます。訳文案は確認待ちのままです。公開範囲を見直してから、もう一度確認してください。',
          'The public data size limit would be exceeded. The draft is still in review. Check what is public before trying again.'):
        t('変更を確認できません。権限と最新の公開版を確認してください。','Check your permissions and reload the latest publication.')
      const retry=button(capacity?t('一覧に戻る','Back to list'):t('再読み込み','Reload'),()=>load())
      body.replaceChildren(retry)
      retry.focus()
    }
  }
  function label(row){
    return row.revision?kinds[row.key.slice(4)]+' · v'+row.revision:'#'+row.key.slice(6)+' '+row.title
  }
  function act(action,keys,message,translationOnlyKeys){
    if(confirm(message))load({action,keys,translationOnlyKeys,agent:model.agent,confirmed:true,revision:model.revision,version:model.version})
  }
  function compare(row,data){
    const back=button(t('一覧に戻る','Back to list'),()=>load())
    body.append(back,node('h3',label(row)))
    const translated=data.answer||data.published
    for(const [i,source] of data.parts.entries()){
      const pair=node('div','','localePair')
      const column=(name,text)=>{
        const div=node('div')
        div.append(node('strong',name),node('pre',text))
        pair.append(div)
      }
      column(t('公開中の原文','Public original'),source)
      if(translated)column(data.answer?t('AIの訳文案','AI draft'):t('公開中の訳文','Published translation'),translated[i])
      body.append(pair)
    }
    if(data.answer)body.append(button(t('確認した訳文を公開','Publish reviewed translation'),()=>
      act('publish',[row.key],t('この訳文をログイン不要の公開ページに表示しますか？','Publish this translation for anyone to read?')),'primary'))
    if(row.published)body.append(button(t('訳文を非公開にする','Unpublish translation'),()=>
      act('hide',[row.key],t('この訳文を取り下げ、原文表示に戻しますか？','Remove this translation and display the original?'))))
    if(row.status!=='none')body.append(button(t('この依頼を取り消す','Cancel this request'),()=>
      act('cancel',[row.key],t('この依頼と未公開の訳文を破棄しますか？','Discard this request and its draft?'))))
  }
  function list(){
    const toolbar=node('div','','line')
    const select=node('select')
    select.setAttribute('aria-label',t('翻訳先','Target language'))
    const languages=new Intl.DisplayNames([document.documentElement.lang],{type:'language'})
    for(const code of model.languages)select.add(new Option(languages.of(code),code))
    select.value=language
    select.onchange=()=>{language=select.value;load()}
    const agent=model.agent?.name||t('翻訳担当AIなし','No translator assigned')
    toolbar.append(select,node('strong',agent),button(t('更新','Refresh'),()=>load()))
    body.append(toolbar)
    if(!model.agent){
      body.append(node('p',t('メンバーのAIエージェントに翻訳専用の権限を設定してください。','Assign a dedicated translator under Members → AI agents.')),
        button(t('メンバーを開く','Open members'),()=>{reset();showPage('admin');el('showAgents').click()}))
    }
    const tasks=model.items.filter(row=>row.status!=='none')
    const blocked=!!tasks.length||!model.agent||model.stopped
    body.append(node('p',model.stopped?t('緊急停止中','Emergency stop active'):tasks.length?
      t('依頼中と確認待ちの処理が終わると、次の一括依頼ができます。','Complete or cancel this batch before starting another.'):
      t('課題は外部AI送信を許可した公開件名・本文だけ、文書は選択した公開版だけを送ります。訳文は確認後に個別に公開できます。',
        'Only permitted public titles, descriptions and selected published document versions are sent. Review each draft before publishing.')))
    if(tasks.length&&model.until){
      const until=new Date(model.until).toLocaleString(document.documentElement.lang)
      body.append(node('p',t('依頼・確認の期限　','Request and review deadline · ')+until))
    }
    const actions=node('div','','line')
    const picks=new Map()
    const selectedKeys=()=>[...picks].filter(([,box])=>box.checked&&!box.disabled).map(([key])=>key)
    const limited=model.items.filter(row=>row.canConsent)
    if(!blocked&&limited.length){
      const scope=node('label','','localeScope')
      const allow=node('input')
      allow.id='localeConsent'
      allow.type='checkbox'
      allow.onchange=()=>{
        for(const row of limited){
          const box=picks.get(row.key)
          box.disabled=!allow.checked
          if(!allow.checked)box.checked=false
        }
        scope.classList.toggle('active',allow.checked)
        count()
      }
      scope.append(allow,node('span',t('今回の翻訳に限り、AI送信がオフの公開課題も選択できるようにする',
        'Include public issues with AI sharing off for this translation request only')))
      body.append(scope,node('p',t('選択した課題の公開件名と公開本文だけを翻訳担当AIに送信します。他のAIへの送信設定は変わりません。',
        'Only the selected public titles and public descriptions go to the translator. Sharing with other agents stays unchanged.')))
    }
    const send=button('',()=>{
      const keys=selectedKeys()
      const consent=limited.filter(row=>keys.includes(row.key)).map(row=>row.key)
      const reminder=consent.length?t('\nうち課題 '+consent.length+' 件は今回の翻訳だけに送信を許可します。他のAIへの許可は変更しません。',
        '\n'+consent.length+' issues will be shared for this translation only. Other AI permissions stay unchanged.'):''
      act('request',keys,t(agent+' に選択した公開原文 '+keys.length+' 件を外部送信して翻訳を依頼しますか？',
        'Send '+keys.length+' selected public originals to '+agent+' for translation?')+reminder,consent)
    },'primary')
    function count(){
      const n=selectedKeys().length
      send.disabled=!n||n>500
      send.textContent=t(n+'件を翻訳依頼','Request translation ('+n+')')
    }
    if(!blocked)actions.append(button(t('未翻訳を選択','Select untranslated'),()=>{
      for(const row of model.items){
        const box=picks.get(row.key)
        if(box)box.checked=!box.disabled&&!row.published
      }
      count()
    }),button(t('選択解除','Clear selection'),()=>{for(const b of picks.values())b.checked=false;count()}),send)
    if(tasks.length)actions.append(button(t('残りの依頼を取り消す','Cancel remaining requests'),()=>
      act('cancel',tasks.map(x=>x.key),t('未公開の訳文を含めて残りの依頼をすべて取り消しますか？','Cancel remaining requests and discard drafts?'))))
    body.append(actions)
    if(!model.items.length)body.append(node('p',t('公開中の原文はありません。','No published sources.')))
    for(const row of model.items){
      const item=node('div','','localeItem')
      item.dataset.key=row.key
      const info=node('label')
      if((row.allowed||row.canConsent)&&!blocked){
        const input=node('input')
        input.type='checkbox'
        input.disabled=!row.allowed
        input.onchange=count
        info.append(input)
        picks.set(row.key,input)
      }
      info.append(node('span',label(row)))
      const state=status[row.status]||(row.published?t('公開中','Published'):row.canConsent?t('翻訳限定','Translation only'):
        row.allowed?t('未翻訳','Untranslated'):t('送信対象外','Excluded'))
      item.append(info,node('small',state),button(t('確認','View'),()=>load(null,row.key)))
      body.append(item)
    }
    count()
  }
  open.onclick=()=>{project=selected;dialog.showModal();load()}
  return {reset}
})()
