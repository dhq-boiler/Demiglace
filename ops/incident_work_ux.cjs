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
      const panel=area.locator('.opsWork')
      const cards=panel.locator(':scope > .opsBody > .opsWorkItem')
      const expand=async()=>{
        await p.locator('#home:not([inert]) #operations .opsWork > summary').press('Enter')
        await cards.first().waitFor()
        await wide()
      }
      await login('/1')
      await expand()
      const target=cards.filter({hasText:'Retry writes'})
      assert.match(await cards.first().innerText(),/Retry writes/)
      const text=await target.innerText()
      for(const value of ['v2.4','Offline submit',en?'Outdated':'旧版',en?'Pass':'合格','v3'])assert(text.includes(value),text)
      assert.match(await panel.locator('summary').first().innerText(),en?/permanent fixes/:/恒久対策/)
      assert.equal(await area.locator('.opsEvents button').count(),token===reader?0:1)
      await panel.locator('.opsWorkHistory summary').press('Enter')
      assert((await panel.locator('.opsWorkHistory li').count())>=5)
      await target.locator('a').press('Enter')
      await p.locator('#home:not([inert]) #incidentLinks > summary').press('Enter')
      const back=p.locator('#incidentLinks .opsWorkItem').first()
      await back.waitFor().catch(async e=>{
        console.error(lang,await p.locator('#incidentLinks').evaluate(e=>[e.open,e.hidden,e.textContent,document.activeElement.id]),errors)
        throw e
      })
      assert.match(await back.innerText(),/Offline submit/)
      assert.match(await back.innerText(),/v2\.2/)
      await back.locator('a').press('Enter')
      await p.waitForURL(/operations\/1\/?$/)
      await expand()
      if(token===reader)assert.equal(await panel.locator('form,button').count(),0)
      else{
        if(en){
          const hint='Unfinished issues · 2. Issue completion and operational recovery are tracked separately.'
          assert.equal(await panel.locator('.opsHint').innerText(),hint)
          await require('./capture_region.cjs').submitRegion('#112 check5',p,panel.locator('.opsHint'),[hint])
        }
        const form=panel.locator('form')
        const save=async()=>{
          await form.locator('button.primary').press('Enter')
          await p.waitForSelector('.opsWork:not([open])')
          await expand()
        }
        if(!en){
          await p.selectOption('#ops-workAction','create')
          await p.selectOption('#ops-workRole','correct')
          await p.selectOption('#ops-workAudience','project')
          await p.fill('#ops-workTitle','Queue test')
          await p.fill('#ops-workReason','Parallel recovery check')
          await save()
          await cards.filter({hasText:'Queue test'}).waitFor()
        }else{
          await p.fill('#ops-workIssue','4')
          await panel.locator('.opsLookup').press('Enter')
          await form.getByText(/Public correction/).waitFor()
          await p.fill('#ops-workReason','Relate the two records')
          await save()
          await cards.filter({hasText:'Public correction'}).locator('button').press('Enter')
          await p.fill('#ops-workReason','Duplicate of diagnosis')
          await save()
          assert.equal(await cards.filter({hasText:'Public correction'}).count(),0)
        }
        await p.reload()
        await expand()
        await cards.filter({hasText:'Queue test'}).waitFor()
        if(process.env.DG_OPS_SCREEN==='1')await panel.screenshot({path:'artifacts/work-'+lang+'.png'})
      }
      const response=await ctx.request.get(url+'/public/dogfooding')
      const html=await response.text()
      assert(response.ok()&&html.includes('Public correction')&&html.includes('Retry writes'))
      for(const omitted of ['Queue test','Server reset','Offline submit','Internal symptom','Parallel saves'])
        assert(!html.includes(omitted))
      assert.deepEqual(errors,[])
      await ctx.close()
    }
    console.log('PASS G5 browser Japanese desktop, English dark 360px, read-only 380px, keyboard and deep links')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
