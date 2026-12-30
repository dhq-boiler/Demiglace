'use strict'
const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const {port,key,observer,project,issue,active}=JSON.parse(fs.readFileSync(0,'utf8'))
assert.match(port,/^\d+$/)
const site='https://127.0.0.1:'+port
const base=site+'/projects/'+project
const path=base+'/issues/'+issue
const errors=[]
let committing=false, publications=0
const ready=p=>p.waitForSelector('#home:not([inert]):not(.loadingProject)')
async function open(browser,user,lang,width){
  const dark=lang==='en'
  const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:890},locale:lang,
    colorScheme:dark?'dark':'light',reducedMotion:dark?'reduce':'no-preference'})
  p.setDefaultTimeout(9000)
  p.on('pageerror',e=>errors.push(e.message))
  p.on('request',r=>{
    const url=new URL(r.url())
    if(url.protocol==='https:'&&url.origin!==site)errors.push('external request')
    if(url.pathname.endsWith('/guest/publish')){
      if(!committing)errors.push('unintended permission change')
      publications++
    }
  })
  await p.addInitScript(l=>{if(window===window.top)localStorage.setItem('demiglace.language',l)},lang)
  await p.goto(path)
  await p.fill('#key',user)
  await p.press('#key','Enter')
  await ready(p)
  await p.waitForSelector('#rechecks:not([hidden])')
  return p
}
async function capture(p,name){
  await p.evaluate(()=>document.fonts.ready)
  if(!process.env.DG_TEST_UUID)await p.screenshot({path:'artifacts/review-stages-'+name+'.png',animations:'disabled'})
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),name)
}
async function verify(browser,width,lang){
  const p=await open(browser,key,lang,width)
  const english=lang==='en'
  const ai=english?'AI review in progress':'レビュー中（AI）'
  const human=english?'Human review in progress':'レビュー中（人間）'
  const settings='.guestAdmin[open]'
  const direct='#rechecks .reviewPermission'
  const toggle=settings+' .guestAdminCheck input'
  const preview=settings+' .guestAdminActions button.primary'
  await p.locator(direct).waitFor()
  assert.equal(await p.locator(direct).innerText(),english?'Open external AI settings':'外部AIの送信設定を開く')
  await p.locator('#rechecks').evaluate(e=>e.scrollIntoView({block:'center'}))
  await capture(p,lang+'-hint')
  await p.press(direct,'Enter')
  await p.waitForSelector(toggle)
  assert.equal(await p.locator(toggle).count(),1)
  assert.equal(await p.locator(settings+' h3').innerText(),'#'+issue+' Permission settings')
  assert.equal(await p.isChecked(toggle),false)
  assert.equal(await p.isDisabled(preview),true)
  if(english)assert.equal(await p.locator(settings).evaluate(d=>getComputedStyle(d).animationName),'none')
  await capture(p,lang+'-permission')
  await p.press(toggle,'Space')
  const sent=p.waitForRequest(r=>r.url().endsWith('/guest/preview'))
  await p.press(preview,'Enter')
  const body=(await sent).postDataJSON()
  assert.deepEqual(body.items,[])
  assert.deepEqual(body.publishers,[])
  assert(body.grantAi.id && body.grantAi.revision)
  await p.locator(settings+' iframe').waitFor({state:'attached'})
  assert.equal(await p.locator(settings+' h3').innerText(),'#'+issue+' Permission settings')
  assert((await p.innerText(settings)).includes('Synthetic criterion A'))
  assert.equal(await p.locator(preview).innerText(),english?'Approve external AI access':'送信許可を承認')
  await capture(p,lang+'-preview')
  assert(await p.isDisabled(preview))
  await p.keyboard.press('Escape')
  await p.waitForSelector(settings,{state:'hidden'})
  await p.goto(path+'/timeline')
  await ready(p)
  await p.waitForSelector('#timelinePlus')
  await p.press('#timelinePlus','Enter')
  await p.waitForSelector('#timelinePopup .reviewPermission')
  await p.press('#timelinePopup .reviewPermission','Enter')
  await p.waitForSelector(toggle)
  assert(!await p.isChecked(toggle))
  await p.keyboard.press('Escape')
  await p.goto(base+'/issues/'+active)
  await p.locator('#workflow').filter({hasText:ai}).waitFor()
  await p.waitForSelector('#rechecks .reviewChecks .checkStatus')
  assert.equal(await p.locator('#rechecks .takeReview,#workflow button').count(),0)
  if(english){
    const summary=await p.innerText('#rechecks .reviewChecks')
    assert(summary.includes('Unmet 0 · Unchecked 3.')&&summary.includes('Independent AI assessment'))
    const oneLine=await p.locator('.reviewChecks .checkStatus').first().evaluate(e=>{
      const range=document.createRange()
      range.selectNodeContents(e)
      return range.getClientRects().length===1
    })
    assert(oneLine)
  }
  await p.goto(base+'/issues')
  await p.locator('#statePicks [data-state=review-ai]').click()
  assert.equal(await p.locator('#results .ticket').count(),1)
  assert((await p.innerText('#results')).includes(ai))
  await p.click('#boardView')
  assert.equal(await p.locator('.lane[data-lane=review-ai] .ticket').count(),1)
  await p.goto(base+'/charter')
  await p.waitForSelector('#charterGraph [data-id=review-human]')
  await ready(p)
  await p.waitForSelector('#configureFlow:enabled')
  await p.press('#configureFlow','Enter')
  await p.waitForSelector('#reviewStages')
  assert(await p.isChecked('#reviewStages'))
  assert((await p.innerText('#reviewPaths')).includes(human))
  await p.press('#reviewStages','Space')
  assert(await p.isHidden('#reviewPaths'))
  await p.press('#reviewStages','Space')
  await p.locator('#reviewPaths').evaluate(e=>e.scrollIntoView({block:'center'}))
  await capture(p,lang+'-settings')
  p.once('dialog',d=>d.accept())
  await p.keyboard.press('Escape')
  await p.goto(path)
  await ready(p)
  await p.waitForSelector('.takeReview:enabled')
  await p.press('.takeReview','Enter')
  await p.locator('#workflow').filter({hasText:human}).waitFor()
  await ready(p)
  assert.equal(await p.locator('#rechecks .reviewPermission').count(),0)
  await p.press('#workflow button','Enter')
  assert.deepEqual(await p.locator('#action option').evaluateAll(rows=>rows.map(r=>r.value)),['complete','return'])
  await p.keyboard.press('Escape')
  await p.locator('#workflow').evaluate(e=>e.scrollIntoView({block:'center'}))
  await capture(p,lang+'-human')
  const g=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:890},locale:lang,
    colorScheme:english?'dark':'light',reducedMotion:english?'reduce':'no-preference'})
  g.on('pageerror',e=>errors.push(e.message))
  g.setDefaultTimeout(8500)
  await g.addInitScript(l=>localStorage.setItem('demiglace.language',l),lang)
  await g.goto(site+'/public/dogfooding#/issues')
  await g.locator('#results .ticket').filter({hasText:human}).waitFor()
  assert((await g.innerText('#results')).includes(ai))
  assert(!(await g.content()).includes('project-po'))
  await g.goto(site+'/public/dogfooding#/issues/'+issue+'/timeline')
  await g.locator('#meta').filter({hasText:human}).waitFor()
  await g.locator('#entries .eventRow').last().filter({hasText:'→ ' + human}).waitFor()
  await capture(g,lang+'-public')
  await g.close()
  await p.press('#rechecks .releaseReview','Enter')
  await p.waitForSelector('.takeReview')
  await p.close()
  const read=await open(browser,observer,lang,width)
  assert.equal(await read.locator('.reviewPermission,.takeReview,.releaseReview').count(),0)
  assert((await read.innerText('#rechecks')).includes(english?'Ask the product owner':'PO）にこの課題の送信許可を依頼'))
  await read.close()
  console.log('PASS',width,lang,'PO shortcut and preview, no publication, human claim, permissions, timeline, graph, public and member status')
}
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    await verify(browser,1360,'ja')
    await verify(browser,360,'en')
    assert.equal(publications,0)
    const p=await open(browser,key,'ja',1200)
    await p.click('#rechecks .reviewPermission')
    const settings='.guestAdmin[open] '
    const confirm=settings+'.guestAdminActions button.primary'
    await p.check(settings+'.guestAdminCheck input')
    await p.click(confirm)
    await p.waitForSelector(settings+'iframe',{state:'attached'})
    await p.check(settings+'.guestAdminCheck input')
    const saved=p.waitForResponse(r=>r.url().endsWith('/guest/publish'))
    committing=true
    await p.click(confirm)
    assert.equal((await saved).status(),200)
    committing=false
    await p.waitForSelector('#rechecks .takeReview')
    assert.equal(await p.locator('#rechecks .reviewPermission').count(),0)
    assert.equal(publications,1)
    await p.close()
    assert.deepEqual(errors,[])
  }catch(e){
    for(const context of browser.contexts())for(const p of context.pages()){
      if(!process.env.DG_TEST_UUID)await p.screenshot({path:'artifacts/review-stages-failure.png'}).catch(()=>{})
    }
    console.error(errors)
    throw e
  }finally{await browser.close()}
})()
