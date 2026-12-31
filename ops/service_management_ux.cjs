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

      const outbound=[]
      await p.route('https://cmdb.example.org/**',r=>{outbound.push('cmdb');return r.abort()})
      await login('/services')
      const list=area.locator('.opsDirectory')
      const links=list.locator('a')
      await list.waitFor()
      await p.selectOption('#ops-teamFilter','Storefront')
      assert.equal(await links.count(),2)
      await p.selectOption('#ops-teamFilter','Data')
      await p.selectOption('#ops-taskFilter','attention')
      assert.equal(await links.count(),1)
      await p.selectOption('#ops-taskFilter','mine')
      assert.equal(await links.count(),token===reader?0:1)
      await p.selectOption('#ops-taskFilter','all')
      await wide()
      if(token===reader)assert.equal(await area.locator('form').count(),0)
      await links.first().press('Enter')
      const current=area.locator('.opsCurrent')
      await current.waitFor()
      assert.match(await current.innerText(),/Billing \/ prod/)
      assert.match(await current.innerText(),/Store · v3/)
      assert.equal(await current.locator('a[target="_blank"]').getAttribute('rel'),'noopener noreferrer')
      const first=area.locator('.opsResult').first()
      assert.match(await first.innerText(),en?/Target exceeded/:/目標超過/)
      const jobs=area.locator('.opsJob')
      const backup=jobs.filter({hasText:'Backup'})
      await backup.locator('.opsRoutineLog summary').press('Enter')
      if(token===reader){
        assert.equal(await area.locator('form,.opsRoutineEdit,.opsRoutineSetup').count(),0)
        assert.match(await backup.innerText(),/Restricted evidence/)
        assert(!/Synthetic run 900/.test(await area.textContent()))
      }else{
        assert.match(await backup.innerText(),/Synthetic run 900/)
        const editor=area.locator('.opsServiceEdit')
        await editor.locator('summary').press('Enter')
        assert(await p.locator('#ops-service').evaluate(x=>x.readOnly))
        await wide()
        await editor.locator('summary').press('Enter')
        const setup=area.locator('.opsRoutineSetup')
        await setup.locator('summary').press('Enter')
        const name='Restore rehearsal '+lang
        const due=new Date(Date.now()+3600*1000)
        for(const [field,value] of Object.entries({name,procedure:'Restore and compare 42 rows',everyHours:'24',
          firstDue:new Date(due.getTime()-due.getTimezoneOffset()*60000).toISOString().slice(0,16)}))
          await setup.locator('[name='+field+']').fill(value)
        await wide()
        await setup.locator('button.primary').press('Enter')
        const added=jobs.filter({hasText:name})
        const edit=added.locator('.opsRoutineEdit')
        await edit.locator('summary').press('Enter')
        await edit.locator('[name=result]').fill('Matches source')
        await edit.locator('[name=proof]').fill('Counted 42 rows')
        await wide()
        await edit.locator('button.primary').press('Enter')
        await added.locator('.opsBadge.restored').waitFor()
        await p.waitForFunction(()=>document.activeElement?.matches('.opsJob h4'))
        await added.locator('.opsRoutineLog summary').press('Enter')
        assert.match(await added.innerText(),/Counted 42 rows/)
      }
      await wide()
      await first.locator('a').press('Enter')
      const past=area.locator('.opsAsOf')
      await past.locator('summary').press('Enter')
      const impact=past.locator('.opsServiceImpact')
      await impact.waitFor()
      assert.match(await past.innerText(),/Store · v2/)
      assert.match(await impact.innerText(),/Web \/ prod/)
      assert(!/Billing \/ stage/.test(await impact.innerText()))
      assert.match(await impact.innerText(),en?/Via Checkout/:/経由 Checkout/)
      await wide()
      if(token!==reader){
        if(en)await require('./capture_region.cjs').submitRegion('#116 check5',p,impact,
          ['Potentially affected services','Checkout / prod','v2 · Storefront','Direct','Web / prod','Via Checkout / prod'])
        if(process.env.DG_OPS_SCREEN==='1'){
          await past.evaluate(e=>e.scrollIntoView({block:'start',behavior:'instant'}))
          await past.screenshot({path:'artifacts/sla-'+lang+'.png'})
          await impact.evaluate(e=>e.scrollIntoView({block:'center',behavior:'instant'}))
          await p.screenshot({path:'artifacts/sla-viewport-'+lang+'.png'})
        }
      }
      await past.locator('a[href$="services-1"]').press('Enter')
      await current.waitFor()
      await p.reload()
      await current.waitFor()
      assert.match(await current.innerText(),/Store · v3/)
      await wide()
      if(lang==='ja'){
        await area.getByRole('link',{name:'← サービス一覧',exact:true}).press('Enter')
        const config=area.locator('.opsServiceEdit')
        await config.locator('summary').press('Enter')
        const fields={service:'Archive',environment:'prod',version:'v9',team:'Ops',
          components:'Reader = v1\nWriter = v2',responseSeconds:'30',restoreSeconds:'60',basis:'Release checklist'}
        for(const [k,v] of Object.entries(fields))await config.locator('[name='+k+']').fill(v)
        await config.locator('[name=dependency][value="1"]').check()
        await config.locator('button.primary').press('Enter')
        await area.locator('.opsCurrent').getByText('v9',{exact:true}).waitFor()
        await config.locator('summary').press('Enter')
        await config.locator('[name=version]').fill('v10')
        await config.locator('[name=basis]').fill('Revision check')
        await config.locator('button.primary').press('Enter')
        await area.locator('.opsCurrent').getByText('v10',{exact:true}).waitFor()
        await area.locator('.opsServiceHistory > summary').press('Enter')
        assert.equal(await area.locator('.opsEdition').count(),2)
      }
      assert.deepEqual(outbound,[])
      assert.deepEqual(errors,[])
      await ctx.close()
    }
    console.log('PASS G5 browser Japanese desktop, English dark 360px, read-only 380px, keyboard and deep links')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
