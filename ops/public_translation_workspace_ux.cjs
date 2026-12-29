'use strict'
const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,project,owner,phase,warning,number}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')

async function exercise(browser,lang,width){
  const ja=lang==='ja'
  const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:780},
    colorScheme:ja?'light':'dark',reducedMotion:ja?'no-preference':'reduce'})
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.setDefaultTimeout(9000)
  await page.addInitScript(l=>localStorage.setItem('demiglace.language',l),lang)
  const fit=async selector=>assert(await page.locator(selector).evaluate(e=>e.scrollWidth<=e.clientWidth+1))
  const exact=async (selector,text)=>assert.equal(await page.locator(selector).innerText(),text)
  const contains=async (selector,text)=>assert((await page.locator(selector).innerText()).includes(text),selector+' '+text)
  if(phase==='read'){
    await page.goto(url+'/public-projects')
    await exact('.dirCard strong',ja?'公開テスト':'Public test')
    await page.click('.dirCard')
    await exact('#heading',ja?'公開テスト':'Public test')
    const state=ja?'確認作業中':'Checking'
    const route=url+'/public/dogfooding#/'
    for(const view of ['issues','board','flow']){
      await page.goto(route+view)
      const selector=view==='flow'?'#diagram':'#issues'
      await page.waitForSelector(selector+':visible')
      await contains(selector,state)
      await fit('html')
    }
    await page.goto(route+'issues/'+number+'/timeline')
    await page.waitForSelector('#entries:visible')
    await contains('#entries',state)
    await contains('#entries',ja?'残すコメント':'Keep this comment')
    await contains('#entries',ja?'管理者としてのメニュー':'Admin menu')
    await contains('#entries',ja?'検証をスキップしないでください':'Keep verification enabled.')
    await fit('html')
    if(!ja){
      assert(!/[\u3040-\u30ff\u3400-\u9fff]/.test(await page.locator('#entries').innerText()))
      await exact('#entries strong:text-is("comment")','comment')
      await page.locator('#showOriginal').press('Enter')
      await exact('#heading','公開テスト')
      await contains('#entries','確認作業中')
      await contains('#entries','残すコメント')
      await page.locator('#showOriginal').press('Enter')
      await contains('#entries','Keep this comment')
      await page.reload()
      await contains('#entries','Keep this comment')
    }
  }else{
    await page.goto(url+'/projects'+project+'/issues')
    await page.fill('#key',owner)
    await page.press('#key','Enter')
    await page.click('#guestLocales')
    const desk=page.locator('#localeDesk')
    const all=desk.locator('#localeSelectAll')
    await all.waitFor()
    if(phase==='local'){
      await desk.locator('[data-key="'+warning+'"] button').press('Enter')
      const field=desk.locator('textarea')
      const save=desk.locator('.localeDraft button')
      await field.fill('https://private.test')
      await save.press('Enter')
      await desk.getByText(/安全検査に通りません|did not pass safety/).waitFor()
      assert.equal(await field.inputValue(),'https://private.test')
      await fit('.localeBody')
      if(!ja){
        await field.fill('Admin menu')
        await save.press('Enter')
        await desk.getByText('Draft saved for review.').waitFor()
      }
    }else{
      await all.press('Space')
      await fit('#localeDesk')
      await fit('.localeBody')
      assert.equal(await desk.locator('.localeItem input:checked').count(),7)
      await contains('.localeReview',ja?'コメント 4件':'Comments: 4')
      await contains('.localeReview',ja?'名称 2件':'Names: 2')
      await contains('.localeReview',ja?'外部送信なし 3件':'Includes 3 local drafts')
      let confirm
      page.once('dialog',async d=>{confirm=d.message();if(ja)await d.dismiss();else await d.accept()})
      await desk.locator('#localePublish').press('Enter')
      assert.match(confirm,ja?/コメント 4件.*名称 2件/:/Comments: 4.*Names: 2/)
      if(!ja)await desk.getByText('Translations published: 7').waitFor()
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
