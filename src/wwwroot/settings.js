'use strict'
const settingsDesk=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const projectName=t('プロジェクト設定','Project settings')
  const personalName=t('プリファレンス','Preferences')
  const nested=new Set(['admin','tagManager','clients','protection'])
  const labels={
    projectSettings:projectName,personalSettings:personalName,
    projectGuide:t('基本情報、公開と権限、開発の設定','Project details, access and development'),
    personalGuide:t('表示言語・テーマ・通知・実行キー','Language, theme, notifications and submit key')
  }
  const search=el('settingSearch')
  const groups=el('settingGroups')
  const controls=['renameProject','guestSettings','documentVisibility','guestLocales','openModeration']
  let scope=''
  function initialize(){
    el('settingsTitle').textContent=projectName
    el('personalTitle').textContent=personalName
    el('settingReturn').append(workspaceIcon('projectSettings'),projectName)
    el('settingReturn').onclick=navigateTo('projectSettings')
    search.placeholder=t('設定を検索','Find a setting')
    search.setAttribute('aria-label',search.placeholder)
    el('settingEmpty').textContent=t('該当する設定がありません。別の語句をお試しください。','No matching settings. Try another search.')
    el('clearSettingSearch').textContent=t('クリア','Clear')
    el('clearSettingSearch').onclick=()=>{search.value='';filter();search.focus()}
    search.addEventListener('input',filter)
    search.onkeydown=e=>{
      if(e.key==='Escape'&&search.value){
        e.preventDefault()
        search.value=''
        filter()
      }
    }
    el('renameProject').textContent=t('名前・ロゴを変更','Edit name or logo')
    el('guestSettings').dataset.action=t('変更','Change')
    el('showPersonal').textContent=personalName
    el('showPersonal').onclick=navigateTo('personalSettings')
    el('settingScope').textContent=t('表示言語・テーマ・実行キーの変更は','For language, theme and submit shortcuts, open')
    el('poAccess').querySelector('h3').textContent=t('参加申請と公開ページ','Applications and showcase')
    el('poAccess').querySelector('p').textContent=t('プロダクトオーナー向け。参加の受付と、選んだ課題だけを載せる公開ページを管理します。','For product owners. Manage requests to join and a separate public page for selected issues.')
    el('publishDesk').querySelector('summary').textContent=t('選択した課題の公開ページ','Showcase of selected issues')
    initPersonal()
  }
  function filter(){
    const words=search.value.normalize('NFKC').trim().toLowerCase().split(/\s+/)
    let count=0
    for(const group of groups.children){
      const heading=group.querySelector('h3').textContent
      for(const row of group.querySelectorAll('.settingRow')){
        const text=(heading+' '+row.textContent+' '+(row.dataset.keywords||'')).normalize('NFKC').toLowerCase()
        row.hidden=!words.every(w=>text.includes(w))
        if(!row.hidden)count++
      }
      group.hidden=!group.querySelector('.settingRow:not([hidden])')
    }
    const owner=el('poAccess')
    const ownerText=[...owner.querySelectorAll(':scope > h3,:scope > p,:scope > details > summary')].map(n=>n.textContent).join(' ').toLowerCase()
    owner.classList.toggle('offPage',!words.every(w=>ownerText.includes(w)))
    if(!owner.hidden&&!owner.classList.contains('offPage'))count++
    el('clearSettingSearch').hidden=!search.value
    el('settingMatches').textContent=search.value.trim()?t(count+'件',count+(count===1?' match':' matches')):''
    el('settingEmpty').hidden=count!==0
  }
  function project(allowed,changed){
    const next=selected+'|'+dutyRoles.join()
    if(scope!==next||changed)search.value=''
    scope=next
    const can=id=>allowed.includes(id)
    const access=dutyAccess(dutyRoles)
    const manage=dutyRoles.includes('manage')
    const stop=manage&&dutyRoles.includes('read')
    const link=el('showPersonal')
    link.href=projectPath('personalSettings')
    const bank=el('settingControls')
    for(const id of controls)bank.append(el(id))
    groups.replaceChildren()
    let section
    function group(name){
      section=node('section','','settingGroup')
      section.append(node('h3',name))
    }
    function row(icon,name,description,control,keywords=''){
      if(control.hidden)return
      const pageLink=control.tagName==='A'
      const entry=pageLink?control:node('div')
      entry.className='settingRow'
      entry.dataset.keywords=keywords
      const copy=node('span','','settingText')
      copy.append(node('strong',name),node('span',description))
      entry.append(workspaceIcon(icon),copy,pageLink?workspaceIcon('next'):control)
      if(!pageLink){
        copy.id='setting-'+control.id
        control.setAttribute('aria-describedby',copy.id)
      }
      section.append(entry)
      if(!section.parentNode)groups.append(section)
    }
    function destination(id,name,description,keywords=''){
      if(!can(id))return
      const link=node('a')
      link.dataset.setting=id
      link.href=projectPath(id)
      link.onclick=navigateTo(id)
      row(id,name,description||access[id],link,keywords)
    }
    group(t('基本情報と公開','General and visibility'))
    row('edit',t('プロジェクト名とロゴ','Name and logo'),t('プロジェクトの表示名、ロゴ、変更履歴','Project name, image and change history'),el('renameProject'))
    row('projectSettings',t('プロジェクトの公開範囲','Project visibility'),
      dutyRoles.includes('po')?t('公開する課題・本文・履歴・表示名を確認','Review the issues, descriptions, history and display names visible to guests'):
        t('一般公開を停止してプロジェクト内に限定','Stop public access and limit visibility to project members'),el('guestSettings'),'Public Private')
    row('books',t('公開する文書','Public documents'),
      t('プロジェクト憲章と開発3文書の公開版を指定','Choose published versions of the charter and development documents'),el('documentVisibility'))
    row('languages',t('公開コンテンツの翻訳','Public content translations'),
      t('翻訳依頼、確認待ち、自動英訳と自動承認','Request or review translations and manage automatic translation and approval'),el('guestLocales'),'English i18n')
    group(t('メンバーと権限','People and access'))
    if(dutyRoles.includes('po')&&dutyRoles.some(role=>['read','write','run','approve'].includes(role))){
      const transfers=button(t('送信設定','Transfer settings'),()=>aiTransfers.open())
      transfers.id='openAiTransfers'
      transfers.type='button'
      transfers.setAttribute('aria-haspopup','dialog')
      row('agent',t('外部AIへの送信','External AI transfers'),
        t('公開課題の一括許可、課題ごとの拒否、全経路の停止','Allow public issues, block individual issues or stop all transfers'),
        transfers,'PO AI 送信許可 トリアージ 翻訳 審査 review translation triage')
    }
    destination('admin',t('メンバー','Members'),manage?t('招待、役割変更、権限の失効','Invitations, roles and access changes'):access.admin)
    if(manage&&can('admin')){
      const agents=button(t('AIを管理','Manage AI'),()=>{showPage('admin');el('showAgents').click()})
      agents.id='settingAgents'
      row('agent',t('AIエージェント','AI agents'),t('プロジェクトの担当AIと許可する操作','Project agents and allowed actions'),agents)
    }
    row('protection',t('外部投稿者','External contributors'),t('投稿停止と解除、管理権限','Posting bans, reinstatement and moderation permissions'),el('openModeration'),'BAN')
    destination('clients',t('連携キー','Integration keys'),stop?
      t('キーの発行・失効、AIと外部連携の緊急停止・再開','Issue or revoke keys and pause or resume automation'):access.clients,'REST MCP API')
    group(t('開発と運用','Development and operations'))
    destination('tagManager',t('タグとトリアージ','Tags and triage'),t('タグ管理、初回タグの担当、必須条件と自動分類','Tag names, colors, assignment and automatic triage'))
    if(manage)destination('charter',t('ルールとワークフロー','Rules and workflows'),
      t('プロジェクト憲章、状態遷移図、担当者の引き継ぎ、憲法','Project charter, status transitions, handoffs and constitution'))
    if(manage)destination('pulls',t('リポジトリとプルリクエスト','Repositories and pull requests'),
      t('リポジトリの接続とPRの管理方式','Repository connections and pull request management'),'GitHub GitLab')
    destination('protection',t('証跡の保護','Evidence protection'),access.protection)
    el('poAccess').hidden=!dutyRoles.includes('po')
    filter()
  }
  function reset(){
    scope=''
    search.value=''
    for(const id of controls)el('settingControls').append(el(id))
    groups.replaceChildren()
  }
  function initPersonal(){
    el('personalScope').textContent=t('このブラウザーで全プロジェクトに適用されます。表示とキーボードの設定は共有、通知はアカウントごとに保存されます。',
      'Saved in this browser for all projects. Display and keyboard preferences are shared. Notifications are per account.')
    el('personalDisplay').textContent=t('表示','Display')
    el('personalLanguage').textContent=t('表示言語','Language')
    el('personalReload').textContent=t('切り替えるとページを再読み込みします。','Changing language reloads this page.')
    el('personalTheme').textContent=t('テーマ','Theme')
    el('personalKeyboard').textContent=t('キーボード','Keyboard')
    el('personalSubmit').textContent=t('フォームの実行キー','Submit shortcut')
    el('openShortcuts').replaceChildren(workspaceIcon('keyboard'),t('変更','Change'),el('currentShortcut'))
    el('shortcutTitle').textContent=t('実行キーの設定','Submit shortcut')
    el('personalSubmitHint').textContent=t('フォームで送信に使うキーを選択します。','Choose how to submit forms.')
    const pick=el('preferenceLanguage')
    pick.value=document.documentElement.lang
    pick.onchange=()=>{
      if(!dgPreferences.changeLanguage(pick.value))pick.value=document.documentElement.lang
    }
    const themes=[
      ['system',t('システム設定','System')],
      ['light',t('ライト','Light')],
      ['dark',t('ダーク','Dark')]]
    for(const [value,text] of themes){
      const label=node('label','','themeOption')
      const radio=node('input')
      radio.type='radio'
      radio.name='colorScheme'
      radio.value=value
      const swatch=node('span','','themeSample '+value)
      swatch.setAttribute('aria-hidden','true')
      swatch.append(node('i'),node('i'),node('i'))
      const caption=node('span')
      caption.append(radio,workspaceIcon(value),node('strong',text))
      label.append(swatch,caption)
      el('preferenceThemes').append(label)
      radio.onchange=()=>{
        if(!radio.checked)return
        const saved=dgPreferences.changeTheme(value)
        el('personalFeedback').textContent=saved?t('テーマを保存しました。','Theme saved.'):
          t('ブラウザーに保存できないため、今回の画面だけに適用しました。','Storage unavailable. Applied to this page only.')
      }
    }
    window.addEventListener('dg-theme',syncTheme)
    syncTheme()
  }
  function syncTheme(){
    const value=dgPreferences.themeMode()
    for(const input of el('preferenceThemes').querySelectorAll('input'))input.checked=input.value===value
  }
  return {initialize,labels,nested,project,reset}
})()
