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
      await login('/changes')
      const cards=area.locator('.opsChangeCard')
      await p.waitForSelector('#home:not([inert]) .opsChangeCard')
      await area.locator('#ops-changeQuery').fill('r12')
      assert.equal(await cards.count(),1)
      await cards.first().press('Enter')
      const summary=area.locator('.opsChange')
      await summary.waitFor()
      await wide()
      assert.match(await summary.innerText(),/r12/)
      assert.match(await area.locator('.opsExplanation').innerText(),/Limit\.cs r12/)
      assert.match(await area.locator('.opsExplanation').innerText(),/L2\s*Save accepted entries/)
      assert.equal(await area.locator('.opsDecision').count(),0)
      if(en&&token===key)await require('./capture_region.cjs').submitRegion('#113 check5',p,
        summary.locator('.opsLine'),['Checkout · stage · r12','Application confirmed'])
      await p.goto(base+'/changes-2')
      await area.locator('.opsChange').waitFor()
      const versions=await summary.locator('dd').allTextContents()
      assert.deepEqual(versions.slice(0,2),['r13','r12'])
      const trail=area.locator('.opsDecisions li')
      assert.match(await trail.last().innerText(),/r12/)
      await trail.first().locator('summary').press('Enter')
      assert.match(await trail.first().innerText(),/Prevent duplicate writes/)
      await area.locator('a[href$="/operations/1"]').press('Enter')
      await area.locator('.opsReleaseRefs summary').press('Enter')
      const incident=area.locator('.opsReleaseRefs a[href$="/changes-2"]')
      await incident.press('Enter')
      await summary.waitFor()
      await wide()
      if(token===key&&process.env.DG_OPS_SCREEN==='1')await summary.screenshot({path:'artifacts/change-'+lang+'.png'})
      await p.goto(base+'/changes')
      await cards.first().waitFor()
      if(token===reader){
        assert.equal(await area.locator('button.primary').count(),0)
      }else{
        await area.locator('button.primary').press('Enter')
        const form=area.locator('form')
        const fields={service:en?'Search':'検索',environment:'stage',issue:'2',version:'search-2',
          reason:'Retry invalid index',impact:'Index reload',basis:'Verified in laboratory',
          scheduled:'2026-02-03T09:30',verification:'Eight tests',rollbackIf:'Timeout',
          rollbackHow:'Restore snapshot',notify:'Operations',check:'Verify result count'}
        for(const [name,value] of Object.entries(fields))await p.fill('#ops-'+name,value)
        await form.locator('button.primary').press('Enter')
        assert(await form.locator('[role=alert]').innerText())
        await form.locator('.opsSource').press('Enter')
        await form.getByText(/New indexes/).waitFor()
        await wide()
        await form.locator('button.primary').press('Enter')
        await summary.waitFor()
        assert.match(await summary.innerText(),/search-2/)
        for(const [action,ver] of [['approve'],['authorize'],['apply','search-2'],['confirm','search-2']]){
          await p.selectOption('#ops-action',action)
          await p.fill('#ops-basis','Signed '+action)
          if(ver)await p.fill('#ops-observed',ver)
          await area.locator('.opsDecision .primary').press('Enter')
          await area.locator('.opsDecisions').getByText('Signed '+action,{exact:true}).waitFor()
        }
        await p.reload()
        await summary.waitFor()
        assert.match(await summary.innerText(),en?/Application confirmed/:/適用確認済み/)
        assert.equal(await trail.count(),5)
        await wide()
      }
      assert.deepEqual(errors,[])
      await ctx.close()
    }
    console.log('PASS G5 browser Japanese desktop, English dark 360px, read-only 380px, keyboard and deep links')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
