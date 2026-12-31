'use strict'
const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const fixture=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const {url,key,reader,project}=fixture
assert.equal(new URL(url).hostname,'127.0.0.1')
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    for(const [lang,theme,width,token] of [['ja','light',1360,key],['en','dark',360,key],['en','light',380,reader]]){
      const en=lang==='en'
      const ctx=await browser.newContext({viewport:{width,height:840},ignoreHTTPSErrors:true,reducedMotion:en?'reduce':'no-preference'})
      await ctx.addInitScript(([lang,theme])=>{
        localStorage.setItem('demiglace.language',lang)
        localStorage.setItem('demiglace.theme',theme)
      },[lang,theme])
      const p=await ctx.newPage(),errors=[]
      p.on('pageerror',e=>errors.push(e.message))
      p.setDefaultTimeout(9000)
      const base=url+'/projects/'+project+'/operations'
      const area=p.locator('#operations')
      const wide=async()=>assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
      const login=async path=>{
        await p.goto(base+path)
        await p.fill('#key',token)
        await p.press('#key','Enter')
      }
      await login('/7')
      const panel=area.locator('.opsAnalysis')
      const analyze=panel.locator(':scope > .opsForm button.primary')
      const examples=panel.locator('.opsExamples'),prevent=panel.locator('.opsPrevention')
      await p.locator('#home:not([inert]) .opsAnalysis > summary').press('Enter')
      if(token===reader){
        assert.equal(await panel.locator('#ops-logStep').count(),0)
        await analyze.press('Enter')
        await examples.waitFor()
        assert.equal(await panel.locator('.opsVote,.opsVotes').count(),0)
        assert(!/lock wait|Cover simultaneous|contention/i.test(await panel.innerText()))
      }else{
        assert.equal(await p.inputValue('#ops-logStep'),'')
        assert(await p.isDisabled('#ops-firstLine'))
        await p.fill('#ops-signal','Timeout count rose to ten')
        await p.selectOption('#ops-logStep','1')
        await p.fill('#ops-firstLine','2')
        await analyze.press('Enter')
        await examples.waitFor()
        assert.match(await panel.locator('.opsObservation').innerText(),/lock wait after 20 ms/)
        assert.equal(await panel.locator('.opsHypotheses .opsFacts').count(),3)
        assert.match(await panel.locator('.opsHypotheses').innerText(),en?/Counterexample/:/反証となる例/)
        assert.match(await panel.locator('.opsHypotheses').innerText(),en?/Next check/:/追加確認/)
        assert.match(await examples.innerText(),/Restarted queue/)
        assert.match(await examples.innerText(),/One hundred successful retries/)
        assert.equal(await prevent.locator('.opsVote').count(),4)
        await wide()
        if(en)await require('./capture_region.cjs').submitRegion('#114 check5',p,
          panel.locator('.opsHypotheses .opsFacts').first(),['Counterexample','Also fails with normal latency','Next check','Compare latency at failure with the timeout setting'])
        await prevent.locator('summary').nth(2).press('Enter')
        await p.fill('#ops-basis-monitor','Track a sustained rise '+lang)
        await prevent.locator('details[open] button.primary').press('Enter')
        await panel.getByText('Track a sustained rise '+lang,{exact:true}).waitFor()
        if(process.env.DG_OPS_SCREEN==='1')await panel.locator('.opsHypotheses').screenshot({path:'artifacts/analysis-'+lang+'.png'})
        await panel.locator(':scope > summary').press('Enter')
        await panel.locator('.opsObservation').waitFor({state:'detached'})
        assert.equal(await p.inputValue('#ops-signal'),'')
        assert(await p.isDisabled('#ops-firstLine'))
        assert.equal(await p.inputValue('#ops-firstLine'),'1')
        assert.equal(await p.inputValue('#ops-logStep'),'')
      }
      await wide()
      assert.deepEqual(errors,[])
      await ctx.close()
    }
    console.log('PASS G5 browser Japanese desktop, English dark 360px, read-only 380px, keyboard and deep links')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
