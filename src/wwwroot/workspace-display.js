'use strict'
const workspaceDisplay=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const name=t('機能の表示レベル','Feature visibility')
  const presets=[
    [t('ライト','Light'),t('課題・カンバン・コメントとAI連携','Issues, board, comments and AI integrations')],
    [t('独立検証','Independent verification'),t('要件適合チェックと再現手順を追加','Adds requirements checks and replay')],
    [t('チーム開発','Team development'),t('開発文書・意思決定・PR・運用などを追加','Adds documents, decisions, pull requests and operations')],
    [t('統治・監査','Governance and audit'),t('憲章・審議・監査・クラウドを追加（全表示）','Adds the charter, deliberations, audit and cloud (all features)')]
  ].map(([title,detail],i)=>['Lv.'+(i+1)+' '+title,detail])
  function includesPrevious(level){
    if(level===0)return ''
    const previous=presets[level-1][0]
    return t(previous+'を含む','Includes '+previous)
  }
  const features={
    verification:t('要件適合チェック','Requirements checks'),
    replay:t('再現・検証と端末','Replay, testing and devices'),
    documents:t('開発3文書','Development documents'),
    decisions:t('意思決定','Decisions'),
    records:t('意思決定記録・ADR','Decision records and ADRs'),
    pulls:t('プルリクエストとGit連携','Pull requests and Git'),
    operations:t('保守・運用','Operations'),
    tools:t('課題の分析・翻訳・作業記録・引き継ぎ','Issue analysis, translation, work logs and handoffs'),
    charter:t('プロジェクト憲章','Project charter'),
    chamber:t('要件審議とAIへの作業委託','Requirements deliberation and AI work orders'),
    audit:t('システム監査','System audit'),
    cloud:t('クラウド見積と試験予算','Cloud estimates and trial budget')
  }
  const keywords=[...presets.flat(),...Object.values(features),'文明レベル'].join(' ')
  const pages={specDoc:'documents',basicDoc:'documents',detailDoc:'documents',journal:'audit',devices:'replay',trialBudget:'cloud'}
  const tools={
    gitImport:'pulls',pullQueue:'pulls',gitPanel:'pulls',procedurePanel:'replay',rechecks:'verification',
    workPanel:'chamber',delegationPanel:'chamber',openHandoffs:'tools',
    workThreads:'tools',translationPanel:'tools',inspectionPanel:'tools',effortPanel:'tools',drillPanel:'tools'
  }
  let active=null,levels=[],dialog=null,expanded=false,pinned=false
  const signature=()=>selected+'|'+(active?.revision??'')
  function summary({level,extras}){
    const count=extras.length
    const added=count?t(' ＋ '+count+'機能',' + '+count+(count===1?' extra':' extras')):''
    const included=includesPrevious(level)
    return presets[level][0]+added+(included?t('（'+included+'）',' · '+included):'')
  }
  const description=()=>active?summary(active)+t('　プロジェクト共通',' · Shared by the project'):t('すべて表示','All features')
  const optional=key=>!!active&&!active.extras.includes(key)&&levels.some((keys,i)=>i>active.level&&keys.includes(key))
  function mark(link,id){
    // A focused duty must keep its own landing page in the primary menu.
    const home=dutyRoles.length===1&&dutyHome[dutyRoles[0]]===id
    if(!home&&optional(pages[id]||id))link.classList.add('displaySecondary')
    if(id==='decisions')link.classList.toggle('displayPinned',pinned)
  }
  function pending(value){
    pinned=value
    for(const link of document.querySelectorAll('#railNav [data-page=decisions],#overviewLinks a:has(.proposalCount)'))
      link.classList.toggle('displayPinned',value)
  }
  function bind(value,groups){
    levels=groups||[]
    active=levels.length===presets.length?value:null
    expanded=false
    document.body.classList.remove('displayExpanded')
    for(const [id,key] of Object.entries(tools))el(id).classList.toggle('displaySecondary',optional(key))
    for(const link of el('issueNav').querySelectorAll('a')){
      const target=link.dataset.target||link.hash.slice(1)
      link.classList.toggle('displaySecondary',optional('replay')&&['playVersion','recipeSummary'].includes(target))
    }
    for(const id of ['issueNav','issueTools'])el(id).querySelector('.displayToggle')?.remove()
    const navToggle=el('railNav').querySelector('.displayToggle')
    if(navToggle)renderToggle(navToggle)
  }
  function reset(){
    if(dialog){dialog.close();dialog.remove();dialog=null}
    pinned=false
    bind(null,[])
  }
  function renderToggle(control){
    control.setAttribute('aria-expanded',String(expanded))
    const label=expanded?t('追加機能をたたむ','Collapse extras'):t('その他の機能','More features')
    control.title=expanded?t('この画面をプロジェクトの基本表示に戻します','Return to the project display preset'):
      t('権限のある機能をこのタブで一時表示します','Temporarily show all available features in this tab')
    control.replaceChildren(workspaceIcon('next'),node('span',label))
  }
  function offer(box){
    const scope=box.id==='issueNav'?el('issues'):box
    if(box.querySelector('.displayToggle')||!scope.querySelector('.displaySecondary'))return
    const control=button('',event=>{
      expanded=!expanded
      document.body.classList.toggle('displayExpanded',expanded)
      for(const toggle of document.querySelectorAll('.displayToggle'))renderToggle(toggle)
      if(expanded&&event.detail===0){
        const first=[...scope.querySelectorAll('.displaySecondary:not(.displayPinned,[aria-current])')].find(n=>n.getClientRects().length)||
          scope.querySelector('.documentGroup:has(.displaySecondary) summary')
        if(first)moveFocus(first.closest('.documentGroup')?.querySelector('summary')||first.querySelector('summary')||first)
      }
    },'displayToggle')
    control.type='button'
    control.setAttribute('aria-controls',box.id==='issueNav'?['issueNav',...Object.keys(tools).filter(id=>!el('issueTools').contains(el(id)))].join(' '):box.id)
    renderToggle(control)
    if(box.id==='overviewLinks'){
      const guide=node('div','','displayGuide')
      const badge=node('strong',summary(active))
      const note=node('span',t('追加の機能はこのタブだけで開けます。判断待ちは常に表示します。',
        'Show extra features in this tab. Pending decisions stay visible.'))
      guide.append(badge,note,control)
      box.append(guide)
    }else box.insertBefore(control,box.querySelector('[data-page=projectSettings]'))
  }
  // When review data is unavailable, keep the order and its stop control reachable.
  function govern(required){
    for(const id of ['workPanel','delegationPanel'])el(id).classList.toggle('displayPinned',required)
  }
  function issue(list,detail){
    if(list)offer(el('issueTools'))
    if(detail)offer(el('issueNav'))
    const extra=el('issueNav').querySelector('.displayToggle')
    if(extra)extra.hidden=!detail||!current
    const more=el('issueTools').querySelector('.displayToggle')
    if(more)more.hidden=!list
  }
  function editor(box,initial,save){
    let level=initial.level
    const chosen=new Set(initial.extras)
    const cards=node('fieldset','','visibilityLevels')
    cards.append(node('legend',t('基本の表示','Project preset')))
    const extras=node('details','','visibilityExtras')
    const more=node('summary','')
    const list=node('div','','visibilityChoices')
    extras.open=chosen.size>0
    extras.append(more,list)
    const hint=node('p','','visibilityResult')
    hint.setAttribute('role','status')
    function selection(){
      return {revision:initial.revision,level,extras:levels.slice(level+1).flat().filter(key=>chosen.has(key))}
    }
    function preview(){
      const next=selection()
      save.disabled=next.level===initial.level&&next.extras.join()===initial.extras.join()
      more.textContent=t('個別に追加表示','Show additional features')+' ('+next.extras.length+')'
      hint.textContent=t('保存後　','After saving · ')+summary(next)
    }
    function draw(){
      list.replaceChildren()
      for(const key of levels.slice(level+1).flat()){
        const label=node('label')
        const check=document.createElement('input')
        check.type='checkbox'
        check.value=key
        check.checked=chosen.has(key)
        check.onchange=()=>{if(check.checked)chosen.add(key);else chosen.delete(key);preview()}
        label.append(check,node('span',features[key]))
        list.append(label)
      }
      extras.hidden=!list.childElementCount
      preview()
    }
    presets.forEach(([title,detail],index)=>{
      const label=node('label')
      const radio=document.createElement('input')
      radio.type='radio'
      radio.name='display-level'
      radio.value=String(index)
      radio.checked=index===level
      radio.onchange=()=>{level=index;draw()}
      const text=node('span')
      const help=node('small')
      if(index>0)help.append(includesPrevious(index),node('br'))
      help.append(detail)
      text.append(node('strong',title),help)
      label.append(radio,text)
      cards.append(label)
    })
    box.replaceChildren(cards,extras,hint)
    draw()
    return selection
  }
  function open(){
    if(dialog||!selected||!dutyRoles.includes('manage'))return
    const project=selected,session=token
    const path='/'+project+'/workspace-display'
    const box=node('dialog')
    dialog=box
    const valid=()=>dialog===box&&token===session&&selected===project&&dutyRoles.includes('manage')
    box.id='workspaceDisplay'
    box.setAttribute('aria-labelledby','displayTitle')
    const title=node('h2',name)
    title.id='displayTitle'
    const intro=node('p',t('全メンバーの基本表示を変更します。権限、審査条件、公開画面は変わりません。',
      'Choose what members see by default. Permissions, review rules and public pages stay the same.'))
    const body=node('div','','visibilityForm')
    const status=node('p','','visibilityStatus')
    status.setAttribute('role','status')
    const cancel=button(dgText('キャンセル'),()=>box.close())
    const save=button(t('保存','Save'),submit,'primary')
    save.id='saveWorkspaceDisplay'
    const retry=button(t('最新の設定を読み込む','Reload settings'),load)
    retry.id='reloadWorkspaceDisplay'
    const footer=node('div','','visibilityActions')
    footer.append(retry,cancel,save)
    box.append(title,node('strong',el('heading').textContent,'visibilityProject'),intro,body,status,footer)
    let saving=false,selection
    box.oncancel=event=>{if(saving)event.preventDefault()}
    box.onclose=()=>{
      box.remove()
      if(dialog!==box)return
      dialog=null
      if(selected===project&&page==='projectSettings')moveFocus(el('openWorkspaceDisplay'))
    }
    function update(next){
      if(active?.revision===next.revision)return
      bind(next,levels)
      settingsDesk.project(allowedPages().map(([key])=>key),false)
      updateNavigation()
    }
    function failure(error){
      const denied=[403,404].includes(error.status)
      if(denied)body.replaceChildren()
      status.textContent=denied?t('このプロジェクトの管理権限を確認してください。','Check your access as a project administrator.'):
        error.status===409?t('別の管理者が変更しました。最新の設定を読み込み、選び直してください。','The settings changed. Reload and choose again.'):
        t('設定を確認できませんでした。接続を確認して最新の設定を読み込んでください。','Could not confirm the settings. Check your connection and reload.')
      retry.hidden=denied
      save.disabled=true
      body.inert=true
      moveFocus(denied?cancel:retry)
    }
    async function load(){
      body.inert=true
      save.disabled=retry.hidden=true
      status.textContent=dgText('読み込み中…')
      try{
        const data=await api(path)
        if(!valid())return
        update(data)
        selection=editor(body,data,save)
        body.inert=false
        status.textContent=t('変更は他のメンバーがプロジェクトを開き直すと反映されます。','Other members see changes when they reopen the project.')
        moveFocus(body.querySelector('input:checked'))
      }catch(error){if(valid())failure(error)}
    }
    async function submit(){
      if(saving||save.disabled||!valid())return
      saving=body.inert=cancel.disabled=save.disabled=true
      status.textContent=t('保存中…','Saving…')
      try{
        const result=await api(path,'PUT',selection())
        if(!valid())return
        update(result)
        box.close()
        setNotice(t('機能の表示を変更しました。','Feature visibility updated.'))
      }catch(error){
        if(valid()){
          saving=cancel.disabled=false
          failure(error)
        }
      }
    }
    document.body.append(box)
    box.showModal()
    load()
  }
  const highlightKeys=()=>active?.level<3&&!usesReader('clients')
  return {name,keywords,description,bind,reset,signature,mark,offer,issue,pending,open,highlightKeys,govern}
})()
