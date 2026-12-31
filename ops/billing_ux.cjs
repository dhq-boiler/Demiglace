const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,owner,audit}=JSON.parse(require('fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  for(const mobile of [false,true]){
   const width=mobile?375:1360
   const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:930},reducedMotion:mobile?'reduce':'no-preference'})
   p.setDefaultTimeout(9000)
   const posts=[]
   p.on('request',r=>{if(r.url().endsWith('/billing'))posts.push(r.postData())})
   await p.goto(url+'/members.html#issues')
   await p.fill('#key',mobile?audit:owner)
   await p.press('#key','Enter')
   await p.waitForSelector('#home:not([inert])')
   if(mobile)await p.click('#menuToggle')
   await p.click('#railNav .displayToggle')
   await p.click('#railNav a[data-page="cloud"]')
   await p.click('#quoteHistory')
   await p.locator('#quoteArchive button').last().click()
   const panel=p.locator('#quoteOutput .billing')
   await panel.locator(':scope > summary').click()
   if(mobile){
    assert.equal(await panel.locator('form').count(),0)
    await panel.getByText('前の版を見る').click()
    await panel.getByText('旧版 ・ 第1版').waitFor()
    await panel.getByText('最新版に戻る').click()
   }else{
    await panel.getByLabel('対象分の請求額').fill('1012.25')
    await panel.getByLabel('請求外の費用').fill('0')
    await panel.locator('form input[type=file]').setInputFiles({name:'private-name.txt',mimeType:'text/plain',buffer:Buffer.from('invoice fixture')})
    await panel.getByText('訂正版を保存').click()
   }
   await panel.getByText('最新版 ・ 第2版').waitFor()
   if(mobile){
    await panel.getByText('照合記録',{exact:true}).click()
    const file=panel.getByLabel('手元のファイルと比較')
    const requests=[]
    p.on('request',r=>requests.push(r.url()))
    for(const [data,text] of [['','空でない'],['other','一致しません'],['invoice fixture','一致しました']]){
      await file.setInputFiles({name:'copy.txt',mimeType:'text/plain',buffer:Buffer.from(data)})
      await panel.getByRole('status').filter({hasText:text}).waitFor()
    }
    assert.deepEqual(requests,[])
   }
   assert((await panel.innerText()).includes('+12.25 円'))
   assert((await panel.innerText()).includes('上限見積 1,000 円 を超過'))
   assert.equal(posts.length,mobile?0:1)
   assert(!/private-name|invoice fixture/.test(posts.join('')))
   assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   await panel.evaluate(e=>e.scrollIntoView({block:'start',behavior:'instant'}))
   await panel.screenshot({path:'artifacts/billing-'+width+'.png',animations:'disabled'})
   console.log('PASS billing UI',width,mobile?'auditor':'manager')
   if(!await p.locator('#quoteArchive').isVisible())await p.click('#quoteHistory')
   await p.route('**/cloud/quotes?before=*',route=>route.fulfill({status:409}))
   await p.getByText('さらに前の見積',{exact:true}).click()
   await p.locator('#message').filter({hasText:'見積履歴と監査記録が一致しない'}).waitFor()
   assert.equal(await p.locator('#quoteArchive button').count(),0)
   assert(!await p.locator('#quoteArchive').isVisible())
   await p.click('#quoteHistory')
   await p.locator('#quoteArchive button').last().waitFor()
   console.log('PASS quote history conflict and reopen',width)
   await p.close()
  }
 }finally{await browser.close()}
})()
