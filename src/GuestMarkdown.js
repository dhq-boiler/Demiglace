'use strict'

// Never insert parser HTML in the public page or the PO preview. Only text from
// the post can cross this boundary, including for links, raw HTML and images.
function guestMarkdown(source) {
  const body = document.createElement('div')
  body.className = 'guestMarkdown'
  body.dir = 'auto'

  function add(parent, tag) {
    const child = document.createElement(tag)
    parent.append(child)
    return child
  }

  function list(parent, token) {
    const group = add(parent, token.ordered ? 'ol' : 'ul')
    if (token.ordered) group.start = token.start
    for (const item of token.items) {
      const row = add(group, 'li')
      render(row, item.tokens)
      if (item.task) {
        row.className = 'guestTask'
        const check = document.createElement('input')
        check.type = 'checkbox'
        check.disabled = true
        check.checked = item.checked
        check.setAttribute('aria-label', row.textContent.trim())
        row.prepend(check)
      }
    }
  }

  function table(parent, token) {
    const container = add(parent, 'div')
    container.className = 'guestTable'
    const grid = add(container, 'table')
    function row(group, cells, tag) {
      const tr = add(group, 'tr')
      cells.forEach((cell, index) => {
        const td = add(tr, tag)
        if (tag === 'th') td.scope = 'col'
        if (token.align[index]) td.dataset.align = token.align[index]
        render(td, cell.tokens)
      })
    }
    row(add(grid, 'thead'), token.header, 'th')
    const rows = add(grid, 'tbody')
    for (const cells of token.rows) row(rows, cells, 'td')
  }

  function render(parent, tokens) {
    for (const token of tokens) {
      switch (token.type) {
        case 'space': case 'checkbox': break
        case 'paragraph': render(add(parent, 'p'), token.tokens); break
        case 'heading': {
          const heading = add(parent, 'h' + Math.min(6, token.depth + 2))
          heading.dataset.outlineLevel = token.depth
          render(heading, token.tokens)
          break
        }
        case 'list': list(parent, token); break
        case 'table': table(parent, token); break
        case 'code': {
          const pre = add(parent, 'pre')
          add(pre, 'code').textContent = token.text
          if (token.lang?.trim().toLowerCase() === 'mermaid') pre.dataset.mermaid = ''
          break
        }
        case 'codespan': add(parent, 'code').textContent = token.text; break
        case 'hr': case 'br': add(parent, token.type); break
        case 'blockquote': case 'strong': case 'em': case 'del':
          render(add(parent, token.type), token.tokens)
          break
        case 'text': case 'link': case 'image':
          if (token.tokens) render(parent, token.tokens)
          else parent.append(token.text)
          break
        case 'escape': parent.append(token.text); break
        default: parent.append(token.raw)
      }
    }
  }

  try {
    render(body, marked.lexer(source, { gfm: true }))
  } catch {
    // A malformed or deeply nested post must not take down the whole timeline.
    body.replaceChildren()
    add(body, 'p').textContent = source
  }
  return body
}
