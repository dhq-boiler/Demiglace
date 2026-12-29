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
    await checkGroup(page,lang,['charter','specDoc','basicDoc','detailDoc'])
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
    await page.goto(url+'/projects'+project+'/issues')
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
    await frame.getByText('Principles v3',{exact:true}).waitFor()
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
