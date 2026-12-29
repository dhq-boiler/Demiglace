'use strict'
window.moderation = (() => {
  const t = (ja, en) => document.documentElement.lang === 'en' ? en : ja
  const actions = {
    grant: ['BAN権限を付与', 'Grant ban permission'],
    revoke: ['BAN権限を取り消す', 'Revoke ban permission'],
    ban: ['投稿者をBAN', 'Ban author'],
    unban: ['投稿者のBANを解除', 'Unban author'],
    hide: ['この投稿を非公開にする', 'Hide this post']
  }
  const effects = {
    grant: ['この対象は、このプロジェクトで外部投稿者のBANと解除を行えるようになります。', 'This member or agent will be able to ban and unban external authors in this project.'],
    revoke: ['この対象に付与したBAN権限を取り消します。', 'This revokes the ban permission granted to this member or agent.'],
    ban: ['この投稿者による、このプロジェクトへの新規外部投稿を停止します。既存の投稿の公開状態は維持されます。', 'This prevents the author from submitting new external posts in this project. Existing posts retain their visibility.'],
    unban: ['この投稿者は、このプロジェクトへ再び外部投稿できるようになります。', 'This allows the author to submit external posts in this project again.'],
    hide: ['この投稿は一般公開から外れます。', 'This post will be removed from public view.']
  }
  const actionName = action => Object.hasOwn(actions, action) ? t(...actions[action]) : action
  const indefinite = () => t('無期限', 'Indefinite')
  let scope

  function literal(element) {
    element.translate = false
    element.dir = 'auto'
    return element
  }

  function dateTime(value) {
    const element = node('time', new Intl.DateTimeFormat(document.documentElement.lang, {
      dateStyle: 'medium', timeStyle: 'long'
    }).format(new Date(value)))
    element.dateTime = value
    return element
  }

  function reset() {
    if (!scope) return
    const {dialog} = scope
    scope = null
    if (dialog.open) dialog.close()
    dialog.remove()
  }

  function live(view) {
    return scope === view && view.dialog.open && view.project === selected && view.token === token
  }

  function open() {
    if (!selected || !token || scope) return
    const dialog = node('dialog', '', 'moderationDialog')
    dialog.id = 'moderationDialog'
    const heading = node('h2', t('外部投稿の管理', 'External post moderation'))
    heading.id = 'moderationHeading'
    heading.tabIndex = -1
    dialog.setAttribute('aria-labelledby', heading.id)
    const projectName = literal(node('p', el('heading').textContent, 'moderationMeta'))
    const status = node('p', '', 'moderationStatus')
    status.setAttribute('role', 'status')
    const error = node('p', '', 'moderationError')
    error.setAttribute('role', 'alert')
    const list = node('div', '', 'moderationListView')
    const step = node('div', '', 'moderationStep')
    step.hidden = true
    const refresh = button(t('最新の状態に更新', 'Refresh'), () => update(view))
    const close = button(t('閉じる', 'Close'), () => {
      if (!view.pending) reset()
    })
    const toolbar = node('div', '', 'moderationToolbar')
    toolbar.append(refresh, close)
    dialog.append(heading, projectName, toolbar, status, error, list, step)
    const view = scope = {dialog, heading, status, error, list, step, toolbar, refresh, close, project: selected, token}
    dialog.addEventListener('cancel', event => {
      event.preventDefault()
      if (view.pending) return
      if (view.back) view.back()
      else reset()
    })
    dialog.addEventListener('close', () => {
      if (scope === view && !dialog.open) reset()
    })
    document.body.append(dialog)
    dialog.showModal()
    return update(view)
  }

  async function update(view, payload) {
    if (!live(view) || view.pending) return
    view.pending = true
    view.snapshot = view.back = null
    view.step.replaceChildren()
    view.step.hidden = true
    view.toolbar.hidden = view.list.hidden = false
    view.list.replaceChildren()
    view.list.setAttribute('aria-busy', 'true')
    view.refresh.disabled = view.close.disabled = true
    view.error.textContent = ''
    view.status.textContent = payload ? t('変更を保存中…', 'Saving changes…') : t('最新の状態を取得中…', 'Loading current status…')
    view.heading.focus()
    try {
      const snapshot = await api('/' + encodeURIComponent(view.project) + '/moderation',
        payload ? 'POST' : 'GET', payload, false, 'Session ' + view.token)
      if (!live(view)) return
      render(view, snapshot)
      view.snapshot = snapshot
      view.status.textContent = payload ? t('変更を保存しました。', 'Changes saved.') : ''
    } catch (error) {
      if (!live(view)) return
      view.list.replaceChildren()
      view.status.textContent = ''
      view.error.textContent = error.status === 403
        ? t('外部投稿の管理権限を確認し、最新の状態に更新してください。', 'Check your moderation access, then refresh.')
        : payload
          ? t('保存結果を確認できません。「最新の状態に更新」で結果と権限を確認してください。', 'The result could not be confirmed. Refresh to check the result and your permissions.')
          : t('最新の状態を取得できません。権限と接続を確認して更新してください。', 'Could not load current status. Check your access and connection, then refresh.')
    } finally {
      if (live(view)) {
        view.pending = false
        view.refresh.disabled = view.close.disabled = false
        view.list.removeAttribute('aria-busy')
      } else if (scope === view) {
        reset()
      }
    }
  }

  function section(view, title, empty, items, renderRow) {
    const section = node('section', '', 'moderationSection')
    section.append(node('h3', title))
    if (items.length) {
      const list = node('ul', '', 'moderationRows')
      for (const item of items) list.append(renderRow(item))
      section.append(list)
    } else {
      section.append(node('p', empty, 'moderationMeta'))
    }
    view.list.append(section)
  }

  function postTitle(post) {
    return '#' + post.number + ' ' + post.title
  }

  function authorLabel() {
    return t('投稿者', 'Author')
  }

  function rowButton(view, row, action, key, target, label) {
    const control = button(actionName(action), () => edit(view, control, action, key, target), 'moderationAction')
    control.setAttribute('aria-label', actionName(action) + ' · ' + label)
    row.append(control)
  }

  function render(view, snapshot) {
    section(view, t('外部投稿', 'External posts'), t('外部投稿はありません。', 'There are no external posts.'), snapshot.posts, post => {
      const row = node('li', '', 'moderationRow')
      const meta = node('p', '', 'moderationMeta')
      meta.append(authorLabel() + ' ', literal(node('bdi', post.poster)), ' · ',
        post.hidden ? t('非公開', 'Hidden') : t('公開', 'Public'), ' · ',
        post.blocked ? t('BAN中', 'Banned') : t('BANなし', 'No ban'))
      if (post.blocked) meta.append(' · ', post.until ? dateTime(post.until) : indefinite())
      const controls = node('div', '', 'moderationRowActions')
      rowButton(view, controls, post.blocked ? 'unban' : 'ban', {number: post.number}, post,
        post.poster + ' · ' + postTitle(post))
      if (snapshot.manage && !post.hidden) rowButton(view, controls, 'hide', {number: post.number}, post, postTitle(post))
      row.append(literal(node('strong', postTitle(post))), meta, controls)
      return row
    })

    if (snapshot.manage) {
      const names = new Map()
      for (const {name} of snapshot.candidates) names.set(name, (names.get(name) ?? 0) + 1)
      section(view, t('BAN権限', 'Ban permissions'), t('対象のメンバーやAIはありません。', 'There are no eligible members or agents.'), snapshot.candidates, candidate => {
        const row = node('li', '', 'moderationRow')
        const name = names.get(candidate.name) > 1 ? candidate.name + ' (' + candidate.key + ')' : candidate.name
        const controls = node('div', '', 'moderationRowActions')
        row.append(literal(node('strong', name)), node('p', candidate.granted ? t('付与済み', 'Granted') : t('未付与', 'Not granted'), 'moderationMeta'), controls)
        rowButton(view, controls, candidate.granted ? 'revoke' : 'grant', {key: candidate.key}, name, name)
        return row
      })
    }

    section(view, t('監査履歴（古い順）', 'Audit history (oldest first)'), t('履歴はありません。', 'There is no history yet.'), snapshot.history, event => {
      const row = node('li', '', 'moderationRow')
      row.append(node('strong', actionName(event.action)))
      const details = node('dl', '', 'moderationDetails')
      detail(details, t('日時', 'Time'), dateTime(event.at))
      detail(details, t('実行者', 'Changed by'), event.actor)
      detail(details, t('対象', 'Target'), event.target)
      detail(details, t('理由', 'Reason'), event.reason)
      if (event.until || event.action === 'ban') detail(details, t('期限', 'Expiry'), event.until ? dateTime(event.until) : indefinite())
      row.append(details)
      return row
    })
  }

  function detail(list, label, value) {
    const item = node('dd', '')
    if (typeof value === 'string') item.append(literal(node('span', value)))
    else item.append(value)
    list.append(node('dt', label), item)
  }

  function targetDetails(target) {
    const details = node('dl', '', 'moderationDetails')
    if (typeof target === 'string') detail(details, t('対象', 'Target'), target)
    else {
      detail(details, t('起点の投稿', 'Selected post'), postTitle(target))
      detail(details, authorLabel(), target.poster)
    }
    return details
  }

  function stepHeading(text) {
    const heading = node('h3', text)
    heading.tabIndex = -1
    return heading
  }

  function edit(view, source, action, key, target) {
    if (!live(view) || view.pending || !view.snapshot || view.back) return
    const revision = view.snapshot.revision
    const heading = stepHeading(actionName(action))
    const form = node('form', '', 'moderationForm')
    const reason = node('textarea', '')
    reason.required = true
    reason.maxLength = 300
    reason.rows = 3
    const reasonLabel = node('label', t('理由（必須、1〜300文字）', 'Reason (required, 1–300 characters)'))
    reasonLabel.append(reason)
    form.append(reasonLabel)
    reason.oninput = () => reason.setCustomValidity('')

    const date = node('input', '')
    date.type = 'datetime-local'
    const duration = node('select', '')
    if (action === 'ban') {
      duration.add(new Option(t('有期限', 'Until a date and time'), 'timed'))
      duration.add(new Option(indefinite(), 'indefinite'))
      const durationLabel = node('label', t('BANの期間', 'Ban duration'))
      durationLabel.append(duration)
      const dateLabel = node('label', t('終了日時（端末の現地時刻、必須）', 'End date and time (local time, required)'))
      dateLabel.append(date)
      form.append(durationLabel, dateLabel)
      const updateDuration = () => {
        dateLabel.hidden = date.disabled = duration.value === 'indefinite'
        date.required = !date.disabled
        date.setCustomValidity('')
      }
      duration.onchange = updateDuration
      date.oninput = () => date.setCustomValidity('')
      updateDuration()
    }

    function cancel() {
      view.back = null
      view.step.hidden = true
      view.step.replaceChildren()
      view.list.hidden = view.toolbar.hidden = false
      source.focus()
    }

    const editScreen = node('div', '', 'moderationStage')
    const description = node('p', t(...effects[action]))
    editScreen.append(heading, targetDetails(target), description, form)
    const formActions = node('div', '', 'moderationRowActions')
    const cancelButton = button(t('キャンセル', 'Cancel'), cancel)
    cancelButton.type = 'button'
    const next = node('button', t('変更内容を確認', 'Review change'), 'primary')
    next.type = 'submit'
    formActions.append(cancelButton, next)
    form.append(formActions)

    function showEdit() {
      view.back = cancel
      view.step.replaceChildren(editScreen)
      heading.focus()
    }

    const expiryError = () => t('将来の日時を入力してください。', 'Enter a date and time in the future.')

    form.onsubmit = event => {
      event.preventDefault()
      if (!live(view) || view.pending || view.back !== cancel) return
      const text = reason.value.trim()
      if (!text || text.length > 300) {
        reason.setCustomValidity(t('理由を1〜300文字で入力してください。', 'Enter a reason of 1–300 characters.'))
        reason.reportValidity()
        return
      }
      const payload = {revision, action, ...key, reason: text}
      if (action === 'ban') {
        const timed = duration.value === 'timed'
        const expiry = new Date(date.value)
        if (timed && !(expiry.getTime() > Date.now())) {
          date.setCustomValidity(expiryError())
          date.reportValidity()
          return
        }
        payload.until = timed ? expiry.toISOString() : null
      }
      const review = node('div', '', 'moderationStage')
      const reviewHeading = stepHeading(t('変更内容の確認', 'Review change'))
      const details = targetDetails(target)
      detail(details, t('操作', 'Action'), actionName(action))
      detail(details, t('理由', 'Reason'), text)
      if (action === 'ban') detail(details, t('期限', 'Expiry'), payload.until ? dateTime(payload.until) : indefinite())
      const controls = node('div', '', 'moderationRowActions')
      controls.append(button(t('入力に戻る', 'Back to edit'), showEdit), button(t('変更を確定', 'Confirm change'), () => {
        if (!live(view) || view.back !== showEdit || view.pending) return
        if (payload.until && Date.parse(payload.until) <= Date.now()) {
          showEdit()
          date.setCustomValidity(expiryError())
          date.reportValidity()
          return
        }
        update(view, payload)
      }, 'primary'))
      review.append(reviewHeading, details, node('p', t(...effects[action])), controls)
      view.back = showEdit
      view.step.replaceChildren(review)
      reviewHeading.focus()
    }

    view.status.textContent = ''
    view.list.hidden = view.toolbar.hidden = true
    view.step.hidden = false
    showEdit()
  }

  return {open, reset}
})()
