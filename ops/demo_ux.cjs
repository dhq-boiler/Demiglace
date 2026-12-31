'use strict'
const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const {link,key,step}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const host=new URL(link)
assert.equal(host.hostname,'127.0.0.1')

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    for(const [lang,width,theme,motion] of [['ja',1360,'light','no-preference'],['en',360,'dark','reduce']]){
      const context=await browser.newContext({ignoreHTTPSErrors:true,viewport:{width,height:860},reducedMotion:motion})
      context.setDefaultTimeout(12000)
      const problems=[]
      await context.route('**/*',route=>{
        const url=new URL(route.request().url())
        if(url.origin===host.origin)return route.continue()
        problems.push('unexpected origin')
        return route.abort()
      })
      await context.addInitScript(([l,t])=>{
        localStorage.setItem('demiglace.language',l)
        localStorage.setItem('demiglace.theme',t)
      },[lang,theme])
      const page=await context.newPage()
      page.on('pageerror',e=>problems.push(e.message))
      await page.goto(link)
      await page.fill('#key',key)
      await page.press('#key','Enter')
      const panel=page.locator('#home:not([inert]) #sampleGuide')
      await panel.waitFor()
      assert.equal(await panel.getAttribute('data-step'),step)
      assert((await panel.innerText()).includes(lang==='ja'?'ローカル演習':'Local exercise'))
      assert.equal(await page.locator('#rechecks .reviewChecks .checkStatus.pass').count(),step==='missing'?2:3)
      assert.equal(await page.locator('#rechecks .reviewChecks .checkStatus.inconclusive').count(),step==='missing'?1:0)
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
      if(motion==='reduce')assert.equal(await panel.evaluate(p=>getComputedStyle(p).animationName),'none')
      if(process.env.DG_SAMPLE_CAPTURE && !process.env.DG_TEST_UUID)
        await panel.screenshot({path:process.env.DG_SAMPLE_CAPTURE+'-panel-'+step+'-'+lang+'.png'})
      await panel.locator('button').first().press('Enter')
      await page.waitForSelector('#rechecks:focus')
      await page.locator('#rechecks .reviewChecks details summary').last().press('Enter')
      const evidence=await page.locator('#rechecks .reviewChecks details[open] p').innerText()
      assert.match(evidence,step==='missing'?/未確認|No reconnect/:/全3件|3 notes/)
      if(process.env.DG_SAMPLE_CAPTURE && !process.env.DG_TEST_UUID){
        await page.screenshot({path:process.env.DG_SAMPLE_CAPTURE+'-'+step+'-'+lang+'.png'})
      }
      await panel.locator('button.primary').press('Enter')
      await page.waitForSelector('#move[open]')
      assert.equal(await page.inputValue('#action'),step==='missing'?'return':'complete')
      assert(await page.locator('#reason').evaluate(t=>t.required))
      await page.locator('#cancelMove').press('Enter')
      assert.equal(await page.isVisible('#move'),false)
      const apply=width===360
      if(apply){
        await page.locator('#rechecks > button.primary').press('Enter')
        await page.fill('#reason',step==='missing'?'Test offline reconnect.':'再接続、再試行、別のメモの3件を確認。')
        await page.press('#applyMove','Enter')
        await page.waitForSelector('#home:not([inert]) #sampleGuide[data-step='+(step==='missing'?'retry':'finished')+']')
        if(step==='missing')assert.match(await panel.innerText(),/python ops\/demo.py next/)
        await panel.locator('a').press('Enter')
        await page.waitForURL(link+'/timeline')
        await page.waitForSelector('#comments')
      }
      assert.deepEqual(problems,[])
      console.log('PASS G5',step,width,lang,theme,motion,'evidence, keyboard and decision')
      await context.close()
    }
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
