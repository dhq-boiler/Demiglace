'use strict'

// The public page and the member's same-origin Markdown frame share the page scrollbar.
function attachDocumentOutline(host, body, frame) {
  const headings = Array.from(body.querySelectorAll('h1,h2,h3,h4,h5,h6'))
    .filter(h => !h.closest('pre,code,button') && h.textContent.trim())
  if (!headings.length) return
  const ja = document.documentElement.lang === 'ja'
  const title = ja ? '目次' : 'Contents'
  function element(tag, name, label = '') {
    const item = document.createElement(tag)
    item.className = name
    item.textContent = label
    if (tag === 'button') item.type = 'button'
    return item
  }
  const nav = element('nav', 'docOutline')
  nav.setAttribute('aria-label', title)
  const caption = element('strong', 'outlineCaption', title)
  const toggle = element('button', 'outlineToggle')
  const here = element('span', 'outlineHere')
  toggle.append(element('strong', '', title), here)
  const tree = element('ul', 'outlineTree')
  nav.append(caption, toggle, tree)
  const rail = document.getElementById('rail')
  const stack = []
  let compact, current, pending, jump, inset = 0

  function reveal() {
    if (!current || tree.hidden) return
    if (tree.contains(document.activeElement)) return
    const link = current.link
    const box = tree.getBoundingClientRect()
    const row = link.getBoundingClientRect()
    if (row.top < box.top || row.bottom > box.bottom)
      tree.scrollTop += row.top - box.top - (box.height - row.height) / 2
  }
  function expand(open) {
    tree.hidden = compact && !open
    toggle.setAttribute('aria-expanded', !tree.hidden)
    if (!tree.hidden) reveal()
  }
  toggle.onclick = () => expand(tree.hidden)
  nav.onkeydown = event => {
    if (compact && event.key === 'Escape' && !tree.hidden) {
      event.preventDefault()
      expand(false)
      toggle.focus({preventScroll:true})
    }
  }
  nav.onfocusout = event => {
    if (compact && !nav.contains(event.relatedTarget)) expand(false)
  }
  function position(heading) {
    return heading.getBoundingClientRect().top + (frame ? frame.getBoundingClientRect().top : 0)
  }
  function readingTop() {
    return inset + (compact ? toggle.offsetHeight : 0) + 14
  }
  function select(entry) {
    if (entry === current) return
    current?.link.removeAttribute('aria-current')
    current = entry
    current.link.setAttribute('aria-current', 'location')
    here.textContent = current.link.textContent
    for (let p = entry.parent; p; p = p.parent) p.open(true)
    reveal()
  }
  function go(entry) {
    expand(false)
    const h = entry.heading
    h.tabIndex = -1
    h.focus({preventScroll:true})
    window.scrollBy({top:position(h) - readingTop(), behavior:'instant'})
    // Near the end several headings may share the same clamped scroll position.
    jump = {entry, y:scrollY}
    select(entry)
  }
  const entries = headings.map(heading => {
    const level = Number(heading.dataset.outlineLevel || heading.tagName[1])
    while (stack.length && stack.at(-1).level >= level) stack.pop()
    const parent = stack.at(-1)
    if (parent && !parent.children) {
      const fold = element('button', 'outlineFold')
      parent.children = element('ul', 'outlineBranch')
      parent.item.append(parent.children)
      parent.row.prepend(fold)
      parent.open = open => {
        parent.children.hidden = !open
        fold.setAttribute('aria-expanded', open)
        const action = open ? (ja ? '折りたたむ' : 'Collapse') : (ja ? '展開する' : 'Expand')
        fold.setAttribute('aria-label', action + ' · ' + parent.link.textContent)
      }
      parent.open(true)
      fold.onclick = () => parent.open(parent.children.hidden)
    }
    const item = element('li', 'outlineItem')
    const row = element('div', 'outlineRow')
    const link = element('button', 'outlineLink', heading.textContent.trim())
    link.dir = 'auto'
    row.append(link)
    item.append(row)
    const group = parent ? parent.children : tree
    group.append(item)
    const entry = {heading, level, item, row, link, parent}
    link.onclick = () => go(entry)
    stack.push(entry)
    return entry
  })

  function update() {
    pending = 0
    if (!host.getClientRects().length) return
    if (jump && scrollY === jump.y && position(jump.entry.heading) < innerHeight &&
        position(jump.entry.heading) >= readingTop() - 2) return
    jump = null
    const top = readingTop() + 2
    let lo = 0, hi = entries.length
    if (scrollY > 0 && Math.ceil(scrollY + innerHeight) >= document.documentElement.scrollHeight)
      lo = hi - 1
    while (lo + 1 < hi) {
      const mid = (lo + hi) >> 1
      if (position(entries[mid].heading) <= top) lo = mid
      else hi = mid
    }
    select(entries[lo])
  }
  function schedule() {
    if (!pending) pending = requestAnimationFrame(update)
  }
  function size() {
    if (!host.clientWidth) return
    const narrow = host.clientWidth < 760
    if (narrow !== compact) {
      compact = narrow
      host.classList.toggle('outlineCompact', compact)
      toggle.hidden = !compact
      caption.hidden = compact
      expand(false)
    }
    const offset = rail && matchMedia('(max-width:900px)').matches ? rail.offsetHeight : 8
    if (offset !== inset) {
      inset = offset
      nav.style.setProperty('--outline-top', inset + 'px')
    }
    schedule()
  }
  host.classList.add('withOutline')
  host.prepend(nav)
  const observer = new ResizeObserver(size)
  observer.observe(host)
  if (rail) observer.observe(rail)
  window.addEventListener('scroll', schedule, {passive:true})
  window.addEventListener('resize', size)
  size()
  return () => {
    observer.disconnect()
    window.removeEventListener('scroll', schedule)
    window.removeEventListener('resize', size)
    cancelAnimationFrame(pending)
    nav.remove()
    host.classList.remove('withOutline', 'outlineCompact')
  }
}
