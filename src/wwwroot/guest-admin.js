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
    const view = s.view = {}
    render(view)
    heading.focus()
    dialog.scrollTop = 0
  }

  const projectTitle = t('プロジェクトの公開範囲', 'Project visibility')
  const only = t('プロジェクト内に限定', 'Restrict to project')

  function start() {
    if (!selected || !token || dialog.open || !discardDraft()) return
    const s = session = { project: selected, token, query: '', path: '/' + encodeURIComponent(selected) }
    dialog.showModal()
    return s
  }

  function open(issue) {
    const s = start()
    if (s) return load(s, issue)
  }

  function openAi(issue) {
    const s = start()
    if (!s) return
    s.aiIssue = issue
    return load(s)
  }

  function restrict(issue, revision) {
    const s = start()
    if (!s) return
    screen(s, only, () => {
      const name = node('h3', issueName({ number: issue.number, title: issue.fields.title }))
      name.translate = false
      content.append(name, node('p', t(
        'この課題と子課題をすべてプロジェクト内に限定します。公開ページから直ちに外し、関連する外部AI送信許可も取り消します。再公開にはプレビューと承認が必要です。',
        'This issue and all its descendants will be removed from public view immediately. Their external AI permissions will be revoked. Publishing them again requires a preview and approval.')))
      actions.append(button(only, () => commit(s, '/restrict/' + issue.id, { revision }), 'danger'))
    })
  }

  async function load(s, issue) {
    s.configuration = null
    s.items = s.publishers = s.aliases = null
    screen(s, projectTitle, () => {})
    status.textContent = t('公開範囲を確認中…', 'Checking project visibility…')
    try {
      const config = await api(s.path + '/guest')
      if (!isCurrent(s)) return
      s.configuration = config
      if (s.aiIssue) {
        const target = config.items?.find(row => row.id === s.aiIssue)
        if (!config.canManage || config.mode !== 'live' || !target)
          return stale(s, t('公開範囲、権限または課題が変わりました。', 'Visibility, permissions or the issue have changed.'))
        s.target = target
        return details(s, target)
      }
      if (issue && config.canManage && config.mode === 'live') return candidates(s, issue)
      s.issue = issue
      visibility(s)
    } catch {
      if (isCurrent(s)) stale(s, t('公開範囲を取得できません。権限と接続を確認してください。', 'Could not load visibility. Check your permissions and connection.'))
    }
  }

  function visibility(s) {
    screen(s, projectTitle, () => {
      const config = s.configuration
      const live = config.mode === 'live'
      const name = node('h3', el('heading').textContent)
      name.translate = false
      content.append(name)
      function option(label, description, active, action) {
        const choice = button('', action, 'visibilityChoice')
        choice.disabled = !action
        choice.setAttribute('aria-pressed', String(active))
        choice.append(node('strong', label), node('span', description))
        if (active) choice.append(node('small', t('現在の設定', 'Current')))
        content.append(choice)
      }
      option('Private', t('プロジェクトのメンバーだけが閲覧できます。', 'Only project members can read issues.'),
        !live, live && (config.canManage || config.canStop) ? () => confirmStop(s) : null)
      option('Public', t('誰でもログインなしで閲覧できます。課題ごとにプロジェクト内に限定できます。', 'Anyone can read issues without signing in. Individual issues can be restricted to the project.'),
        live, config.canManage ? () => candidates(s, s.issue) : null)
      if (live) {
        const link = node('a', t('公開プロジェクトを開く ↗', 'Open public project ↗'))
        link.href = config.path
        link.target = '_blank'
        link.rel = 'noopener noreferrer'
        content.append(link)
      }
      if (config.canManage) content.append(node('p', live
        ? t('Public を選ぶと課題のセキュリティレベルを変更できます。', 'Select Public to change issue security levels.')
        : t('Public を選んだ後、公開内容をプレビューして承認するまで Private のままです。', 'After selecting Public, the project stays Private until you preview and approve it.')))
    })
  }

  async function candidates(s, issue) {
    screen(s, projectTitle, () => {})
    status.textContent = t('公開候補を確認中…', 'Checking eligible issues…')
    try {
      const config = await api(s.path + '/guest/candidates')
      if (!isCurrent(s)) return
      if (s.configuration.revision !== config.revision || s.configuration.mode !== config.mode) {
        stale(s, t('公開範囲が変わりました。', 'Visibility has changed.'))
        return
      }
      s.configuration = config
      s.publishers = new Set(config.mode === 'live' ? config.publishers : config.members.map(m => m.id))
      s.updateName = false
      s.aliases = new Map(config.members.filter(m => m.alias).map(m => [m.id, m.alias]))
      s.items = config.items.map(item => ({
        ...item, listed: item.defaults.listed, body: item.defaults.body, history: item.defaults.history,
        comments: new Set(item.defaults.comments)
      }))
      s.byId = new Map(s.items.map(item => [item.id, item]))
      if (issue && s.byId.has(issue)) s.query = '#' + s.byId.get(issue).number
      edit(s, issue)
    } catch {
      if (isCurrent(s)) stale(s, t('公開候補を取得できません。', 'Could not load eligible issues.'))
    }
  }

  function parentHidden(s, item) {
    let parent = item.defaults.parent
    const seen = new Set()
    while (parent) {
      const row = s.byId.get(parent)
      if (!row?.listed || seen.has(parent)) return true
      seen.add(parent)
      parent = row.defaults.parent
    }
    return false
  }

  function visible(s, item) {
    return item.listed && !parentHidden(s, item)
  }

  function aliasSettings(s) {
    const panel = node('details', '', 'guestAdminPublishers guestAliases')
    panel.append(node('summary', t('人の公開用表示名', 'Public names for people')),
      node('p', t('公開課題の種別・優先度・タグ・AI名は表示されます。担当者・責任者・実装責任者の人名は、ここで許可した表示名だけが今後の担当変更も含めて表示されます。',
        'Public issues show type, priority, tags and AI names. Only approved public names appear for human assignees, AI owners and implementers, including future assignments.')),
      node('small', t('ログイン名や連絡先は使えません。文字・数字で始め、空白・ハイフン・下線を含め40文字まで。チェックを外して再承認すると非表示になります。',
        'Use a unique name of up to 40 letters, numbers, spaces, hyphens or underscores, starting with a letter or number. Avoid account names and contact details. Uncheck and approve again to hide.')))
    for (const member of s.configuration.members) {
      const field = document.createElement('input')
      field.type = 'text'
      field.autocomplete = 'off'
      field.maxLength = 40
      field.required = true
      field.placeholder = t('公開用表示名', 'Public name')
      field.setAttribute('aria-label', member.name + ' · ' + field.placeholder)
      field.disabled = !s.aliases.has(member.id)
      field.value = s.aliases.get(member.id) ?? ''
      field.oninput = () => s.aliases.set(member.id, field.value.trim())
      const choice = check(member.name, !field.disabled, enabled => {
        field.disabled = !enabled
        if (enabled) {
          s.aliases.set(member.id, field.value.trim())
          field.focus()
        } else {
          s.aliases.delete(member.id)
          field.value = ''
        }
      })
      const row = node('div', '', 'guestAlias')
      row.append(choice.label, field)
      panel.append(row)
    }
    return panel
  }

  function edit(s, returnTo) {
    let focusTarget
    screen(s, t('Public にする課題の確認', 'Review public issues'), () => {
      actions.firstElementChild.textContent = t('公開範囲に戻る', 'Back to visibility')
      actions.firstElementChild.onclick = () => visibility(s)
      content.append(node('p', t(
        '隠したい課題だけ「プロジェクト内に限定」を選んでください。子課題も一緒に隠れます。本文やコメントは「詳細」で個別に除外できます。',
        'Restrict only the issues you want to hide. Their children will also be hidden. Use details to exclude individual descriptions or comments.')))
      const search = document.createElement('input')
      search.type = 'search'
      search.value = s.query
      const searchLabel = node('label', t('課題番号・件名で検索', 'Search by number or title'))
      searchLabel.append(search)
      const list = node('ul', '', 'guestAdminItems')
      const counts = node('p', '', 'guestAdminCounts')
      counts.setAttribute('role', 'status')
      const exceptions = check(t('除外がある課題だけ表示', 'Show only issues with exclusions'), !!s.exceptions, value => {
        s.exceptions = value
        showItems()
      })
      function showItems(focusId) {
        const query = s.query.trim().toLocaleLowerCase(document.documentElement.lang)
        const listed = s.items.filter(item => visible(s, item)).length
        counts.textContent = t('公開 ' + listed + '件 ／ プロジェクト内 ' + (s.items.length - listed) + '件',
          listed + ' public · ' + (s.items.length - listed) + ' project only')
        list.replaceChildren()
        for (const item of s.items) {
          const name = issueName(item)
          if (/^#\d+$/.test(query) ? query !== '#' + item.number : !name.toLocaleLowerCase(document.documentElement.lang).includes(query)) continue
          const policy = item.defaults
          if (s.exceptions && visible(s, item) && !policy.excluded && item.body && item.history && item.comments.size === policy.eligible.length) continue
          const row = node('li', '', 'guestAdminItem')
          const title = node('strong', name)
          title.translate = false
          const inherited = parentHidden(s, item)
          const hide = check(only, !item.listed || inherited, value => {
            item.listed = !value
            showItems(item.id)
          })
          hide.input.disabled = inherited || !policy.titleSafe
          hide.input.setAttribute('aria-label', name + ' — ' + only)
          const detail = button(t('詳細', 'Choose details'), () => details(s, item))
          detail.setAttribute('aria-label', name + ' — ' + detail.textContent)
          if (item.id === returnTo) focusTarget = detail
          const controls = node('div', '', 'guestAdminRow')
          controls.append(hide.label, detail)
          const summary = inherited ? t('親課題に従い非公開', 'Hidden by parent') : !policy.titleSafe
            ? t('件名に公開できない記述あり', 'Title not suitable for publication')
            : item.listed ? issueSummary(item) : t('プロジェクト内', 'Project only')
          row.append(title, controls, node('span', summary, 'guestAdminMeta'))
          list.append(row)
          if (item.id === focusId) hide.input.focus({ preventScroll: true })
        }
        if (!list.childElementCount) list.append(node('li', t('該当する課題はありません。', 'No matching issues.')))
        if (focusId && !list.contains(document.activeElement)) search.focus()
      }
      search.oninput = () => {
        s.query = search.value
        showItems()
      }
      showItems()
      content.append(searchLabel, exceptions.label, counts, list)
      const publishers = node('details', '', 'guestAdminPublishers')
      publishers.append(node('summary', t('公開投稿者の設定', 'Public posting permissions')))
      for (const member of s.configuration.members) {
        const choice = check(member.name, s.publishers.has(member.id), value => {
          if (value) s.publishers.add(member.id)
          else s.publishers.delete(member.id)
        })
        publishers.append(choice.label)
      }
      const { publicName, currentName } = s.configuration
      if (publicName && publicName !== currentName) {
        const rename = check(t('公開プロジェクト名も変更する', 'Update the public project name too'),
          s.updateName, value => { s.updateName = value })
        const names = node('p', publicName + ' → ' + currentName)
        names.translate = false
        content.append(rename.label, names, node('small', t(
          '変更すると今の公開名の訳文は表示されなくなります。チェックを外すと公開名と訳文を維持します。',
          'Changing the public name removes its translations. Leave unchecked to keep the current public name and its translations.')))
      }
      content.append(publishers, aliasSettings(s))
      actions.append(button(t('公開内容をプレビュー', 'Preview public content'), () => preview(s), 'primary'))
    })
    focusTarget?.focus()
  }

  function issueName(item) {
    return '#' + item.number + ' ' + item.title
  }

  function issueSummary(item) {
    const parts = []
    parts.push(item.body ? t('本文あり', 'Body') : t('本文を除外', 'Body excluded'))
    if (item.defaults.excluded) parts.push(t('自動除外 ' + item.defaults.excluded + '件', item.defaults.excluded + ' automatically excluded'))
    if (item.history) parts.push(t('状態変更履歴あり', 'Status history'))
    if (item.comments.size) parts.push(t(`コメント ${item.comments.size}件`, `${item.comments.size} comments`))
    if (item.ai) parts.push(t('外部AIへの送信を許可', 'External AI sending allowed'))
    return parts.join(' · ')
  }

  async function details(s, item) {
    let view
    screen(s, s.aiIssue ? t('公開設定 ／ 外部AIへの送信', 'Public access / External AI') :
      t('課題の公開内容', 'Issue publication details'), current => {
      view = current
      if (!s.aiIssue) {
        actions.firstElementChild.textContent = t('一覧に戻る', 'Back to issue list')
        actions.firstElementChild.onclick = () => edit(s, item.id)
      }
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
      if (s.aiIssue) {
        const next = button(t('変更をプレビュー', 'Preview change'), () => preview(s), 'primary')
        next.disabled = true
        if (item.aiRestricted) return stale(s, t('プロジェクトの送信設定で拒否されています。', 'Project transfer settings block this issue.'))
        const initial = item.ai
        if (initial) {
          status.textContent = t('この課題の送信はすでに許可されています。課題を再読み込みしてください。',
            'Sending is already allowed for this issue. Reload the issue.')
          return
        }
        content.append(node('p', t('送信する項目を確認し、許可にチェックを入れてプレビューへ進んでください。承認するまで設定は変わりません。',
          'Review the fields, allow sending and preview the change. Nothing changes until you approve.')))
        const { input, inputs } = aiPermission(item, result)
        s.aiInputs = inputs
        input.addEventListener('change', () => { next.disabled = item.ai === initial })
        actions.append(next)
      } else showDetails(s, item, result)
    } catch {
      if (!isCurrent(s) || s.view !== view) return
      status.textContent = ''
      error.textContent = t('課題の詳細を取得できません。権限と接続を確認してください。', 'Could not load issue details. Check your access and connection.')
      actions.append(button(t('再読み込み', 'Reload issue details'), () => details(s, item)))
    }
  }

  function showDetails(s, item, result) {
    const eligible = new Set(item.defaults.eligible)
    const entries = result.entries.filter(entry => eligible.has(entry.id))
    const permitted = new Set(entries.map(entry => entry.id))
    if ([...item.comments].some(id => !permitted.has(id))) {
      stale(s, t('掲載対象のコメントが変わりました。最新の公開設定から確認し直してください。', 'The available comments changed. Reload the settings and review again.'))
      return
    }
    const choices = node('fieldset', '', 'guestAdminDetails')
    choices.append(node('legend', t('公開する内容', 'Public content')))
    choices.disabled = !visible(s, item)
    const body = check(t('本文を掲載', 'Publish the body'), item.body, value => { item.body = value })
    body.input.disabled = !item.defaults.bodySafe
    const history = check(t('既存の状態変更履歴を掲載', 'Publish existing status changes'), item.history, value => { item.history = value })
    if (!item.defaults.bodySafe || item.defaults.excluded) content.append(node('p',
      t('内部投稿や、URL・添付参照・連絡先などを含む内容は公開候補から除外しています。',
        'Internal notes and content with URLs, attachment references or contact details are excluded.')))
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
    content.append(choices)
    aiPermission(item, result)
  }

  function aiPermission(item, result) {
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
    if (item.aiRestricted) ai.input.disabled = !item.ai
    content.append(inputs, ai.label,
      node('small', item.aiRestricted
        ? t('プロジェクトの送信設定で拒否中です。この個別許可は適用されません。', 'Project settings block this issue. This grant is inactive.')
        : t('個別許可を外しても一括許可は残ります。送信を止めるにはプロジェクト設定の「外部AIへの送信」で個別拒否してください。',
          'Removing this grant keeps any public rule in effect. To block this issue, use External AI transfers in Project settings.')),
      node('small', t('公開とは別の許可です。種別・件名・本文・期待結果・実際の結果・再現手順が対象です。内容の変更や公開停止で失効します。',
        'Separate permission for type, title, description, expected and actual results, and steps. Changes to these fields or stopping publication revoke it.')))
    return { input: ai.input, inputs }
  }

  function payload(s) {
    if (s.aiIssue) return { revision: s.configuration.revision, publishers: [], items: [],
      grantAi: { id: s.target.id, revision: s.target.revision } }
    return {
      revision: s.configuration.revision,
      publishers: [...s.publishers],
      aliases: Object.fromEntries(s.aliases),
      updateName: s.updateName,
      items: s.items.map(item => {
        const { id, revision, body, history, comments, ai } = item
        const listed = visible(s, item)
        return { id, revision, listed, body: listed && body, history: listed && history,
          comments: listed ? [...comments] : [], ai }
      })
    }
  }

  async function preview(s) {
    const missing = [...content.querySelectorAll('.guestAlias input[type=text]:enabled')].find(field => !field.value.trim())
    if (missing) {
      missing.closest('details').open = true
      missing.value = ''
      missing.focus()
      missing.reportValidity()
      return
    }
    const request = payload(s)
    let view
    screen(s, s.aiIssue ? t('外部AIへの送信許可のプレビュー', 'Preview external AI permission') :
      t('公開プレビュー', 'Public preview'), current => {
      view = current
      actions.firstElementChild.textContent = t('設定に戻る', 'Back to settings')
      actions.firstElementChild.onclick = () => s.aiIssue ? load(s) : edit(s)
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
      if (s.aiIssue && failure.status === 422) {
        stale(s, t('送信対象に機密情報の可能性があるため許可できません。課題の内容を確認してください。',
          'This issue may contain sensitive information. Check the fields before allowing external AI access.'))
        return
      }
      if (failure.status === 409 || failure.status === 403) {
        stale(s, t('公開設定、課題の版または権限が変わりました。最新の設定から確認し直してください。',
          'The settings, issue revisions or permissions changed. Reload settings and review again.'))
        return
      }
      status.textContent = ''
      error.textContent = failure.status === 422
        ? t('公開用表示名の形式・重複、親課題の掲載範囲、内部URL・連絡先・添付の参照・機密情報がないか確認してください。',
          'Check public name format and duplicates, parent visibility, internal URLs, contact details, attachments and sensitive information.')
        : t('プレビューを作成できません。接続を確認するか、最新の公開設定を読み込んでください。',
          'Could not create the preview. Check your connection or reload the latest settings.')
      actions.append(button(t('最新の公開設定を読み込む', 'Reload public access settings'), () => load(s)))
    }
  }

  function review(s, request, result) {
    const listed = request.items.filter(item => item.listed).length
    const publishers = s.configuration.members.filter(member => request.publishers.includes(member.id)).map(member => member.name)
    const ai = s.items?.filter(item => item.ai).map(issueName)
    const none = t('なし', 'None')
    const counts = node('p', t(`一般公開 ${listed}件 ／ プロジェクト内 ${request.items.length - listed}件`,
      `${listed} public · ${request.items.length - listed} project only`))
    const frame = document.createElement('iframe')
    frame.className = 'guestAdminPreview'
    frame.title = t('一般の人に表示される内容', 'What the public will see')
    frame.setAttribute('sandbox', 'allow-scripts')
    frame.referrerPolicy = 'no-referrer'
    frame.srcdoc = '<!doctype html><meta http-equiv="Content-Security-Policy" content="' +
      "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'" +
      '">' + result.html.replace(/^\s*<!doctype html>/i, '')
    if (request.grantAi) {
      const name = node('h3', issueName(s.target))
      name.translate = false
      const scope = node('p', t('この課題だけ、外部AIへの送信を許可します。公開範囲は変わりません。要件適合チェックは課題に戻ってから依頼してください。',
        'Allow external AI processing for this issue only. Visibility stays the same. Return to the issue to request a requirements check.'))
      const publicView = node('details')
      publicView.append(node('summary', t('現在の公開画面を確認', 'View current public page')), frame)
      const control = check(t('送信対象の課題と項目を確認しました。', 'I reviewed the issue and the fields to share.'),
        false, value => { allow.disabled = !value })
      const allow = button(t('送信許可を承認', 'Approve external AI access'), () => {
        if (control.input.checked) commit(s, '/publish', { revision: request.revision, preview: result.id })
      }, 'primary')
      allow.disabled = true
      s.aiInputs.open = true
      content.append(name, scope, s.aiInputs, publicView, control.label)
      actions.append(allow)
      return
    }
    const control = check(t('公開プレビュー、投稿権限、外部AIへの送信許可を確認しました。',
      'I reviewed the public preview, posting permissions, and external AI permissions.'), false, value => { publish.disabled = !value })
    const publish = button(t('承認して一般公開', 'Approve and publish'), () => {
      if (control.input.checked) commit(s, '/publish', { revision: request.revision, preview: result.id })
    }, 'primary')
    publish.disabled = true
    const workflow = node('p', t('課題の掲載中に公開する状態名', 'Statuses shown while issues are public') + ' — ' + s.configuration.states.join(' · '))
    workflow.translate = false
    if (s.configuration.mode !== 'live') content.append(node('p', t(
      '旧版では投稿先を記録していないため、過去の作業メモも公開候補に含まれることがあります。プレビューで内容を確認してください。',
      'Older posts may lack audience information. Check the preview for internal notes before publishing.')))
    const names = s.configuration.members.filter(m => request.aliases[m.id]).map(m => m.name + ' → ' + request.aliases[m.id])
    if (s.configuration.automaticTranslation) content.append(node('p', t(
      '初めて公開する課題は、下の個別許可と別に、公開する件名・本文を安全検査後に Codex に1回送信し、検査を通った英訳を自動公開します。',
      'For newly public issues, the public title and description go to Codex once after checks, independently of the permissions below. English translations that pass checks are published automatically.')))
    content.append(counts, workflow,
      node('p', t('許可する公開用表示名', 'Public names to approve') + ' — ' + (names.join(' · ') || none)),
      node('p', t('一般公開で投稿できる人', 'Public posting allowed for') + ' — ' + (publishers.join(' · ') || none)),
      node('p', t('外部AIへの送信を許可する課題', 'External AI sending allowed for') + ' — ' + (ai.join(' · ') || none)),
      node('p', t('公開投稿者の通常の課題やコメントは公開が初期値です。公開課題の状態変更も自動で反映されます。',
        'New issues and comments by public authors default to Public. Status changes on public issues appear automatically.')),
      frame, control.label)
    actions.append(publish)
  }

  function confirmStop(s) {
    screen(s, t('Private に変更', 'Make private'), () => {
      content.append(node('p', t('一般の人は閲覧できなくなり、外部AIへの送信許可も失効します。課題の除外設定は保持されます。',
        'Public access ends and external AI permissions are revoked. Issue exclusions are kept.')))
      actions.firstElementChild.textContent = t('戻る', 'Back')
      actions.firstElementChild.onclick = () => visibility(s)
      actions.append(button(t('Private に変更する', 'Make private'), () =>
        commit(s, '/stop', { revision: s.configuration.revision }), 'danger'))
    })
  }

  function stale(s, message) {
    s.items = s.publishers = s.aliases = null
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

  return { open, openAi, reset, restrict }
})()
