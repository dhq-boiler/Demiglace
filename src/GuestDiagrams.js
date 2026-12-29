'use strict'
const guestDiagrams = (() => {
  const root = document.documentElement
  const nonce = document.currentScript.nonce
  const bundle = document.getElementById('guest-engine')
  const hash = bundle.dataset.hash
  let packed = bundle.textContent, engine, active, observer
  bundle.remove()
  const text = (ja, en) => root.lang === 'ja' ? ja : en

  function receive(html) {
    if (packed || engine) return
    // A refresh may introduce the first diagram. Never execute scripts from refreshed markup.
    packed = /<script id="guest-engine" type="application\/octet-stream" data-hash="[^"]+">([A-Za-z0-9+/=]+)<\/script>/.exec(html)?.[1]
  }

  async function unpack() {
    const raw = atob(packed)
    const bytes = new Uint8Array(raw.length)
    for (let i = 0; i < bytes.length; i++) bytes[i] = raw.charCodeAt(i)
    const digest = await crypto.subtle.digest('SHA-256', bytes)
    if (btoa(String.fromCharCode(...new Uint8Array(digest))) !== hash) throw new Error()
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))
    const script = await new Response(stream).text()
    if (/<\/script/i.test(script)) throw new Error()
    packed = null
    return '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="' +
      "default-src 'none'; script-src 'nonce-" + nonce + "'; style-src 'nonce-" + nonce + "'; base-uri 'none'; form-action 'none'" +
      '"><body><script nonce="' + nonce + '">' + script + '<\/script>'
  }

  async function draw(source, dark, signal) {
    if (!source.trim() || source.length > 50000 ||
        /%%\s*\{|^\s*---|\b(?:click|href)\s|<\s*(?:img|script|iframe)\b|https?:\/\/|(?:javascript|data):|url\s*\(/im.test(source)) throw new Error()
    engine ??= unpack().catch(e => { engine = packed = null; throw e })
    const template = await engine
    signal.throwIfAborted()
    const design = dark
      ? { background:'#142523', fill:'#20453f', border:'#75c6b2', text:'#f1fcf9', line:'#b2d8cf', radius:8 }
      : { background:'#fff', fill:'#dcf4e8', border:'#528070', text:'#18382f', line:'#416a5d', radius:8 }
    const frame = document.createElement('iframe')
    frame.className = 'guestDiagramFrame'
    frame.setAttribute('sandbox', 'allow-scripts')
    frame.setAttribute('aria-hidden', 'true')
    frame.tabIndex = -1
    frame.srcdoc = template
    const channel = new MessageChannel()
    let timer, abort, layout
    try {
      return await new Promise((resolve, reject) => {
        abort = () => reject(new Error())
        signal.addEventListener('abort', abort, { once:true })
        timer = setTimeout(abort, 15000)
        channel.port1.onmessage = ({data}) => {
          if (typeof data?.svg === 'string' && data.svg.startsWith('<svg') && data.svg.length <= 4000000) resolve(data.svg)
          else abort()
        }
        frame.onload = () => {
          // A newly loaded sandbox can still return an empty getBBox() until its first layout.
          frame.onload = null
          clearTimeout(timer)
          layout = requestAnimationFrame(() => {
            layout = requestAnimationFrame(() => {
              timer = setTimeout(abort, 15000)
              frame.contentWindow.postMessage({ source, design }, '*', [channel.port2])
            })
          })
        }
        document.body.append(frame)
      })
    } finally {
      signal.removeEventListener('abort', abort)
      clearTimeout(timer)
      cancelAnimationFrame(layout)
      frame.onload = null
      frame.remove()
      channel.port1.close()
      channel.port2.close()
    }
  }

  function add(parent, tag, label) {
    const el = document.createElement(tag)
    if (label) el.textContent = label
    parent.append(el)
    return el
  }

  function prepare(pre, index) {
    const figure = document.createElement('figure')
    figure.className = 'guestDiagram'
    pre.replaceWith(figure)
    const caption = add(figure, 'figcaption')
    const name = text('Mermaid 図 ', 'Mermaid diagram ') + (index + 1)
    const description = /^\s*accTitle\s*:\s*(.+)$/im.exec(pre.textContent)?.[1]
    add(caption, 'strong', name)
    const status = add(caption, 'span', text('描画中…', 'Rendering…'))
    status.setAttribute('role', 'status')
    const zoom = add(caption, 'button')
    zoom.type = 'button'
    zoom.hidden = true
    const view = add(figure, 'div')
    view.className = 'guestDiagramView'
    view.setAttribute('role', 'region')
    view.setAttribute('aria-label', name)
    view.tabIndex = 0
    view.hidden = true
    function expand(on) {
      zoom.setAttribute('aria-pressed', String(on))
      zoom.textContent = on ? text('幅に合わせる', 'Fit width') : text('拡大', 'Zoom in')
      view.classList.toggle('expanded', on)
    }
    zoom.onclick = () => expand(!view.classList.contains('expanded'))
    expand(false)
    const details = add(figure, 'details')
    add(details, 'summary', text('ソースコード', 'Source code'))
    details.append(pre)
    return async signal => {
      if (figure.dataset.state === 'failed') return
      const dark = root.dataset.theme === 'dark'
      try {
        const svg = await draw(pre.textContent, dark, signal)
        // Only an image is exposed to the public DOM, never SVG markup or its event handlers.
        const image = new Image()
        image.alt = description || name
        image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg)
        await image.decode()
        if (signal.aborted) return
        view.replaceChildren(image)
        figure.dataset.theme = dark ? 'dark' : 'light'
        figure.dataset.state = 'ready'
        view.hidden = zoom.hidden = false
        status.textContent = ''
      } catch {
        if (signal.aborted) return
        figure.dataset.state = 'failed'
        status.textContent = text('図を表示できないため、原文を表示します。', 'Unable to render. Showing source.')
        view.hidden = zoom.hidden = details.hidden = true
        figure.append(pre)
      }
    }
  }

  function stop() {
    active?.abort()
    observer?.disconnect()
    active = observer = undefined
  }

  function show(container) {
    stop()
    const blocks = [...container.querySelectorAll('pre[data-mermaid]')]
    if (!blocks.length) return
    const jobs = blocks.map(prepare)
    async function paint() {
      active?.abort()
      active = new AbortController()
      const { signal } = active
      // Each diagram measures text in its own frame. Never launch a whole timeline at once.
      for (const job of jobs) {
        if (signal.aborted) return
        await job(signal)
      }
    }
    observer = new MutationObserver(() => { if (container.isConnected && !container.hidden) paint() })
    observer.observe(root, { attributes:true, attributeFilter:['data-theme'] })
    paint()
  }

  return { receive, stop, show }
})()
