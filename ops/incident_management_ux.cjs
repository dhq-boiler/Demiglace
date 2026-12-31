'use strict'
const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const {url,key,reader,project}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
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
      await p.goto(base)
      await p.fill('#key',token)
      await p.press('#key','Enter')
      const area=p.locator('#operations')
      const list=area.locator('.opsIncident')
      const wide=async()=>assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
      await p.waitForSelector('#home:not([inert]) .opsTotals')
      await p.fill('#ops-search','Checkout')
      assert((await p.locator('[data-page=operations]').count())>0)
      await p.press('.opsTotals [data-key=pending]','Enter')
      assert.equal(await list.count(),1)
      await list.first().press('Enter')
      await area.locator('.opsEvents').waitFor()
      assert.equal(await area.locator('.opsEvents li').count(),10)
      assert.match(await area.innerText(),en?/Follow-up due/:/復旧後の残作業/)
      await wide()
      if(token===reader){
        assert.equal(await area.locator('form:not(.opsAnalysis form),#ops-action,.opsEvents button,.opsVote').count(),0)
        await p.goBack()
        await area.locator('.opsTotals').waitFor()
        assert.equal(await area.locator('button.primary').count(),0)
      }else{
        assert.equal(await area.locator('.opsEvents button').count(),1)
        await p.goBack()
        await area.locator('.opsTotals').waitFor()
        await p.press('.opsTotals [data-key=active]','Enter')
        await p.fill('#ops-search','catalog')
        assert.equal(await list.count(),1)
        await wide()
        await area.locator('button.primary').press('Enter')
        const product=en?'Store':'決済'
        for(const [k,v] of Object.entries({service:product,environment:'Demo',scope:'All payments',impact:'Retries',basis:'Reports'}))await p.fill('#ops-'+k,v)
        await wide()
        await area.locator('form:has(#ops-service) button.primary').press('Enter')
        await p.waitForURL(new RegExp('/operations/[0-9]+$'))
        await p.waitForSelector('#home:not([inert]) #ops-action')
        assert.match(await area.innerText(),new RegExp(product))
        for(const [i,act] of ['respond','mitigate','confirm'].entries()){
          await p.selectOption('#ops-action',act)
          await p.fill('#ops-basis','Status '+(i+1))
          await area.locator('form:has(#ops-action) button.primary').press('Enter')
          await area.locator('.opsEvents li').nth(i+1).waitFor()
        }
        await p.reload()
        await area.locator('.opsEvents li').nth(3).waitFor()
        const lines=await area.locator('.opsEvents p').allTextContents()
        assert.deepEqual(lines,['Reports','Status 1','Status 2','Status 3'])
        await wide()
        if(en)await require('./capture_region.cjs').submitRegion('#110 check5',p,
          area.locator('.opsCard .opsLine').first(),['Store · Demo','Major','Recovery confirmed'])
        if(process.env.DG_OPS_SCREEN==='1')await area.screenshot({path:'artifacts/incident-'+lang+'.png'})
      }
      assert.deepEqual(errors,[])
      await ctx.close()
    }
    console.log('PASS G5 Japanese desktop, English dark 360px, read-only 380px, filters, keyboard, deep links and steps')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
