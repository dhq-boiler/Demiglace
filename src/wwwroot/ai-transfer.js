'use strict'
window.aiTransfers = (() => {
  const t = (ja, en) => document.documentElement.lang === 'en' ? en : ja
  const modes = {
    current: t('従来の許可を使う', 'Use existing permissions'),
    public: t('公開課題を一括許可', 'Allow public issues'),
    blocked: t('すべて不許可', 'Block all transfers')
  }
  const reasons = {
    public: t('一括許可', 'Public rule'),
    individual: t('個別許可', 'Individual grant'),
    legacy: t('既存の権限', 'Existing access'),
    blocked: t('全体停止', 'Project blocked'),
    excluded: t('個別拒否', 'Excluded'),
    private: t('内部課題', 'Project only'),
    partial: t('未公開の項目あり', 'Private fields'),
    unsafe: t('安全確認が必要', 'Safety check required'),
    unapproved: t('個別許可なし', 'No grant')
  }
  const dialog = node('dialog', '', 'aiTransferDesk')
  dialog.id = 'aiTransferDialog'
  const heading = node('h2', t('外部AIへの送信', 'External AI transfers'))
  heading.id = 'aiTransferTitle'
  heading.tabIndex = -1
  dialog.setAttribute('aria-labelledby', heading.id)
  const status = node('p', '', 'transferStatus')
  status.setAttribute('role', 'status')
  const content = node('div')
  const actions = node('footer')
  let session
  function action(id, caption, run, primary = false) {
    const b = button(caption, run, primary ? 'primary' : '')
    b.type = 'button'
    b.id = id
    return b
  }
  const close = action('aiTransferClose', t('閉じる', 'Close'), reset)
  const header = node('header')
  header.append(heading, close)
  dialog.append(header, status, content, actions)
  document.body.append(dialog)
  dialog.addEventListener('cancel', e => {
    e.preventDefault()
    if (!session?.saving) reset()
  })
  function reset() {
    session = null
    if (dialog.open) dialog.close()
    content.replaceChildren()
    actions.replaceChildren()
    status.textContent = ''
    busy(false)
  }
  function busy(value) {
    content.inert = actions.inert = value
    close.disabled = value && !!session?.saving
    dialog.setAttribute('aria-busy', String(value))
  }
  function fresh(s) {
    return session === s && s.project === selected && s.token === token && dialog.open
  }
  function start(s, message) {
    status.textContent = message
    dialog.scrollTop = 0
    heading.focus()
    busy(true)
  }
  function failure(s, e) {
    if (!fresh(s)) return
    const retry = action('aiTransferRetry', t('最新の設定を確認', 'Reload settings'), () => open(s.issue))
    status.textContent = e.status === 403 ? t('変更には現在のPOの権限が必要です。', 'Only a current product owner can change this policy.') :
      e.status === 409 ? t('課題や権限、設定が変わったか、確認期限が切れました。再度確認してください。',
        'Issues, access or settings changed, or the preview expired. Review the latest settings.') :
        t('最新の状態を確認できません。再読み込みして保存結果を確認してください。', 'Could not verify the result. Reload settings to check the latest state.')
    s.saving = false
    content.replaceChildren()
    actions.replaceChildren(retry)
    busy(false)
    retry.focus()
  }
  async function open(issue) {
    const s = { project: selected, token, issue, path: '/' + selected + '/ai-transfer', query: '', filter: 'all' }
    session = s
    content.replaceChildren()
    actions.replaceChildren()
    if (!dialog.open) dialog.showModal()
    start(s, t('設定を読み込み中…', 'Loading settings…'))
    try {
      const data = await api(s.path)
      if (!fresh(s)) return
      if (!data.canManage) throw { status: 403 }
      s.data = data
      s.mode = data.mode === 'public' && !data.live ? 'current' : data.mode
      s.excluded = new Set(data.items.filter(x => x.excluded).map(x => x.id))
      const target = data.items.find(x => x.id === issue)
      if (target) s.query = '#' + target.number
      draw(s)
    } catch (e) { failure(s, e) }
  }
  function message(data) {
    if (data.mode === 'public' && !data.active) return t('一括許可は失効中です。公開設定とPOの権限を再確認してください。',
      'The public rule is inactive. Check visibility and the product owner\'s access.')
    return modes[data.mode]
  }
  function info(s) {
    const box = node('fieldset', '', 'transferModes')
    box.append(node('legend', t('プロジェクトの方針', 'Project policy')))
    const details = {
      current: s.data.managed ?
        t('課題ごとの許可と、翻訳・トリアージなどの目的別の許可に従います。',
          'Keep individual grants and purpose-specific permissions for translation, triage and other tasks.') :
        t('このプロジェクトでは従来のメンバーと連携キーの権限に従います。',
          'Use existing member and integration permissions in this project.'),
      public: s.data.live ?
        t('今後の公開分も含め、公開版と一致し安全検査を通った種別・件名・本文を許可します。',
          'Allow type, title and description for current and future issues matching their public version and passing safety checks.') :
        t('Public のプロジェクトでのみ選べます。', 'Available for public projects only.'),
      blocked: t('翻訳・トリアージ・審査・文書分析・自動着手と、REST・MCP連携キーによるアクセスを停止します。',
        'Pause translation, triage, reviews, document analysis, automatic work and access via REST and MCP integration keys.')
    }
    for (const [value, caption] of Object.entries(modes)) {
      const radio = document.createElement('input')
      radio.name = 'aiTransferMode'
      radio.type = 'radio'
      radio.value = value
      radio.id = 'aiMode-' + value
      radio.checked = s.mode === value
      radio.disabled = value === 'public' && !s.data.live
      radio.onchange = () => {
        s.mode = value
        updateButton(s)
        updateRows(s)
      }
      const label = node('label')
      const copy = node('span')
      copy.append(node('strong', caption), node('small', details[value]))
      label.append(radio, copy)
      box.append(label)
    }
    return box
  }
  function updateButton(s) {
    const changed = s.mode !== s.data.mode || s.mode === 'public' && !s.data.active ||
      s.data.items.some(x => x.excluded !== s.excluded.has(x.id))
    s.next.disabled = !changed
    s.warning.hidden = s.mode !== 'blocked'
    s.tally.textContent = t('個別拒否 ' + s.excluded.size + '件', s.excluded.size + ' excluded')
  }
  function decision(s, item) {
    if (s.mode === 'blocked') return 'blocked'
    if (s.excluded.has(item.id)) return 'excluded'
    if (item.individual) return 'individual'
    if (!s.data.managed && s.mode === 'current') return 'legacy'
    if (item.eligibility !== 'eligible') return item.eligibility
    return s.mode === 'public' ? 'public' : 'unapproved'
  }
  function updateRows(s) {
    for (const { item, badge, row } of s.rows) {
      const reason = s.preview ? item.reason : decision(s, item)
      const allowed = ['public', 'individual', 'legacy'].includes(reason)
      badge.textContent = reasons[reason]
      badge.dataset.allowed = String(allowed)
      row.dataset.reason = reason
    }
    filterRows(s)
  }
  function filterRows(s, keep = null) {
    const q = s.query.trim().normalize('NFKC').toLowerCase()
    let count = 0
    for (const { item, row, badge } of s.rows) {
      const matches = /^#\d+$/.test(q) ? '#' + item.number === q :
        ('#' + item.number + ' ' + item.title).normalize('NFKC').toLowerCase().includes(q)
      const category = s.filter === 'all' || s.filter === 'excluded' && s.excluded.has(item.id) ||
        s.filter === 'allowed' && badge.dataset.allowed === 'true' ||
        s.filter === 'held' && badge.dataset.allowed === 'false'
      row.hidden = !(matches && category) && keep !== row
      if (!row.hidden) count++
    }
    s.matches.textContent = t(count + '件を表示', count + ' shown')
    s.empty.hidden = count > 0
  }
  function issueList(s, data) {
    const group = node('section', '', 'transferExceptions')
    const bar = node('div', '', 'transferTools')
    const query = document.createElement('input')
    query.type = 'search'
    query.id = 'aiTransferSearch'
    query.value = s.query
    query.placeholder = t('課題番号・件名を検索', 'Find by number or title')
    query.setAttribute('aria-label', query.placeholder)
    query.oninput = () => { s.query = query.value; filterRows(s) }
    const filter = document.createElement('select')
    filter.id = 'aiTransferFilter'
    filter.setAttribute('aria-label', t('送信設定で絞り込み', 'Filter by transfer policy'))
    for (const [value, label] of Object.entries({
      all: t('すべて', 'All issues'), allowed: t('許可', 'Allowed'), held: t('許可対象外', 'Not allowed'), excluded: t('個別拒否', 'Excluded')
    })) filter.add(new Option(label, value))
    filter.value = s.filter
    filter.onchange = () => { s.filter = filter.value; filterRows(s) }
    s.matches = node('small')
    s.matches.setAttribute('role', 'status')
    bar.append(query, filter, s.matches)
    const list = node('ul', '', 'transferList')
    list.tabIndex = 0
    list.setAttribute('aria-label', t('対象課題と送信の可否', 'Issues and transfer permissions'))
    s.rows = data.items.slice().sort((a, b) => b.number - a.number).map(item => {
      const row = node('li')
      row.dataset.number = item.number
      const title = node('bdi', '#' + item.number + ' ' + item.title)
      title.translate = false
      const badge = node('small', '', 'transferBadge')
      row.append(title, badge)
      if (!s.preview) {
        const label = node('label')
        const check = document.createElement('input')
        check.type = 'checkbox'
        check.checked = s.excluded.has(item.id)
        check.setAttribute('aria-label', t('#' + item.number + ' を個別拒否', 'Block issue #' + item.number))
        check.onchange = () => {
          if (check.checked) s.excluded.add(item.id)
          else s.excluded.delete(item.id)
          updateButton(s)
          const reason = decision(s, item)
          row.dataset.reason = reason
          badge.textContent = reasons[reason]
          badge.dataset.allowed = String(['public', 'individual', 'legacy'].includes(reason))
          filterRows(s, row)
        }
        check.onblur = () => filterRows(s)
        label.append(check, t('送信しない', 'Block'))
        row.append(label)
      }
      list.append(row)
      return { item, badge, row }
    })
    s.empty = node('p', t('該当する課題はありません。', 'No matching issues.'))
    s.tally = node('small')
    const header = node('div', '', 'transferCounts')
    header.append(node('h3', s.preview ? t('変更後の対象', 'After this change') : t('課題ごとの例外', 'Issue exceptions')), s.tally)
    group.append(header, bar, list, s.empty)
    updateRows(s)
    return group
  }
  function draw(s, data = null) {
    busy(false)
    s.preview = data
    content.replaceChildren()
    actions.replaceChildren()
    const result = data || s.data
    status.textContent = (data ? t('変更後', 'After change') : t('現在', 'Current')) + ' · ' + message(result) +
      ' · ' + t('許可 ' + result.allowed + ' / ' + result.items.length + '件', result.allowed + ' of ' + result.items.length + ' allowed') +
      t('（一括 ' + result.bulk + '件）', ' (' + result.bulk + ' via public rule)')
    if (result.emergency) content.append(node('p', t('緊急停止中のため、許可された送信も停止中です。',
      'The emergency stop overrides these permissions.'), 'transferWarning'))
    if (data) {
      s.query = ''
      s.filter = 'all'
      content.append(node('p', t('変更後の全課題を表示しています。検索や絞り込みは保存する対象に影響しません。',
        'Review all issues below. Search and filters do not change what will be saved.')))
    } else content.append(info(s))
    s.warning = node('p', t('進行中の要件適合チェックは中断され、課題が差し戻される場合があります。送信済みの内容は回収できません。停止前の依頼は再開時に自動再送されません。',
      'Ongoing checks will stop and issues may return to the implementer. Data already sent cannot be recalled. Paused jobs will not be automatically resent.'), 'transferWarning')
    s.warning.hidden = s.mode !== 'blocked'
    content.append(s.warning)
    content.append(node('p', t('個別拒否は目的別の許可にも優先します。内部課題・未公開の項目・文書の許可は別に管理します。公開範囲は変わりません。',
      'Issue blocks override purpose-specific grants. Private issues, unpublished fields and documents need separate permission. Visibility stays the same.')))
    content.append(issueList(s, result))
    if (!data) {
      s.next = action('aiTransferPreview', t('変更をプレビュー', 'Preview changes'), () => send(s, false), true)
      actions.append(s.next)
      updateButton(s)
      if (s.data.at) actions.prepend(node('small', t('最終更新 ', 'Last changed ') + new Date(s.data.at).toLocaleString(document.documentElement.lang)))
    } else {
      s.tally.textContent = t('個別拒否 ' + s.excluded.size + '件', s.excluded.size + ' excluded')
      const confirm = node('label', '', 'transferConfirm')
      const box = document.createElement('input')
      box.id = 'aiTransferConfirm'
      box.type = 'checkbox'
      confirm.append(box, t('対象と送信範囲を確認しました', 'I checked the issues and transfer scope'))
      const apply = action('aiTransferSave', t('設定を保存', 'Save policy'), () => send(s, true), true)
      apply.disabled = true
      box.onchange = () => { apply.disabled = !box.checked }
      actions.append(action('aiTransferBack', t('戻る', 'Back'), () => draw(s)), confirm, apply)
    }
    dialog.scrollTop = 0
    heading.focus()
  }
  async function send(s, save) {
    if (!fresh(s) || actions.inert || (save && !s.preview)) return
    s.saving = save
    start(s, save ? t('保存中…', 'Saving…') : t('対象を照合中…', 'Checking issues…'))
    try {
      const request = { revision: s.data.revision, mode: s.mode, excluded: [...s.excluded] }
      if (save) Object.assign(request, { confirmed: true, preview: s.preview.preview })
      const result = await api(s.path + (save ? '' : '/preview'), 'POST', request)
      if (!fresh(s)) return
      s.saving = false
      if (!save) return draw(s, result)
      s.data = result
      draw(s)
      status.textContent = t('保存しました。', 'Saved. ') + status.textContent
      if (s.issue && current?.id === s.issue) {
        refreshRechecks()
        if (page === 'comments') loadTimeline(true)
      }
    } catch (e) { failure(s, e) }
  }
  return { open, reset }
})()
