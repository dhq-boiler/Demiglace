'use strict'
window.guestAdmin = (() => {
  const t = (ja, en) => document.documentElement.lang === 'en' ? en : ja
  const dialog = node('dialog', '', 'guestAdmin')
  const heading = node('h2', '', 'guestAdminHeading')
  heading.id = 'guestAdminHeading'
  heading.tabIndex = -1
  dialog.setAttribute('aria-labelledby', heading.id)
  const status = node('p', '', 'guestAdminStatus')
  status.setAttribute('role', 'status')
  const error = node('p', '', 'guestAdminError')
  error.setAttribute('role', 'alert')
  const content = node('div', '', 'guestAdminContent')
  const actions = node('footer', '', 'guestAdminActions')
  dialog.append(heading, status, error, content, actions)
  document.body.append(dialog)

  let session

  function reset() {
    session = null
    if (dialog.open) dialog.close()
    content.inert = actions.inert = false
    content.replaceChildren()
    actions.replaceChildren()
    status.textContent = error.textContent = ''
  }

  dialog.addEventListener('cancel', event => {
    event.preventDefault()
    if (!session?.committing) reset()
  })
  dialog.addEventListener('close', () => {
    if (!dialog.open) reset()
  })

  function isCurrent(s) {
    return session === s && dialog.open && selected === s.project && token === s.token
  }

  function check(text, checked, change) {
    const input = document.createElement('input')
    input.type = 'checkbox'
    input.checked = checked
    input.onchange = () => change(input.checked)
    const label = node('label', '', 'guestAdminCheck')
    label.append(input, node('span', text))
    return { label, input }
  }

  function screen(s, title, render) {
    heading.textContent = title
    status.textContent = error.textContent = ''
    content.replaceChildren()
    const close = button(t('閉じる', 'Close'), reset)
    actions.replaceChildren(close)
    if (s.configuration?.mode === 'live' && (s.configuration.canManage || s.configuration.canStop)) {
      actions.append(button(t('公開を停止…', 'Stop public access…'), () => confirmStop(s), 'danger'))
    }
    const view = s.view = {}
    render(view)
    heading.focus()
    dialog.scrollTop = 0
  }

  async function open() {
    if (!selected || !token || dialog.open) return
    const s = session = { project: selected, token, query: '' }
    s.path = '/' + encodeURIComponent(s.project)
    dialog.showModal()
    await load(s)
  }

  async function load(s) {
    s.configuration = null
    s.items = s.publishers = null
    screen(s, t('一般公開設定', 'Public access settings'), () => {})
    status.textContent = t('公開設定を読み込み中…', 'Loading public access settings…')
    try {
      const configuration = await api(s.path + '/guest')
      if (!isCurrent(s)) return
      s.configuration = configuration
      if (!configuration.canManage) {
        screen(s, t('一般公開設定', 'Public access settings'), () => {
          content.append(node('p', t('公開設定を変更できるのはプロダクトオーナーです。', 'The product owner manages public access.')))
        })
        return
      }
      const live = configuration.mode === 'live'
      s.publishers = new Set(live ? configuration.publishers : [])
      s.items = configuration.items.map(item => {
        const listed = live && item.listed
        return {
          ...item,
          listed,
          body: listed && item.body,
          history: listed && item.history,
          comments: new Set(listed ? item.comments : []),
          ai: live && item.ai
        }
      })
      edit(s)
    } catch {
      if (!isCurrent(s)) return
      status.textContent = ''
      error.textContent = t('公開設定を取得できません。権限と接続を確認してください。', 'Could not load public access settings. Check your access and connection.')
      actions.append(button(t('再読み込み', 'Reload settings'), () => load(s)))
    }
  }

  function setListed(item, listed) {
    item.listed = listed
    if (!listed) {
      item.body = item.history = false
      item.comments.clear()
    }
  }

  function edit(s, returnTo) {
    let focusTarget
    screen(s, t('一般公開設定', 'Public access settings'), () => {
      const mode = {
        index: t('公開前です。選択した内容は承認後に公開されます。', 'Nothing is public yet. Selected content becomes public after approval.'),
        live: t('現在は一般公開中です。', 'Public access is active.'),
        stopped: t('現在は一般公開を停止しています。', 'Public access is stopped.')
      }
      content.append(node('p', mode[s.configuration.mode]))
      const search = document.createElement('input')
      search.type = 'search'
      search.value = s.query
      const searchLabel = node('label', t('件名で課題を検索', 'Search by issue title'))
      searchLabel.append(search)
      const list = node('ul', '', 'guestAdminItems')
      const counts = node('p', '', 'guestAdminCounts')
      counts.setAttribute('role', 'status')
      const bulk = button(t('検索結果を一括で概要のみにする', 'Select summaries only for these results'), () => {
        for (const item of matching()) {
          setListed(item, false)
          setListed(item, true)
        }
        showItems()
      })
      const matching = () => {
        const query = s.query.trim().toLocaleLowerCase(document.documentElement.lang)
        return s.items.filter(item => item.title.toLocaleLowerCase(document.documentElement.lang).includes(query))
      }
      function showCounts(matches) {
        const listed = s.items.filter(item => item.listed).length
        counts.textContent = t(`検索結果 ${matches}件 ／ 掲載対象 ${listed}件`, `${matches} matching · ${listed} selected for publication`)
      }
      function showItems() {
        const matches = matching()
        bulk.disabled = matches.length === 0
        showCounts(matches.length)
        list.replaceChildren()
        for (const item of matches) {
          const row = node('li', '', 'guestAdminItem')
          const name = issueName(item)
          const title = node('strong', name)
          title.translate = false
          const listing = check(t('件名と状態を掲載', 'List title and status'), item.listed, value => {
            setListed(item, value)
            summary.textContent = issueSummary(item)
            showCounts(matches.length)
          })
          listing.input.setAttribute('aria-label', name + ' — ' + listing.label.textContent)
          const summary = node('span', issueSummary(item), 'guestAdminMeta')
          const detail = button(t('詳細を選ぶ', 'Choose details'), () => details(s, item))
          detail.setAttribute('aria-label', name + ' — ' + detail.textContent)
          if (item.id === returnTo) focusTarget = detail
          const controls = node('div', '', 'guestAdminRow')
          controls.append(listing.label, detail)
          row.append(title, node('span', (issueTypes[item.type] || item.type) + ' · ' + dgState(item.state), 'guestAdminMeta'), controls, summary)
          list.append(row)
        }
      }
      search.oninput = () => {
        s.query = search.value
        showItems()
      }
      showItems()
      content.append(searchLabel, bulk, counts, list)

      const publishers = node('fieldset', '', 'guestAdminPublishers')
      publishers.append(node('legend', t('一般公開で投稿できる人', 'Who can post publicly')))
      if (!s.configuration.members.length) {
        publishers.append(node('p', t('選択できるメンバーがいません。', 'No members are available to select.')))
      }
      for (const member of s.configuration.members) {
        const choice = check(member.name, s.publishers.has(member.id), value => {
          if (value) s.publishers.add(member.id)
          else s.publishers.delete(member.id)
        })
        publishers.append(choice.label)
      }
      content.append(publishers)
      actions.append(button(t('公開内容をプレビュー', 'Preview public content'), () => preview(s), 'primary'))
    })
    focusTarget?.focus()
  }

  function issueName(item) {
    return '#' + item.number + ' ' + item.title
  }

  function issueSummary(item) {
    const parts = []
    if (item.body) parts.push(t('本文あり', 'Body'))
    if (item.history) parts.push(t('状態変更履歴あり', 'Status history'))
    if (item.comments.size) parts.push(t(`コメント ${item.comments.size}件`, `${item.comments.size} comments`))
    if (item.ai) parts.push(t('外部AIへの送信を許可', 'External AI sending allowed'))
    return parts.join(' · ')
  }

  async function details(s, item) {
    let view
    screen(s, t('課題の公開内容', 'Issue publication details'), current => {
      view = current
      actions.firstElementChild.textContent = t('一覧に戻る', 'Back to issue list')
      actions.firstElementChild.onclick = () => edit(s, item.id)
      const name = node('h3', issueName(item))
      name.translate = false
      content.append(name)
    })
    status.textContent = t('本文とコメントを読み込み中…', 'Loading the body and comments…')
    try {
      const result = await api(s.path + '/issues/' + encodeURIComponent(item.id))
      if (!isCurrent(s) || s.view !== view) return
      status.textContent = ''
      if (result.item.id !== item.id || result.item.revision !== item.revision) {
        stale(s, t('課題の版が変わりました。最新の公開設定から確認し直してください。', 'The issue revision changed. Reload the settings and review again.'))
        return
      }
      showDetails(s, item, result)
    } catch {
      if (!isCurrent(s) || s.view !== view) return
      status.textContent = ''
      error.textContent = t('課題の詳細を取得できません。権限と接続を確認してください。', 'Could not load issue details. Check your access and connection.')
      actions.append(button(t('再読み込み', 'Reload issue details'), () => details(s, item)))
    }
  }

  function showDetails(s, item, result) {
    const entries = result.entries.filter(entry => entry.kind == null)
    const permitted = new Set(entries.map(entry => entry.id))
    if ([...item.comments].some(id => !permitted.has(id))) {
      stale(s, t('掲載対象のコメントが変わりました。最新の公開設定から確認し直してください。', 'The available comments changed. Reload the settings and review again.'))
      return
    }
    const choices = node('fieldset', '', 'guestAdminDetails')
    choices.append(node('legend', t('追加で掲載する内容', 'Additional public content')))
    const shown = check(t('件名と状態を掲載', 'List title and status'), item.listed, value => {
      setListed(item, value)
      choices.disabled = !value
      if (!value) for (const input of choices.querySelectorAll('input')) input.checked = false
    })
    choices.disabled = !item.listed
    const body = check(t('本文を掲載', 'Publish the body'), item.body, value => { item.body = value })
    const history = check(t('既存の状態変更履歴を掲載', 'Publish existing status changes'), item.history, value => { item.history = value })
    const bodyText = node('pre', result.item.fields.body || t('本文はありません。', 'No body text.'), 'guestAdminText')
    bodyText.translate = false
    choices.append(body.label, bodyText, history.label, node('h4', t('掲載するコメント', 'Comments to publish')))
    if (!entries.length) choices.append(node('p', t('選択できるコメントはありません。', 'There are no comments to select.')))
    for (const entry of entries) {
      const at = new Date(entry.at).toLocaleString(dgPreferences.locale)
      const choice = check(t(`${at}のコメントを掲載`, `Publish comment from ${at}`), item.comments.has(entry.id), value => {
        if (value) item.comments.add(entry.id)
        else item.comments.delete(entry.id)
      })
      const text = node('pre', entry.text, 'guestAdminText')
      text.id = 'guestAdminComment-' + entry.id
      text.translate = false
      choice.input.setAttribute('aria-describedby', text.id)
      choices.append(choice.label, text)
    }
    const ai = check(t('この課題の外部AIへの送信を許可', 'Allow sending this issue to external AI'), item.ai, value => { item.ai = value })
    const inputs = node('details')
    inputs.append(node('summary', t('外部AIに渡せる課題の項目を確認', 'Review the fields available to external AI')))
    for (const [key, caption] of [
      ['type', t('種別', 'Type')], ['title', t('件名', 'Title')], ['body', t('本文', 'Description')],
      ['expected', t('期待結果', 'Expected result')], ['actual', t('実際の結果', 'Actual result')], ['steps', t('再現手順', 'Steps')]
    ]) {
      const value = result.item.fields[key]
      if (!value) continue
      const field = node('pre', value, 'guestAdminText')
      field.translate = false
      inputs.append(node('strong', caption), field)
    }
    content.append(shown.label, choices, inputs, ai.label,
      node('small', t('公開とは別の許可です。種別・件名・本文・期待結果・実際の結果・再現手順が対象です。内容の変更や公開停止で失効します。',
        'Separate permission for type, title, description, expected and actual results, and steps. Changes to these fields or stopping publication revoke it.')))
  }

  function payload(s) {
    return {
      revision: s.configuration.revision,
      publishers: [...s.publishers],
      items: s.items.map(({ id, revision, listed, body, history, comments, ai }) => ({
        id, revision, listed, body: listed && body, history: listed && history,
        comments: listed ? [...comments] : [], ai
      }))
    }
  }

  async function preview(s) {
    const request = payload(s)
    let view
    screen(s, t('公開プレビュー', 'Public preview'), current => {
      view = current
      actions.firstElementChild.textContent = t('設定に戻る', 'Back to settings')
      actions.firstElementChild.onclick = () => edit(s)
    })
    status.textContent = t('公開プレビューを作成中…', 'Preparing the public preview…')
    try {
      const result = await api(s.path + '/guest/preview', 'POST', request)
      if (!isCurrent(s) || s.view !== view) return
      if (typeof result?.id !== 'string' || !result.id || typeof result.html !== 'string' || !result.html.trim()) {
        throw Error()
      }
      status.textContent = ''
      review(s, request, result)
    } catch (failure) {
      if (!isCurrent(s) || s.view !== view) return
      if (failure.status === 409 || failure.status === 403) {
        stale(s, t('公開設定、課題の版または権限が変わりました。最新の設定から確認し直してください。',
          'The settings, issue revisions or permissions changed. Reload settings and review again.'))
        return
      }
      status.textContent = ''
      error.textContent = failure.status === 422
        ? t('親課題が掲載対象か、内部URL・連絡先・添付の参照・機密情報がないか確認してください。',
          'Check parent visibility, internal URLs, contact details, attachments and sensitive information.')
        : t('プレビューを作成できません。接続を確認するか、最新の公開設定を読み込んでください。',
          'Could not create the preview. Check your connection or reload the latest settings.')
      actions.append(button(t('最新の公開設定を読み込む', 'Reload public access settings'), () => load(s)))
    }
  }

  function review(s, request, result) {
    const listed = request.items.filter(item => item.listed).length
    const publishers = s.configuration.members.filter(member => request.publishers.includes(member.id)).map(member => member.name)
    const ai = s.items.filter(item => item.ai).map(issueName)
    const none = t('なし', 'None')
    const counts = node('p', t(`一般公開 ${listed}件 ／ 非掲載 ${request.items.length - listed}件`,
      `${listed} public · ${request.items.length - listed} unlisted`))
    const frame = document.createElement('iframe')
    frame.className = 'guestAdminPreview'
    frame.title = t('一般の人に表示される内容', 'What the public will see')
    frame.setAttribute('sandbox', 'allow-scripts')
    frame.referrerPolicy = 'no-referrer'
    frame.srcdoc = '<!doctype html><meta http-equiv="Content-Security-Policy" content="' +
      "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'" +
      '">' + result.html.replace(/^\s*<!doctype html>/i, '')
    const control = check(t('公開プレビュー、投稿権限、外部AIへの送信許可を確認しました。',
      'I reviewed the public preview, posting permissions, and external AI permissions.'), false, value => { publish.disabled = !value })
    const publish = button(t('承認して一般公開', 'Approve and publish'), () => {
      if (control.input.checked) commit(s, '/publish', { revision: request.revision, preview: result.id })
    }, 'primary')
    publish.disabled = true
    const workflow = node('p', t('課題の掲載中に公開する状態名', 'Statuses shown while issues are public') + ' — ' + s.configuration.states.join(' · '))
    workflow.translate = false
    content.append(counts, workflow,
      node('p', t('一般公開で投稿できる人', 'Public posting allowed for') + ' — ' + (publishers.join(' · ') || none)),
      node('p', t('外部AIへの送信を許可する課題', 'External AI sending allowed for') + ' — ' + (ai.join(' · ') || none)),
      node('p', t('公開後は、公開権限者が明示的に一般公開した投稿と、掲載課題の今後の状態変更が自動で公開されます。',
        'After approval, posts explicitly submitted as public by authorized members and future status changes on listed issues will appear automatically.')),
      frame, control.label)
    actions.append(publish)
  }

  function confirmStop(s) {
    screen(s, t('一般公開を停止', 'Stop public access'), () => {
      content.append(node('p', t('公開を停止すると一般の人は課題を閲覧できなくなり、外部AIへの送信許可も失効します。再開には再確認が必要です。',
        'Stopping hides all issues from visitors and revokes external AI permissions. Reopening requires a fresh review.')))
      actions.firstElementChild.textContent = s.items ? t('設定に戻る', 'Back to settings') : t('閉じる', 'Close')
      actions.firstElementChild.onclick = s.items ? () => edit(s) : reset
      actions.lastElementChild.replaceWith(button(t('公開を停止する', 'Stop public access'), () =>
        commit(s, '/stop', { revision: s.configuration.revision }), 'danger'))
    })
  }

  function stale(s, message) {
    s.items = s.publishers = null
    screen(s, t('公開設定を再確認', 'Review public access settings again'), () => {
      actions.append(button(t('最新の公開設定を読み込む', 'Reload public access settings'), () => load(s), 'primary'))
    })
    error.textContent = message
  }

  async function commit(s, action, request) {
    if (!isCurrent(s) || s.committing) return
    s.committing = true
    status.textContent = t('公開設定を更新中…', 'Updating public access settings…')
    content.inert = actions.inert = true
    heading.focus()
    let reloading = false
    try {
      await api(s.path + '/guest' + action, 'POST', request)
      if (isCurrent(s)) {
        location.reload()
        reloading = true
      }
    } catch {
      if (!isCurrent(s)) return
      stale(s, t('変更結果を確認できません。最新の設定を読み込み、公開状態と権限を確認してください。',
        'Could not confirm the change. Reload settings to check the current public status and your permissions.'))
    } finally {
      if (!reloading && isCurrent(s)) {
        content.inert = actions.inert = false
        s.committing = false
      }
    }
  }

  return { open, reset }
})()
