'use strict'
const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,project,owner,keys}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
assert.equal(keys.length,141)

async function exercise(browser,lang,width){
  const ja=lang==='ja'
  const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:780},
    reducedMotion:ja?'no-preference':'reduce',colorScheme:ja?'light':'dark'})
  const errors=[],posts=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.on('request',r=>{
    if(r.method()==='POST'&&r.url().endsWith('/guest/locales/en'))posts.push(r.postDataJSON())
  })
  page.setDefaultTimeout(12000)
  await page.addInitScript(l=>{if(window===window.top)localStorage.setItem('demiglace.language',l)},lang)
  await page.goto(url+'/projects'+project+'/settings')
  await page.fill('#key',owner)
  await page.press('#key','Enter')
  await page.click('#guestLocales')
  const desk=page.locator('#localeDesk'),body=desk.locator('.localeBody')
  const all=desk.locator('#localeSelectAll'),publish=desk.locator('#localePublish')
  const inputs=body.locator('.localeItem input'),checked=body.locator('.localeItem input:checked')
  const focused=el=>el.evaluate(node=>node===document.activeElement)
  const layout=async()=>{
    assert(await desk.evaluate(d=>d.scrollWidth<=d.clientWidth+1&&d.scrollHeight<=d.clientHeight+1))
    assert(await body.evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.clientHeight>=175))
    assert(await publish.evaluate(el=>el.getBoundingClientRect().bottom<=innerHeight))
  }
  await all.waitFor()
  assert(await focused(all))
  assert.equal(await inputs.count(),141)
  assert.equal(await checked.count(),0)
  assert(await publish.isDisabled())
  assert.equal(await desk.locator('.localeReview').evaluate(n=>getComputedStyle(n).transitionDuration==='0s'),!ja)
  await inputs.first().press('Space')
  assert.equal(await checked.count(),1)
  assert(await all.evaluate(el=>el.indeterminate))
  await all.press('Space')
  assert.equal(await checked.count(),141)
  assert(await all.isChecked())
  await all.press('Space')
  assert.equal(await checked.count(),0)
  await all.press('Space')
  await page.keyboard.press('Tab')
  assert(await focused(publish))
  await layout()
  await inputs.first().uncheck()
  const middle=body.locator('[data-key="'+keys[89]+'"]')
  await middle.locator('input').uncheck()
  assert.equal(await checked.count(),139)
  const summary=desk.locator('.localeReview [role=status]')
  assert.match(await summary.textContent(),ja?/英語.*文書 2件.*課題 137件/:/English.*Documents: 2.*Issues: 137/)
  if(process.env.DG_BATCH_SCREENSHOTS==='1'){
    await desk.screenshot({path:'artifacts/166-batch-'+lang+'.png'})
  }
  const at=await body.evaluate(el=>el.scrollTop)
  assert(at>0)
  await middle.locator('button').press('Enter')
  await desk.locator('.localePair').first().waitFor()
  assert.equal(await all.count(),0)
  await desk.getByRole('button',{name:/一覧に戻る|Back to list/}).press('Enter')
  await all.waitFor()
  assert(await focused(middle.locator('button')))
  assert(Math.abs(await body.evaluate(el=>el.scrollTop)-at)<2)
  assert.equal(await checked.count(),139)
  assert(!await middle.locator('input').isChecked())
  assert(!await inputs.first().isChecked())
  let message=''
  async function confirm(accept){
    page.once('dialog',async d=>{
      message=d.message()
      if(accept)await d.accept()
      else await d.dismiss()
    })
    await publish.press('Enter')
  }
  await confirm(false)
  assert.match(message,ja?/英語.*139件.*ログイン不要.*\n文書 2件・課題 137件/:/139 translations in English.*anyone.*\nDocuments: 2.*Issues: 137/)
  assert.equal(posts.length,0)
  assert.equal(await checked.count(),139)
  await layout()
  if(ja){
    for(const status of [413,409]){
      await page.route('**/guest/locales/en',r=>r.fulfill({status}),{times:1})
      await confirm(true)
      const retry=desk.getByRole('button',{name:status===413?'一覧に戻る':'再読み込み'})
      await retry.waitFor()
      assert(await focused(retry))
      assert.equal(await all.count(),0)
      assert.deepEqual(posts.at(-1).keys,keys.filter((_,i)=>i!==0&&i!==89))
      await retry.press('Enter')
      await all.waitFor()
      assert.equal(await checked.count(),status===413?139:0)
    }
  }else{
    await all.press('Space')
    await layout()
    await confirm(true)
    await desk.getByText('Translations published: 141',{exact:true}).waitFor()
    assert.match(message,/141 translations in English.*anyone.*\nDocuments: 3.*Issues: 138/)
    assert.equal(posts.length,1)
    assert.equal(posts[0].action,'publish')
    assert.equal(posts[0].confirmed,true)
    assert.deepEqual(posts[0].keys,keys)
    assert.equal(await publish.count(),0)
    assert.equal(await desk.getByText('Published',{exact:true}).count(),141)
  }
  assert.deepEqual(errors,[])
  await page.close()
  console.log('PASS #166 G1 G4 G5',lang,width,'keyboard, mixed selection, restore, confirmation and',ja?'413/409 recovery':'single POST for 141 drafts')
}
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    await exercise(browser,'ja',1360)
    await exercise(browser,'en',320)
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
