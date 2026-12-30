'use strict'
const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,project,owner,phase}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')

async function exercise(browser,lang,width){
  const ja=lang==='ja'
  const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:820},
    colorScheme:ja?'light':'dark',reducedMotion:ja?'no-preference':'reduce'})
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.setDefaultTimeout(9000)
  await page.addInitScript(l=>localStorage.setItem('demiglace.language',l),lang)
  await page.goto(url+'/projects'+project+'/settings')
  await page.fill('#key',owner)
  await page.press('#key','Enter')
  await page.click('#guestLocales')
  const desk=page.locator('#localeDesk')
  const policy=desk.locator('.localePolicy')
  const toggle=policy.locator('#localeReviewToggle')
  await toggle.waitFor()
  async function fit(){
    for(const item of [desk,desk.locator('.localeBody'),policy])
      assert(await item.evaluate(e=>e.scrollWidth<=e.clientWidth+1))
  }
  const confirm=async (target,pattern,accept)=>{
    let message
    page.once('dialog',async d=>{message=d.message();if(accept)await d.accept();else await d.dismiss()})
    await target.press('Enter')
    assert.match(message,pattern)
  }
  const history=policy.locator('summary')
  const row=key=>desk.locator('[data-key="'+key+'"]')
  if(phase==='activate'){
    assert.match(await policy.innerText(),ja?/検査合格 2件・保留 7件/:/2 passed · 7 held/)
    await history.press('Enter')
    await fit()
    if(!process.env.DG_TEST_UUID)await page.screenshot({path:'artifacts/185-activate-'+lang+'.png'})
    await confirm(toggle,ja?/手入力.*AI.*一般公開/:/Manual and AI.*public/,!ja)
    if(!ja){
      await desk.getByText(/2 published · 7 held after/).waitFor()
      assert.equal(await toggle.evaluate(e=>e===document.activeElement),true)
      await fit()
    }
  }else{
    assert.match(await toggle.innerText(),ja?/解除/:/Disable/)
    await history.press('Space')
    assert.equal(await policy.locator('li').count(),2)
    assert.match(await policy.locator('li').first().innerText(),ja?/公開 2件・保留 7件/:/2 published · 7 held/)
    assert.match(await row('issue-1').innerText(),ja?/自動承認・公開済み/:/Auto-approved/)
    assert.match(await row('issue-3').innerText(),ja?/数字・書式/:/Numbers, formatting/)
    await fit()
    if(!process.env.DG_TEST_UUID)await page.screenshot({path:'artifacts/185-results-'+lang+'.png'})
    await confirm(toggle,ja?/停止/:/Stop/,false)
    await row('issue-3').locator('button').press('Enter')
    await desk.locator('.localeHold').waitFor()
    await desk.locator('.localeBody button').first().press('Enter')
    await row('issue-7').locator('button').press('Enter')
    const fields=desk.locator('.localeDraft textarea')
    await fields.first().fill('Policy')
    await fields.last().fill('External transfers and publication are on hold.')
    const submit=desk.locator('.localeDraft button')
    await confirm(submit,ja?/ログイン不要/:/everyone/,!ja)
    if(ja)assert.equal(await fields.first().inputValue(),'Policy')
    else{
      await desk.getByText('Translation passed the checks and is now public.').waitFor()
      assert.match(await row('issue-7').innerText(),/Auto-approved/)
      await fit()
    }
  }
  assert.deepEqual(errors,[])
  await page.close()
  console.log('PASS G5',phase,lang,width)
}
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    await exercise(browser,'ja',1360)
    await exercise(browser,'en',360)
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
