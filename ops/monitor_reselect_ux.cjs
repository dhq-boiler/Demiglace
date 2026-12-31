const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,owner,refresh,trial,auditor,held,approve,warning,preflight}=JSON.parse(require('fs').readFileSync(0,'utf8'))
assert(Number.isInteger(port))
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    for(const width of (held||preflight==='expires')?[1360]:[1360,375]){
      const mobile=width===375
      const resourceWarning=warning==='残存資源を検出'
      const english=resourceWarning&&mobile
      const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:900},
        reducedMotion:mobile?'reduce':'no-preference'})
      p.setDefaultTimeout(9000)
      const errors=[]
      p.on('pageerror',e=>errors.push(e.message))
      if(english)await p.addInitScript(()=>localStorage.setItem('demiglace.language','en'))
      await p.goto('https://127.0.0.1:'+port+'/members.html#issues')
      await p.fill('#key',mobile&&!approve&&!resourceWarning?auditor:owner)
      await p.press('#key','Enter')
      await p.waitForSelector('#home:not([inert])')
      const budget=async()=>{
        if(mobile)await p.click('#menuToggle')
        if(await p.isVisible('#railNav .displayToggle[aria-expanded=false]'))await p.click('#railNav .displayToggle')
        const response=p.waitForResponse(r=>r.url().endsWith('/cloud/rehearsals/history?withRecovery=true'))
        await p.click('#railNav a[data-page="trialBudget"]')
        const data=await (await response).json()
        await p.waitForSelector('#budgetHistory article')
        const attempts=await p.locator('#budgetHistory article').evaluateAll(rows=>rows.map(row=>row.dataset.attempt))
        assert.deepEqual(attempts,data.items.map(item=>item.trial.attempt).reverse())
        assert.equal(new Set(attempts).size,attempts.length)
      }
      const output=p.locator('#quoteOutput')
      if(approve){
        await budget()
        const active=p.locator('#budgetHistory article').last()
        const label=mobile?'確認済みの再見積を開く':'模擬送信の条件を確認する'
        await active.getByText(label).waitFor()
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        await active.screenshot({path:'artifacts/confirmation-target-'+width+'.png'})
        await active.getByText(label).click()
        const box=output.locator('.capacityNotice')
        await box.waitFor()
        assert((await box.innerText()).includes(approve))
        assert((await box.innerText()).includes('実際のVM起動や課金は許可されません'))
        if(mobile){
          await box.getByText('確認を撤回する').click()
          await box.getByText('模擬送信の確認待ち',{exact:false}).waitFor()
        }
        const confirm=box.getByText('この条件で模擬送信を認める')
        assert(await confirm.evaluate(x=>x.classList.contains('requiresFreshQuote')&&!x.disabled))
        assert((await output.locator('.priceDeadline').innerText()).includes('操作期限'))
        await confirm.click()
        await box.getByText('確認を撤回する').waitFor()
        assert.equal(await output.locator('.requiresFreshQuote').count(),0)
        assert(await box.getByText('確認を撤回する').isEnabled())
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        await box.screenshot({path:'artifacts/consent-'+width+'.png'})
        assert.deepEqual(errors,[])
        console.log('PASS simulated confirmation',width)
        await p.close()
        continue
      }
      const row=p.locator('[data-attempt="'+(held||trial.attempt)+'"]')
      if(preflight){
        await budget()
        const observation=row.locator('.trialObservation')
        await observation.waitFor()
        const text=await observation.innerText()
        for(const label of ['作成権限','照会権限','削除権限','作業時間','回収時間','上限時間','日本時間'])
          assert(text.includes(label),text)
        const motion=await observation.evaluate(el=>getComputedStyle(el).transitionDuration)
        assert.equal(motion==='0s',mobile)
        const create=observation.getByRole('button',{name:'代替見積を作成'})
        const saved=observation.getByRole('button',{name:'代替見積を開く'})
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        assert.equal(await row.getByText('予約を取り消す').count(),mobile?0:1)
        if(!mobile && ['capacity','permission'].includes(preflight)){
          assert.equal(await row.getByText('観測対象の見積を開く').count(),0)
          assert.equal(await row.getByText(/模擬送信の条件を確認する|確認済みの再見積を開く/).count(),1)
        }
        await row.screenshot({path:'artifacts/57-'+preflight+'-'+width+'.png',animations:'disabled'})
        if(preflight==='capacity'){
          assert(text.includes('空き台数なし'))
          if(mobile){
            assert.equal(await create.count(),0)
            await saved.click()
          }else{
            const req=p.waitForRequest(r=>r.url().endsWith('/capacity-quote'))
            await create.click()
            const data=(await req).postDataJSON()
            assert.deepEqual(Object.keys(data).sort(),['observationId','refresh'])
            assert(data.observationId)
          }
          await output.locator('.capacityNotice').waitFor()
          assert((await output.locator('h3').innerText()).includes('AWS'))
          const comparison=await output.innerText()
          assert(comparison.includes('予約先は変わりません'))
          assert(comparison.includes('初回見積で対象外') && comparison.includes('初回見積から機種構成が変更されています'))
          assert.equal(await output.getByText('模擬予約する').count(),0)
        }else if(preflight==='expires'){
          assert(text.includes('割当枠の残りなし')&&await create.isEnabled())
          await observation.getByText(/有効期限が切れました/).waitFor({timeout:17000})
          assert(await create.isDisabled())
        }else{
          const expected={permission:'削除権限なし',unknown:'未確認の項目あり',
            'recovery-window':'作業と回収で 601 秒（上限 600 秒）'}
          assert(text.includes(expected[preflight])&&text.includes('送信を保留中'),text)
          assert.equal(await create.count(),0)
          assert.equal(await saved.count(),0)
        }
        assert.deepEqual(errors,[])
        console.log('PASS monitor observation',preflight,width)
        await p.close()
        continue
      }
      if(warning){
        await budget()
        const text=await row.locator('.trialInterruption').innerText()
        const expected=english?'Remaining resources detected':warning
        assert(text.includes(expected)&&text.includes(english?'(JST)':'日本時間'))
        if(resourceWarning){
          assert(text.includes(english?'Disk':'ディスク'))
          assert(!text.includes(english?'Cleanup failed':'回収に失敗'))
        }else assert(!text.includes('ディスク'))
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        const capture=resourceWarning?'65-resources-':'57-interruption-'
        await row.screenshot({path:'artifacts/'+capture+width+'.png',animations:'disabled'})
        if(resourceWarning){
          if(mobile)await p.click('#menuToggle')
          await p.click('#railNav a[data-page="inbox"]')
          const notice=p.locator('#notices').getByText(expected,{exact:false})
          await notice.waitFor()
          const message=await notice.innerText()
          assert(message.includes(english?'Cloud test environment':'クラウド試験環境'))
          assert(message.includes(english?' / Attempt ':' ／ 試行 '))
          assert(!message.includes('AWS'))
          assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
          await notice.screenshot({path:'artifacts/65-notice-'+width+'.png',animations:'disabled'})
        }
        console.log('PASS latest monitoring interruption',warning,width)
        await p.close()
        continue
      }
      if(held){
        await budget()
        assert((await row.innerText()).includes('専用の実行クライアント'))
        assert.equal(await row.getByText('同じ模擬単価で再計算して送信を記録').count(),0)
        assert(await row.getByText('予約を取り消す').isVisible())
        await p.close()
        console.log('PASS held monitored trial requires independent client, cancellation available')
        continue
      }
      for(const [label,id] of [['初回',trial.initialQuote],['切替時',trial.quote],['送信時',trial.refresh]]){
        await budget()
        await row.locator('summary').click()
        assert((await row.innerText()).includes(trial.replaces))
        assert((await row.locator('details .trialObservation').innerText()).includes('観測時点で条件を充足'))
        assert.equal(await row.getByRole('button',{name:'代替見積を作成'}).count(),0)
        assert.equal(await row.locator('.quoteChecks button').count(),0)
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        if(label==='初回')await row.screenshot({path:'artifacts/monitor-history-'+width+'.png'})
        const res=p.waitForResponse(r=>r.url().endsWith('/cloud/quotes/'+id+'?withTrial=true'))
        await row.getByText(label+'の見積を見る').click()
        assert.equal((await res).status(),200)
        await output.waitFor()
        await output.getByText('再予約できません。').waitFor()
        assert.equal(await output.getByText('模擬予約する').count(),0)
      }
      console.log('PASS initial, switched and submitted quotes',mobile?'auditor':'operator')
      for(const [index,reason,counts] of [[0,'割当枠不足','空き 1 台 ／ 割当枠の残り 0 台'],
                                         [1,'空き不足','空き 0 台 ／ 割当枠の残り 1 台']]){
        await p.click('#quoteHistory')
        await p.locator('#quoteArchive button').filter({hasText:'監視による再見積'}).nth(-1-index).click()
        const notice=output.locator('.capacityNotice')
        await notice.waitFor()
        const text=await notice.innerText()
        assert(text.includes('AWS') && text.includes(reason) && text.includes(counts),text)
        assert(text.includes('日本時間') && !text.includes('Invalid Date'))
        assert((await output.locator('h3').innerText()).includes('Google Cloud'))
        assert.equal(await output.getByText('模擬予約する').count(),0)
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
        if(mobile)assert.equal(await output.evaluate(x=>getComputedStyle(x).animationName),'none')
        if(!index)await notice.screenshot({path:'artifacts/monitor-quote-'+width+'.png'})
        const response=p.waitForResponse(r=>r.url().endsWith('/cloud/quotes/'+refresh+'?withTrial=true'))
        await notice.getByText('観測対象の見積を開く').click()
        assert.equal((await response).status(),200)
        await notice.waitFor({state:'detached'})
        assert((await output.locator('h3').innerText()).includes('AWS'))
      }
      assert.deepEqual(errors,[])
      console.log('PASS monitor quote history, exclusion and source',width)
      await p.close()
    }
  }finally{await browser.close()}
})()
