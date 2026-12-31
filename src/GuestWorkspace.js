'use strict'
;(() => {
  const el = id => document.getElementById(id)
  const root = document.documentElement
  const text = (ja, en) => root.lang === 'ja' ? ja : en
  const pageSize = 40
  const routes = [
    ['navHome', '#/', 'dashboard', 'ダッシュボード', 'Dashboard'],
    ['navIssues', '#/issues', 'issues', '課題一覧', 'Issues'],
    ['navBoard', '#/board', 'board', 'カンバン', 'Board'],
    ['navFlow', '#/flow', 'flow', '状態遷移図', 'Workflow']
  ]
  const icons = {
    charter: 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',
    requirements: 'M6 3h12v18H6zM9 8h6M9 12h3M9 16l2 2 4-4',
    basic: 'M3 4h18v16H3zM3 9h18M10 9v11',
    detailed: 'M5 3h14v18H5zM10 9l-3 3 3 3M14 9l3 3-3 3',
    books:'M3 4h4v16H3zM7 4h4v16H7zM13 5l4-1 5 15-4 1zM3 8h8M3 16h8',
    dashboard: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
    issues: 'M3 6l2 2 4-5M12 6h9M3 13l2 2 4-5M12 13h9M4 20h4M12 20h9',
    board: 'M3 4h4v12H3zM10 4h4v16h-4zM17 4h4v8h-4z',
    flow: 'M3 3h6v6H3zM15 15h6v6h-6zM9 6h6q3 0 3 3v3m-3-3 3 3 3-3M3 15h6v6H3zM6 9v6',
    menu: 'M3 5h18M3 12h18M3 19h18',
    list: 'M4 5h1m4 0h11M4 12h1m4 0h11M4 19h1m4 0h11',
    details: 'M5 3h14v18H5zM9 8h6M9 12h6M9 16h3',
    timeline: 'M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2',
    bug: 'M8 8h8a2 2 0 0 1 2 2v5a6 6 0 0 1-12 0v-5a2 2 0 0 1 2-2M9 8V6a3 3 0 0 1 6 0v2M12 13v8M3 6l3 4m12 0 3-4M2 13h4m12 0h4M3 20l4-3m10 0 4 3',
    feature: 'M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z',
    improvement: 'M3 18l7-7 4 4 7-9M14 6h7v7',
    task: 'M4 4h16v16H4zM8 12l3 3 5-6'
  }
  const types = new Map([
    ['bug', ['不具合', 'Bug']], ['feature', ['機能要求', 'Feature']],
    ['improvement', ['改善', 'Improvement']], ['task', ['作業', 'Task']]
  ])
  const priorities = new Map([
    ['urgent', ['緊急', 'Urgent']], ['high', ['高', 'High']], ['normal', ['通常', 'Normal']], ['low', ['低', 'Low']]
  ])
  const stateTranslations = new Map([
    ['未対応', 'Open'], ['対応中', 'In progress'], ['確認待ち', 'In review'],
    ['レビュー待ち', 'Awaiting review'], ['レビュー中（AI）', 'AI review in progress'],
    ['レビュー中（人間）', 'Human review in progress'], ['完了', 'Done']
  ])
  const eventKinds = new Map([
    ['created', ['課題を登録', 'Issue created']],
    ['step', ['状態を変更', 'Status changed']],
    ['tags', ['タグを変更', 'Changed tags']],
    ['comment', ['コメント', 'Comment']]
  ])
  const live = window === window.top && /^https?:$/.test(location.protocol) &&
    /^\/public\/[a-z][a-z0-9-]{0,39}$/.test(location.pathname)
  const preview = location.href === 'about:srcdoc'
  const limits = new Map()
  let previewHash = preview && document.body.dataset.document ? '#/documents/' + document.body.dataset.document : '#/'
  const bookLabels = {
    charter: ['プロジェクト憲章','Project charter'], requirements: ['要件定義書','Requirements specification'],
    basic: ['基本設計書','High-level design'], detailed: ['詳細設計書','Detailed design']
  }
  function bookTitle(kind) { return text(...bookLabels[kind]) }
  function drawBooks() {
    const nav = el('publicBooks')
    const kinds = Object.keys(bookLabels).filter(kind => data?.documents?.some(doc => doc.kind === kind))
    const key = root.lang + '/' + kinds.join('/')
    if (nav.dataset.items === key) return
    nav.dataset.items = key
    nav.hidden = !kinds.length
    if (nav.hidden) nav.open = false
    label(nav.querySelector('summary'), text('ドキュメント','Documents'), 'books')
    nav.querySelector('div').replaceChildren(...kinds.map(kind =>
      link('#/documents/' + kind, bookTitle(kind), kind)))
  }
  let removeOutline
  function showBook(doc) {
    el('guestDocTitle').textContent = doc ? bookTitle(doc.kind) : text('この文書は公開されていません','This document is not public')
    el('guestDocRevision').textContent = doc ? text('公開版 · 第' + doc.revision + '版','Published revision · ' + doc.revision) : ''
    el('guestDocText').replaceChildren(...(doc?.chapters ?? []).map(guestMarkdown))
    removeOutline = attachDocumentOutline(el('guestDocReader'), el('guestDocText'))
  }
  let returnTo = '#/issues'
  let returnIssue
  let originalOnly = false
  let listStamp = root.dataset.listStamp
  let data, source, request
  let status = 'loading'
  let states = new Map()
  let availableTypes = []
  let selectedState

  function node(tag, content = '', className = '') {
    const element = document.createElement(tag)
    element.className = className
    element.textContent = content
    return element
  }

  function svg(tag, attributes) {
    const element = document.createElementNS('http://www.w3.org/2000/svg', tag)
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value)
    return element
  }

  function icon(key) {
    const element = svg('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true', focusable: 'false', class: 'workspaceIcon' })
    element.append(svg('path', { d: icons[key] }))
    return element
  }

  function label(element, caption, key) {
    const captionNode = node('span', caption)
    element.replaceChildren(...(key ? [icon(key), captionNode] : [captionNode]))
  }

  function link(href, caption, key) {
    const anchor = node('a')
    anchor.href = href
    label(anchor, caption, key)
    return anchor
  }

  function stateLabel(name) {
    return data?.statusNames?.get(name) ?? text(name, stateTranslations.get(name) ?? name)
  }

  function typeLabel(kind) {
    return text(...(types.get(kind) ?? [kind, kind]))
  }

  function tone(state) {
    if (state === 'review-ai' || state === 'review-human') return 'review'
    return ['open', 'working', 'review', 'done'].includes(state) ? state : ''
  }

  function metadata(issue) {
    const kind = node('span', typeLabel(issue.type), 'ticketType')
    kind.dir = 'auto'
    kind.dataset.type = issue.type
    if (types.has(issue.type)) kind.prepend(icon(issue.type))
    const state = node('strong', stateLabel(states.get(issue.state).label))
    state.dir = 'auto'
    const meta = node('div', '', 'metadata')
    meta.append(kind)
    const priority = issue.card?.priority
    if (priorities.has(priority)) meta.append(node('span', text(...priorities.get(priority)), priority))
    if (routeHash() !== '#/board') meta.append(state)
    if (issue.automatic) meta.append(node('span', text('AI自動翻訳', 'AI translation'), 'autoTranslation'))
    return meta
  }

  function issuePath(number) {
    return '#/issues/' + number
  }

  function assignment(role) {
    if (!role) return text('未割り当て', 'Unassigned')
    if (!role.agent) return role.alias ? text('人間　', 'Human · ') + role.alias : text('人間', 'Human')
    return 'AI　' + role.agent + (role.alias ? text('（責任者 ' + role.alias + '）', ' (Owner ' + role.alias + ')') : '')
  }

  function ownerKey(role) {
    if (!role) return 'unassigned'
    return role.agent ? 'ai:' + role.agent : role.alias ? 'person:' + role.alias : 'human'
  }

  function card(issue) {
    const item = node('article', '', 'ticket')
    item.dataset.state = tone(issue.state)
    const title = link(issuePath(issue.number), '#' + issue.number + ' ' + issue.title)
    title.className = 'issueLink'
    title.lastChild.dir = 'auto'
    const group = node('div', '', 'tagGroup')
    const details = node('div', '', 'ticketTitle')
    for (const tag of issue.card?.tags ?? []) group.append(tagChip(tag))
    if (!group.childElementCount) group.append(node('span', text('タグ未設定', 'No tags'), 'tagEmpty'))
    details.append(title, group)
    item.append(metadata(issue), details)
    const { assigned, implementation } = issue.card ?? {}
    if (implementation) {
      const box = node('div', '', 'ticketAssignment')
      const roles = node('dl', '', 'reviewTransferRoles')
      for (const [caption, role] of [[text('現在の担当','Current assignee'), assigned],
        [text('実装責任者','Implementer'), implementation]]) {
        const row = node('div')
        row.append(node('dt', caption), node('dd', assignment(role)))
        roles.append(row)
      }
      box.append(roles)
      item.append(box)
    } else item.append(node('small', assignment(assigned)))
    return item
  }

  const unfinished = id => id !== 'done' && !states.get(id)?.terminal
  const matchesState = id => selectedState === 'unfinished' ? unfinished(id) :
    selectedState === undefined || selectedState === id

  function statusChoices() {
    const choices = [...states].map(([key, state]) => [key, stateLabel(state.label)])
    const label = text('未完了', 'Incomplete')
    return [['unfinished', choices.some(([, name]) => name === label) ?
      text('未完了（終了状態を除く）', 'Incomplete (all non-final statuses)') : label], ...choices]
  }

  function buttons() {
    const container = el('statePicks')
    const counts = new Map()
    counts.set('unfinished', 0)
    for (const { state } of data?.items ?? []) {
      counts.set(state, (counts.get(state) ?? 0) + 1)
      if (unfinished(state)) counts.set('unfinished', counts.get('unfinished') + 1)
    }
    function pick(state, name, count) {
      const button = node('button', name)
      button.type = 'button'
      button.dataset.state = state ?? ''
      button.append(node('span', count))
      button.onclick = () => {
        selectedState = state
        filter()
      }
      container.append(button)
    }
    container.replaceChildren()
    if (!data) return
    pick(undefined, text('すべて', 'All'), data.items.length)
    for (const [id, label] of statusChoices()) pick(id, label, counts.get(id) ?? 0)
  }

  function showCards(box, items, lane) {
    const count = limits.get(lane) ?? pageSize
    box.append(...items.slice(0, count).map(card))
    if (items.length <= count) return
    const more = node('button', text(`続きを表示（残り ${items.length - count} 件）`,
      `Show more (${items.length - count} remaining)`), 'guestMore')
    more.type = 'button'
    more.onclick = () => {
      limits.set(lane, count + pageSize)
      const next = items[count].number
      renderIssues()
      el('results').querySelector(`a[href="${issuePath(next)}"]`).focus()
    }
    box.append(more)
  }

  function routeHash() {
    return preview ? previewHash : location.hash || '#/'
  }

  function renderIssues() {
    const board = routeHash() === '#/board'
    const normalize = value => value.normalize('NFKC').toLowerCase()
    const tokens = normalize(el('query').value.trim()).split(/\s+/).filter(Boolean)
    const kind = availableTypes[el('typeFilter').value]
    const owner = el('ownerFilter').value
    const priority = el('priorityFilter').value
    const tag = el('tagFilter').value
    el('statusFilter').value = selectedState ?? ''
    const items = data.items.filter(issue => {
      if (!matchesState(issue.state) || (kind && issue.type !== kind)) return false
      const state = states.get(issue.state).label
      const { assigned, implementation, tags = [] } = issue.card ?? {}
      if (owner && owner !== ownerKey(assigned) || priority && issue.card?.priority !== priority ||
          tag && (tag === 'none' ? tags.length : !tags.some(t => 'tag:' + t.label === tag))) return false
      const corpus = normalize([issue.title, issue.body, issue.searchText, state, stateLabel(state),
        typeLabel(issue.type), assignment(assigned), implementation && assignment(implementation), ...tags.map(t => t.label)].join(' '))
      return tokens.every(token => /^#\d+$/.test(token) ?
        token.replace('#', '') === String(issue.number) : (tokens.length === 1 && token === String(issue.number)) || corpus.includes(token))
    })
    el('matches').textContent = text(`${items.length} / ${data.items.length} 件`, `${items.length} of ${data.items.length} issues`)
    for (const button of el('statePicks').children)
      button.setAttribute('aria-pressed', String(button.dataset.state === (selectedState ?? '')))
    el(board ? 'listView' : 'boardView').removeAttribute('aria-current')
    el(board ? 'boardView' : 'listView').setAttribute('aria-current', 'page')
    const results = el('results')
    results.replaceChildren()
    results.className = board ? 'kanban' : 'records'
    if (!items.length) {
      results.append(node('p', data.items.length ?
        text('条件に一致する課題はありません。', 'No matching issues.') :
        text('公開中の課題はありません。', 'No public issues.')))
      return
    }
    if (!board) {
      showCards(results, items)
      return
    }
    for (const { id, label } of states.values()) {
      if (!matchesState(id)) continue
      const lane = node('section', '', 'lane ' + tone(id))
      const rows = items.filter(issue => issue.state === id)
      const heading = node('h3', stateLabel(label) + ' · ' + rows.length)
      lane.append(heading)
      showCards(lane, rows, id)
      results.append(lane)
    }
  }

  function clearSearch() {
    el('query').value = ''
    for (const select of el('workspace').querySelectorAll('.filters select')) select.value = ''
  }

  function filter() {
    limits.clear()
    renderIssues()
  }

  function story(issue, timeline) {
    el('issueHeading').textContent = issue ? '#' + issue.number + ' ' + issue.title :
      text('課題が見つかりません', 'Issue not found')
    el('meta').replaceChildren()
    el('info').replaceChildren()
    el('entries').replaceChildren()
    el('info').hidden = !issue || timeline
    el('comments').hidden = !issue || !timeline
    el('noEvents').hidden = !issue || issue.events.length > 0
    const nav = el('issueNav')
    nav.replaceChildren(link(returnIssue === issue?.number ? returnTo : '#/issues', text('← 戻る', '← Back')))
    if (!issue) return
    el('meta').dataset.state = tone(issue.state)
    el('meta').append(metadata(issue))
    const path = issuePath(issue.number)
    nav.append(link(path, text('詳細', 'Details'), 'details'), link(path + '/timeline', text('タイムライン', 'Timeline'), 'timeline'))
    nav.children[timeline ? 2 : 1].setAttribute('aria-current', 'page')
    if (!timeline) {
      el('info').append(issue.body?.trim() ? guestMarkdown(issue.body) :
        node('p', text('公開された本文はありません。', 'No public description.'), 'guestEmpty'))
      return
    }
    const clock = new Intl.DateTimeFormat(text('ja-JP', 'en-US'), {
      year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short'
    })
    for (const event of issue.events) {
      const row = node('li', '', 'eventRow')
      const line = node('div', '', 'line')
      const time = node('time', clock.format(new Date(event.time)))
      time.dateTime = new Date(event.time).toISOString()
      line.append(node('strong', text(...eventKinds.get(event.kind))), time)
      row.append(line)
      if (event.kind === 'comment') {
        row.append(guestMarkdown(event.text))
      } else if (event.kind === 'step') {
        const paragraph = node('p', stateLabel(event.before) + ' → ' + stateLabel(event.after))
        paragraph.dir = 'auto'
        row.append(paragraph)
      } else if (event.kind === 'tags') {
        timelineTagDelta(row, event.tagDelta)
      }
      el('entries').append(row)
    }
  }

  function drawWorkflow() {
    const { nodes, edges } = data.flow
    const graph = el('graph')
    const list = el('charterEdges')
    graph.replaceChildren()
    list.replaceChildren()
    el('flowHint').textContent = nodes.length ? text('状態を選ぶと、その状態の課題を一覧で確認できます。',
      'Select a status to see the issues in it.') : ''
    el('flowRegion').hidden = !nodes.length
    el('noFlow').hidden = !!nodes.length
    if (!nodes.length) return
    const pitch = 170, half = 70, boxHeight = 92
    const index = new Map(nodes.map(({ id }, i) => [id, i]))
    const x = id => (index.get(id) + .5) * pitch
    const links = edges.map(({ from, to }) => ({ from, to, span: index.get(to) - index.get(from) }))
    const top = Math.max(46, ...links.map(({ span }) => 32 + span * 16))
    const height = top + boxHeight + Math.max(46, ...links.map(({ span }) => 32 - span * 16))
    const canvas = svg('svg', {
      width: nodes.length * pitch, height, role: 'group', 'aria-labelledby': 'workflowTitle workflowStates', focusable: 'false'
    })
    const title = svg('title', { id: 'workflowTitle' })
    title.textContent = text('状態遷移図', 'Workflow')
    const description = svg('desc', { id: 'workflowStates' })
    description.textContent = nodes.map(({ label, terminal }) =>
      stateLabel(label) + (terminal ? text('（終了）', ' (end)') : '')).join(text('、', ', '))
    const arrow = svg('marker', { id: 'workflowArrow', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 6, markerHeight: 6, orient: 'auto' })
    arrow.append(svg('path', { d: 'M0 0 L10 5 L0 10 Z', fill: 'context-stroke' }))
    canvas.append(title, description, arrow)
    function port(edge, id) {
      const neighbors = links.filter(other => other.span !== 1 && Math.sign(other.span) === Math.sign(edge.span) &&
        (other.from === id || other.to === id))
      const adjacent = other => x(other.from === id ? other.to : other.from)
      neighbors.sort((a, b) => Math.sign(adjacent(a) - x(id)) - Math.sign(adjacent(b) - x(id)) ||
        adjacent(b) - adjacent(a))
      return x(id) + (neighbors.indexOf(edge) - (neighbors.length - 1) / 2) *
        Math.min(22, (2 * half - 24) / Math.max(1, neighbors.length - 1))
    }
    for (const edge of links) {
      const { from, to, span } = edge
      const y = span < 0 ? top + boxHeight : top
      const crest = y - (span < 0 ? -1 : 1) * (20 + Math.abs(span) * 16)
      const a = span === 0 ? x(from) - 22 : port(edge, from)
      const b = span === 0 ? x(to) + 22 : port(edge, to)
      const d = span === 1 ? `M${x(from) + half} ${top + boxHeight / 2} H${x(to) - half - 3}` :
        `M${a} ${y} C${a} ${crest} ${b} ${crest} ${b} ${y + (span < 0 ? 3 : -3)}`
      const edgePath = svg('path', { d, class: span < 0 ? 'guestEdge returns' : 'guestEdge', 'marker-end': 'url(#workflowArrow)' })
      canvas.append(edgePath)
      const row = node('li', stateLabel(states.get(from).label) + ' → ' + stateLabel(states.get(to).label))
      row.onpointerenter = () => edgePath.classList.add('traceEdge')
      row.onpointerleave = () => edgePath.classList.remove('traceEdge')
      list.append(row)
    }
    for (const { id, label, terminal } of nodes) {
      const frame = svg('foreignObject', { x: x(id) - half, y: top, width: 2 * half, height: boxHeight })
      const box = node('button', '', terminal ? 'guestState endNode' : 'guestState')
      box.type = 'button'
      box.setAttribute('aria-label', text(stateLabel(label) + 'の課題を表示', 'View issues in ' + stateLabel(label)))
      box.onclick = () => {
        clearSearch()
        selectedState = id
        limits.clear()
        if (preview) {
          previewHash = '#/issues'
          route(true)
        } else location.hash = '#/issues'
      }
      if (terminal) box.append(node('small', text('終了', 'End')))
      const caption = node('strong', stateLabel(label))
      caption.dir = 'auto'
      box.append(caption)
      frame.append(box)
      canvas.append(frame)
    }
    graph.append(canvas)
    if (!edges.length) list.append(node('li', text('状態間の遷移はありません。', 'No transitions between states.')))
  }

  function route(focus = false) {
    guestDiagrams.stop()
    const hash = routeHash()
    const detail = /^#\/issues\/(\d+)(\/timeline)?$/.exec(hash)
    const book = /^#\/documents\/([a-z]+)$/.exec(hash)
    if (!detail) {
      el('info').replaceChildren()
      el('entries').replaceChildren()
    }
    removeOutline?.()
    removeOutline = null
    if (!book || !data) el('guestDocText').replaceChildren()
    if (book && data) showBook(data?.documents?.find(d => d.kind === book[1]))
    for (const a of el('publicBooks').querySelectorAll('a')) {
      if (a.getAttribute('href') === hash) {
        if (focus || !a.hasAttribute('aria-current')) el('publicBooks').open = true
        a.setAttribute('aria-current', 'page')
      } else a.removeAttribute('aria-current')
    }
    const view = book ? 'guestDocument' : detail ? 'reportTop' : hash === '#/flow' ? 'diagram' :
      hash === '#/issues' || hash === '#/board' ? 'issues' : 'overview'
    for (const section of ['overview', 'issues', 'reportTop', 'diagram', 'guestDocument']) el(section).hidden = !data || view !== section
    for (const [id, href] of routes) {
      const active = href === hash || detail && href === (returnIssue === Number(detail[1]) ? returnTo : '#/issues') ||
        view === 'overview' && href === '#/'
      if (active) el(id).setAttribute('aria-current', 'page')
      else el(id).removeAttribute('aria-current')
    }
    if (!data) {
      document.title = 'Demiglace'
      if (focus) el('heading').focus()
      return
    }
    if (detail) story(data.items.find(issue => String(issue.number) === detail[1]), !!detail[2])
    if (view === 'issues') {
      el('issuesTitle').textContent = hash === '#/board' ? text('カンバン', 'Board') : text('課題一覧', 'Issues')
      renderIssues()
    }
    if (view === 'diagram') drawWorkflow()
    if (book || detail) guestDiagrams.show(el(view))
    const heading = el(view).querySelector('h2')
    document.title = heading.textContent + ' | Demiglace'
    if (focus) {
      heading.focus({ preventScroll: true })
      window.scrollTo(0, 0)
    }
  }

  function drawStatus() {
    const messages = {
      loading: ['公開状況を確認中…', 'Checking availability…'],
      ready: live ? ['', ''] : ['公開プレビュー', 'Public preview'],
      unavailable: ['公開ワークスペースは現在表示できません。', 'The public workspace is currently unavailable.'],
      failed: ['公開データを更新できませんでした。再試行します。', 'Could not refresh the public data. Retrying shortly.']
    }
    el('guestStatus').textContent = text(...messages[status])
  }

  function localize() {
    if (source) data = readData(source)
    if (live) {
      const directory = node('a', text('← 公開プロジェクト一覧', '← Public projects'))
      directory.href = '/'
      el('projectRole').replaceChildren(directory)
    } else el('projectRole').textContent = text('公開プロジェクト', 'Public project')
    label(el('menuToggle'), text('メニュー', 'Menu'), 'menu')
    el('railNav').setAttribute('aria-label', text('プロジェクト内の移動', 'Project navigation'))
    for (const [id, , key, ja, en] of routes) label(el(id), text(ja, en), key)
    el('overviewTitle').textContent = text('プロジェクトダッシュボード', 'Project dashboard')
    el('recentTitle').textContent = text('最近の課題', 'Recent issues')
    el('viewChoices').setAttribute('aria-label', text('課題の表示形式', 'Issue view'))
    el('statePicks').setAttribute('aria-label', text('状態で絞り込む', 'Filter by status'))
    label(el('listView'), text('一覧', 'List'), 'list')
    label(el('boardView'), text('カンバン', 'Board'), 'board')
    el('queryLabel').textContent = text('検索', 'Search')
    el('query').placeholder = text('番号・件名・本文・担当・タグ', 'Number, title, body, assignee, tag')
    el('statusLabel').textContent = text('状態','Status')
    el('ownerLabel').textContent = text('担当','Assignee')
    el('priorityLabel').textContent = text('優先度','Priority')
    el('tagLabel').textContent = text('タグ','Tag')
    el('typeLabel').textContent = text('種別', 'Type')
    el('resetFilters').textContent = text('解除', 'Clear')
    el('issueNav').setAttribute('aria-label', text('課題内の移動', 'Issue navigation'))
    el('timelineTitle').textContent = text('タイムライン', 'Timeline')
    el('noEvents').textContent = text('公開された履歴はありません。', 'No public events.')
    el('flowTitle').textContent = text('状態遷移図', 'Workflow')
    el('flowRegion').setAttribute('aria-label', el('flowTitle').textContent)
    el('noFlow').textContent = text('公開中の状態はありません。', 'No public statuses.')
    el('transitionsTitle').textContent = text('遷移できる状態', 'Allowed transitions')
    drawStatus()
    drawData()
    route()
  }

  function drawData() {
    const hasCopies = !!data?.translations?.[root.lang]
    el('readingLanguage').hidden = !hasCopies
    el('readingLabel').textContent = originalOnly ? text('原文を表示中','Showing originals') :
      text('訳文を表示中。未翻訳の箇所は原文です。','Showing translations · untranslated content appears in the original language.')
    el('showOriginal').textContent = originalOnly ? text('訳文を表示','Show translations') : text('原文を表示','Show originals')
    drawBooks()
    window.guestPosting(live && data?.posting === true ? data.name : null)
    el('heading').textContent = data?.name || 'Demiglace'
    el('publicBadge').hidden = !data
    const overview = el('overviewLinks')
    overview.replaceChildren()
    const recent = el('recent')
    recent.replaceChildren()
    if (data) {
      for (const [, href, key, ja, en] of routes.slice(1)) {
        const card = link(href, text(ja, en), key)
        const count = key === 'issues' ? text(`${data.items.length} 件`, `${data.items.length} issues`) :
          key === 'board' ? text(`${states.size} 列`, `${states.size} columns`) :
          text(`${data.flow.edges.length} 本`, `${data.flow.edges.length} transitions`)
        card.append(node('span', count))
        overview.append(card)
      }
      if (data.items.length) recent.append(...data.items.slice(0, 4).map(card))
      else recent.append(node('p', text('公開中の課題はありません。', 'No public issues.'), 'guestEmpty'))
    }
    buttons()
    function options(id, entries) {
      const select = el(id)
      const selection = select.value
      select.replaceChildren(new Option(text('すべて','All'), ''),
        ...entries.map(([key, name]) => new Option(name, key)))
      select.value = selection
      if (select.selectedIndex < 0) select.selectedIndex = 0
    }
    const owners = new Map(), tags = new Map()
    for (const issue of data?.items ?? []) {
      const assigned = issue.card?.assigned
      owners.set(ownerKey(assigned), assignment(assigned))
      for (const { label } of issue.card?.tags ?? []) tags.set('tag:' + label, label)
    }
    const byLabel = ([,a],[,b]) => a.localeCompare(b, root.lang)
    options('ownerFilter', [...owners].sort(byLabel))
    options('tagFilter', [['none', text('タグ未設定', 'No tags')], ...[...tags].sort(byLabel)])
    options('priorityFilter', [...priorities].map(([key, value]) => [key, text(...value)]))
    options('statusFilter', statusChoices())
    options('typeFilter', availableTypes.map((kind, index) => [String(index), typeLabel(kind)]))
  }

  function readData(raw) {
    const value = JSON.parse(raw)
    const string = value => typeof value === 'string'
    const { name, flow, items } = value
    if (!string(name) || !Array.isArray(flow?.nodes) || !Array.isArray(flow.edges) || !Array.isArray(items))
      throw new Error('Invalid public workspace')
    const ids = new Set()
    for (const { id, label, terminal } of flow.nodes) {
      if (!string(id) || !string(label) || typeof terminal !== 'boolean' || ids.has(id))
        throw new Error('Invalid public status')
      ids.add(id)
    }
    if (!flow.edges.every(({ from, to }) => ids.has(from) && ids.has(to)))
      throw new Error('Invalid public transition')
    const numbers = new Set()
    for (const { number, title, type, state, body, events } of items) {
      if (!Number.isInteger(number) || number < 1 || numbers.has(number) || !string(title) ||
        !string(type) || !ids.has(state) || (body !== null && !string(body)) || !Array.isArray(events))
        throw new Error('Invalid public issue')
      numbers.add(number)
      for (const { time, kind, before, after, text } of events) {
        if (!string(time) || !Number.isFinite(Date.parse(time)) || !eventKinds.has(kind) ||
          kind === 'step' && (!string(before) || !string(after)) || kind === 'comment' && !string(text))
          throw new Error('Invalid public event')
      }
      events.sort((a, b) => Date.parse(a.time) - Date.parse(b.time))
    }
    if (value.documents !== undefined && (!Array.isArray(value.documents) ||
        value.documents.some(d => !Object.hasOwn(bookLabels,d.kind) || !Number.isInteger(d.revision) || d.revision < 1 ||
          !Array.isArray(d.chapters) || !d.chapters.every(string)))) throw new Error('Invalid document')
    items.sort((a, b) => b.number - a.number)
    for (const row of items) {
      const copies = Object.values(value.translations ?? {}).flatMap(locale => locale['issue-' + row.number] ?? [])
      row.searchText = [row.title, row.body, ...copies].join(' ')
    }
    const translated = !originalOnly && value.translations?.[root.lang]
    value.statusNames = new Map()
    if (translated) {
      function single(key) {
        const parts = translated[key]
        return Array.isArray(parts) && parts.length === 1 && string(parts[0]) ? parts[0] : null
      }
      value.name = single('project-name') || name
      const labels = new Set(flow.nodes.map(n => n.label))
      for (const row of items) {
        const parts = translated['issue-' + row.number]
        if (Array.isArray(parts) && parts.every(string) && parts.length === (row.body?.trim() ? 2 : 1)) {
          row.title = parts[0]
          row.automatic = row.automaticLanguages?.includes(root.lang)
          if (parts.length === 2) row.body = parts[1]
        }
        const occurrences = new Map()
        for (const event of row.events) {
          if (event.kind === 'step') {
            labels.add(event.before)
            labels.add(event.after)
          }
          if (event.kind !== 'comment') continue
          const ms = Date.parse(event.time)
          const n = occurrences.get(ms) || 0
          occurrences.set(ms, n + 1)
          const key = 'comment-' + row.number + '-' + ms + (n ? '-' + n : '')
          event.text = single(key) || event.text
        }
      }
      const encoder = new TextEncoder()
      for (const label of labels) {
        const bytes = Array.from(encoder.encode(label), b => b.toString(16).padStart(2, '0'))
        const title = single('state-' + bytes.join('').toUpperCase())
        if (title) value.statusNames.set(label, title)
      }
      for (const doc of value.documents ?? []) {
        const parts = translated['doc-' + doc.kind]
        if (Array.isArray(parts) && parts.every(string) && parts.length === doc.chapters.length) doc.chapters = parts
      }
    }
    return value
  }

  function replaceData(next, raw, nextStatus) {
    const focused = document.activeElement
    const type = availableTypes[el('typeFilter').value]
    const focusedState = focused.closest('#statePicks button')?.dataset.state
    const focusedLink = focused.closest('a')?.getAttribute('href')
    const focusSection = focused.closest('section[id]')
    const flowScroll = el('flowRegion').scrollLeft
    const positions = [...el('results').querySelectorAll('a.issueLink')].map(a =>
      [a.getAttribute('href'), a.getBoundingClientRect()]).filter(([,r]) => r.top < innerHeight && r.bottom > 0)
    data = next
    source = raw
    status = nextStatus
    states = new Map(data?.flow.nodes.map(entry => [entry.id, entry]))
    availableTypes = [...new Set(data?.items.map(issue => issue.type))].sort()
    if (!data || (selectedState !== 'unfinished' && !states.has(selectedState))) selectedState = undefined
    for (const lane of limits.keys()) if (lane !== undefined && !states.has(lane)) limits.delete(lane)
    for (const id of ['results', 'meta', 'issueHeading', 'issueNav', 'info', 'entries', 'graph', 'charterEdges', 'guestDocTitle', 'guestDocText', 'guestDocRevision'])
      el(id).replaceChildren()
    el('matches').textContent = ''
    drawData()
    el('typeFilter').value = availableTypes.includes(type) ? String(availableTypes.indexOf(type)) : ''
    drawStatus()
    route()
    el('flowRegion').scrollLeft = flowScroll
    if (scrollY > 0) for (const [href, rect] of positions) {
      const row = el('results').querySelector('a[href="' + href + '"]')
      if (row) {
        window.scrollBy(0, row.getBoundingClientRect().top - rect.top)
        break
      }
    }
    if (focused === document.body || (focused.isConnected && (!focusSection || !focusSection.closest('[hidden]')))) return
    const replacement = focusedState !== undefined ?
      [...el('statePicks').children].find(button => button.dataset.state === focusedState) ?? el('statePicks').firstElementChild :
      [...(focusSection?.querySelectorAll('a') ?? [])].find(anchor => anchor.getAttribute('href') === focusedLink)
    const destination = data ? replacement ?? el('panel').querySelector(':scope > section:not([hidden]) h2') : el('heading')
    destination?.focus({ preventScroll: true })
  }

  async function refresh(check = false) {
    if (document.hidden || request) return
    const active = new AbortController()
    request = active
    const timeout = setTimeout(() => active.abort(), 10000)
    try {
      const options = {
        credentials: 'omit', cache: 'no-store', mode: 'same-origin', redirect: 'error',
        referrerPolicy: 'no-referrer', signal: active.signal
      }
      let response
      if (check === true && data && listStamp) {
        response = await fetch(location.pathname, { ...options, method: 'HEAD' })
        if (request !== active || (response.ok && response.headers.get('X-Demiglace-List') === listStamp)) return
      }
      if (!response || response.ok) response = await fetch(location.pathname, options)
      if (request !== active) return
      if (!response.ok) {
        replaceData(undefined, undefined, [401, 403, 404, 410].includes(response.status) ? 'unavailable' : 'failed')
        return
      }
      const html = await response.text()
      if (request !== active) return
      // Parsing the response as a document could load subresources from its markup.
      const payload = /<script id="guest-data" type="application\/json">([^<]*)<\/script>/.exec(html)
      if (!payload) throw new Error('Missing public workspace data')
      listStamp = /data-list-stamp="([A-F0-9]{64})"/.exec(html)?.[1]
      if (payload[1] !== source) {
        guestDiagrams.receive(html)
        replaceData(readData(payload[1]), payload[1], 'ready')
      }
    } catch {
      if (request === active) replaceData(undefined, undefined, 'failed')
    } finally {
      clearTimeout(timeout)
      if (request === active) request = undefined
    }
  }

  function setMenu(open) {
    el('menuToggle').setAttribute('aria-expanded', String(open))
  }

  el('heading').tabIndex = -1
  el('menuToggle').onclick = () => setMenu(el('menuToggle').getAttribute('aria-expanded') !== 'true')
  el('query').oninput = filter
  for (const select of el('workspace').querySelectorAll('.filters select')) select.onchange = () => {
    if (select.id === 'statusFilter') selectedState = select.value || undefined
    filter()
  }
  el('resetFilters').onclick = () => {
    clearSearch()
    selectedState = undefined
    filter()
  }
  document.addEventListener('focusin', event => {
    if (!el('rail').contains(event.target)) setMenu(false)
  })
  document.addEventListener('pointerdown', () => root.removeAttribute('data-keyboard'))
  document.addEventListener('keydown', event => {
    root.setAttribute('data-keyboard', '')
    if (event.key === 'Escape' && el('menuToggle').getAttribute('aria-expanded') === 'true') {
      setMenu(false)
      el('menuToggle').focus()
    }
    if (event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey &&
      !el('issues').hidden && !event.target.closest('input,select,textarea,[contenteditable]')) {
      event.preventDefault()
      el('query').focus()
    }
  })
  document.addEventListener('click', event => {
    const anchor = event.target.closest('a[href^="#/"]')
    if (!anchor) return
    const href = anchor.getAttribute('href')
    if (preview) event.preventDefault()
    else if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    if (anchor.matches('.issueLink')) {
      returnTo = routeHash()
      returnIssue = Number(href.split('/').at(-1))
    }
    setMenu(false)
    if (preview || href === routeHash()) {
      previewHash = href
      route(true)
    }
  })
  addEventListener('hashchange', () => route(true))
  addEventListener('dg-language', localize)

  el('showOriginal').onclick = () => {
    originalOnly = !originalOnly
    if (source) replaceData(readData(source), source, status)
  }
  window.refreshGuest = refresh
  const initial = el('guest-data')
  try {
    source = initial.textContent
    data = readData(source)
    states = new Map(data.flow.nodes.map(entry => [entry.id, entry]))
    availableTypes = [...new Set(data.items.map(issue => issue.type))].sort()
    status = 'ready'
  } catch {
    source = undefined
    status = live ? 'failed' : 'unavailable'
  }
  initial.remove()
  localize()
  if (live) {
    document.addEventListener('visibilitychange', refresh)
    addEventListener('pageshow', event => { if (event.persisted) refresh() })
    addEventListener('pagehide', event => {
      if (!event.persisted) return
      request?.abort()
      request = undefined
      replaceData(undefined, undefined, 'loading')
    })
    const watching = () => ['#/issues', '#/board'].includes(routeHash()) && !!listStamp
    setInterval(() => { if (watching()) refresh(true) }, 2000)
    setInterval(() => { if (!watching()) refresh() }, 60000)
    addEventListener('online', () => refresh(true))
  }
})()
