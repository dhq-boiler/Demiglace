'use strict'
const { chromium }=require('playwright-core')
const assert=require('node:assert/strict')
const {port,project,other,owner,pm,reader,history,expectedUnread}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const root='https://127.0.0.1:'+port+'/projects/',base=root+project
const noticeUrl='**/api/projects/'+project+'/documents/notifications'
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  const errors=[]
  async function login(key,path,narrow=false){
    const p=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width:narrow?360:1340,height:870},
      reducedMotion:narrow?'reduce':'no-preference'})
    p.setDefaultTimeout(9000)
    p.on('pageerror',e=>errors.push(e.message))
    await p.addInitScript(en=>{
      if(top===window){
        localStorage.setItem('demiglace.language',en?'en':'ja')
        localStorage.setItem('demiglace.theme',en?'dark':'light')
      }
    },narrow)
    await p.goto(base+path)
    await p.fill('#key',key)
    await p.press('#key','Enter')
    await p.waitForSelector('#home:not([inert])')
    return p
  }
  async function shot(p,label){
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    if(process.env.DG_NOTICE_SHOT)await p.screenshot({path:'artifacts/180-'+label+'.png',animations:'disabled'})
  }
  async function checkQueue(narrow){
    const page=await login(owner,'/judges/',narrow)
    const tile=page.locator('#waitingLink')
    const link=page.locator('.documentTask a')
    const selected=page.locator('#decisionHistory #wordmarkRequest')
    const stamp='2026-12-20T06:00:00Z'
    let extra=false
    await page.route('**/api/projects/'+project+'/dashboard',async route=>{
      const response=await route.fetch()
      const json=await response.json()
      json.wordmark={sequence:'1',stale:false,choice:{
        id:'previous',number:79,revision:3,name:'owner',option:'choice1',requested:stamp,decided:stamp,
        prompt:{title:narrow?'Feature name':'機能名の選定',guidance:'OLD-GUIDANCE',options:[
          {label:narrow?'Compliance check':'要件適合チェック',description:'Option A'},{label:'Other',description:'Option B'}]}
      }}
      if(extra)json.items.push({id:'blocked',number:'2',kind:'blocked',actionable:false,title:'Queued work',
        basis:'approval_invalid',impact:'Review',options:'Hold',due:stamp})
      await route.fulfill({response,json})
    })
    const refresh=async()=>{
      await page.click('#decisionRefresh')
      await page.waitForSelector('#home:not([inert])')
      await selected.waitFor()
    }
    await refresh()
    const url=base+'/basic-design#history/3'
    assert.equal(await tile.evaluate(a=>a.href),url)
    assert.equal(await link.evaluate(a=>a.href),url)
    assert.equal(await page.textContent('#waitingCount'),narrow?'1 item':'1件')
    assert.match(await tile.innerText(),narrow?/Open proposal 3/:/文書発議 第3号を開く/)
    assert.doesNotMatch(await selected.innerText(),/OLD-GUIDANCE/)
    assert.match(await selected.innerText(),narrow?/Compliance check/:/要件適合チェック/)
    assert.equal(await selected.locator('a').evaluate(a=>a.href),base+'/judges/1')
    assert(await link.evaluate(a=>a.getBoundingClientRect().bottom<document.querySelector('#decisionHistory').getBoundingClientRect().top))
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    if(narrow)assert.equal(await tile.evaluate(a=>getComputedStyle(a).transitionDuration),'0s')
    if(process.env.DG_NOTICE_SHOT)await page.locator('#decisions').screenshot({path:'artifacts/183-'+(narrow?'en':'ja')+'.png',animations:'disabled'})
    extra=true
    await refresh()
    await page.waitForSelector('.decisionCard')
    assert.equal(await page.textContent('#waitingCount'),narrow?'2 items':'2件')
    assert.equal(await tile.getAttribute('href'),'#pendingDecisions')
    await tile.press('Enter')
    assert.equal(await page.evaluate(()=>document.activeElement.id),'pendingDecisions')
    assert.equal(page.url(),base+'/judges/')
    await page.check('#decisionMine')
    assert.equal(await page.locator('.decisionCard').count(),0)
    assert.equal(await page.textContent('#railNav .decisionBadge'),'2')
    assert.equal(await page.textContent('#waitingCount'),narrow?'1 item':'1件')
    assert.equal(await tile.evaluate(a=>a.href),url)
    const start=await page.evaluate(()=>performance.timeOrigin)
    await tile.press('Enter')
    await page.waitForURL(url)
    await page.waitForSelector('#basicDoc .docVote button.primary')
    assert.equal(await page.evaluate(()=>performance.timeOrigin),start)
    const comparisons=page.locator('#basicDoc .docReview details:has(.docCompare)')
    assert.equal(await comparisons.count(),3)
    for(const comparison of await comparisons.all()){
      await comparison.locator('summary').press('Enter')
      await comparison.locator('.diffHunk[aria-current="true"]').waitFor()
      assert(await comparison.locator('.diffHunk .minus').count())
      assert(await comparison.locator('.diffHunk .plus').count())
    }
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await page.goBack()
    await link.waitFor()
    assert(await page.isChecked('#decisionMine'))
    await page.close()
  }
  const rail=id=>'#railNav a[data-page="'+id+'"]'
  const mark=async (p,button)=>{
    const saved=p.waitForResponse(r=>r.url().endsWith('/notifications/read')&&r.request().method()==='POST')
    await p.locator(button).press('Enter')
    assert.equal((await saved).status(),204)
    await p.waitForFunction(()=>document.querySelector('#railNav .unread').textContent==='')
  }
  try{
    if(history){
      const p=await login(owner,'/notifications')
      const results=p.locator('#documentNotices [data-proposal]')
      await results.last().waitFor()
      assert.deepEqual((await results.evaluateAll(rows=>rows.map(x=>Number(x.dataset.proposal)))).slice(-4),[3,4,5,6])
      const original=p.locator('#documentNotices [data-proposal="4"]')
      assert.match(await original.innerText(),/差し替え済み/)
      await shot(p,'results')
      await original.locator('a').click()
      await p.waitForURL(base+'/basic-design#history/4')
      await p.waitForSelector('#basicDoc .docState:text("差し替え済み")')
      assert.equal(await p.locator('#basicDoc .docVote button').count(),0)
      await p.reload()
      await p.waitForSelector('#basicDoc .docState:text("差し替え済み")')
      await p.locator('#basicDoc .docHistory button').last().click()
      await p.waitForSelector('#basicDoc .docState:text("却下")')
      assert.deepEqual(errors,[])
      console.log('PASS G5 outcomes in order, pinned links open the superseded proposal rather than the latest one')
      return
    }
    await checkQueue(false)
    await checkQueue(true)
    console.log('PASS G5 single proposal shortcut, multiple decisions, filtered counts and separate completed history at 1340/360px')
    const p=await login(owner,'/judges/')
    await p.locator('.documentTask[data-proposal="3"]').waitFor()
    assert.equal(await p.textContent('#waitingCount'),'1件')
    assert.equal(await p.textContent('#railNav .decisionBadge'),'1')
    assert.match(await p.innerText('.documentTask'),/PM・PO 承認待ち/)
    assert(!await p.isVisible('.decisionEmpty'))
    await p.check('#decisionMine')
    assert.equal(await p.locator('.documentTask:visible').count(),1)
    assert(!await p.isVisible('.decisionEmpty'))
    await shot(p,'judges')
    await p.click('#projectOverview')
    assert.match(await p.textContent('.proposalCount'),/1件/)
    await p.click(rail('inbox'))
    await p.waitForSelector('#documentNotices [data-proposal="3"] .proposalUnread')
    assert.match(await p.innerText('#documentNotices'),/文書発議 第3号/)
    assert.equal(await p.locator('#documentNotices [data-proposal="3"]').count(),1)
    assert.equal(await p.locator('#documentNotices .proposalCard').last().evaluate(x=>getComputedStyle(x).animationName),'reveal')
    await shot(p,'inbox')
    const readApi='**/api/projects/'+project+'/notifications/read'
    for(const [status,reason] of [[409,'通知が更新されました'],[403,'既読にできませんでした']]){
      await p.route(readApi,route=>route.fulfill({status}))
      await p.click('#readAll')
      await p.locator('#notice').filter({hasText:reason}).waitFor()
      assert.equal(await p.textContent('#railNav .unread'),String(expectedUnread))
      assert.equal(await p.locator('#documentNotices .proposalUnread:visible').count(),expectedUnread)
      await p.unroute(readApi)
    }
    await mark(p,'#readAll')
    await p.click(rail('decisions'))
    await p.locator('.documentTask a').waitFor()
    assert.equal(await p.textContent('#waitingCount'),'1件')
    assert(!await p.isVisible('.decisionEmpty'))
    const start=await p.evaluate(()=>performance.timeOrigin)
    await p.locator('.documentTask a').press('Enter')
    await p.waitForURL(base+'/basic-design#history/3')
    await p.waitForSelector('#basicDoc .docState:text("承認待ち")')
    assert.equal(await p.evaluate(()=>performance.timeOrigin),start)
    assert.equal(await p.locator('#basicDoc .docVote button.primary').count(),2)
    await p.goBack()
    await p.waitForSelector('.documentTask a')
    assert(await p.isChecked('#decisionMine'))
    await p.goForward()
    await p.waitForSelector('#basicDoc .docState:text("承認待ち")')
    await p.reload()
    await p.waitForSelector('#basicDoc .docState:text("承認待ち")')
    assert.equal(await p.textContent('#railNav .unread'),'')
    console.log('PASS G5 dual-role dashboard and overview count once, read-all leaves action and link intact after reload')

    const m=await login(pm,'/notifications',true)
    await m.waitForSelector('#readerNotices [data-proposal="3"]')
    assert.equal(await m.textContent('#viewHint'),expectedUnread+' unread')
    const card=m.locator('#readerNotices [data-proposal="3"]')
    assert.match(await card.innerText(),/as PM\./)
    assert(!/[\u3040-\u30ff]/.test(await card.innerText()))
    assert.equal(await card.evaluate(x=>getComputedStyle(x).animationName),'none')
    assert(!await m.isVisible('#issues'))
    await shot(m,'narrow')
    await mark(m,'#readerNotices button')
    assert.equal(await m.textContent('#viewHint'),'0 unread')
    await card.locator('a').press('Enter')
    await m.waitForURL(base+'/basic-design#history/3')
    await m.waitForSelector('#basicDoc .docVote button.primary')
    assert.equal(await m.locator('#basicDoc .docVote button.primary').count(),1)
    await m.goto(base+'/judges/')
    await m.waitForSelector('.documentTask')
    assert.equal(await m.textContent('#viewHint'),'Pending document proposals: 1')
    assert.equal(await m.textContent('#railNav .decisionBadge'),'1')
    assert.equal(await m.textContent('#railNav .unread'),'')
    assert(!await m.isVisible('#decisionBody'))
    await shot(m,'narrow-judges')
    await m.locator('#viewHint a').press('Enter')
    await m.waitForURL(base+'/basic-design#history/3')
    await m.waitForSelector('#basicDoc .docVote button.primary')
    assert.equal(await m.locator('#basicDoc .docVote button.primary').count(),1)
    console.log('PASS G5 PM-only documents, keyboard, English dark 360px and reduced motion, no issue API access')

    const r=await login(reader,'/notifications')
    assert.equal(await r.textContent('#railNav .unread'),'')
    assert(!await r.isVisible('#documentNotices'))
    await p.click(rail('decisions'))
    await p.waitForSelector('.documentTask a')
    await p.route(noticeUrl,route=>route.fulfill({status:503}))
    await p.click('#decisionRefresh')
    await p.waitForSelector('.documentTask:text("取得できません")')
    await p.waitForSelector('#home:not([inert])')
    assert(!/判断待ちを更新しました/.test(await p.textContent('#notice')))
    assert.equal(await p.locator('.documentTask a').count(),0)
    assert.equal(await p.textContent('#waitingCount'),'—')
    assert.equal(await p.getAttribute('#waitingLink','href'),null)
    await p.unroute(noticeUrl)
    await p.evaluate(()=>window.dispatchEvent(new Event('online')))
    await p.waitForSelector('.documentTask a')
    assert.equal(await p.textContent('#waitingCount'),'1件')
    let unblock,arrived
    const held=new Promise(resolve=>{unblock=resolve})
    const requestSeen=new Promise(resolve=>{arrived=resolve})
    await p.route(noticeUrl,async route=>{
      const response=await route.fetch()
      arrived()
      await held
      await route.fulfill({response})
    })
    await p.evaluate(()=>window.dispatchEvent(new Event('online')))
    await requestSeen
    await p.evaluate(url=>{
      history.pushState(null,'',url)
      window.dispatchEvent(new PopStateEvent('popstate'))
    },root+other+'/judges/')
    await p.waitForFunction(()=>document.querySelector('#heading').textContent==='Separate project'&&!document.querySelector('#home').inert)
    const complete=p.waitForResponse(r=>r.url().endsWith('/'+project+'/documents/notifications'))
    unblock()
    await complete
    await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
    assert.equal(await p.locator('.documentTask,[data-proposal]').count(),0)
    assert.equal(await p.textContent('#waitingCount'),'0件')
    assert.equal(await p.getAttribute('#waitingLink','href'),null)
    assert(!await p.isVisible('#waitingAction'))
    assert(!await p.isVisible('#decisionHistory'))
    assert.equal(await p.textContent('#railNav .unread'),'')
    assert.deepEqual(errors,[])
    console.log('PASS G4/G5 network recovery, no false zero, observer inbox and late response after project switch')
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
