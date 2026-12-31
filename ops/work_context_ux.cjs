'use strict'
const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const {url,project,issue,planner,reader,receipt}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    for(const [lang,theme,width,key] of [['en','dark',360,receipt?planner:reader],['ja','light',1360,planner]]){
      const ctx=await browser.newContext({ignoreHTTPSErrors:true,viewport:{width,height:825},reducedMotion:width===360?'reduce':'no-preference'})
      await ctx.addInitScript(([lang,theme])=>{
        localStorage.setItem('demiglace.language',lang)
        localStorage.setItem('demiglace.theme',theme)
      },[lang,theme])
      const page=await ctx.newPage(),errors=[]
      page.setDefaultTimeout(15000)
      page.on('pageerror',e=>errors.push(e.message))
      const target=url+'/projects/'+project+'/issues/'+issue
      await page.goto(target)
      await page.fill('#key',key)
      await page.press('#key','Enter')
      await page.waitForSelector('#home:not([inert]) #openHandoffs')
      await page.press('#openHandoffs','Enter')
      const start=async()=>{
        await page.locator('#showStartingBrief').press('Enter')
        await page.waitForSelector('.startingBrief')
      }
      await start()
      const pane=page.locator('dialog.handoffDesk')
      const text=await pane.innerText()
      if(receipt){
        const msg=await pane.locator('.briefReceipt').innerText()
        assert.match(msg,/plan-dev/)
        assert.match(msg,lang==='en'?/cannot be used again/:/再取得はできません/)
        assert.equal(await pane.locator('#allowStartingContext').count(),0)
        assert(await pane.evaluate(x=>x.scrollWidth<=x.clientWidth+1))
        assert.deepEqual(errors,[])
        await ctx.close()
        continue
      }
      assert.match(text,/Keep the local store/)
      assert.match(await pane.locator('.resumeGuide').innerText(),lang==='en'?/untested condition/:/未検証の条件/)
      assert.match(text,/Only one record after reconnect/)
      assert.match(text,/Do not create duplicate/)
      assert.doesNotMatch(text,/NEVER-COPY|PRIVATE-ORIGINAL/)
      const href=await pane.locator('a[href*="#ref-"]').getAttribute('href')
      assert.match(href,/#ref-\d+-0-h2$/)
      assert(await pane.locator('a[href*="records/"]').count()>0)
      assert(await pane.evaluate(x=>x.scrollWidth<=x.clientWidth+1))
      if(lang==='en'){
        assert.match(text,/Starting brief/)
        assert.equal(await pane.locator('.briefGrant').count(),0)
        assert.equal(await page.locator('.startingBrief').evaluate(x=>getComputedStyle(x).animationName),'none')
        await pane.getByRole('button',{name:'Open handoff H1',exact:true}).press('Enter')
        await page.waitForSelector('.handoffEntry[open]')
        await start()
        let mode='pending'
        await page.route('**/work-context',async r=>{
          if(mode==='denied')return r.fulfill({status:403,body:''})
          const response=await r.fetch()
          const json=await response.json()
          json.brief.gaps=[mode]
          await r.fulfill({response,json})
        })
        for(const [flag,phrase] of [['pending','on hold'],['corrected','corrected decision'],['handoff','gaps below']]){
          mode=flag
          await pane.getByRole('button',{name:'Refresh',exact:true}).press('Enter')
          await page.waitForFunction(s=>document.querySelector('.resumeGuide')?.textContent.includes(s),phrase)
        }
        mode='denied'
        await pane.getByRole('button',{name:'Refresh',exact:true}).press('Enter')
        await page.waitForFunction(()=>document.querySelector('.handoffStatus')?.textContent.includes('Could not load'))
        assert.doesNotMatch(await pane.innerText(),/Keep the local store|Do not create duplicate/)
        console.log('PASS G5 English narrow dark, reduced motion, source jumps, no grant and access-loss clearing')
      }else{
        assert.match(text,/着手情報/)
        const go=page.locator('#allowStartingContext')
        assert(await go.isDisabled())
        await pane.locator('.briefGrant input').press('Space')
        assert(await go.isEnabled())
        await go.press('Enter')
        await page.waitForFunction(()=>document.querySelector('.briefGrant')?.innerText.includes('取り消す'))
        await page.keyboard.press('Escape')
        await page.goto(new URL(href,url).href)
        await page.waitForURL(/#ref-\d+-0-h2$/)
        await page.waitForFunction(()=>Array.from(document.querySelectorAll('iframe')).some(f=>{
          try{return f.contentDocument?.querySelector('h2.dgPassage:nth-of-type(2)')?.textContent.includes('Sync')}catch{return false}
        }))
        console.log('PASS G2 Japanese PC, keyboard, explicit PO grant and versioned document navigation')
      }
      assert.deepEqual(errors,[])
      await ctx.close()
    }
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
