'use strict'
const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const {url,project,key,reader,issue}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
const target=url+'/projects/'+project+'/issues/'+issue

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    for(const [width,lang,theme,reducedMotion] of [[1360,'ja','light','no-preference'],[360,'en','dark','reduce']]){
      const ctx=await browser.newContext({ignoreHTTPSErrors:true,viewport:{width,height:850},reducedMotion})
      await ctx.addInitScript(([language,color])=>{
        localStorage.setItem('demiglace.language',language)
        localStorage.setItem('demiglace.theme',color)
      },[lang,theme])
      const page=await ctx.newPage()
      ctx.setDefaultTimeout(12000)
      const errors=[]
      page.on('pageerror',e=>errors.push(e.message))
      const enter=async token=>{
        await page.goto(target)
        await page.fill('#key',token)
        await page.press('#key','Enter')
        await page.waitForSelector('#home:not([inert]) #openHandoffs')
        await page.press('#openHandoffs','Enter')
        await page.waitForSelector('.handoffEntry')
      }
      await enter(width===1360?key:reader)
      const modal=page.locator('dialog.handoffDesk')
      assert.equal(await modal.locator('.handoffEntry').count(),width===1360?3:4)
      assert(await modal.evaluate(x=>x.scrollWidth<=x.clientWidth+1))
      const latest=modal.locator('.handoffEntry').nth(2)
      if(width===360)await latest.locator('summary').first().press('Enter')
      assert.match(await latest.innerText(),/branch B/)
      assert.match(await latest.innerText(),lang==='en'?/Superseded/:/訂正済み/)
      assert.equal(await latest.locator('.threadRow').count(),2)
      assert.equal(await latest.locator('.threadRow details').count(),0)
      await latest.getByRole('button',{name:'H1',exact:true}).press('Enter')
      await page.waitForSelector('.handoffEntry[data-number="1"][open]')
      assert.match(await modal.innerText(),/Run reconnect fixture/)
      if(width===360){
        assert.equal(await modal.locator('button.primary').count(),0)
        assert.equal(await modal.evaluate(m=>getComputedStyle(m).animationName),'none')
        assert(await modal.evaluate(m=>m.scrollWidth<=m.clientWidth+1))
        await page.keyboard.press('Escape')
        await page.waitForSelector('.handoffDesk',{state:'detached'})
        console.log('PASS G5 English narrow dark read-only, predecessor, keyboard and reduced motion')
        await ctx.close()
        continue
      }
      await modal.locator('button.primary').press('Enter')
      const form=modal.locator('form')
      const words={achieved:'Saved a test',artifact:'notes/save.cs',version:'42',test:'No duplicate after retry',
        remaining:'No more work in this fixture',next:'Collect evidence',pending:'Ask before release'}
      for(const [k,v] of Object.entries(words))await form.locator('[name='+k+']').fill(v)
      await form.locator('[name=outcome]').selectOption('pass')
      await page.waitForFunction(()=>document.querySelector('.handoffDesk [name=section]')?.options.length>1)
      await form.locator('[name=section]').selectOption({index:1})
      await page.press('#saveHandoffDraft','Enter')
      await page.waitForFunction(()=>document.querySelector('.handoffStatus')?.textContent.includes('保存しました'))
      await page.keyboard.press('Escape')
      await page.reload()
      await page.waitForSelector('#home:not([inert]) #openHandoffs')
      await page.press('#openHandoffs','Enter')
      await modal.locator('button.primary').press('Enter')
      assert.equal(await form.locator('[name=next]').inputValue(),words.next)
      await form.locator('[type=submit]').press('Enter')
      await page.waitForSelector('.handoffEntry[data-number="4"][open]')
      assert.match(await modal.innerText(),/Collect evidence/)
      await page.keyboard.press('Escape')
      await page.goto(target+'/timeline')
      await page.locator('#entries [data-kind=handoff] button').last().press('Enter')
      await page.waitForSelector('dialog.handoffDesk .handoffEntry[open]')
      assert.deepEqual(errors,[])
      console.log('PASS G5 Japanese desktop, private draft after reload, save and timeline link')
      await ctx.close()
    }
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
