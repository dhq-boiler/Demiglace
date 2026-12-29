const assert = require('node:assert/strict')

module.exports = async function guestMermaid(browser, { fixture, render, open, guestUrl, previewUrl, noOverflow }) {
  const fence = (code, lang = 'mermaid') => '~~~' + lang + '\n' + code + '\n~~~'
  const flow = 'flowchart TB\n  subgraph Clients["クライアント"]\n  A["公開利用者"] --> B["Web"]\n  end\nB --> C[(DB)]'
  const er = 'erDiagram\n  PROJECT ||--o{ MEMBER : includes'
  const unsafe = ['%%{init: {}}%%\n' + flow, '---\ntitle: x\n---\n' + flow,
    flow + '\nclick B "https://example.invalid"', 'graph LR\nA["<img src=//example.invalid>"]',
    'flowchart LR\nA -->', padded(50001)]
  function padded(size) { return (er + '\n%%').padEnd(size, 'x') }
  const project = fixture(1)
  project.documents = [{ kind: 'basic', revision: 1, chapters: [fence(flow), fence(er, 'Mermaid')] }]
  const issue = project.items[0]
  issue.body = fence('const literal = true', 'js') + '\n' + fence(flow)
  issue.events = [...unsafe, padded(49999), padded(50000)].map(code => ({ kind: 'comment', text: fence(code), time: '2026-12-29T10:05:00Z' }))
  const [html, clean] = render([project, fixture(1)])
  const image = '.guestDiagram img'
  async function loaded(where, count) {
    await where.locator(image).nth(count - 1).waitFor({ timeout: 12000 })
    assert.equal(await where.locator(image).count(), count)
    assert(await where.locator(image).evaluateAll(images => images.every(img =>
      img.complete && img.naturalWidth > 50 && img.naturalHeight > 35 && img.alt &&
      img.src.startsWith('data:image/svg+xml'))))
  }

  for (const width of [1360, 320]) {
    const test = await open(browser, { viewport: {width, height: 850}, reducedMotion: width===320?'reduce':'no-preference' })
    const { page } = test
    test.respond(html)
    await page.goto(guestUrl + '#/documents/basic')
    await loaded(page, 2)
    await noOverflow(page)
    const first = page.locator('.guestDiagram').first()
    const zoom = first.locator('button')
    await zoom.press('Enter')
    assert.equal(await zoom.getAttribute('aria-pressed'), 'true')
    await noOverflow(page)
    await zoom.press('Space')
    await first.locator('summary').press('Enter')
    assert.equal(await first.locator('pre').innerText(), flow)
    await page.locator('.themeSwitch').click()
    await page.waitForSelector('.guestDiagram[data-theme=dark] img')
    await loaded(page, 2)
    await page.locator('.localeSwitch').click()
    await loaded(page, 2)
    assert.match(await first.locator('summary').textContent(), /source/i)
    console.log('PASS #160 G1/G5 two document chapters, zoom, source, theme, language and width', width)
    await page.goto(guestUrl + '#/issues/1')
    await loaded(page.locator('#info'), 1)
    assert.equal(await page.locator('#info > .guestMarkdown > pre').innerText(), 'const literal = true')
    await page.goto(guestUrl + '#/issues/1/timeline')
    await loaded(page.locator('#entries'), 2)
    const failures = page.locator('#entries .guestDiagram[data-state=failed]')
    assert.equal(await failures.count(), unsafe.length)
    assert.deepEqual(await failures.locator('pre').allTextContents(), unsafe)
    assert.equal(await page.locator('.guestDiagram a, .guestDiagram svg, .guestDiagram script, iframe').count(), 0)
    assert.equal(test.requests.length, 1)
    await noOverflow(page)
    console.log('PASS #160 G2/G3 code, body, comments, unsafe and invalid sources, independent success', width)
    await page.goto(guestUrl + '#/documents/basic')
    await page.waitForSelector('.guestDiagram')
    test.respond('', 404)
    await page.evaluate(() => window.refreshGuest())
    assert.equal(await page.locator('.guestDiagram, iframe').count(), 0)
    test.respond(clean)
    await page.evaluate(() => window.refreshGuest())
    assert.equal(await page.locator('.guestDiagram').count(), 0)
    await page.reload()
    await page.locator('#guestDocTitle').waitFor()
    test.respond(html)
    await page.evaluate(() => window.refreshGuest())
    await loaded(page, 2)
    await page.goto(guestUrl + '#/')
    await page.waitForSelector('#overview')
    assert.equal(await page.locator('.guestDiagram').count(), 0)
    assert.equal(await page.locator('iframe').count(), 0)
    await test.close()
    console.log('PASS #160 G4 navigation, revocation and recovery remove obsolete diagrams', width)
  }
  const corrupt = await open(browser)
  corrupt.respond(html.replace(/(id="guest-engine"[^>]*>)[A-Za-z0-9+/]+/, '$1AAAA'))
  await corrupt.page.goto(guestUrl + '#/documents/basic')
  await corrupt.page.locator('.guestDiagram[data-state=failed]').nth(1).waitFor()
  assert.equal(await corrupt.page.locator('iframe,.guestDiagram img').count(), 0)
  await corrupt.close()
  console.log('PASS #160 G2 altered renderer rejected')
  const test = await open(browser)
  const { page } = test
  await page.goto(previewUrl)
  await page.evaluate(html => {
    const frame = document.createElement('iframe')
    frame.setAttribute('sandbox', 'allow-scripts')
    frame.srcdoc = html.replace('<body>', '<body data-document="basic">').replace("connect-src 'self'", "connect-src 'none'")
    document.body.append(frame)
  }, html)
  await loaded(page.frameLocator('iframe'), 2)
  assert.equal(test.requests.length, 0)
  await test.close()
  console.log('PASS #160 G1/G2 isolated preview, no network')
}
