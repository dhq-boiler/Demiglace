'use strict'
const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const {url,base,key,reader,issue}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
const project=url+'/projects'+base
const errors=[]
const working='#flowCompletionRoutes select[data-from=working]'
const ready=p=>p.waitForSelector('#home:not([inert]):not(.loadingProject)')
async function visit(browser,token,lang,width){
  const en=lang==='en'
  const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:930},locale:lang,
    colorScheme:en?'dark':'light',reducedMotion:en?'reduce':'no-preference'})
  p.setDefaultTimeout(12000)
  p.on('pageerror',e=>errors.push(e.message))
  await p.addInitScript(l=>localStorage.setItem('demiglace.language',l),lang)
  await p.goto(project+'/charter')
  await p.fill('#key',token)
  await p.press('#key','Enter')
  await ready(p)
  await p.waitForSelector('#charterFlow')
  return p
}
async function open(p){
  await ready(p)
  await p.waitForSelector('#configureFlow:enabled')
  await p.press('#configureFlow','Enter')
  await p.waitForSelector('#flowEditor[open]')
  await ready(p)
  await p.press('#flowCompletion summary','Space')
  await p.waitForSelector(working)
}
async function save(p){
  const response=p.waitForResponse(r=>r.url().endsWith('/issue-flow')&&r.request().method()==='PUT')
  await p.press('#saveFlow','Enter')
  const r=await response
  assert.equal(r.status(),200)
  const saved=await r.json()
  assert.equal(saved.revision,0)
  await p.waitForSelector('#flowEditor',{state:'hidden'})
  await ready(p)
  await p.waitForSelector('#charterFlow')
  return saved.aiCompletion
}
async function check(browser,lang,width){
  const en=lang==='en'
  const p=await visit(browser,key,lang,width)
  const choice=p.locator(working)
  await open(p)
  assert.equal(await p.locator('#flowCompletionRoutes select').count(),2)
  assert.equal(await choice.inputValue(),'review')
  assert.equal(await choice.locator('option').first().textContent(),en?'Do not advance':'自動遷移しない')
  assert.match(await choice.getAttribute('aria-label'),en?/In progress/:/対応中/)
  assert.equal(await p.locator('#flowGraph .autoEdge').count(),1)
  assert.equal(await p.locator('#edgeList .completionBadge:visible').count(),0)
  assert.equal(await p.locator('#edgeList .completionBadge:not([hidden])').count(),1)
  await choice.focus()
  await choice.press('Home')
  assert.equal(await choice.inputValue(),'')
  assert.equal(await p.locator('#flowGraph .autoEdge').count(),0)
  assert.equal(await p.locator('#flowCompletionRoutes label.active').count(),0)
  assert(await choice.evaluate(e=>e===document.activeElement))
  assert.deepEqual((await save(p)).routes,[])
  await open(p)
  assert.equal(await choice.inputValue(),'')
  await choice.press('End')
  assert.equal(await choice.inputValue(),'review')
  assert.equal(await p.locator('#flowCompletionRoutes label.active').count(),1)
  if(en)assert.equal(await p.locator('#flowCompletionRoutes').evaluate(e=>getComputedStyle(e).animationName),'none')
  const layout=await p.evaluate(()=>[...document.querySelectorAll('#flowEditor,#flowCompletion,#flowCompletionRoutes,#flowCompletionRoutes label')]
    .filter(n=>n.scrollWidth>n.clientWidth+1).map(n=>n.id||n.outerHTML.slice(0,50)))
  assert.deepEqual(layout,[])
  await p.locator('#flowCompletion').evaluate(e=>e.scrollIntoView({block:'center'}))
  if(!process.env.DG_TEST_UUID)await p.locator('#flowEditor').screenshot({path:'artifacts/187-flow-'+lang+'.png',animations:'disabled'})
  assert.deepEqual((await save(p)).routes,[{from:'working',to:'review'}])
  await p.waitForSelector('#charterGraph path.autoEdge',{state:'attached'})
  assert.match(await p.innerText('#charterCompletion'),en?/In progress → In review/:/対応中 → 確認待ち/)
  await p.press('#charterTransitions summary','Enter')
  assert.match(await p.innerText('#charterEdges'),en?/Auto-advance on AI completion/:/AI完了時に自動遷移/)
  await open(p)
  await p.click('#flowGraph button[data-id=working]')
  await p.click('#flowGraph button[data-id=review]')
  assert(await p.isVisible('#flowCompletionWarning'))
  assert.equal(await choice.count(),0)
  p.once('dialog',d=>d.accept())
  await p.press('#closeFlow','Enter')
  await p.waitForSelector('#flowEditor',{state:'hidden'})
  await p.goto(project+'/issues/'+issue+'/timeline')
  await ready(p)
  const badges=p.locator('#entries .completionBadge')
  await badges.first().waitFor()
  assert.equal(await badges.count(),2)
  assert.match(await badges.first().textContent(),en?/Advanced automatically on AI completion/:/AI担当の作業完了で自動遷移/)
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
  await p.close()
  console.log('PASS G5 keyboard, toggle, remove, discard, timeline, reduced motion and viewport',lang,width)
}
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    await check(browser,'ja',1360)
    await check(browser,'en',360)
    const p=await visit(browser,reader,'ja',360)
    assert(await p.isHidden('#configureFlow'))
    assert.equal(await p.locator('#charterGraph path.autoEdge').count(),1)
    await p.close()
    assert.deepEqual(errors,[])
    console.log('PASS G5 read-only diagram reflects the saved route without edit access')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
