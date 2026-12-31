const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {url,owner,google,azurePartial,googlePartial}=JSON.parse(require('fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
async function checkEnglishRates(browser){
  const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width:1360,height:950}})
  p.setDefaultTimeout(9000)
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  await p.addInitScript(()=>{
    localStorage.setItem('demiglace.language','en')
    localStorage.setItem('demiglace.theme','dark')
  })
  await p.goto(url+'/members.html#issues')
  await p.fill('#key',owner)
  await p.press('#key','Enter')
  await p.waitForSelector('#home:not([inert])')
  assert.deepEqual(await p.locator('#kitVariant optgroup').evaluateAll(xs=>xs.map(x=>x.label)),
    ['Recording','Recording and exception diagnostics','Offscreen rendering'])
  await p.click('#railNav .displayToggle')
  await p.click('#railNav a[data-page="cloud"]')
  await p.click('#publicRates>summary')
  await p.click('#readRates')
  const card=p.locator('#rateCatalogs article').filter({has:p.getByRole('heading',{name:'Google Cloud',exact:true})})
  await card.waitFor()
  assert.match(await card.innerText(),/Disk and external IPv4 charges are separate/)
  assert.equal(await card.locator('strong').innerText(),'1 missing')
  assert.doesNotMatch(await card.textContent(),/[ぁ-んア-ヶ一-鿿]/)
  for(const width of [1360,375]){
    await p.setViewportSize({width,height:width===375?790:950})
    await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
    for(const [label,unit] of [['e2-standard-2','hour'],['CPU','vCPU-hour'],['Memory','GiB-hour'],
        ['Windows license','vCPU-hour'],['Standard persistent disk','GiB-month'],['External IPv4','hour']]){
      const group=card.locator('details').filter({has:p.locator('summary').filter({hasText:label})})
      await group.locator('summary').press('Enter')
      const amount=group.locator('.rateLine').filter({hasText:'us-west1'}).locator('b')
      assert((await amount.innerText()).endsWith(' USD per '+unit))
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      if(label==='Windows license'){
        await p.setViewportSize({width,height:Math.ceil((await card.boundingBox()).height)+240})
        await card.evaluate(x=>x.scrollIntoView({block:'center',behavior:'instant'}))
        await card.screenshot({path:'artifacts/60-google-en-'+width+'.png',animations:'disabled'})
      }
      await group.locator('summary').press('Space')
    }
  }
  assert.deepEqual(errors,[])
  await p.close()
  console.log('PASS English rate units, Windows sample groups, narrow and wide dark layouts')
}

;(async()=>{
 const b=await chromium.launch({channel:'chrome'})
 try{
  const p=await b.newPage({ignoreHTTPSErrors:true,viewport:{width:1360,height:950}})
  p.setDefaultTimeout(9000)
  p.on('pageerror',error=>console.error(error.message))
  await p.goto(url+'/members.html#issues')
  await p.fill('#key',owner)
  await p.press('#key','Enter')
  await p.waitForSelector('#home:not([inert])')
  await p.click('#railNav .displayToggle')
  await p.click('#railNav a[data-page="cloud"]')
  await p.click('#publicRates>summary')
  await p.click('#readRates')
  await p.waitForSelector('#rateCatalogs article')
  for(const card of await p.locator('#rateCatalogs article').all()){
    const missing=await card.locator('.rateLine b').filter({hasText:'欠測'}).count()
    const expired=await card.locator('.rateLine small').filter({hasText:'期限切れ'}).count()
    const status=await card.locator('strong').textContent()
    if(missing)assert(status.includes('欠測 '+missing+' 件'))
    assert.equal(status.includes('期限切れ'),expired>0)
  }
  if(google || googlePartial){
    const card=p.locator('#rateCatalogs article').filter({has:p.getByRole('heading',{name:'Google Cloud',exact:true})})
    assert.equal(await card.locator('strong').textContent(),googlePartial?'欠測 1 件':'取得済み')
    assert((await card.innerText()).includes('ディスクと外部 IPv4 は別途加算'))
    assert.equal(await card.locator('summary').count(),6)
    for(const width of [1360,375]){
      await p.setViewportSize({width,height:width===375?760:950})
      await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
      const first=card.locator('summary').first()
      await first.focus()
      for(const [name,amount,code] of [
        ['e2-standard-2','0.172 USD / 時間',null],['CPU','0.02 USD / vCPU 時間',0],
        ['メモリ','0.005 USD / GiB 時間',1],['Windows ライセンス','0.046 USD / vCPU 時間',2],
        ['標準永続ディスク','0.0525 USD / GiB 月',3],['外部 IPv4','0.01 USD / 時間',4]
      ]){
        const group=card.locator('details').filter({has:p.locator('summary').filter({hasText:name})})
        const summary=group.locator('summary')
        if(code!==null){
          await p.keyboard.press('Tab')
          assert(await summary.evaluate(e=>document.activeElement===e))
          await p.waitForFunction(el=>{
            const b=el.getBoundingClientRect()
            return [b.top+1,b.bottom-1].every(y=>el.contains(document.elementFromPoint(b.x+b.width/2,y)))
          },await summary.elementHandle(),{timeout:1800})
        }
        await summary.press('Enter')
        const lines=group.locator('.rateLine')
        assert.equal(await lines.count(),4)
        const west=lines.filter({hasText:'us-west1'})
        assert.equal(await west.locator('b').innerText(),amount)
        assert.equal(await west.evaluate(e=>getComputedStyle(e).animationName),width===375?'none':'reveal')
        if(code===null)assert.equal(await lines.locator('small').count(),0)
        else assert.equal(await west.locator('small').innerText(),'料金 ID　TEST-0003-000'+code)
        if(googlePartial && (code===2 || code===null)){
          const expected=code===null?'試算不可':'欠測'
          assert.equal(await lines.filter({hasText:'asia-northeast1'}).locator('b').innerText(),expected)
          assert((await summary.innerText()).includes(expected))
        }
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        await summary.press('Space')
        assert.equal(await card.locator('details[open]').count(),0)
      }
      if(googlePartial){
        await card.locator('summary').filter({hasText:'Windows ライセンス'}).press('Enter')
        await p.setViewportSize({width,height:Math.ceil((await card.boundingBox()).height)+240})
        await card.evaluate(c=>c.scrollIntoView({block:'center',behavior:'instant'}))
        await card.screenshot({path:'artifacts/60-google-'+width+'.png',animations:'disabled'})
        await card.locator('details[open] summary').press('Enter')
      }
    }
    console.log('PASS Google Windows, CPU, RAM, disk and IPv4 units, IDs, keyboard and reduced motion, partial='+!!googlePartial)
    if(googlePartial){
      await checkEnglishRates(b)
      return
    }
  }
  if(azurePartial){
    const card=p.locator('#rateCatalogs article').filter({has:p.getByRole('heading',{name:'Azure',exact:true})})
    assert.equal(await card.locator('strong').textContent(),'欠測 1 件 ・ 期限切れ 1 件')
    for(const width of [1360,375]){
      await p.setViewportSize({width,height:width===375?760:950})
      await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
      const uncovered=element=>{
        const box=element.getBoundingClientRect()
        return [box.top+1,box.bottom-1].every(y=>element.contains(document.elementFromPoint(box.x+box.width/2,y)))
      }
      await card.locator('summary').filter({hasText:'Standard_D2s_v5'}).focus()
      for(const [name,region,reason,amount] of [['E10 LRS','japaneast','欠測','6.72 USD / 月'],
                                               ['固定 IPv4','japanwest','期限切れ','0.01 USD / 時間']]){
        const group=card.locator('details').filter({has:p.locator('summary').filter({hasText:name})})
        const summary=group.locator('summary')
        assert((await summary.textContent()).includes(reason))
        await p.keyboard.press('Tab')
        assert(await summary.evaluate(e=>document.activeElement===e))
        await p.waitForFunction(uncovered,await summary.elementHandle(),{timeout:1500}).catch(async error=>{
          console.error(width,name,await summary.evaluate(e=>({top:e.getBoundingClientRect().top,
            bottom:e.getBoundingClientRect().bottom,keyboard:e.matches(':focus-visible'),height:innerHeight})))
          throw error
        })
        await summary.press('Enter')
        const affected=group.locator('.rateLine').filter({hasText:region})
        await affected.waitFor({state:'visible'})
        assert((await affected.innerText()).includes(reason))
        assert((await group.locator('.rateLine').filter({hasText:'eastus'}).innerText()).includes(amount))
        assert.equal(await affected.evaluate(line=>getComputedStyle(line).animationName),width===375?'none':'reveal')
        await summary.press('Space')
        await summary.press('Enter')
        assert(await affected.isVisible())
      }
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      // The full card exceeds the usable mobile height below the sticky navigation.
      await p.setViewportSize({width,height:Math.ceil((await card.boundingBox()).height)+220})
      await card.evaluate(c=>c.scrollIntoView({block:'center',behavior:'instant'}))
      assert(await card.locator('h4').evaluate(uncovered))
      await card.screenshot({path:'artifacts/59-azure-'+width+'.png',animations:'disabled'})
      for(const summary of (await card.locator('details[open] summary').all()).reverse())await summary.press('Enter')
      assert.equal(await card.locator('details[open]').count(),0)
    }
    console.log('PASS Azure storage and IP status, units, keyboard toggles, desktop and reduced motion mobile')
    return
  }
  await p.locator('#rateCatalogs summary').filter({hasText:'Standard_D2s_v5'}).click()
  for(const width of [1360,375]){
    await p.setViewportSize({width,height:950})
    await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
    await p.locator('#rateCatalogs article').nth(1).scrollIntoViewIfNeeded()
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await p.screenshot({path:'artifacts/rates-'+width+'.png',animations:'disabled'})
  }
  console.log('PASS missing and expired labels in desktop and mobile layouts')
  for(const [field,value] of Object.entries({yenPerUsd:150,taxPercent:10,awsIp:.005,awsTransfer:.1,
    azureTransfer:.2,videoStorage:.01,other:.02,usedYen:0,count:2})){
    await p.fill('#referenceForm [name='+field+']',String(value))
  }
  let savedAt
  if(google)await p.fill('[name=gcpTransfer]','0')
  await p.click('#referenceForm button')
  await p.waitForSelector('#quoteOutput article')
  assert.equal(await p.locator('#quoteOutput article').count(),google?16:12)
  for(const sku of ['m6i.large','m7i.large'])
    assert.equal(await p.locator('#quoteOutput article h4').filter({hasText:sku}).count(),4)
  assert((await p.innerText('#quoteOutput')).includes('公開単価による参考試算'))
  await p.locator('#quoteOutput article summary').first().click()
  if(google){
    assert((await p.innerText('#quoteOutput h3')).includes('Google Cloud'))
    assert((await p.innerText('#quoteOutput')).includes('Windows × 2 vCPU'))
  }
  for(const width of [375,1360]){
    await p.setViewportSize({width,height:950})
    await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
    await p.locator('#quoteOutput').evaluate(x=>x.scrollIntoView({block:'start',behavior:'instant'}))
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await p.screenshot({path:'artifacts/yen-'+(google?'google-':'')+width+'.png',animations:'disabled'})
  }
  if(google){
    await p.check('#splitAi')
    await p.fill('#azureAi','0')
    // (0.172 / 2 + 0.02 + 0.03 + AI) * 330 versus Azure's 412.50 yen.
    await p.fill('#gcpAi','1')
    await p.click('#referenceForm button')
    await p.locator('#quoteOutput h3').filter({hasText:'Google Cloud'}).filter({hasText:'374.88'}).waitFor()
    await p.fill('#gcpAi','2')
    await p.click('#referenceForm button')
    await p.locator('#quoteOutput h3').filter({hasText:'Azure'}).filter({hasText:'412.5'}).waitFor()
    assert((await p.innerText('#quoteOutput')).includes('AWS 未入力（対象外） ・ Azure 0 USD ・ Google Cloud 2 USD'))
    for(const width of [375,1360]){
      await p.setViewportSize({width,height:950})
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    }
    const copyConditions=p.getByRole('button',{name:'条件をコピーして新規試算'})
    await copyConditions.click()
    assert.equal(await p.inputValue('#awsAi'),'')
    assert.equal(await p.inputValue('#azureAi'),'0')
    assert.equal(await p.inputValue('#gcpAi'),'2')
    assert(await p.isChecked('#splitAi'))
    await p.fill('[name=yenPerUsd]','150')
    await p.fill('[name=usedYen]','0')
    await p.uncheck('#splitAi')
    assert(await p.isHidden('#aiFees'))
    console.log('PASS company-specific AI fee changes winner, unknown label, mobile and desktop')
    const select=p.locator('#referenceSelection')
    assert.equal(await select.locator('option').count(),16)
    await p.click('#referenceTiming summary')
    await p.fill('#gcpMinutes','15')
    await p.fill('#gcpUpper','10')
    assert(!(await p.locator('#gcpUpper').evaluate(field=>field.validity.valid)))
    await p.fill('#gcpUpper','30')
    await p.selectOption('#priority1','gcp-us-west1')
    await p.selectOption('#priority2','gcp-us-west1')
    assert(!(await p.locator('#priority2').evaluate(field=>field.validity.valid)))
    await p.selectOption('#priority2','aws')
    await p.click('#referenceForm button')
    await p.locator('#quoteOutput .quoteBest h4').filter({hasText:'us-west1'}).waitFor()
    const text=await p.innerText('#quoteOutput')
    assert(text.includes('設定した優先順') && text.includes('上限総額 44.88 円'),text)
    assert((await p.innerText('#quoteOutput .quoteBest')).includes('必要な予算 46 円（1回ごとに円単位で切り上げ）'),text)
    for(const width of [375,1360]){
      await p.setViewportSize({width,height:950})
      await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
      await p.locator('#referenceTiming').evaluate(x=>x.scrollIntoView({block:'start',behavior:'instant'}))
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await p.screenshot({path:'artifacts/yen-timing-'+width+'.png',animations:'disabled'})
    }
    console.log('PASS timing fields, validation, ranked choice and upper total on desktop and mobile')
    const budget=p.locator('#referenceForm [name=deadlineMinutes]')
    await budget.fill('301')
    assert(!(await budget.evaluate(x=>x.validity.valid)))
    await budget.fill('59')
    await p.click('#referenceForm button')
    await p.locator('#quoteOutput article').filter({hasText:'上限 30分 × 2回 ＝ 60分（制限 59分）'}).first().waitFor()
    assert.equal(await p.locator('#quoteOutput .quoteBest').count(),0)
    await p.fill('#gcpUpper','20')
    await budget.fill('40')
    await p.click('#referenceForm button')
    await p.locator('#quoteOutput .quoteBest h4').filter({hasText:'us-west1'}).waitFor()
    assert((await p.innerText('#quoteOutput')).includes('全試行の制限時間 40分 ／ 選定候補の上限 20分 × 2回 ＝ 40分'))
    for(const width of [375,1360]){
      await p.setViewportSize({width,height:950})
      await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
      await budget.scrollIntoViewIfNeeded()
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await p.screenshot({path:'artifacts/total-deadline-'+width+'.png'})
    }
    const quote=p.locator('#quoteOutput')
    const initial=await quote.getAttribute('data-quote')
    await copyConditions.click()
    assert.equal(await budget.inputValue(),'40')
    assert.equal(await p.inputValue('#gcpUpper'),'20')
    assert.equal(await p.inputValue('#priority1'),'gcp-us-west1')
    assert.equal(await p.inputValue('#priority2'),'aws')
    await p.fill('[name=yenPerUsd]','150')
    await p.fill('[name=usedYen]','0')
    await p.click('#quoteHistory')
    await p.locator('#quoteArchive button').last().click()
    await quote.getByText(/全試行の制限時間 40分/).waitFor()
    await quote.getByRole('button',{name:'同じ期限で単価を再比較'}).click()
    await quote.getByText(/再比較時の残り時間/).waitFor()
    assert.notEqual(await quote.getAttribute('data-quote'),initial)
    assert.equal(await quote.locator('.quoteBest').count(),0)
    await quote.getByRole('button',{name:'再見積の元を開く'}).click()
    await quote.locator('.quoteBest h4').filter({hasText:'us-west1'}).waitFor()
    assert.equal(await quote.getAttribute('data-quote'),initial)
    console.log('PASS public re-price keeps deadline, excludes late offers and returns to original')
    console.log('PASS time limit, empty result and exact fit at 375px and 1360px')
    await budget.fill('')
    await p.fill('#gcpMinutes','')
    await p.fill('#gcpUpper','')
    await p.selectOption('#priority1','')
    await p.selectOption('#priority2','')
    await select.selectOption('gcp-us-west1')
    for(const name of ['awsIp','awsTransfer','azureTransfer'])await p.fill('[name='+name+']','')
    await p.click('#referenceForm button')
    await p.locator('#quoteOutput .quoteBest h4').filter({hasText:'us-west1'}).waitFor()
    assert.equal(await p.locator('#quoteOutput .scopeDifference').count(),0)
    await select.selectOption('gcp')
    await p.fill('[name=gcpTransfer]','')
    await p.click('#referenceForm button')
    await p.getByText('指定範囲で選べる候補がありません',{exact:true}).waitFor()
    assert.equal(await p.locator('#quoteOutput .quoteBest').count(),0)
    await p.fill('[name=gcpTransfer]','0')
    await select.selectOption('azure-japanwest')
    await p.fill('[name=azureTransfer]','.2')
    const [saved]=await Promise.all([
      p.waitForResponse(r=>r.url().endsWith('/cloud/reference-quotes') && r.request().method()==='POST'),
      p.click('#referenceForm button')
    ])
    savedAt=Date.parse((await saved.json()).at)
    await p.locator('#quoteOutput .quoteBest h4').filter({hasText:'japanwest'}).waitFor()
    assert((await p.textContent('#quoteOutput .scopeDifference')).includes('Google Cloud'))
    assert(!(await p.innerText('#quoteOutput')).includes('比較上の最安'))
    for(const width of [1360,375]){
      await p.setViewportSize({width,height:950})
      await p.emulateMedia({reducedMotion:width===375?'reduce':'no-preference'})
      await p.locator('#quoteOutput').evaluate(x=>x.scrollIntoView({block:'start',behavior:'instant'}))
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await p.screenshot({path:'artifacts/yen-scope-'+width+'.png',animations:'disabled'})
    }
    console.log('PASS manual selection, no silent fallback, cross-provider premium and mobile layout')
  }
  const result=await p.textContent('#quoteOutput h3')
  const expiry=p.locator('#quoteOutput .priceDeadline')
  if(google){
    assert((await expiry.innerText()).includes('単価・為替の期限'))
    await p.clock.setFixedTime(new Date(savedAt+16*60000))
  }
  await p.reload()
  await p.click('#quoteHistory')
  await p.locator('#quoteArchive button').last().click()
  await p.waitForSelector('#quoteOutput h3')
  assert.equal(await p.textContent('#quoteOutput h3'),result)
  if(google){
    assert((await expiry.innerText()).includes('期限切れ'))
    assert.equal(await p.locator('#quoteOutput .requiresFreshQuote').count(),0)
    assert(await p.locator('#quoteOutput .quoteBest summary').isVisible())
    console.log('PASS reference price expired on reopen, original selection and details preserved')
  }
  const copy=p.getByRole('button',{name:'条件をコピーして新規試算'})
  const savedId=await p.getAttribute('#quoteOutput','data-quote')
  await copy.click()
  assert(await p.isVisible('#referenceCopy'))
  assert.equal(await p.inputValue('[name=yenPerUsd]'),'')
  assert.equal(await p.inputValue('[name=usedYen]'),'')
  assert.equal(await p.inputValue('#referenceSelection'),google?'azure-japanwest':'')
  assert(await p.evaluate(()=>document.activeElement.name==='yenPerUsd'&&!document.querySelector('#referenceForm').checkValidity()))
  await p.fill('[name=yenPerUsd]','170')
  await p.click('#quoteHistory')
  await p.locator('#quoteArchive button').last().click()
  await copy.waitFor()
  p.once('dialog',d=>d.dismiss())
  await copy.click()
  assert.equal(await p.inputValue('[name=yenPerUsd]'),'170')
  assert.equal(await p.getAttribute('#quoteOutput','data-quote'),savedId)
  assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  console.log('PASS fresh quote copy preserves scope, requires new FX and monthly spend, protects draft and history')
  console.log('PASS public comparison and saved result after reload',result)
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
