const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const {url,project,owner,samples}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
async function revealMenu(page){
  if(await page.isVisible('#menuToggle') && await page.getAttribute('#menuToggle','aria-expanded')==='false')
    await page.press('#menuToggle','Enter')
}
async function checkGroup(page,lang,expected){
  await revealMenu(page)
  const group=page.locator('#railNav .documentGroup')
  const toggle=group.locator('summary')
  const links=group.locator('a')
  assert.equal(await toggle.textContent(),lang==='ja'?'ドキュメント':'Documents')
  assert.equal(await group.evaluate(g=>g.open),false)
  assert.deepEqual(await links.evaluateAll(items=>items.map(a=>a.dataset.page||a.hash.split('/').pop())),expected)
  const names=lang==='ja'?['プロジェクト憲章','要件定義書','基本設計書','詳細設計書']:
    ['Project charter','Requirements specification','High-level design','Detailed design']
  if(expected.includes('records'))names.push(lang==='ja'?'意思決定記録・ADR':'Decision records & ADRs')
  assert.deepEqual(await links.allTextContents(),names.slice(0,expected.length))
  await toggle.press('Enter')
  await links.first().waitFor()
  assert(await group.evaluate(g=>g.scrollWidth<=g.clientWidth+1 && [...g.querySelectorAll('a')].every(a=>a.scrollWidth<=a.clientWidth+1)))
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  assert.equal(await toggle.evaluate(s=>getComputedStyle(s,'::after').transitionDuration!=='0s'),
    await page.evaluate(()=>!matchMedia('(prefers-reduced-motion: reduce)').matches))
  if(process.env.DG_NAV_SHOTS && expected.length===4)
    await page.locator('#rail').screenshot({path:'artifacts/nav-'+lang+'-'+expected[1]+'.png',animations:'disabled'})
  await toggle.press('Space')
  assert(await links.first().isHidden())
  await toggle.press('Enter')
  await page.keyboard.press('Tab')
  assert(await links.first().evaluate(a=>document.activeElement===a))
}
const article=[
  '# Overview','## Setup','#### Details','##### Deep','###### Leaf',
  '## Setup','```text\n# Not a heading\n```',
  ...Array.from({length:35},(_,i)=>'## Chapter '+(i+1)+'\n\n'+('Sample content. '.repeat(35))),
  '## '+('long-heading'.repeat(15)),'# End'
].join('\n\n')

async function follow(page,host,lang,member){
  const small=page.viewportSize().width<760
  const nav=host.locator('.docOutline')
  const links=nav.locator('.outlineLink')
  const toggle=nav.locator('.outlineToggle')
  const active=nav.locator('[aria-current=location]')
  await nav.waitFor()
  await active.waitFor({state:'attached'})
  await page.evaluate(async()=>{
    await document.fonts.ready
    await Promise.allSettled(document.getAnimations().filter(a=>a.animationName==='reveal').map(a=>a.finished))
  })
  assert.equal(await nav.getAttribute('aria-label'),lang==='ja'?'目次':'Contents')
  assert.equal(await links.count(),43,'G1 heading count excludes fenced code')
  assert.equal(await nav.locator('ul ul ul ul ul .outlineLink').first().textContent(),'Leaf')
  assert.equal(await links.filter({hasText:'Not a heading'}).count(),0)
  assert.equal(await toggle.isVisible(),small)
  if(small){
    assert(await links.first().isHidden())
    await toggle.press('Enter')
    await page.keyboard.press('Escape')
    assert(await links.first().isHidden())
    await toggle.press('Space')
  }
  const fold=nav.locator('.outlineFold').first()
  assert.equal(await fold.evaluate(b=>getComputedStyle(b,'::after').transitionDuration==='0s'),small)
  await fold.press('Enter')
  assert(await links.nth(1).isHidden())
  await fold.press('Space')
  const headings=member?host.frameLocator('iframe').locator('#markdownPreview :is(h1,h2,h3,h4,h5,h6)'):
    host.locator('.guestMarkdown :is(h3,h4,h5,h6)')
  await links.nth(5).press('Enter')
  assert(await headings.nth(5).evaluate(h=>h.matches(':focus')),'G2 second identical heading')
  assert.equal(await links.nth(5).getAttribute('aria-current'),'location')
  if(small)assert(await links.first().isHidden())
  const top=async n=>(await headings.nth(n).boundingBox()).y
  const rail=await page.locator('#rail').boundingBox()
  const bar=await nav.boundingBox()
  if(small)assert(bar.y>=rail.y+rail.height-1 && await top(5)>=bar.y+bar.height-1)
  else assert(bar.x>=(await headings.nth(5).boundingBox()).x+(await headings.nth(5).boundingBox()).width-1)
  if(!member){
    const y=await top(5)
    assert(y>=(small?bar.y+bar.height:0) && y<page.viewportSize().height,'G3 target below sticky controls')
    console.log('PASS G3 visible outline target after Mermaid',lang)
  }
  const delta=await top(33)-await top(5)
  await page.evaluate(y=>scrollBy({top:y,behavior:'instant'}),delta)
  await links.nth(33).and(active).waitFor({state:'attached'})
  assert(Math.abs((await nav.boundingBox()).y-bar.y)<2,'G2 sticky navigation')
  if(small)await toggle.press('Enter')
  const row=await active.boundingBox(),tree=await nav.locator('.outlineTree').boundingBox()
  assert(row.y>=tree.y-1 && row.y+row.height<=tree.y+tree.height+1,'G2 visible current entry')
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  if(process.env.DG_OUTLINE_SHOT)
    await page.screenshot({path:'artifacts/outline-'+(member?'member':'guest')+'-'+lang+'.png',animations:'disabled'})
  await links.last().click()
  assert.equal(await active.textContent(),'End')
  await page.evaluate(()=>scrollTo({top:0,behavior:'instant'}))
  await links.first().and(active).waitFor({state:'attached'})
  if(!member&&!small){
    for(const width of [759,760,761]){
      await host.evaluate((h,w)=>{h.style.width=w+'px'},width)
      await toggle.waitFor({state:width<760?'visible':'hidden'})
      assert.equal(await host.evaluate(h=>h.clientWidth),width)
    }
    await host.evaluate(h=>h.style.removeProperty('width'))
  }
  console.log('PASS G1/G2/G5 outline structure, duplicate target, scrolling, last, first, keyboard and width',member?'member':'guest',lang)
}

async function navigation(browser,workspace,failures){
  for(const [lang,width] of [['ja',1360],['en',320]]){
    const ctx=await browser.newContext({ignoreHTTPSErrors:true,locale:lang,viewport:{width,height:900},
      colorScheme:width===320?'dark':'light',reducedMotion:width===320?'reduce':'no-preference'})
    await ctx.addInitScript(lang=>{
      if(window===window.top && location.protocol==='https:')localStorage.setItem('demiglace.language',lang)
    },lang)
    ctx.setDefaultTimeout(9000)
    const page=await ctx.newPage()
    page.on('pageerror',e=>failures.push(e.message))
    await page.goto(url+'/projects'+project+'/issues')
    await page.fill('#key',owner)
    await page.press('#key','Enter')
    await page.waitForSelector('#home:not([inert]) #issues')
    await checkGroup(page,lang,['charter','specDoc','basicDoc','detailDoc','records'])
    await page.keyboard.press('Enter')
    await page.waitForSelector('#charterHeading')
    await page.reload()
    await page.waitForSelector('#charterHeading')
    await revealMenu(page)
    const group=page.locator('.documentGroup')
    assert(await group.locator('[data-page=charter][aria-current=page]').isVisible())
    await group.locator('[data-page=detailDoc]').click()
    await page.waitForURL('**/detailed-design')
    await page.reload()
    await page.waitForSelector('#home:not([inert]) #detailDoc')
    await revealMenu(page)
    assert(await group.locator('[data-page=detailDoc][aria-current=page]').isVisible())
    await page.route('**/api/projects/*/documents',async route=>{
      const response=await route.fetch(),data=await response.json()
      data.git=null
      for(const d of data.current)Object.assign(d,{body:article,chapters:null})
      await route.fulfill({response,json:data})
    })
    await page.reload()
    await follow(page,page.locator('#detailDoc .docCurrent .docBody'),lang,true)
    await page.locator('#detailDocHistoryTab').click()
    assert(await page.locator('#detailDoc .docOutline').isHidden())
    await ctx.close()
    const guest=await browser.newContext({locale:lang,viewport:{width,height:900},colorScheme:width===320?'dark':'light',
      reducedMotion:width===320?'reduce':'no-preference'})
    await guest.addInitScript(lang=>{
      if(window===window.top && location.protocol==='https:')localStorage.setItem('demiglace.language',lang)
    },lang)
    guest.setDefaultTimeout(9000)
    const tab=await guest.newPage()
    tab.on('pageerror',e=>failures.push(e.message))
    for(const count of [0,1,4]){
      await tab.unroute(workspace)
      await tab.route(workspace,route=>route.fulfill({path:require('node:path').join(samples,'books-'+count+'.html'),contentType:'text/html'}))
      await tab.goto('about:blank')
      await tab.goto(workspace)
      await tab.waitForSelector('#overviewTitle')
      if(!count){
        await revealMenu(tab)
        assert(await tab.isHidden('#publicBooks'))
        assert.equal(await tab.locator('#publicBooks a').count(),0)
        continue
      }
      await checkGroup(tab,lang,['charter','requirements','basic','detailed'].slice(0,count))
      await tab.keyboard.press('Enter')
      await tab.waitForURL(workspace+'#/documents/charter')
      await tab.reload()
      await tab.waitForSelector('#guestDocText .guestMarkdown')
      await revealMenu(tab)
      assert(await tab.locator('#publicBooks a[aria-current=page][href="#/documents/charter"]').isVisible())
    }
    const html=require('node:fs').readFileSync(require('node:path').join(samples,'books-4.html'),'utf8')
    const sample=html.replace(/(<script id="guest-data" type="application\/json">)([^<]+)/,(_,start,raw)=>{
      const data=JSON.parse(raw)
      for(const d of data.documents)d.chapters=[d.kind==='basic'?'Plain text':article]
      data.documents.find(d=>d.kind==='charter').chapters[0]=
        article.replace('## Setup','```mermaid\nflowchart LR\n  A --> B\n```\n\n## Setup')
      data.translations={en:{'doc-detailed':['# English copy']}}
      return start+JSON.stringify(data).replaceAll('<','\\u003c')
    })
    await tab.unroute(workspace)
    await tab.route(workspace,r=>r.fulfill({body:sample,contentType:'text/html'}))
    await tab.reload()
    await tab.locator('#guestDocText .guestDiagram img').waitFor()
    await follow(tab,tab.locator('#guestDocReader'),lang,false)
    await tab.goto(workspace+'#/documents/basic')
    await tab.getByText('Plain text',{exact:true}).waitFor()
    assert.equal(await tab.locator('.docOutline').count(),0,'G1/G4 empty outline after navigation')
    await tab.goto(workspace+'#/documents/detailed')
    await tab.locator('.outlineLink').first().waitFor({state:'attached'})
    if(lang==='en'){
      await tab.locator('.outlineLink').filter({hasText:'English copy'}).waitFor({state:'attached'})
      assert.equal(await tab.locator('.outlineLink').count(),1)
      await tab.locator('#showOriginal').click()
      assert.equal(await tab.locator('.outlineLink').first().textContent(),'Overview')
      assert.equal(await tab.locator('.outlineLink').count(),43)
      await tab.locator('#showOriginal').click()
      assert.deepEqual(await tab.locator('.outlineLink').allTextContents(),['English copy'])
    }
    await tab.route(workspace,r=>r.fulfill({status:404}))
    await tab.evaluate(()=>window.refreshGuest())
    await tab.locator('.docOutline').waitFor({state:'detached'})
    assert.equal(await tab.locator('#guestDocText').textContent(),'')
    console.log('PASS G4 outline removed after public withdrawal and content switch',lang)
    await guest.close()
    console.log('PASS G1-G5 navigation, permissions, 0/1/4 public documents, key presses, reload and layout '+lang+' '+width)
  }
}

async function main(){
  const browser=await chromium.launch({channel:'chrome'})
  const failures=[]
  const workspace=url+'/public/dogfooding'
  try{
    await navigation(browser,workspace,failures)
    for (const [lang,width,mode] of [['ja',1360,'light'],['en',360,'dark']]){
      const context=await browser.newContext({ignoreHTTPSErrors:true,locale:lang,viewport:{width,height:900},
        reducedMotion:width===360?'reduce':'no-preference',colorScheme:mode})
      await context.addInitScript(lang=>{
      if(window===window.top && location.protocol==='https:')localStorage.setItem('demiglace.language',lang)
    },lang)
      context.setDefaultTimeout(8000)
      const page=await context.newPage()
      page.on('pageerror',err=>failures.push(err.message))
      page.on('request',req=>{if(req.url()!==workspace)failures.push('unexpected public request')})
      await page.goto(workspace+'#/documents/requirements')
      await page.locator('#guestDocText .guestMarkdown').first().waitFor()
      assert.equal(await page.locator('#guestDocText .guestMarkdown').count(),2)
      assert.ok((await page.innerText('#guestDocText')).includes('11件目'))
      const image=page.locator('#guestDocText .guestDiagram img')
      await image.waitFor()
      assert(await image.evaluate(img=>img.naturalWidth>50 && img.naturalHeight>35))
      const outline=page.locator('#guestDocReader .docOutline')
      if(width<500)await outline.locator('.outlineToggle').click()
      await outline.locator('.outlineLink').filter({hasText:'件数の上限'}).click()
      assert(await page.locator('#guestDocText :focus').evaluate(h=>h.textContent.includes('件数の上限')),'G3 jump after diagram layout')
      assert.equal(await page.locator('iframe').count(),0)
      assert.equal(await page.locator('#publicBooks a').count(),3)
      assert.equal(await page.locator('#publicBooks a[aria-current]').getAttribute('href'),'#/documents/requirements')
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await page.goto(workspace+'#/documents/basic')
      await page.waitForFunction(()=>document.getElementById('guestDocText').childElementCount===0)
      assert.ok(!(await page.content()).includes('注文画面'))
      await context.close()
    }
    const ctx=await browser.newContext({ignoreHTTPSErrors:true,locale:'ja-JP',viewport:{width:360,height:870},reducedMotion:'reduce'})
    ctx.setDefaultTimeout(10000)
    const page=await ctx.newPage()
    page.on('pageerror',err=>failures.push(err.message))
    page.on('request',req=>{if(req.url().includes('/public/') || req.frame().parentFrame())failures.push('preview request')})
    await page.goto(url+'/projects'+project+'/settings')
    await page.fill('#key',owner)
    await page.press('#key','Enter')
    await page.click('#documentVisibility')
    const box=page.locator('#documentVisibilityDialog')
    for(const kind of ['requirements','basic','detailed']){
      for(const status of [422,409,403]){
        await page.route('**/guest/documents/'+kind+'/preview',route=>route.fulfill({status}),{times:1})
        assert.equal(await page.evaluate(async k=>{
          try { await api('/'+selected+'/guest/documents/'+k+'/preview','POST',{revision:0}) }
          catch(e){ return e.status }
        },kind),status)
      }
    }
    const basic=box.locator('[data-kind="basic"] button').first()
    await page.route('**/guest/documents/basic/preview',route=>route.fulfill({status:422}),{times:1})
    await basic.click()
    await box.locator('.bookStatus').filter({hasText:'連絡先'}).waitFor()
    assert.equal(await box.locator('[data-kind]').count(),4)
    assert.equal(await box.locator('iframe').count(),0)
    await basic.click()
    await box.frameLocator('iframe').locator('#guestDocText .guestMarkdown').first().waitFor()
    const figure=box.frameLocator('iframe').locator('#guestDocText .guestDiagram img')
    await figure.waitFor()
    assert(await figure.evaluate(img=>img.naturalWidth>50 && img.naturalHeight>35))
    assert(await box.locator('button.primary').isDisabled())
    console.log('PASS #160 G1 authenticated sandbox preview and live anonymous diagrams under production CSP')
    await box.getByRole('button',{name:'戻る',exact:true}).click()
    await page.route('**/guest/documents/basic/preview',route=>route.fulfill({status:409}),{times:1})
    await basic.click()
    await box.locator('.bookStatus').filter({hasText:'確認期限'}).waitFor()
    assert.equal(await box.locator('iframe').count(),0)
    await box.getByRole('button',{name:'再読み込み',exact:true}).click()
    await basic.waitFor()
    console.log('PASS #159 G3 explain 422, retry preview, reload stale settings on 409 without publishing')
    const row=box.locator('[data-kind="charter"]')
    await row.locator('button').first().click()
    const frame=box.frameLocator('iframe')
    await frame.getByRole('heading',{name:'Principles v3',exact:true}).waitFor()
    assert.equal(await frame.locator('.outlineLink').textContent(),'Principles v3')
    const publish=box.locator('button.primary')
    assert.ok(await publish.isDisabled())
    await box.locator('input[type="checkbox"]').check()
    await publish.click()
    await row.getByText('公開中 · 第3版').waitFor()
    assert.ok(await box.evaluate(d=>d.scrollWidth<=d.clientWidth+1))
    await page.keyboard.press('Escape')
    assert.deepEqual(failures,[])
    console.log('PASS D5 narrow admin preview, explicit opt-in, sandbox isolation, direct links, Japanese light and English dark')
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
