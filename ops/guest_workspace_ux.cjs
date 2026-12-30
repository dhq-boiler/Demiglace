// Run with the repository's existing playwright-core on NODE_PATH.
const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const { mkdtempSync, writeFileSync, rmSync } = require('node:fs')
const { tmpdir } = require('node:os')
const path = require('node:path')
const { chromium } = require('playwright-core')

const repo = path.join(__dirname, '..')
const guestUrl = 'https://demiglace-guest.invalid/public/dogfooding'
const previewUrl = 'https://demiglace-guest.invalid/preview'
const literal = '</script><img src="https://demiglace-guest.invalid/pixel" onerror="throw 1"> {{nonce}} {{data}}'
const flow = {
  nodes: [
    { id: 'open', label: '未対応', terminal: false },
    { id: 'working', label: '対応中', terminal: false },
    { id: 'review', label: '確認待ち', terminal: false },
    { id: 'done', label: '完了', terminal: false },
    { id: 'custom', label: '公開用の追加状態', terminal: true }
  ],
  edges: [
    { from: 'open', to: 'working' }, { from: 'working', to: 'review' },
    { from: 'review', to: 'done' }, { from: 'review', to: 'working' },
    { from: 'done', to: 'working' }, { from: 'open', to: 'custom' }
  ]
}
const events = [
  { kind: 'comment', time: '2026-12-29T10:05:00+09:00', text: literal },
  { kind: 'created', time: '2026-12-29T08:50:00+09:00' },
  { kind: 'step', time: '2026-12-29T09:10:00+09:00', before: '未対応', after: '対応中' },
  { kind: 'comment', time: '2026-12-29T10:05:00+09:00', text: '同時刻の公開コメント' }
]

function fixture(count) {
  const items = Array.from({ length: count }, (_, i) => ({
    number: i + 1, type: i % 2 ? 'feature' : 'bug', state: ({ 3: 'done', 5: 'review', 7: 'custom' })[i] ?? (i % 2 ? 'open' : 'working'),
    title: i === 0 ? '入力位置がずれる ' + 'longword'.repeat(15) : '公開課題 ' + (i + 1),
    body: i === 0 ? '公開本文\n' + literal : null, events: i === 0 ? events : []
  }))
  return { name: '公開テストプロジェクト', flow, items }
}

function render(fixtures) {
  const temp = mkdtempSync(path.join(tmpdir(), 'demiglace-guest-'))
  try {
    const project = path.join(repo, 'src', 'Demiglace.csproj')
    const metadata = JSON.parse(execFileSync('dotnet', ['msbuild', project, '-nologo',
      '-getProperty:TargetFramework', '-getItem:EmbeddedResource'], { encoding: 'utf8' }))
    const names = new Set(['marked.umd.js', 'GuestMarkdown.js', 'GuestDiagrams.js', 'GuestDiagramFrame.js', 'ponkotsu_mermaid.min.js', 'ponkotsu_diagram_frame.js', 'GuestPosting.js', 'GuestPosting.css', 'timeline-tags.js', 'document-outline.css', 'document-outline.js', 'GuestWorkspace.html', 'GuestWorkspace.js', 'GuestWorkspace.css',
      'members.css', 'workspace.css', 'dark.css', 'preferences.js', 'preferences.css',
      'demiglace-128.png', 'parisienne.ttf'])
    const xml = value => value.replaceAll('&', '&amp;').replaceAll('"', '&quot;').replaceAll('<', '&lt;')
    const resources = metadata.Items.EmbeddedResource.filter(item => names.has(item.LogicalName))
    assert.equal(resources.length, names.size)
    const resourceXml = resources.map(item =>
      '<EmbeddedResource Include="' + xml(item.FullPath) + '" LogicalName="' + item.LogicalName + '" />').join('\n')
    writeFileSync(path.join(temp, 'Render.csproj'), '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>' +
      '<OutputType>Exe</OutputType><ImplicitUsings>enable</ImplicitUsings>' +
      '<TargetFramework>' + metadata.Properties.TargetFramework + '</TargetFramework>' +
      '<RestoreSources>' + xml(temp) + '</RestoreSources><NuGetAudit>false</NuGetAudit>' +
      '</PropertyGroup><ItemGroup><Compile Include="' + xml(path.join(repo, 'src', 'GuestWorkspace.cs')) + '" />' +
      resourceXml + '</ItemGroup></Project>')
    writeFileSync(path.join(temp, 'Program.cs'), [
      'using System.Text.Json;',
      'using var input = JsonDocument.Parse(Console.In.ReadToEnd());',
      'foreach (var dto in input.RootElement.EnumerateArray())',
      '    Console.WriteLine(JsonSerializer.Serialize(AccessApi.Render(dto)));',
      'static partial class AccessApi {',
      '    internal static string Render(JsonElement dto) => GuestHtml(',
      '        JsonSerializer.Serialize(dto, JsonSerializerOptions.Web), "test-nonce");',
      '}'
    ].join('\n'))
    const output = execFileSync('dotnet', ['run', '--project', path.join(temp, 'Render.csproj'),
      '--verbosity', 'quiet'], { input: JSON.stringify(fixtures), encoding: 'utf8', maxBuffer: 12 * 1024 * 1024, timeout: 45000 })
    return output.trim().split(/\r?\n/).filter(line => line.startsWith('"')).map(line => JSON.parse(line))
  } finally {
    rmSync(temp, { recursive: true, force: true })
  }
}

async function open(browser, options = {}) {
  const page = await browser.newPage({ locale: 'ja-JP', timezoneId: 'Asia/Tokyo', ...options })
  page.setDefaultTimeout(4000)
  const errors = [], requests = [], unexpected = []
  let response
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => {
    if (message.type() === 'error' && !message.text().startsWith('Failed to load resource:')) errors.push(message.text())
  })
  await page.route(/^https?:/, async route => {
    const request = route.request()
    if (request.method() !== 'GET' || ![guestUrl, previewUrl].includes(request.url())) {
      unexpected.push(request.url())
      await route.abort()
      return
    }
    if (request.url() === previewUrl) {
      await route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>Fixture preview</title>' })
      return
    }
    requests.push({ kind: request.resourceType(), headers: await request.allHeaders() })
    if (!response) return route.abort()
    await route.fulfill({ contentType: 'text/html; charset=utf-8', ...response })
  })
  return {
    page, requests, respond: (body, status = 200) => { response = body === undefined ? undefined : { body, status } },
    async close() {
      assert.deepEqual(unexpected, [])
      assert.deepEqual(errors, [])
      await page.close()
    }
  }
}

async function visible(page, selector) {
  await page.locator(selector).waitFor()
}

async function noOverflow(page) {
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
}

async function ui(browser, html, width) {
  const compact = width < 600
  const test = await open(browser, { viewport: { width, height: 900 },
    reducedMotion: compact ? 'reduce' : 'no-preference', colorScheme: compact ? 'dark' : 'light' })
  const { page } = test
  test.respond(html)
  await page.goto(guestUrl)
  await page.evaluate(() => document.fonts.ready.then(() => undefined))
  assert(await page.evaluate(() => [...document.fonts].some(font => font.family === 'Parisienne' && font.status === 'loaded')))
  assert.equal(await page.locator('#heading').innerText(), '公開テストプロジェクト')
  assert.match(await page.locator('#recent .ticket').first().innerText(), /#41 /)
  await page.click('#overviewLinks a[href="#/flow"]')
  await visible(page, '#graph svg')
  assert.equal(await page.locator('#graph .guestState').count(), 5)
  assert.equal(await page.locator('#graph .endNode').innerText(), '終了\n公開用の追加状態')
  assert.equal(await page.locator('#charterEdges li').count(), 6)
  await page.locator('#graph .guestState').nth(1).focus()
  await page.keyboard.press('Enter')
  await visible(page, '#results .ticket:first-child')
  assert.equal(await page.locator('#results .ticket').count(), 21)
  assert.equal(await page.locator('#statePicks [aria-pressed=true]').textContent(), '対応中21')
  await page.click('#resetFilters')
  await page.goBack()
  await visible(page, '#graph svg')
  await noOverflow(page)
  if (compact) {
    await page.click('#menuToggle')
    await page.keyboard.press('Escape')
    assert.equal(await page.locator('#menuToggle').getAttribute('aria-expanded'), 'false')
    assert.equal(await page.evaluate(() => document.activeElement.id), 'menuToggle')
    await page.keyboard.press('Enter')
  }
  await page.click('#navIssues')
  await visible(page, '#results .ticket:first-child')
  assert.equal(await page.locator('#results .ticket').count(), 40)
  await page.click('#results .guestMore')
  assert.equal(await page.locator('#results .ticket').count(), 41)
  const colors = await page.locator('#results .ticket').evaluateAll(cards => Object.fromEntries(
    cards.map(card => [card.dataset.state, getComputedStyle(card.querySelector('.metadata strong')).backgroundColor])))
  assert.equal(new Set(['open','working','review','done'].map(id => colors[id])).size, 4)
  assert.ok(colors.done && colors.review && colors.working && colors.open)
  assert.equal(colors[''], colors.open)
  assert.equal(await page.evaluate(() => document.activeElement.hash), '#/issues/1')
  await page.keyboard.press('/')
  assert.equal(await page.evaluate(() => document.activeElement.id), 'query')
  await page.fill('#query', 'nothing found')
  assert.match(await page.locator('#results').innerText(), /条件に一致する課題はありません/)
  await page.fill('#query', '＃１')
  assert.equal(await page.locator('#results .ticket').count(), 1)
  await page.click('#resetFilters')
  await page.click('#boardView')
  await visible(page, '.kanban')
  assert.equal(await page.locator('.kanban .lane').count(), 5)
  await page.getByRole('button', { name: /^対応中/ }).click()
  assert.equal(await page.locator('.kanban .lane').count(), 1)
  await page.selectOption('#typeFilter', { label: '不具合' })
  await page.fill('#query', '公開本文')
  await page.click('#results a[href="#/issues/1"]')
  assert.equal(await page.locator('#info').innerText(), '公開本文\n' + literal)
  assert.equal(await page.locator('#info img,#info script').count(), 0)
  await noOverflow(page)
  await page.click('#issueNav a[href$="/timeline"]')
  await visible(page, '#comments')
  assert.deepEqual(await page.locator('#entries time').evaluateAll(times => times.map(time => time.dateTime)), [
    '2026-12-28T23:50:00.000Z', '2026-12-29T00:10:00.000Z', '2026-12-29T01:05:00.000Z', '2026-12-29T01:05:00.000Z'
  ])
  assert.deepEqual(await page.locator('#entries p').allTextContents(),
    ['未対応 → 対応中', literal, '同時刻の公開コメント'])
  await page.goBack()
  await visible(page, '#info')
  await page.goBack()
  await visible(page, '.kanban')
  assert.equal(await page.locator('#results .ticket').count(), 1)
  await page.goto(guestUrl + '#/issues/99')
  await page.waitForFunction(() => document.title.startsWith('課題が見つかりません'))
  await page.goto(guestUrl + '#/issues/1/timeline')
  await page.reload()
  await visible(page, '#entries li:first-child')
  await page.click('.localeSwitch')
  await page.click('.themeSwitch')
  assert.equal(await page.locator('html').getAttribute('lang'), 'en')
  assert.equal(await page.locator('html').getAttribute('data-theme'), compact ? 'light' : 'dark')
  assert.equal(await page.locator('#entries p').first().innerText(), 'Open → In progress')
  assert.equal(await page.locator('form,[contenteditable]').count(), 0)
  assert.equal(await page.evaluate(() => sessionStorage.length), 0)
  if (compact) assert.equal(await page.evaluate(() => document.getAnimations().length), 0)
  await noOverflow(page)
  assert(test.requests.every(request => request.kind === 'document'))
  await test.close()
  console.log('PASS workspace UI, keyboard, filters, board, workflow, deep links, timeline and preferences at ' + width + 'px')
}

async function updates(browser, html, revised) {
  const test = await open(browser)
  const { page } = test
  await page.clock.install()
  await page.context().addCookies([{ name: 'fixture-session', value: 'dummy', url: guestUrl }])
  await page.addInitScript(() => {
    const fetchFromPage = window.fetch
    window.guestRequests = []
    window.fetch = (url, options) => {
      window.guestRequests.push({ url, credentials: options.credentials, cache: options.cache })
      return fetchFromPage(url, options)
    }
  })
  test.respond(html)
  await page.goto(guestUrl + '#/issues/1')
  await visible(page, '#info p')
  test.respond(revised)
  await page.clock.fastForward(60000)
  await page.waitForFunction(() => document.querySelector('#info').textContent === '更新済みの公開本文')
  assert.equal(await page.locator('#heading').innerText(), '変更後の公開プロジェクト')
  const wake = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await page.evaluate(() => Object.defineProperty(document, 'hidden', { configurable: true, value: true }))
  await page.clock.fastForward(60000)
  assert.equal(test.requests.length, 2)
  await page.evaluate(() => delete document.hidden)
  test.respond('not published', 404)
  await wake()
  await page.waitForFunction(() => document.querySelector('#guestStatus').textContent.includes('現在表示できません'))
  assert.equal(await page.locator('#info').textContent(), '')
  assert.equal(await page.locator('#recent,#results,#entries,#graph').allTextContents().then(x => x.join('')), '')
  assert.equal(await page.locator('#guest-data').count(), 0)
  test.respond(revised)
  await wake()
  await visible(page, '#info p')
  test.respond('<p>Unexpected response</p>')
  await wake()
  await page.waitForFunction(() => document.querySelector('#guestStatus').textContent.includes('更新できません'))
  assert.equal(await page.locator('#info').textContent(), '')
  test.respond(html)
  await wake()
  await visible(page, '#info p')
  test.respond(undefined)
  await wake()
  await page.waitForFunction(() => document.querySelector('#guestStatus').textContent.includes('更新できません'))
  assert.equal(await page.locator('#info').textContent(), '')
  const actual = await page.evaluate(() => window.guestRequests)
  assert.equal(actual.length, 6)
  assert(actual.every(options => options.url === '/public/dogfooding' &&
    options.credentials === 'omit' && options.cache === 'no-store'))
  assert.match(test.requests[0].headers.cookie, /fixture-session=dummy/)
  assert(test.requests.slice(1).every(request => !request.headers.cookie && !request.headers.authorization))
  assert.equal((await page.context().cookies()).find(cookie => cookie.name === 'fixture-session').value, 'dummy')
  test.respond(html)
  await wake()
  await visible(page, '#info p')
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true })))
  assert.equal(await page.locator('#info').textContent(), '')
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })))
  await visible(page, '#info p')
  await test.close()
  console.log('PASS anonymous minute/visibility refresh, revocation, malformed response, network failure and recovery')
}

async function preview(browser, html) {
  const test = await open(browser)
  const { page } = test
  await page.clock.install()
  await page.goto(previewUrl)
  await page.evaluate(srcdoc => {
    const frame = document.createElement('iframe')
    frame.setAttribute('sandbox', 'allow-scripts')
    frame.srcdoc = '<!doctype html><meta http-equiv="Content-Security-Policy" content="' +
      "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'" +
      '">' + srcdoc.replace(/^\s*<!doctype html>/i, '')
    document.body.append(frame)
  }, html)
  const frame = page.frameLocator('iframe')
  await visible(frame, '#overview')
  assert.match(await frame.locator('#guestStatus').innerText(), /公開プレビュー/)
  await frame.locator('#overviewLinks a[href="#/issues"]').click()
  await frame.locator('#query').fill('＃１')
  await frame.locator('#results a').click()
  await visible(frame, '#info p')
  await frame.locator('#issueNav a[href$="/timeline"]').click()
  await visible(frame, '#entries li:first-child')
  await frame.locator('body').evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await page.clock.fastForward(120000)
  assert.equal(test.requests.length, 0)
  assert.equal(page.url(), previewUrl)
  assert.equal(await frame.locator('#entries li').count(), 4)
  await test.close()
  console.log('PASS opaque sandbox srcdoc navigation without requests')
}

async function boundaries(browser, rendered) {
  const test = await open(browser)
  for (const [size, html] of rendered) {
    test.respond(html)
    await test.page.goto(guestUrl + '#/issues', { waitUntil: 'load' })
    await test.page.reload()
    assert.equal(await test.page.locator('#results .ticket').count(), Math.min(size, 40))
    assert.equal(await test.page.locator('.guestMore').count(), Number(size > 40))
  }
  await test.close()
  console.log('PASS issue count boundaries 0, 1, 39, 40 and 41')
}

async function sample() {
  const workspace = {
    name: 'Demiglace ドッグフーディング（サンプル）',
    flow: { nodes: flow.nodes.slice(0, 4), edges: flow.edges.slice(0, 5) },
    items: [
      { number: 1, type: 'improvement', state: 'done', title: '検索欄で全角の課題番号も使えるようにする',
        body: '検索欄で「＃４」と入力しても、公開課題 #4 が見つかります。', events: [] },
      { number: 2, type: 'task', state: 'open', title: 'キーボード操作の手順をまとめる',
        body: null, events: [] },
      { number: 3, type: 'feature', state: 'review', title: 'カンバンに状態別の件数を表示する',
        body: '絞り込みに合わせて各列の件数を更新します。', events: [] },
      { number: 4, type: 'bug', state: 'working', title: '画像を貼り付けると入力位置がずれる',
        body: 'コメント欄で文章の途中に画像を貼り付けると、入力位置が末尾に移動します。修正の進み具合はタイムラインで確認できます。',
        events: [events[1], events[2], { kind: 'comment', time: events[3].time, text: '狭い画面でも再現しました。修正後にパソコンとスマートフォンの両方で確認します。' }] }
    ]
  }
  const file = path.join(repo, 'artifacts', '144-guest-sample.html')
  writeFileSync(file, render([workspace])[0])
  const browser = await chromium.launch({ channel: 'chrome' })
  try {
    const page = await browser.newPage({ locale: 'ja-JP', viewport: { width: 1360, height: 920 } })
    const network = []
    await page.route(/^https?:/, route => { network.push(route.request().url()); return route.abort() })
    await page.goto(require('node:url').pathToFileURL(file).href)
    await page.click('#navFlow')
    await page.getByRole('button', { name: '対応中の課題を表示' }).click()
    await page.click('#results a[href="#/issues/4"]')
    await page.click('#issueNav a[href$="/timeline"]')
    await page.waitForSelector('#entries li')
    assert.equal(await page.locator('#entries li').count(), 3)
    assert.deepEqual(network, [])
    console.log('PASS self-contained sample, status to issue and timeline')
  } finally {
    await browser.close()
  }
}

function markdownFixture() {
  const model = fixture(1)
  const issue = model.items[0]
  issue.number = 144
  issue.type = 'task'
  issue.title = 'ログインせずにドッグフーディングの課題や履歴をメンバーと同じ操作で閲覧できるようにする'
  issue.body = [
    '初めての人が、ログインせずに開発の進み具合や操作感を確認できるようにする。公開する内容はPOが確認する。',
    '',
    '- [ ] G1 ダッシュボード、状態遷移図から課題に到達できる。',
    '- [x] G2 一覧・ボードの絞り込み、直接リンク、本文と古い順のタイムラインを確認する。',
    '- [ ] G3 **公開対象**に限定し、添付や内部情報を含めない。',
    '- [X] G4 公開前に内容を確認できる。',
    '- [ ] G5 日本語と英語、明暗、PCと狭幅を確認する。'
  ].join('\n')
  issue.events = events.concat({ kind: 'comment', time: '2026-12-30T10:05:00Z', text: [
    '## 確認事項', '', '> *確認済み* と ~~取り消し~~', '',
    '1. 箇条書き', '2. \x60<code>\x60', '',
    '- [x] **再現済み**', '', '| 言語 | 結果 |', '|---|---:|', '| 日本語 | OK |', '',
    '\x60\x60\x60html', '<b>literal</b>' + 'long_value'.repeat(45), '\x60\x60\x60', '',
    '<input autofocus>', '', '[移動](javascript:void(0)) ![画像](https://example.invalid/image)',
    '<a href="https://example.invalid">raw</a>', literal
  ].join('\n') })
  return model
}

async function issueDetail(browser, html, width) {
  const compact = width < 600
  const test = await open(browser, { viewport: { width, height: 900 }, colorScheme: 'dark',
    reducedMotion: compact ? 'reduce' : 'no-preference' })
  const { page } = test
  test.respond(html)
  await page.goto(guestUrl + '#/issues/144')
  const heading = page.locator('#issueHeading')
  const ring = element => element.evaluate(el => getComputedStyle(el).outlineStyle !== 'none')
  for (const reload of [false, true]) {
    if (reload) await page.reload()
    await visible(page, '#info')
    await page.evaluate(async () => {
      await document.fonts.ready
      await Promise.all(document.getAnimations().map(a => a.finished))
    })
    assert.equal(await ring(heading), false, 'G4 no initial heading ring')
    const metrics = await page.evaluate(() => {
      const rect = query => document.querySelector(query).getBoundingClientRect()
      const panel = rect('#reportTop'), meta = rect('#meta .metadata'), heading = rect('#issueHeading')
      const nav = rect('#issueNav'), content = rect('#info .guestMarkdown')
      return [meta.top - panel.top, heading.top - meta.bottom, nav.top - heading.bottom,
        content.top - nav.bottom, panel.bottom - content.bottom, heading.left - meta.left, content.left - heading.left]
    })
    assert(metrics.slice(0, 5).every(value => value >= 6), 'G1 separate rows ' + metrics)
    assert(metrics.slice(5).every(value => Math.abs(value) <= 1), 'G1 aligned rows ' + metrics)
    await noOverflow(page)
  }
  const checks = page.locator('#info .guestTask input[type=checkbox]:disabled')
  assert.deepEqual(await checks.evaluateAll(nodes => nodes.map(node => node.checked)), [false, true, false, true, false])
  assert.equal(await page.locator('#info strong').innerText(), '公開対象')
  assert.doesNotMatch(await page.innerText('#info'), /- \[[ xX]\]|\*\*/)
  if (process.argv.includes('--screenshots')) {
    await page.screenshot({path: path.join(repo, 'artifacts', '144md-issue-' + width + '.png'), fullPage: true})
  }
  await page.locator('#issueNav [href$="/timeline"]').focus()
  await page.keyboard.press('Enter')
  await visible(page, '#comments')
  assert.equal(await page.evaluate(() => document.activeElement.id), 'issueHeading')
  assert(await ring(heading), 'G4 keep keyboard focus')
  await page.keyboard.press('Tab')
  assert(await ring(page.locator('#issueNav a').first()))
  const comment = page.locator('#entries > li').last()
  assert.equal(await comment.locator('h4').innerText(), '確認事項')
  assert.equal(await comment.locator('blockquote em').innerText(), '確認済み')
  assert.equal(await comment.locator('del').innerText(), '取り消し')
  assert.equal(await comment.locator('ol code').innerText(), '<code>')
  assert.equal(await comment.locator('table th[scope=col]').count(), 2)
  assert.equal(await comment.locator('table td').last().innerText(), 'OK')
  assert.match(await comment.locator('pre code').innerText(), /^<b>literal<\/b>/)
  assert.equal(await comment.locator('input[type=checkbox]:checked:disabled').count(), 1)
  assert.equal(await comment.locator('a, img, form, script, iframe, svg, input:not(:disabled), [autofocus]').count(), 0)
  assert.match(await comment.innerText(), /<input autofocus>/)
  await noOverflow(page)
  await page.click('.localeSwitch')
  await page.click('.themeSwitch')
  assert.equal(await page.locator('html').getAttribute('lang'), 'en')
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'light')
  if (compact) assert(await page.evaluate(() => {
    const rail = document.getElementById('rail')
    const menu = document.getElementById('menuToggle')
    return Math.abs(rail.querySelector('.preferences').getBoundingClientRect().top - menu.getBoundingClientRect().top) < 4
  }), 'G5 keep narrow header controls on one line')
  if (process.argv.includes('--screenshots')) {
    await page.evaluate(() => Promise.all(document.getAnimations().map(a => a.finished)))
    await page.screenshot({path: path.join(repo, 'artifacts', '144md-comment-' + width + '.png'), fullPage: true})
  }
  await noOverflow(page)
  await page.click('#issueNav a[href="#/issues/144"]')
  await visible(page, '#info')
  assert.equal(await ring(heading), false)
  assert.equal(await checks.count(), 5)
  if (compact) assert.equal(await page.evaluate(() => document.getAnimations().length), 0)
  assert(test.requests.every(request => request.kind === 'document'))
  await test.close()
  console.log('PASS G1–G5 public issue layout, read-only Markdown, inert markup, focus and themes at ' + width + 'px')
}

async function main() {
  if (process.argv.includes('--sample')) return sample()
  const sizes = [0, 1, 39, 40, 41]
  const changed = fixture(1)
  changed.name = '変更後の公開プロジェクト'
  changed.items[0].body = '更新済みの公開本文'
  const rendered = render([...sizes.map(fixture), changed, markdownFixture()])
  assert.equal(rendered.length, 7)
  const html = rendered[4]
  assert(!html.includes(literal))
  assert(html.includes('nonce-test-nonce'))
  const browser = await chromium.launch({ channel: 'chrome' })
  try {
    await require('./guest_mermaid_ux.cjs')(browser, { fixture, render, open, guestUrl, previewUrl, noOverflow })
    if (process.argv.includes('--mermaid')) return
    await issueDetail(browser, rendered[6], 1484)
    await issueDetail(browser, rendered[6], 360)
    await issueDetail(browser, rendered[6], 320)
    await ui(browser, html, 1360)
    await ui(browser, html, 360)
    await boundaries(browser, sizes.map((size, index) => [size, rendered[index]]))
    await updates(browser, html, rendered[5])
    await preview(browser, html)
  } finally {
    await browser.close()
  }
}

main().catch(error => {
  console.error(error)
  process.exitCode = 1
})
