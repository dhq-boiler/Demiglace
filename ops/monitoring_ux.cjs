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

      const sent=[]
      await p.route('https://alerts.example.org/**',r=>{sent.push('external');return r.abort()})
      await login('/alerts')
      const sources=area.locator('.opsMonitor'),head=sources.first().locator('.opsLine').first()
      const items=area.locator('.opsReceipts li')
      await items.first().waitFor()
      assert.match(await items.first().innerText(),en?/Source registered/:/連携元を登録/)
      for(const flag of en?['Acquisition failed','Out of order','Over 15 min late','Recurrence']:['取得失敗','順序逆転','15分超の遅延','復旧後の再発'])
        assert.match(await items.allInnerTexts().then(x=>x.join(' ')),new RegExp(flag))
      await wide()
      const jump=items.filter({hasText:'evt-11'}).locator('a[target="_blank"]')
      assert.equal(await jump.getAttribute('href'),'https://alerts.example.org/events/evt-11')
      assert.equal(await jump.getAttribute('rel'),'noopener noreferrer')
      if(token===reader){
        assert.equal(await area.locator('form,.opsMonitorAdd').count(),0)
      }else{
        const manage=sources.first().locator('summary')
        await manage.press('Enter')
        const apply=sources.first().locator('button.primary')
        await apply.press('Enter')
        await head.getByText(en?'Paused':'受信停止',{exact:true}).waitFor()
        await manage.press('Enter')
        await apply.press('Enter')
        await head.getByText(en?'Enabled':'受信可能',{exact:true}).waitFor()
        if(en)await require('./capture_region.cjs').submitRegion('#115 check5',p,head,['#1 QueueWatch','Enabled'])
        if(process.env.DG_OPS_SCREEN==='1')await sources.first().screenshot({path:'artifacts/alert-'+lang+'.png'})
        const add=area.locator('.opsMonitorAdd')
        await add.locator('summary').press('Enter')
        for(const [field,value] of Object.entries({name:'Collector-'+lang,service:'Reports',environment:'test',prefix:'https://alerts.example.org/events/'}))
          await add.locator('[name='+field+']').fill(value)
        await wide()
        await add.locator('button.primary').press('Enter')
        const box=area.locator('.opsSecret')
        await box.waitFor()
        const shown=await box.locator('input').elementHandle()
        assert(await shown.evaluate(x=>/^dm1\.[A-F0-9]{64}$/.test(x.value)))
        await box.locator('button').press('Enter')
        await sources.filter({hasText:'Collector-'+lang}).waitFor()
        assert(await shown.evaluate(x=>x.value===''))
        assert.equal(await area.locator('.opsSecret').count(),0)
      }
      await items.filter({hasText:'evt-11'}).getByText('INC-1',{exact:true}).press('Enter')
      const drawer=area.locator('.opsSignals')
      await drawer.locator('summary').press('Enter')
      await drawer.getByText('evt-11',{exact:true}).waitFor()
      assert.match(await drawer.innerText(),en?/Recovery signal/:/復旧通知/)
      assert.doesNotMatch(await drawer.innerText(),/again|stage|evt-12/)
      assert.deepEqual(sent,[])
      await wide()
      assert.deepEqual(errors,[])
      await ctx.close()
    }
    console.log('PASS G5 browser Japanese desktop, English dark 360px, read-only 380px, keyboard and deep links')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
