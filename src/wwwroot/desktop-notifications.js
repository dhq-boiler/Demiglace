'use strict'
const desktopAlerts=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const toggle=el('desktopToggle'),test=el('desktopTest'),status=el('desktopStatus')
  const supported=isSecureContext&&typeof window.Notification==='function'&&typeof Notification.requestPermission==='function'&&!!navigator.locks
  const unsupported=t('このブラウザーでは利用できません。アプリ内の通知をご利用ください。','Desktop notifications are unavailable in this browser. Use the inbox instead.')
  const blocked=t('このサイトの通知がブロックされています。ブラウザーのサイト設定で通知を許可してください。','Notifications are blocked. Allow notifications for this site in your browser settings.')
  const disabled=t('オンにすると、このブラウザーで自分のアカウントにだけ適用されます。','Turn on for your account in this browser only.')
  const failed=t('通知を表示できませんでした。ブラウザーと端末の通知設定を確認してください。','Could not display a notification. Check your browser and system notification settings.')
  const storageError=t('ブラウザーに設定を保存できないため、通知を停止しました。','Stopped notifications because this browser cannot save the preference.')
  const disconnected=t('新着を取得できません。接続が戻ると再確認します。','Could not check for updates. Will retry when connected.')
  let active=null,popup=null,suspended=false
  el('desktopTitle').textContent=t('通知','Notifications')
  el('desktopLabel').textContent=t('デスクトップ通知','Desktop notifications')
  el('desktopHint').textContent=t('開いているプロジェクトの新着を、別のタブで作業中も通知します。件名、本文、人名は表示しません。','Get alerts for open projects, even in a background tab. Titles, content and names stay private.')
  test.textContent=t('テスト通知を送る','Send test notification')
  function close(){
    if(popup){
      popup.onclick=null
      popup.close()
      popup=null
    }
  }
  function reset(){
    active=null
    close()
  }
  function render(a,message){
    if(active!==a)return
    toggle.disabled=!supported||a.asking||a.unavailable||Notification.permission==='denied'
    toggle.setAttribute('aria-checked',String(a.enabled))
    el('desktopValue').textContent=a.enabled?t('オン','On'):t('オフ','Off')
    test.disabled=!a.enabled
    const hint=a.project?
      t('タブを閉じると通知は止まります。端末やタブの休止中は遅れることがあります。','Closing the tab stops alerts. Alerts may be delayed while this device or tab is asleep.'):
      t('プロジェクトを開くと新着の確認が始まります。','Open a project to start receiving alerts.')
    status.textContent=message||(!supported?unsupported:a.unavailable?storageError:Notification.permission==='denied'?blocked:a.enabled?hint:disabled)
  }
  function current(a){
    return !suspended&&a===active&&a.enabled&&a.session===token&&a.project===selected&&!el('home').hidden
  }
  function valid(a){
    if(!current(a))return false
    try{
      if(Notification.permission==='granted'&&localStorage.getItem(a.preference)==='on')return true
    }catch{}
    bind(a.scope)
    return false
  }
  function bind(scope){
    reset()
    if(!scope||!token)return
    const a=active={scope,session:token,project:selected,preference:'demiglace.desktop.'+scope,enabled:false,
      unavailable:false,asking:false,checking:false,revoked:false,seen:null}
    if(supported){
      try{
        if(Notification.permission!=='granted')localStorage.removeItem(a.preference)
        a.enabled=localStorage.getItem(a.preference)==='on'
      }catch{a.unavailable=true}
    }
    render(a)
    if(a.enabled)check()
  }
  toggle.onclick=async()=>{
    const a=active
    if(!a||toggle.disabled)return
    if(!a.enabled&&Notification.permission!=='granted'){
      a.asking=true
      render(a,t('ブラウザーで通知を許可してください。','Allow notifications in your browser.'))
      try{await Notification.requestPermission()}catch{if(a===active){a.asking=false;render(a,failed)}return}
      if(a!==active)return
      a.asking=false
      if(Notification.permission!=='granted')return render(a,Notification.permission==='denied'?blocked:
        t('通知はオフのままです。','Notifications remain off.'))
    }
    try{
      if(a.enabled)localStorage.removeItem(a.preference)
      else localStorage.setItem(a.preference,'on')
    }catch{
      close()
      a.enabled=false
      a.unavailable=true
      return render(a)
    }
    bind(a.scope)
  }
  function notify(a,items){
    close()
    a.keys=items.map(x=>x.key)
    const single=items.length===1?items[0]:null
    const body=!items.length?t('テスト通知です。','This is a test notification.'):
      !single?t('新着通知が複数あります。','You have new notifications.'):
      single.kind==='document'?t('文書発議に新着があります。','There is an update to a document proposal.'):
      single.kind==='pull'?t('プルリクエストのレビュー依頼が届きました。','You have a pull request to review.'):
      t('課題に新着があります。','There is an update to an issue.')
    const alert=popup=new Notification('Demiglace',{body,lang:document.documentElement.lang})
    alert.onclose=()=>{if(popup===alert)popup=null}
    alert.onerror=()=>{if(current(a)&&popup===alert)render(a,failed)}
    alert.onclick=event=>{
      event.preventDefault()
      if(!valid(a)||popup!==alert)return
      window.focus()
      close()
      if(items.length&&!busy)run(()=>open(a,single))
    }
  }
  test.onclick=()=>{
    const a=active
    if(!a||!valid(a))return
    try{
      notify(a,[])
      render(a,t('テスト通知が届かない場合は、端末の通知設定も確認してください。','If the test notification does not appear, check your system notification settings.'))
    }catch{render(a,failed)}
  }
  async function snapshot(a){
    const data=await api('/'+a.project+'/notifications/desktop')
    if(data.scope!==a.scope||!Array.isArray(data.targets))throw new Error(disconnected)
    return data.targets
  }
  async function open(a,single){
    const targets=await snapshot(a)
    if(!valid(a))return
    if(document.querySelector('dialog[open]')||dirty||recipeDirty||el('note').value||el('file').value||billDirty||decisionDraft())
      return t('入力を保護しました。作業後に「通知」を開いてください。','Your draft is safe. Open Notifications after finishing your work.')
    const pages=allowedPages().map(([key])=>key)
    const entry=single&&targets.find(x=>x.key===single.key)
    if(entry){
      const n=entry.number
      const doc=Object.keys(documentPages).find(id=>documentPages[id]===entry.origin)
      if(entry.kind==='issue'&&dutyAccess(dutyRoles).reportTop&&!el('issues').hidden){
        await loadRefs()
        if(!valid(a))return
        const row=refs.find(x=>x.number===n)
        if(row){await openReport(row.id);return}
      }
      if(entry.kind==='document'&&pages.includes(doc)){
        history.pushState(null,'',projectPath(doc)+'#history/'+n)
        await restorePage()
        return
      }
      if(entry.kind==='pull'&&pages.includes('pulls')){
        history.pushState(null,'',projectPath('pulls',n))
        await restorePage()
        return
      }
    }
    if(!pages.includes('inbox'))return t('担当を切り替えて通知を確認してください。','Switch roles to view your notifications.')
    showPage('inbox','push',true)
    if(!usesReader('inbox')){
      el('inbox').open=true
      await loadInbox()
    }
  }
  async function check(){
    const a=active
    if(!a||!a.project||a.revoked||a.checking||!valid(a))return
    a.checking=true
    try{
      const targets=await snapshot(a)
      if(!valid(a))return
      const incoming=a.seen?targets.filter(x=>!a.seen.has(x.key)):[]
      if(popup&&a.keys.length&&!targets.some(x=>a.keys.includes(x.key)))close()
      if(incoming.length){
        // Tabs can see the same delivery before a storage event arrives. Only the lock holder can claim it.
        await navigator.locks.request(a.preference,()=>{
          if(!valid(a))return
          const key=a.preference+'.delivered'
          let fresh
          try{
            const sent=JSON.parse(localStorage.getItem(key)||'[]')
            fresh=incoming.filter(x=>!sent.includes(x.key))
            if(!fresh.length)return
            localStorage.setItem(key,JSON.stringify([...fresh.map(x=>x.key),...sent].slice(0,128)))
          }catch{
            close()
            a.enabled=false
            a.unavailable=true
            return render(a)
          }
          try{notify(a,fresh)}catch{render(a,failed)}
        })
      }
      a.seen=new Set(targets.map(x=>x.key))
      if(status.textContent===disconnected)render(a)
    }catch(error){
      if(!current(a))return
      if([403,404].includes(error.status)){
        close()
        a.revoked=true
        return render(a,t('プロジェクトの閲覧権限を確認してください。','Check your access to this project.'))
      }
      render(a,disconnected)
    }finally{a.checking=false}
  }
  window.addEventListener('storage',e=>{
    if(active&&(e.key===active.preference||e.key===null))bind(active.scope)
  })
  if(supported&&navigator.permissions)navigator.permissions.query({name:'notifications'}).then(result=>{
    result.onchange=()=>{if(active&&!active.asking)bind(active.scope)}
  }).catch(()=>{})
  setInterval(check,30000)
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)check()})
  window.addEventListener('online',check)
  window.addEventListener('pagehide',()=>{suspended=true;close()})
  window.addEventListener('pageshow',event=>{
    suspended=false
    if(event.persisted&&active)check()
  })
  return {bind,reset}
})()
