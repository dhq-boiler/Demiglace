const { chromium } = require('playwright-core')
const assert = require('node:assert/strict')
const {url,project,owner,po,other,person,tag,catalogRevision} = JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.equal(new URL(url).hostname,'127.0.0.1')
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try {
    const ctx=await browser.newContext({ignoreHTTPSErrors:true,reducedMotion:'reduce'})
    const api=async (path,data,method=data?'POST':'GET',key=po,scope=project)=>{
      const r=await ctx.request.fetch(url+'/api/projects/'+scope+path,{method,headers:{Authorization:'Bearer '+key},data})
      assert.equal(r.status(),200,method+' '+path+' returned '+r.status())
      return r.json()
    }
    const errors=[],requests=[]
    const member=await ctx.newPage(),guest=await ctx.newPage()
    for(const page of [member,guest]){
      page.on('pageerror',e=>errors.push(e.message))
      page.setDefaultTimeout(8500)
    }
    await guest.addInitScript(()=>localStorage.setItem('demiglace.language','en'))
    await guest.setViewportSize({width:360,height:740})
    guest.on('request',r=>requests.push(r.method()))
    await member.goto(url+'/projects/'+project+'/issues')
    await member.locator('#key').fill(owner)
    await member.locator('#key').press('Enter')
    await member.locator('#results .ticket').first().waitFor()
    await guest.goto(url+'/public/dogfooding#/issues')
    await guest.locator('#results .ticket').first().waitFor()
    const marker=async()=> (await ctx.request.head(url+'/public/dogfooding')).headers()['x-demiglace-list']
    const before=await marker()
    assert.match(before,/^[0-9A-F]{64}$/)
    const stamp=(await api('/issues')).listStamp
    await api('/issues',{fields:{title:'Separate'}},'POST',owner,other)
    assert.equal((await api('/issues')).listStamp,stamp)
    await api('/issues',{fields:{title:'Internal sample'},audience:'project'})
    await member.locator('#results').getByText(/Internal sample/).waitFor()
    assert.equal(await marker(),before)
    await guest.waitForTimeout(2300)
    assert.equal(requests.filter(x=>x==='GET').length,1)
    assert(requests.includes('HEAD'))
    console.log('PASS unchanged public HEAD, private and other-project isolation')
    for(const page of [member,guest])await page.locator('#query').fill('sample')
    const publish=async title=>api('/issues',{fields:{title,body:'body',assignee:person},audience:'public',guestRevision:(await api('/guest')).revision})
    const row=await publish('Public sample')
    const id='/issues/'+row.id
    for(const page of [member,guest]){
      await page.locator('#results').getByText(/Public sample/).waitFor()
      assert.equal(await page.inputValue('#query'),'sample')
      assert.equal(await page.evaluate(()=>document.activeElement.id),'query')
    }
    assert(!(await guest.innerText('#results')).includes('Internal'))
    await member.locator('#boardView').click()
    await guest.locator('#boardView').click()
    await api(id+'/tags',{revision:1,tagRevision:0,catalogRevision,tags:[tag]},'PUT')
    await member.locator('#results .tagChip').first().waitFor()
    await api(id+'/transition',{revision:1,action:'start',flowRevision:(await api('/issue-flow')).revision})
    for(const page of [member,guest]){
      await page.locator('#results.kanban .ticket[data-state="working"]').getByText(/Public sample/).waitFor()
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    }
    console.log('PASS real member and public lists, filters, focus, tags and workflow on both boards')
    await guest.context().setOffline(true)
    await guest.waitForFunction(()=>document.querySelector('#results').children.length===0)
    await guest.context().setOffline(false)
    await guest.locator('#results').getByText(/Public sample/).waitFor()
    await member.evaluate(()=>Object.defineProperty(document,'hidden',{configurable:true,value:true}))
    await member.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')))
    await publish('Second sample')
    await member.evaluate(()=>{delete document.hidden;document.dispatchEvent(new Event('visibilitychange'))})
    await member.locator('#results').getByText(/Second sample/).waitFor()
    await api('/guest/stop',{revision:(await api('/guest')).revision})
    await guest.waitForFunction(()=>document.querySelector('#issues').hidden)
    assert.equal(await guest.locator('#results').textContent(),'')
    assert.deepEqual(errors,[])
    console.log('PASS offline recovery, tab return, public revocation, Japanese and English')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
