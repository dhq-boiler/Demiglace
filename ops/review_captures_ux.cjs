'use strict'
const fs=require('node:fs')
const assert=require('node:assert/strict')
const {chromium}=require('playwright-core')
const {captureRegion}=require('./capture_region.cjs')
const {port,key,reader,project,issue,mode,imagePath}=JSON.parse(fs.readFileSync(0,'utf8'))
assert.match(port,/^\d+$/)
const site='https://127.0.0.1:'+port
const errors=[]
async function view(browser,user,width,lang){
  const en=lang==='en'
  const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:960},locale:lang,
    colorScheme:en?'dark':'light',reducedMotion:en?'reduce':'no-preference'})
  p.setDefaultTimeout(10000)
  p.on('pageerror',e=>errors.push(e.message))
  p.on('request',r=>{if(/^https?:/.test(r.url())&&new URL(r.url()).origin!==site)errors.push('External request')})
  await p.addInitScript(l=>{if(window===window.top)localStorage.setItem('demiglace.language',l)},lang)
  await p.goto(site+'/projects/'+project+'/issues/'+issue)
  await p.fill('#key',user)
  await p.press('#key','Enter')
  await p.waitForSelector('#rechecks:not([hidden]) .reviewChecks li')
  return p
}
const check='#rechecks .reviewChecks li'
async function acquire(browser){
  const page=await view(browser,key,860,'ja')
  const box=page.locator('#issueHeading')
  const labels=['#'+issue+'　Synthetic note']
  assert.equal(await box.textContent(),labels[0])
  await box.evaluate(e=>{const n=document.createElement('span');n.textContent='fake-person@example.invalid';n.id='pii';e.append(n)})
  await assert.rejects(()=>captureRegion(page,box,labels),/Unapproved/)
  await page.locator('#pii').evaluate(e=>e.remove())
  await box.evaluate(e=>e.append(document.createElement('input')))
  await assert.rejects(()=>captureRegion(page,box,labels),/Unapproved/)
  await box.locator('input').evaluate(e=>e.remove())
  const capture=await captureRegion(page,box,labels)
  assert(new Set(Buffer.from(capture.pixels,'base64')).size>3)
  fs.writeFileSync(imagePath,JSON.stringify(capture),{flag:'wx'})
  await page.close()
}
async function proof(browser,lang,width){
  const en=lang==='en'
  const p=await view(browser,key,width,lang)
  const row=p.locator(check).first(),box=row.locator('.checkCapture')
  const toggle=row.locator('button[aria-controls]')
  await row.locator('summary').press('Enter')
  assert.equal(await p.locator('.checkCapture canvas').count(),0)
  await toggle.press('Space')
  await box.locator('canvas').waitFor()
  if(mode==='owner'){
    assert.match(await box.innerText(),en?/Revision 5 · Attempt 1/:/第5版 ・ 試行 1/)
    const source=JSON.parse(fs.readFileSync(imagePath,'utf8'))
    const drawn=await box.locator('canvas').evaluate(c=>{
      const rgb=c.getContext('2d').getImageData(0,0,c.width,c.height).data
      const bytes=new Uint8Array(c.width*c.height)
      for(let i=0;i<bytes.length;i++)bytes[i]=(rgb[i*4]&224)|((rgb[i*4+1]>>3)&28)|(rgb[i*4+2]>>6)
      return {width:c.width,height:c.height,pixels:btoa(Array.from(bytes,n=>String.fromCharCode(n)).join(''))}
    })
    assert(drawn.width===source.width&&drawn.height===source.height&&drawn.pixels===source.pixels)
    assert.equal(await box.locator('table').count(),0)
  }else{
    assert.match(await box.innerText(),en?/Revision 3 · Attempt 2/:/第3版 ・ 試行 2/)
    assert.equal(await box.locator('tbody tr').count(),1)
    assert.match(await box.innerText(),en?/Expected 1 · Actual 1/:/期待 1件　実際 1件/)
  }
  assert.equal(await box.locator('canvas').getAttribute('role'),'img')
  await box.locator('button').press('Enter')
  assert(await box.locator('.original').count())
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
  await box.locator('button').press('Enter')
  const second=p.locator(check).nth(1)
  await second.locator('summary').press('Enter')
  await second.locator('button[aria-controls]').press('Enter')
  if(mode==='owner'){
    await second.locator('tbody tr').waitFor()
    assert.match(await second.innerText(),en?/Revision 5 · Attempt 1/:/第5版 ・ 試行 1/)
    assert.match(await second.innerText(),en?/Expected 1 · Actual 1/:/期待 1件　実際 1件/)
    assert.deepEqual(await second.locator('tbody tr td').allTextContents(),['109','synced','5','true'])
  }else{
    await second.locator('.proofMismatch').waitFor()
    assert.match(await second.innerText(),en?/Expected 1 · Actual 0/:/期待 1件　実際 0件/)
  }
  assert.match(await p.locator(check).nth(2).textContent(),en?/No screenshot/:/未取得/)
  assert.deepEqual(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true)
  if(en)assert.equal(await box.evaluate(e=>getComputedStyle(e).animationName),'none')
  await row.scrollIntoViewIfNeeded()
  if(!process.env.DG_TEST_UUID)await p.screenshot({path:'artifacts/capture-'+lang+'.png',animations:'disabled'})
  await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')))
  assert.equal(await p.locator('.checkCapture canvas').count(),0)
  await p.route('**/proof/*',route=>route.fulfill({status:503,body:''}))
  await toggle.press('Enter')
  await box.getByText(en?/Unable to load/:/取得できません/).waitFor()
  await toggle.press('Enter')
  await p.unroute('**/proof/*')
  await toggle.press('Enter')
  await box.locator('canvas').waitFor()
  await p.close()
}
async function main(){
  const browser=await chromium.launch({channel:'chrome'})
  try{
    if(mode==='take')await acquire(browser)
    else if(mode==='view'||mode==='owner'){
      await proof(browser,'ja',1360)
      await proof(browser,'en',360)
      const p=await view(browser,reader,360,'en')
      assert.equal(await p.locator('.checkCapture').count(),0)
      assert.match(await p.locator(check).first().textContent(),/File access is required/)
    }else{
      const p=await view(browser,key,1000,'ja')
      await p.locator('#rechecks').getByRole('button',{name:'前の依頼'}).click()
      await p.waitForSelector('[aria-controls="review-proof-1-0"]',{state:'attached'})
      await p.locator(check+' summary').first().click()
      await p.locator('[aria-controls="review-proof-1-0"]').press('Enter')
      await p.locator('.checkCapture').getByText(/保存期限切れ/).waitFor()
      assert.equal(await p.locator('.checkCapture canvas').count(),0)
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
