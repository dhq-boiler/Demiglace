'use strict'
window.guestBooks = (() => {
  const t = (ja,en) => document.documentElement.lang === 'en' ? en : ja
  const titles = {
    charter:['プロジェクト憲章','Project charter'], requirements:['要件定義書','Requirements'],
    basic:['基本設計書','Basic design'], detailed:['詳細設計書','Detailed design']
  }
  const revision = n => t('第' + n + '版', 'Revision ' + n)
  let active
  function reset() {
    const old = active
    active = undefined
    if (old) {
      old.dialog.close()
      old.dialog.remove()
    }
  }
  function open() {
    if (active || !selected || !token) return
    const dialog = node('dialog', '', 'bookSettings')
    dialog.id = 'documentVisibilityDialog'
    const title = node('h2', t('文書の公開設定','Document visibility'))
    title.id = 'bookSettingsTitle'
    title.tabIndex = -1
    dialog.setAttribute('aria-labelledby',title.id)
    const close = button(t('閉じる','Close'),reset)
    const header = node('div','','line')
    header.append(title,close)
    const project = node('strong',el('heading').textContent)
    const status = node('p','','bookStatus')
    status.setAttribute('role','status')
    const content = node('div')
    dialog.append(header,project,status,content)
    const view = {dialog,project:selected,session:token}
    active = view
    const current = () => active===view && selected===view.project && token===view.session && dialog.open
    const path = '/' + selected + '/guest/documents'
    dialog.oncancel = e => {
      e.preventDefault()
      if (!close.disabled) reset()
    }
    document.body.append(dialog)
    dialog.showModal()

    let settings
    function screen(message, ...children) {
      status.textContent = message
      content.replaceChildren(...children)
      title.focus()
    }
    async function run(suffix='', body, render=show) {
      if (!current() || close.disabled) return
      close.disabled = true
      screen(t('確認中…','Checking…'))
      try {
        const data = await api(path+suffix,body?'POST':'GET',body,false,'Session '+view.session)
        if (!current()) return
        render(data)
        if (suffix.endsWith('/publish') || suffix.endsWith('/hide')) {
          status.textContent = t('公開設定を保存しました。','Settings saved. ') + status.textContent
          postScope.documentRevision(body.revision,data.revision)
        }
      } catch(e) {
        if (!current()) return
        const message = {
          422:t('公開できない記述があります。原本の連絡先、認証情報、内部リンク、画像やURLを確認してください。','Check the original for contact details, credentials, internal links, images or URLs before publishing.'),
          409:t('文書または公開設定が変わったか、確認期限が切れました。','The document or settings changed, or the preview expired.'),
          413:t('公開できるデータ量を超えています。','The publication is too large.'),
          403:t('現在の管理権限を確認してください。','Check your current permissions.')
        }[e.status]
        if (suffix.endsWith('/preview') && e.status===422 && settings) {
          show(settings)
          status.textContent=message
          return
        }
        screen(message || t('設定を確認できませんでした。','Could not verify settings.'),button(t('再読み込み','Reload'),()=>run()))
      } finally { if (current()) close.disabled=false }
    }
    function show(snapshot) {
      settings=snapshot
      const message = snapshot.live
        ? t('確認した版だけを公開します。改訂後も、再確認までは現在の公開版が表示されます。',
          'Only reviewed revisions are public. A newer revision stays private until you review it.')
        : t('Private のため全種類が非公開です。Public に変更してから文書を選択してください。',
          'All documents are private. Make the project public before choosing documents.')
      const list = node('ul','','bookOptions')
      for (const item of snapshot.items) {
        const row = node('li')
        row.dataset.kind = item.kind
        const name = t(...titles[item.kind])
        const state = node('span',item.published ? t('公開中 · ','Public · ')+revision(item.published) : t('非公開','Private'),'bookState')
        state.dataset.public = String(!!item.published)
        const heading = node('div','','line')
        heading.append(node('strong',name),state)
        const info = node('p',item.current ? t('現行版 · ','Current · ')+revision(item.current) : t('公開可能な版がありません','No approved revision'))
        if (item.kind==='charter') info.append(t('（原則本文のみ）',' (principles only)'))
        const controls = node('div','','line')
        const base = '/' + item.kind
        if (snapshot.live && item.current && item.current!==item.published) {
          const review = button(t('プレビューを確認','Review preview'),()=>run(base+'/preview',{revision:snapshot.revision},data=>{
            const frame = node('iframe')
            frame.setAttribute('sandbox','allow-scripts')
            frame.title = name
            frame.referrerPolicy = 'no-referrer'
            frame.srcdoc = data.html.replace("connect-src 'self'","connect-src 'none'")
            const label = node('label','','bookConfirm')
            const check = node('input')
            check.type = 'checkbox'
            check.disabled = true
            frame.onload = () => { if (current() && frame.isConnected) check.disabled=false }
            label.append(check,t('この版の内容を確認し、ログインなしでの閲覧を許可します。','I reviewed this revision and allow anyone to read it without signing in.'))
            const publish = button(t('この版を公開','Publish this revision'),()=> {
              if (check.checked) run(base+'/publish',{revision:snapshot.revision,preview:data.token})
            },'primary')
            publish.disabled=true
            check.onchange=()=>{publish.disabled=!check.checked}
            const actions = node('div','','line')
            actions.append(button(t('戻る','Back'),()=>show(snapshot)),publish)
            screen(name+' · '+revision(item.current),frame,label,actions)
          }))
          review.setAttribute('aria-label',name+' · '+review.textContent)
          controls.append(review)
        }
        if (snapshot.live && item.published) {
          const hide=button(t('非公開にする','Make private'),()=>{
            const actions=node('div','','line')
            actions.append(button(t('戻る','Back'),()=>show(snapshot)),button(t('公開を停止','Stop publishing'),()=>run(base+'/hide',{revision:snapshot.revision}),'primary'))
            screen(name+' · '+revision(item.published)+t(' を公開画面から外します。',' will be removed from the public workspace.'),actions)
          })
          hide.setAttribute('aria-label',name+' · '+hide.textContent)
          controls.append(hide)
        }
        row.append(heading,info,controls)
        list.append(row)
      }
      screen(message,list)
    }
    run()
  }
  el('documentVisibility').onclick = open
  return {reset}
})()
