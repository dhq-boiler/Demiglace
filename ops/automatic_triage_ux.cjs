'use strict'
const {chromium,request}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,project,manager,url,token,applied,unsent}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'localhost')
assert.match(port,/^\d+$/)

async function main(){
  const browser=await chromium.launch({channel:'chrome'})
  const errors=[]
  const baseURL='https://127.0.0.1:'+port
  const root=baseURL+'/projects/'+project+'/'
  const api=await request.newContext({ignoreHTTPSErrors:true,baseURL})
  async function work(data){
    const res=await api.post('/api/projects/'+project+'/triage-runner',{headers:{Authorization:'Bearer '+token},data})
    assert.equal(res.status(),200)
    return res.json()
  }
  const fits=async p=>assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Page overflow')
  const setup=async(lang,width,theme)=>{
    const page=await browser.newPage({ignoreHTTPSErrors:true,locale:lang,viewport:{width,height:850},
      colorScheme:theme,reducedMotion:width<400?'reduce':'no-preference'})
    page.on('pageerror',e=>errors.push(e.message))
    page.setDefaultTimeout(8500)
    await page.addInitScript(({lang,theme})=>{
      localStorage.setItem('demiglace.language',lang)
      localStorage.setItem('demiglace.theme',theme)
    },{lang,theme})
    return page
  }
  try{
    const guest=await setup('ja',360,'dark')
    const cdp=await guest.context().newCDPSession(guest)
    await cdp.send('WebAuthn.enable')
    await cdp.send('WebAuthn.addVirtualAuthenticator',{options:{protocol:'ctap2',transport:'internal',hasResidentKey:true,hasUserVerification:true,isUserVerified:true,automaticPresenceSimulation:true}})
    await guest.goto(url+'/public/dogfooding')
    await guest.click('#guestPostingOpen')
    await guest.click('#guestPostingRegister')
    await guest.waitForSelector('#guestPostingTriage')
    assert.match(await guest.innerText('#guestPostingTriage'),/Codex/)
    await guest.fill('#guestPostingTitle','Search sorting')
    await guest.fill('#guestPostingBody','Sort results by creation date')
    await guest.press('#guestPostingReview','Enter')
    assert(await guest.isVisible('#guestPostingTriage'))
    await fits(guest)
    const pub=()=>guest.evaluate(async()=>{
      const send=async(action,data)=>fetch('/public-actions/dogfooding/'+action,{method:'POST',
        headers:{'Content-Type':'application/json','X-Demiglace-Public':'1'},body:JSON.stringify(data)})
      const {revision,name}=await (await send('status',{})).json()
      return (await send('create',{name,revision,requestId:crypto.randomUUID(),title:'Stale page',body:'Old client'})).status
    })
    assert.equal(await pub(),409)
    const submitted=guest.waitForRequest(r=>r.url().endsWith('/create'))
    await guest.press('#guestPostingPublish','Enter')
    const sent=(await submitted).postDataJSON()
    assert.equal(sent.triageNotice,true)
    await guest.waitForURL('**#/issues/1')
    assert.equal(await guest.evaluate(async data=>(await fetch('/public-actions/dogfooding/create',{method:'POST',
      headers:{'Content-Type':'application/json','X-Demiglace-Public':'1'},body:JSON.stringify(data)})).status,sent),200)
    const {input,request:receipt,issue}=await work({action:'claim'})
    assert.deepEqual(Object.keys(input).sort(),['body','tags','title','type'])
    assert.equal(input.title,sent.title)
    assert.equal(input.body,sent.body)
    assert.equal(input.type,'task')
    assert.equal((await work({action:'answer',request:receipt,issue,selection:[1,2]})).state,'applied')
    assert.equal((await work({action:'claim'})).available,false)
    const html=await (await guest.reload()).text()
    const data=html.split('<script id="guest-data" type="application/json">')[1].split('</script>')[0]
    assert(data.includes('frontend')&&data.includes('testing'))
    const result=JSON.parse(data).items.find(row=>row.number===1)
    assert(!data.includes('s000000000195'))
    assert.equal(JSON.parse(data).flow.nodes.find(n=>n.id===result.state).label,'確認済み')
    assert.equal(result.events.filter(e=>e.kind==='step'&&e.after==='確認済み').length,1)
    assert(!['triage-test','initialTriage',issue,token,receipt].some(x=>data.includes(x)))
    console.log('PASS G1 public passkey, notice before publication, stale client rejection, idempotency and public tag projection')
    await guest.close()
    for(const [lang,width,theme] of [['ja',1360,'light'],['en',360,'dark']]){
      const en=lang==='en', p=await setup(lang,width,theme)
      await p.goto(root+'tags')
      await p.fill('#key',manager)
      await p.press('#key','Enter')
      await p.waitForSelector('#home:not([inert]) #tagTriageSettings summary')
      const settings=async()=>{
        await p.waitForSelector('#home:not([inert]) #tagTriageSettings summary')
        if(!await p.locator('#tagTriageSettings[open]').count())await p.locator('#tagTriageSettings summary').press('Enter')
        await p.waitForSelector('#autoTriage:not([hidden])')
        assert.match(await p.innerText('#autoTriageState'),en?/Online/:/稼働中/)
        assert.match(await p.innerText('#autoTriageSummary'),/triage-test/)
        assert.match(await p.innerText('#autoTriageScope'),en?/only the title/:/件名・本文・種別/)
        assert(!await p.evaluate(()=>document.body.innerText.includes('dt1.')))
        await fits(p)
      }
      await settings()
      const toggle=p.locator('#triageAdvanceToggle')
      assert.equal(await toggle.getAttribute('aria-checked'),'true')
      assert.match(await p.innerText('#triageAdvanceTitle'),en?/initial AI triage/:/初回分類/)
      assert.match(await p.innerText('#triageAdvanceHint'),en?/assignee/:/担当/)
      assert.equal(await toggle.getAttribute('role'),'switch')
      p.once('dialog',d=>d.dismiss())
      await toggle.press('Enter')
      await p.waitForSelector('#home:not([inert]) #triageAdvanceToggle[aria-checked="true"]')
      for(const enabled of [false,true]){
        p.once('dialog',d=>d.accept())
        await toggle.press('Space')
        await p.waitForSelector('#home:not([inert]) #triageAdvanceToggle[aria-checked="'+enabled+'"]')
        assert(await p.locator('#autoTriageSummary').isVisible())
        await fits(p)
      }
      if(!process.env.DG_TEST_UUID)await p.locator('#autoTriage').screenshot({
        path:'artifacts/triage-advance-'+lang+'.png',animations:'disabled'})
      console.log('PASS #195 G5',lang,width,'keyboard, cancel, off and on without replacing the runner')
      await p.goto(root+'issues/new')
      await p.waitForSelector('#tagChoices .triageHint')
      assert.match(await p.innerText('#tagChoices'),/Codex/)
      await p.goto(root+'issues/'+applied)
      await p.waitForSelector('#initialTagStatus')
      assert.match(await p.innerText('#initialTagStatus'),en?/assigned the initial tags/:/初回タグを設定済み/)
      assert.equal(await p.locator('#retryInitialTags').count(),0)
      await fits(p)
      await p.goto(root+'issues/'+unsent)
      await p.waitForSelector('#retryInitialTags')
      assert.match(await p.innerText('#initialTagStatus'),en?/cancelled/:/中止/)
      p.once('dialog',d=>en?d.accept():d.dismiss())
      await p.locator('#retryInitialTags').press('Enter')
      if(en){
        await p.waitForSelector('#retryInitialTags',{state:'detached'})
        assert.match(await p.innerText('#initialTagStatus'),/Queued/)
        assert.equal((await work({action:'claim'})).input.title,'変更後の内容')
      }
      await p.goto(root+'tags')
      await settings()
      p.once('dialog',d=>en?d.accept():d.dismiss())
      await p.locator('#stopAutoTriage').press('Enter')
      if(en){
        await p.waitForSelector('#stopAutoTriage',{state:'hidden'})
        assert.match(await p.innerText('#autoTriageState'),/Unregistered/)
      }else assert(await p.isVisible('#stopAutoTriage'))
      console.log('PASS G5',lang,theme,width,'settings, disclosure, applied, requeue, keyboard and disabling')
      await p.close()
    }
    assert.deepEqual(errors,[])
  }finally{await api.dispose();await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
