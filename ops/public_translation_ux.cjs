const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,project,owner,key,consent}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    const errors=[]
    for(const lang of ['ja','en']){
      const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width:lang==='ja'?1280:360,height:780},
        reducedMotion:lang==='en'?'reduce':'no-preference',colorScheme:lang==='en'?'dark':'light'})
      page.on('pageerror',e=>errors.push(e.message))
      page.setDefaultTimeout(10000)
      await page.addInitScript(l=>localStorage.setItem('demiglace.language',l),lang)
      if(lang==='ja'||consent){
        await page.goto(url+'/projects'+project+'/issues')
        await page.fill('#key',owner)
        await page.press('#key','Enter')
        await page.click('#guestLocales')
        if(consent){
          const desk=page.locator('#localeDesk')
          const toggle=desk.locator('#localeConsent')
          const pick=desk.getByRole('button',{name:/未翻訳を選択|Select untranslated/})
          const send=desk.locator('.primary')
          const inputs=desk.locator('.localeItem input')
          await toggle.waitFor()
          assert(!await toggle.isChecked())
          assert.equal(await inputs.count(),2)
          assert.equal(await desk.locator('[data-key="'+consent[2]+'"] input').count(),0)
          await pick.click()
          assert(await send.isDisabled())
          await toggle.press('Space')
          await pick.click()
          assert.equal(await desk.locator('.localeItem input:checked').count(),2)
          await toggle.uncheck()
          assert(await send.isDisabled())
          assert.equal(await desk.locator('.localeItem input:checked').count(),0)
          await toggle.check()
          await pick.click()
          assert(await desk.evaluate(el=>el.scrollWidth<=el.clientWidth&&el.querySelector('.localeBody').scrollWidth<=el.querySelector('.localeBody').clientWidth))
          const duration=await desk.locator('.localeScope').evaluate(el=>getComputedStyle(el).transitionDuration)
          assert.equal(duration==='0s',lang==='en')
          let confirmation
          page.once('dialog',async d=>{confirmation=d.message();await (lang==='ja'?d.dismiss():d.accept())})
          await send.click()
          assert.match(confirmation,lang==='ja'?/課題 2 件は今回の翻訳だけ/:/2 issues will be shared for this translation only/)
          if(lang==='ja')assert.equal(await desk.locator('.localeItem input:checked').count(),2)
          else await desk.getByText('Queued',{exact:true}).first().waitFor()
          await page.close()
          continue
        }
        await page.click('#localeDesk [data-key="'+key+'"] button')
        assert.deepEqual(await page.locator('#localeDesk .localePair pre').first().waitFor().then(()=>page.locator('.localePair pre').allTextContents()),
          ['合成課題','Sample ticket','合成本文','Sample description'])
        page.once('dialog',d=>d.accept())
        await page.click('#localeDesk .primary')
        await page.locator('#localeDesk').getByText('公開中',{exact:true}).first().waitFor()
      }
      await page.goto(url+'/public/dogfooding#/issues')
      if(lang==='en'){
        await page.getByText(/Sample ticket/).first().waitFor({state:'attached'})
        await page.locator('#results').getByText(/Sample ticket/).click()
        await page.locator('#info').getByText('Sample description').waitFor()
        await page.click('#showOriginal')
        await page.locator('#info').getByText('合成本文').waitFor()
        await page.click('#showOriginal')
        await page.locator('#info').getByText('Sample description').waitFor()
      }else await page.locator('#results').getByText(/合成課題/).waitFor()
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await page.close()
    }
    assert.deepEqual(errors,[])
    console.log(consent?'PASS #164 G5 Japanese and English consent scope, keyboard, reduced motion, cancel and submit, narrow and wide':
      'PASS admin comparison and approval, English rendering and original fallback, narrow and wide')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
