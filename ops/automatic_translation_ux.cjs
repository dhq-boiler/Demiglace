'use strict'
const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const {url,project,manager,public:guestURL,visible,number}=JSON.parse(fs.readFileSync(0,'utf8'))
const errors=[]
async function open(browser,lang){
  const dark=lang==='en'
  const page=await browser.newPage({ignoreHTTPSErrors:true,locale:lang,viewport:{width:dark?360:1360,height:850},
    colorScheme:dark?'dark':'light',reducedMotion:dark?'reduce':'no-preference'})
  page.on('pageerror',e=>errors.push(e.message))
  page.setDefaultTimeout(11000)
  await page.addInitScript(l=>{
    if(window===window.top){
      localStorage.setItem('demiglace.language',l)
      localStorage.setItem('demiglace.theme',l==='en'?'dark':'light')
    }
  },lang)
  return page
}
const fits=async el=>assert(await el.evaluate(n=>n.scrollWidth<=n.clientWidth+1),'Horizontal overflow')
async function external(browser){
  assert.equal(new URL(guestURL).hostname,'localhost')
  const page=await open(browser,'en')
  const cdp=await page.context().newCDPSession(page)
  await cdp.send('WebAuthn.enable')
  await cdp.send('WebAuthn.addVirtualAuthenticator',{options:{protocol:'ctap2',transport:'internal',
    hasResidentKey:true,hasUserVerification:true,isUserVerified:true,automaticPresenceSimulation:true}})
  await page.goto(guestURL+'/public/dogfooding')
  await page.click('#guestPostingOpen')
  await page.click('#guestPostingRegister')
  await page.waitForSelector('#guestPostingTranslation')
  assert.match(await page.innerText('#guestPostingTranslation'),/Codex/)
  await page.fill('#guestPostingTitle','公開用の確認')
  await page.fill('#guestPostingBody','検索結果を絞り込む')
  await page.press('#guestPostingReview','Enter')
  assert(await page.isVisible('#guestPostingTranslation'))
  assert(await page.isVisible('#guestPostingTriage'))
  await fits(page.locator('html'))
  assert.equal(await page.evaluate(async()=>{
    const send=async(action,data)=>fetch('/public-actions/dogfooding/'+action,{method:'POST',
      headers:{'Content-Type':'application/json','X-Demiglace-Public':'1'},body:JSON.stringify(data)})
    const {revision,name}=await (await send('status',{})).json()
    return (await send('create',{name,revision,triageNotice:true,requestId:crypto.randomUUID(),title:'Stale',body:'Missing notice'})).status
  }),409)
  const sent=page.waitForRequest(r=>r.url().endsWith('/create'))
  await page.press('#guestPostingPublish','Enter')
  const submitted=(await sent).postDataJSON()
  assert.equal(submitted.translationNotice,true)
  assert.equal(submitted.triageNotice,true)
  await page.waitForURL(/#\/issues\/\d+$/)
  assert.equal(await page.evaluate(async data=>(await fetch('/public-actions/dogfooding/create',{method:'POST',
    headers:{'Content-Type':'application/json','X-Demiglace-Public':'1'},body:JSON.stringify(data)})).status,submitted),200)
  await page.close()
  console.log('PASS G1 G2 external posting, passkey, preview notice, stale client and duplicate submission')
}

async function management(browser,lang){
  const en=lang==='en'
  assert.equal(new URL(url).hostname,'127.0.0.1')
  const page=await open(browser,lang)
  await page.goto(url+'/projects'+project+'/settings')
  await page.fill('#key',manager)
  await page.press('#key','Enter')
  await page.click('#guestLocales')
  const desk=page.locator('#localeDesk')
  const panel=desk.locator('.localeAutomatic')
  await panel.waitFor()
  assert.match(await panel.innerText(),en?/5 minutes/:/5分/)
  assert.match(await panel.innerText(),en?/1 pending/:/1件/)
  assert.match(await panel.innerText(),/Codex/)
  const row=title=>desk.locator('.localeItem').filter({hasText:title})
  assert.match(await row('翻訳待ち').innerText(),en?/Due /:/期限 /)
  assert.match(await row('公開用の確認').innerText(),en?/automatically/:/自動公開済み/)
  assert.match(await row('確認が必要').innerText(),en?/held by checks/:/検査で保留/)
  assert.equal(await row('翻訳待ち').locator('input').count(),0)
  await page.waitForTimeout(220)
  await fits(desk)
  await fits(desk.locator('.localeBody'))
  await fits(panel)
  if(!process.env.DG_TEST_UUID)await page.screenshot({path:'artifacts/181-locales-'+lang+'.png'})
  await page.press('#localeConsent','Space')
  await desk.getByRole('button',{name:/未翻訳を選択|Select untranslated/}).click()
  assert(await row('確認が必要').locator('input').isChecked())
  assert(!await row('公開用の確認').locator('input').isChecked())
  await row('公開用の確認').getByRole('button').press('Enter')
  await desk.locator('.localePair').first().waitFor()
  assert.match(await desk.innerText(),/Filter search results/)
  await desk.getByRole('button',{name:/一覧に戻る|Back to list/}).press('Enter')
  await panel.waitFor()
  page.once('dialog',d=>d.dismiss())
  await page.press('#localeAutoDisable','Enter')
  assert(await panel.isVisible())
  if(en){
    page.once('dialog',d=>d.accept())
    await page.press('#localeAutoDisable','Enter')
    await desk.getByText(/Automatic translation disabled/).waitFor()
    assert(!await panel.isVisible())
    assert.match(await row('公開用の確認').innerText(),/Published/)
  }
  await page.keyboard.press('Escape')
  if(await page.isVisible('#menuToggle'))await page.click('#menuToggle')
  await page.click('#railNav a[data-page=issues]')
  await page.click('#newIssue')
  await page.waitForSelector('#issueAudience')
  assert.equal((await page.innerText('#reportScope')).includes('Codex'),!en)
  await page.selectOption('#issueAudience','project')
  assert(!(await page.innerText('#reportScope')).includes('Codex'))
  await page.close()
  console.log('PASS G5 '+lang+' status, due time, hold reason, keyboard, bulk selection, disable and member notice')
}

async function readPublished(browser){
  assert.equal(new URL(url).hostname,'127.0.0.1')
  const guest=await open(browser,'en')
  await guest.goto(url+'/public/dogfooding#/issues/'+visible)
  await guest.locator('#meta .autoTranslation').waitFor()
  assert.match(await guest.innerText('#issueHeading'),/Confirm publication/)
  assert.match(await guest.innerText('#info'),/Filter search results/)
  assert.doesNotMatch(await guest.innerText('#readingLabel'),/Reviewed/)
  await guest.press('#showOriginal','Enter')
  await guest.locator('#issueHeading').filter({hasText:'公開用の確認'}).waitFor()
  assert.equal(await guest.locator('#meta .autoTranslation').count(),0)
  await guest.close()
  const member=await open(browser,'en')
  await member.goto(url+'/projects'+project+'/issues/'+number)
  await member.fill('#key',manager)
  await member.press('#key','Enter')
  await member.locator('#issueTextStatus').filter({hasText:'AI translation'}).waitFor()
  assert.match(await member.innerText('#issueHeading'),/Confirm publication/)
  await member.close()
  console.log('PASS G5 durable AI attribution after disabling, public and member detail, switch to original')
}
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    if(guestURL)await external(browser)
    else{
      for(const lang of ['ja','en'])await management(browser,lang)
      await readPublished(browser)
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
