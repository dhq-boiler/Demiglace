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
  const review=node('div','','localeReview')
  review.hidden=true
  header.append(title,button(t('閉じる','Close'),()=>dialog.close()))
  dialog.append(header,notice,review,body)
  document.body.append(dialog)
  const open=el('guestLocales')
  open.textContent=t('公開翻訳','Translations')
  const kinds={charter:t('プロジェクト憲章','Charter'),requirements:t('要件定義書','Requirements'),
    basic:t('基本設計書','Basic design'),detailed:t('詳細設計書','Detailed design')}
  const status={queued:t('依頼済み','Queued'),running:t('翻訳中','Translating'),review:t('確認待ち','Review'),
    stopped:t('送信停止で中止','Cancelled by transfer stop'),failed:t('失敗・原文を維持','Failed · original retained'),stale:t('依頼失効','Expired')}
  let project,generation=0,language='en',model
  function clearBody(){
    review.hidden=true
    review.replaceChildren()
    body.replaceChildren()
  }
  function reset(){
    ++generation
    dialog.close()
    project=model=null
    clearBody()
    notice.textContent=''
  }
  dialog.onclose=()=>{if(!dialog.open)reset()}
  async function load(command,key,restore){
    const version=++generation
    const url='/'+project+'/guest/locales/'+language
    const valid=()=>version===generation&&selected===project&&dialog.open
    clearBody()
    notice.textContent=t('確認中…','Loading…')
    try{
      const disable=command?.action==='disable'
      if(disable){
        await api(url+'/automatic','POST',command)
        if(!valid())return
        command=null
      }
      const decision=command?.autoReview
      const data=await api(url+(decision?'/auto-review':key?'?key='+encodeURIComponent(key):''),command?'POST':'GET',decision??command??undefined)
      if(!valid())return
      notice.textContent=''
      if(key){
        if(data.version!==model.version||data.revision!==model.revision)throw new Error()
        compare(model.items.find(row=>row.key===key),data,restore)
      }else{
        if(restore&&(data.version!==model.version||data.revision!==model.revision)){
          restore=null
          notice.textContent=t('一覧が変わったため選択を解除しました。','The list changed. Your selection was cleared.')
        }
        const priorCheck=model?.reviewPolicy?.history.at(-1)?.at
        model=data
        list(restore?.keys)
        if(decision){
          const last=data.reviewPolicy.history.at(-1)
          const checked=model.reviewPolicy.enabled&&last&&last.at!==priorCheck
          notice.textContent=decision.action==='disable'?t('自動承認を解除しました。公開済みの訳文は維持されます。','Automatic approval disabled. Published translations are unchanged.'):
            checked?t('自動判定で'+last.published+'件を公開し、'+last.held+'件を保留しました。',last.published+' published · '+last.held+' held after automatic checks.'):
            t('自動承認を有効にしました。','Automatic approval enabled.')
        }
        if(disable)notice.textContent=t('自動英訳を解除しました。公開済みの訳文は維持されます。','Automatic translation disabled. Published translations are unchanged.')
        if(command?.action==='publish')notice.textContent=t('訳文を'+command.keys.length+'件公開しました。',
          'Translations published: '+command.keys.length)
      }
      const previous=!key&&restore?.key&&body.querySelector('[data-key="'+CSS.escape(restore.key)+'"] button')
      body.scrollTop=previous?restore.top:0
      const target=previous||(decision&&el('localeReviewToggle'))||review.querySelector('input')||body.querySelector('button:enabled')
      target?.focus({preventScroll:!decision})
    }catch(error){
      if(!valid())return
      const capacity=error.status===413&&command?.action==='publish'
      const conflict=error.status===409
      notice.textContent=capacity?
        t('公開データの容量上限を超えます。訳文案は確認待ちのままです。公開範囲を見直してから、もう一度確認してください。',
          'The public data size limit would be exceeded. The draft is still in review. Check what is public before trying again.'):
        conflict?t('依頼の状態や原文が変わったか、期限が切れました。再読み込みして公開状況を確認してください。',
          'The request or source changed, or the review period expired. Reload to check what is public.'):
        t('変更を確認できません。権限と最新の公開版を確認してください。','Check your permissions and reload the latest publication.')
      const retry=button(capacity?t('一覧に戻る','Back to list'):t('再読み込み','Reload'),
        ()=>load(null,null,capacity?{keys:command.keys}:null))
      clearBody()
      body.replaceChildren(retry)
      retry.focus()
    }
  }
  function label(row){
    if(row.key==='project-name')return t('プロジェクト名','Project name')+' · '+row.title
    if(row.key.startsWith('state-'))return t('状態名','Status')+' · '+row.title
    if(row.commentAt){
      const time=new Date(row.commentAt).toLocaleString(document.documentElement.lang)
      return '#'+row.key.split('-')[1]+t(' コメント',' Comment')+' · '+time+' · '+row.title
    }
    return row.revision?kinds[row.key.slice(4)]+' · v'+row.revision:'#'+row.key.slice(6)+' '+row.title
  }
  function breakdown(selected){
    const count=prefix=>selected.filter(row=>row.key.startsWith(prefix)).length
    const docs=count('doc-'),issues=count('issue-'),comments=count('comment-')
    const names=count('state-')+count('project-')
    const local=selected.filter(row=>row.local).length
    return [t('文書 '+docs+'件・課題 '+issues+'件','Documents: '+docs+' · Issues: '+issues),
      comments&&t('コメント '+comments+'件','Comments: '+comments),
      names&&t('名称 '+names+'件','Names: '+names),
      local&&t('うち手入力 '+local+'件','Includes '+local+' manual drafts')].filter(Boolean).join(t('・',' · '))
  }
  function act(action,keys,message,translationOnlyKeys){
    if(action==='request'&&model.reviewPolicy?.enabled)
      message+=t('\n検査に合格した訳文は自動承認され、一般公開されます。','\nPassing translations will be automatically approved and made public.')
    if(confirm(message))load({action,keys,translationOnlyKeys,agent:model.agent,confirmed:true,revision:model.revision,
      version:model.version,reviewRevision:model.reviewPolicy?.revision})
  }
  function compare(row,data,restore){
    const back=button(t('一覧に戻る','Back to list'),()=>load(null,null,restore))
    body.append(back,node('h3',label(row)))
    if(row.reviewProblem)body.append(node('p',t('自動承認の保留理由　','Automatic approval held · ')+reasonFor(row.reviewProblem),'localeHold'))
    if(row.autoReviewed)body.append(node('p',t('現在の公開訳は自動承認されたものです。','The published translation was automatically approved.')))
    const translated=data.answer||data.published
    for(const [i,source] of data.parts.entries()){
      const pair=node('div','','localePair')
      const column=(name,text)=>{
        const div=node('div')
        div.append(node('strong',name),node('pre',text))
        pair.append(div)
      }
      column(t('公開中の原文','Public original'),source)
      const caption=row.local?t('手入力の訳文案','Manual draft'):t('AIの訳文案','AI draft')
      if(translated)column(data.answer?caption:t('公開中の訳文','Published translation'),translated[i])
      body.append(pair)
    }
    if(row.canDraft)draftEditor(row,data)
    if(data.answer)body.append(button(t('確認した訳文を公開','Publish reviewed translation'),()=>
      act('publish',[row.key],t('この訳文をログイン不要の公開ページに表示しますか？','Publish this translation for anyone to read?')),'primary'))
    if(row.published)body.append(button(t('訳文を非公開にする','Unpublish translation'),()=>
      act('hide',[row.key],t('この訳文を取り下げ、原文表示に戻しますか？','Remove this translation and display the original?'))))
    if(row.status!=='none')body.append(button(t('この依頼を取り消す','Cancel this request'),()=>
      act('cancel',[row.key],t('この依頼と未公開の訳文を破棄しますか？','Discard this request and its draft?'))))
  }
  function draftEditor(row,data){
    const form=node('form','','localeDraft')
    const automatic=model.reviewPolicy?.enabled
    form.append(node('p',automatic?t('この原文はAIには送りません。手入力の訳文は検査に合格すると直ちに一般公開されます。',
      'This source stays local. Your manual draft will go public immediately if it passes the checks.'):t('安全検査により、この原文は翻訳担当AIに送れません。訳文案をここで入力して、公開前の確認に回せます。',
      'This source cannot be sent to the translator. Enter a draft here for review before publication.')))
    const fields=data.parts.map((_,i)=>{
      const label=node('label',t('訳文案 ','Draft ')+(i+1)+' / '+data.parts.length)
      const field=node('textarea')
      field.lang=language
      field.spellcheck=false
      field.required=true
      field.rows=5
      field.value=data.published?.[i]||''
      label.append(field)
      form.append(label)
      return field
    })
    const submit=node('button',automatic?t('検査して合格時に公開','Check and publish if passed'):t('確認待ちとして保存','Save for review'),'primary')
    submit.type='submit'
    form.append(submit)
    body.append(form)
    form.onsubmit=async event=>{
      event.preventDefault()
      if(submit.disabled)return
      const texts=fields.map(field=>field.value)
      const empty=fields.find(field=>!field.value.trim())
      if(empty){empty.focus();return}
      if(automatic&&!confirm(t('検査に合格したら、この訳文をログイン不要の公開ページに表示しますか？',
        'Publish this translation for everyone if the checks pass?')))return
      const version=++generation
      submit.disabled=true
      notice.textContent=t('保存中…','Saving…')
      try{
        const next=await api('/'+project+'/guest/locales/'+language,'POST',{action:'draft',keys:[row.key],
          revision:model.revision,version:model.version,reviewRevision:model.reviewPolicy?.revision,confirmed:true,drafts:{[row.key]:texts}})
        if(version!==generation||!dialog.open||selected!==project)return
        clearBody()
        model=next
        list()
        const saved=next.items.find(item=>item.key===row.key)
        notice.textContent=automatic&&saved?.status==='none'&&saved.autoReviewed?t('訳文が検査に合格し、一般公開されました。','Translation passed the checks and is now public.'):
          automatic&&saved?.reviewProblem?t('確認待ちにしました。保留理由　','Held for review · ')+reasonFor(saved.reviewProblem):
          t('訳文案を確認待ちにしました。','Draft saved for review.')
        const target=review.querySelector('input')||el('localeReviewToggle')
        target?.focus()
      }catch(error){
        if(version!==generation||!dialog.open||selected!==project)return
        submit.disabled=false
        notice.textContent=error.status===422?t('訳文案が安全検査に通りませんでした。内容を確認してください。',
          'The draft did not pass safety checks. Review the text and try again.'):
          t('保存できません。入力内容を控えてから一覧に戻り、権限と最新の公開版を確認してください。',
            'Could not save. Copy your text, return to the list and check permissions and the latest source.')
      }
    }
  }
  function reviewControls(rows,picks,languageName){
    const all=node('input')
    all.id='localeSelectAll'
    all.type='checkbox'
    const label=node('label')
    label.append(all,node('strong',t('確認待ちを全選択（'+rows.length+'件）','Select all drafts ('+rows.length+')')))
    const summary=node('span')
    summary.setAttribute('role','status')
    const chosen=()=>rows.filter(row=>picks.get(row.key).checked)
    const publish=button('',()=>{
      const selected=chosen()
      if(!selected.length)return
      const replaced=selected.filter(row=>row.published).length
      const message=t(languageName+'の訳文'+selected.length+'件を承認し、ログイン不要の公開ページに今すぐ表示しますか？',
        'Approve and publish '+selected.length+' translations in '+languageName+' for anyone to read now?')
      const warning=replaced?t('\n公開中の訳文'+replaced+'件を差し替えます。','\nExisting translations to replace: '+replaced):''
      act('publish',selected.map(row=>row.key),message+'\n'+breakdown(selected)+warning)
    },'primary')
    publish.id='localePublish'
    function update(){
      const selected=chosen()
      const n=selected.length
      all.checked=n===rows.length
      all.indeterminate=n>0&&n<rows.length
      summary.textContent=languageName+' · '+breakdown(selected)
      publish.disabled=!n
      publish.textContent=t(n+'件を承認して公開','Approve and publish ('+n+')')
    }
    all.onchange=()=>{
      for(const row of rows)picks.get(row.key).checked=all.checked
      update()
    }
    for(const row of rows)picks.get(row.key).onchange=update
    review.append(label,summary,publish)
    review.hidden=false
    update()
  }
  function reasonFor(problem){
    const reasons={
      source:t('原文の安全検査','Source safety check'),answer:t('訳文の安全検査','Translation safety check'),
      structure:t('数字・書式・英語表記の不一致','Numbers, formatting or English text'),
      changed:t('原文・期限・権限の変更','Source, expiry or permission change'),
      withdrawn:t('訳文の取り下げ','Translation withdrawn'),capacity:t('公開容量の上限','Publication size limit')
    }
    return reasons[problem]||t('要確認','Check required')
  }
  function reviewPanel(){
    const policy=model.reviewPolicy
    if(!policy)return
    const panel=node('section','','localePolicy')
    panel.setAttribute('aria-labelledby','localeReviewName')
    const head=node('div','','line')
    const name=node('strong',t('確認待ちの自動承認','Automatic approval of drafts'))
    name.id='localeReviewName'
    const state=policy.enabled?t('有効','On'):policy.registered?t('停止中・再設定が必要','Paused · reconfigure'):t('無効','Off')
    head.append(name,node('span',state,'localePolicyState'))
    const counts=t('検査合格 '+policy.eligible+'件・保留 '+policy.held+'件',
      policy.eligible+' passed · '+policy.held+' held')
    const text=t('手入力とAIの訳案をサーバー内で検査します。有効にすると、今回と今後の合格分はすぐに一般公開されます。',
      'Manual and AI drafts are checked locally. When enabled, passing drafts go public immediately, including those already waiting.')
    const foot=node('div','','line')
    const count=node('small',counts)
    count.id='localeReviewCounts'
    foot.append(count)
    function change(action){
      const replacing=model.items.filter(row=>row.status==='review'&&row.published&&!row.reviewProblem).length
      const warning=replacing?t('公開中の訳文を最大'+replacing+'件差し替えます。','Up to '+replacing+' existing translations may be replaced.'):''
      const verify=action==='disable'?t('今後の自動承認を停止しますか？ 公開済みの訳文は残ります。',
        'Stop automatic approval? Existing translations will stay public.'):
        [action==='enable'?text:t('確認待ちを再検査し、合格した訳文を一般公開します。','Check pending drafts again and publish those that pass.'),
          counts,warning,t('訳の意味の正しさは判定できません。続けますか？','These checks cannot verify meaning. Continue?')].filter(Boolean).join('\n')
      if(confirm(verify))load({autoReview:{action,revision:policy.revision,book:model.revision,version:model.version,confirmed:true}})
    }
    if(policy.enabled&&policy.canEnable&&policy.eligible+policy.held>0){
      const apply=button(t('再検査して公開','Recheck and publish'),()=>change('apply'))
      apply.id='localeRecheck'
      foot.append(apply)
    }
    if(policy.registered||policy.canEnable){
      const toggle=button(policy.registered?t('自動承認を解除','Disable automatic approval'):t('自動承認を有効にする','Enable automatic approval'),
        ()=>change(policy.registered?'disable':'enable'))
      toggle.id='localeReviewToggle'
      toggle.disabled=!policy.registered&&(model.stopped||model.items.some(row=>row.status==='stale'))
      toggle.setAttribute('aria-describedby',count.id)
      foot.append(toggle)
    }else foot.append(node('small',t('有効化にはPOと管理者の両方の権限が必要です。','Only an owner with management access can enable this.')))
    panel.append(head,node('p',text),foot)
    if(!policy.registered&&model.items.some(row=>row.status==='stale'))
      panel.append(node('small',t('失効した依頼を取り消してから有効にしてください。','Cancel expired requests before enabling.')))
    const details=node('details')
    details.id='localeReviewHistory'
    details.append(node('summary',t('検査内容と履歴','Checks and history')),node('p',t(
      '原文と訳文の安全性、数字、リンク、チェック項目を確認します。意味の正しさは保証できません。保留理由や公開済みの訳文は一覧の「確認」から確認でき、個別に取り下げられます。',
      'Checks cover source and draft safety, numbers, links and checklist items. They cannot verify meaning. Use View to see a held draft or unpublish a translation.')))
    if(policy.history.length){
      const history=node('ol')
      for(const row of policy.history){
        const time=new Date(row.at).toLocaleString(document.documentElement.lang)
        history.append(node('li',time+' · '+t('公開 '+row.published+'件・保留 '+row.held+'件（検査対象のうち手入力 '+row.manual+'件）',
          row.published+' published · '+row.held+' held · '+row.manual+' manual drafts checked')))
      }
      details.append(node('small',t('直近20回まで、古い順','Last 20 checks, oldest first')),history)
    }else details.append(node('small',t('自動判定の履歴はありません。','No automatic checks yet.')))
    panel.append(details)
    body.append(panel)
  }
  function automaticPanel(auto){
    const jobs=new Map()
    if(!auto?.registered)return jobs
    const states={
      queued:t('自動英訳待ち','Queued for automatic translation'),running:t('自動英訳中','Translating automatically'),
      unsafe:t('原文の安全検査で保留','Source held by safety checks'),
      unsafeAnswer:t('訳文の検査で保留','Translation held by checks'),
      uncertain:t('翻訳判断を保留','Uncertain translation'),
      failed:t('翻訳失敗','Translation failed'),interrupted:t('翻訳中断','Interrupted'),
      expired:t('5分の期限切れ','5-minute deadline missed'),
      stopped:t('送信停止で中止','Cancelled by transfer stop'),changed:t('原文変更で中止','Source changed'),
      revoked:t('権限失効','Access revoked'),full:t('待ち行列の上限','Queue full'),capacity:t('公開容量の上限','Publication limit reached'),
      published:t('英訳を自動公開済み','English published automatically')
    }
    for(const job of auto.jobs){
      if(!Object.hasOwn(states,job.state))continue
      const busy=['queued','running'].includes(job.state)
      const published=job.state==='published'
      const stamp=new Date(busy?job.until:job.updated)
      const when=busy?t('期限 ','Due ')+stamp.toLocaleTimeString(document.documentElement.lang):
        published?stamp.toLocaleString(document.documentElement.lang,{dateStyle:'short',timeStyle:'short'}):t('原文を維持','Original retained')
      jobs.set(job.key,{busy,published,label:states[job.state],when})
    }
    const panel=node('section','','localeAutomatic')
    panel.setAttribute('aria-labelledby','localeAutomaticName')
    const name=node('strong',t('新規公開課題の自動英訳','Automatic English translation for new public issues'))
    name.id='localeAutomaticName'
    const status=model.transferStopped?t('外部AIへの送信停止中','External AI transfers blocked'):auto.stopped?t('緊急停止中','Emergency stop'):!auto.enabled?t('権限の確認が必要','Check permissions'):
      auto.online?t('稼働中','Online'):t('接続確認待ち','Waiting for connection')
    const head=node('div','','line')
    head.append(name,node('span',status+' · '+t('処理待ち・実行中 '+auto.pending+'件',auto.pending+' pending or running')))
    const stop=button(t('自動英訳を解除','Disable automatic translation'),()=>{
      if(confirm(t('新規受付と実行中の訳文の公開を止め、専用キーを失効します。公開済みの訳文は残ります。解除しますか？',
        'Stop accepting issues and prevent pending translations from being published? The dedicated key will be revoked. Published translations will stay online.')))
        load({action:'disable',revision:auto.revision})
    })
    stop.id='localeAutoDisable'
    const text=node('p',t('課題を初めて公開したとき、公開する件名・本文だけを安全検査後にCodexへ1回送ります。5分以内を目標に、検査に通った英訳を自動公開します。',
      'Only the public title and description are sent to Codex once, after checks. Checked translations are published automatically, with a target of 5 minutes from first publication.'))
    const foot=node('div','','line')
    foot.append(node('small',t('保留・期限切れは原文のままです。必要に応じて下の一覧から手動で対応してください。',
      'Held or expired issues keep the original. Use the list below for manual review.')),stop)
    panel.append(head,text,foot)
    if(auto.overflow)panel.append(node('strong',t('待ち行列の上限で対象外になった課題 '+auto.overflow+'件',
      'Issues skipped because the queue was full: '+auto.overflow)))
    body.append(panel)
    return jobs
  }
  function list(restored=[]){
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
    reviewPanel()
    const automatic=automaticPanel(model.automatic)
    body.append(node('h3',t('翻訳依頼と確認','Requests and review')))
    if(!model.agent){
      body.append(node('p',t('メンバーのAIエージェントに翻訳専用の権限を設定してください。','Assign a dedicated translator under Members → AI agents.')),
        button(t('メンバーを開く','Open members'),()=>{reset();showPage('admin');el('showAgents').click()}))
    }
    const tasks=model.items.filter(row=>row.status!=='none')
    const drafts=tasks.filter(row=>row.status==='review')
    const blocked=!!tasks.length||!model.agent||model.stopped
    body.append(node('p',model.transferStopped?t('プロジェクト設定で外部AIへの送信を停止中です。','External AI transfers are blocked in Project settings.'):model.stopped?t('緊急停止中','Emergency stop active'):drafts.length?
      t('確認待ちの訳文を選んで承認すると、ログイン不要の公開ページにすぐに表示されます。個別の「確認」で原文と訳文を比較できます。',
        'Approved translations are immediately visible to everyone. Choose View to compare a draft with its original.'):tasks.length?
      t('依頼中と確認待ちの処理が終わると、次の一括依頼ができます。','Complete or cancel this batch before starting another.'):
      t('選択した公開原文だけを送ります。外部送信できない原文は、PO兼管理者が「確認」から訳文案を入力できます。',
        'Only selected public text is sent. A project owner with management access can open View to enter a local draft for excluded sources.')))
    if(tasks.length&&model.until){
      const until=new Date(model.until).toLocaleString(document.documentElement.lang)
      body.append(node('p',t('依頼・確認の期限　','Request and review deadline · ')+until))
    }
    const actions=node('div','','line')
    const picks=new Map()
    const selectedKeys=()=>[...picks].filter(([,box])=>box.checked&&!box.disabled).map(([key])=>key)
    const limited=model.items.filter(row=>row.canConsent&&!automatic.get(row.key)?.busy)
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
      scope.append(allow,node('span',t('今回の翻訳に限り、公開課題・コメント・プロジェクト名・状態名の送信を個別に許可する',
        'Allow selected public issues, comments, project and status names for this translation request only')))
      body.append(scope,node('p',t('課題の件名と本文、各コメント、名称は別々に選べます。他のAIへの送信設定は変わりません。',
        'Select titles and descriptions separately from individual comments and names. Sharing with other agents stays unchanged.')))
    }
    const send=button('',()=>{
      const keys=selectedKeys()
      const consent=limited.filter(row=>keys.includes(row.key)).map(row=>row.key)
      const reminder=consent.length?t('\nうち '+consent.length+' 件は今回の翻訳だけに送信を許可します。他のAIへの許可は変更しません。',
        '\n'+consent.length+' items will be shared for this translation only. Other AI permissions stay unchanged.'):''
      act('request',keys,t(agent+' に選択した公開原文 '+keys.length+' 件を外部送信して翻訳を依頼しますか？',
        'Send '+keys.length+' selected public originals to '+agent+' for translation?')+'\n'+
        breakdown(model.items.filter(row=>keys.includes(row.key)))+reminder,consent)
    },'primary')
    function count(){
      const n=selectedKeys().length
      send.disabled=!n||n>500
      send.textContent=n>500?t('500件以内で選択してください','Select up to 500 items'):t(n+'件を翻訳依頼','Request translation ('+n+')')
    }
    if(!blocked)actions.append(button(t('未翻訳を選択','Select untranslated'),()=>{
      for(const row of model.items){
        const box=picks.get(row.key)
        if(box)box.checked=!box.disabled&&!row.published
      }
      count()
    }),button(t('選択解除','Clear selection'),()=>{for(const b of picks.values())b.checked=false;count()}),send)
    if(!blocked)body.append(actions)
    if(!model.items.length)body.append(node('p',t('公開中の原文はありません。','No published sources.')))
    for(const row of model.items){
      const item=node('div','','localeItem')
      item.dataset.key=row.key
      const info=node('label')
      const auto=automatic.get(row.key)
      if(row.status==='review'||((row.allowed||row.canConsent)&&!blocked&&!auto?.busy)){
        const input=node('input')
        input.type='checkbox'
        if(row.status==='review')input.checked=restored.includes(row.key)
        else{
          input.disabled=!row.allowed
          input.onchange=count
        }
        info.append(input)
        picks.set(row.key,input)
      }
      info.append(node('span',label(row)))
      const state=status[row.status]||(row.autoReviewed?t('自動承認・公開済み','Auto-approved · published'):row.autoPublished?t('英訳を自動公開済み','Published · AI translation'):
        row.published?t('公開中','Published'):row.canDraft?t('手入力のみ','Manual only'):row.canConsent?t('翻訳限定','Translation only'):
        row.allowed?t('未翻訳','Untranslated'):t('送信対象外','Excluded'))
      const detail=node('small',state+(row.local?t(' · 手入力',' · Manual'):''))
      if(row.reviewProblem){
        detail.className='localeAutoState'
        detail.append(node('span',t('保留 · ','Held · ')+reasonFor(row.reviewProblem),'localeHold'))
      }
      if(auto&&row.status==='none'&&auto.published===row.published&&(!auto.published||row.autoPublished)){
        detail.className='localeAutoState'
        detail.replaceChildren(node('strong',auto.label),node('span',auto.when))
      }
      item.append(info,detail,button(t('確認','View'),()=>load(null,row.key,
        {key:row.key,top:body.scrollTop,keys:selectedKeys()})))
      body.append(item)
    }
    if(drafts.length)reviewControls(drafts,picks,languages.of(language))
    if(tasks.length)body.append(button(t('残りの依頼を取り消す','Cancel remaining requests'),()=>
      act('cancel',tasks.map(x=>x.key),t('未公開の訳文を含めて残りの依頼をすべて取り消しますか？','Cancel remaining requests and discard drafts?'))))
    if(!blocked)count()
  }
  open.onclick=()=>{project=selected;dialog.showModal();load()}
  return {reset}
})()
