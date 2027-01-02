'use strict'
const assert=require('node:assert/strict')
const fs=require('node:fs')
const {chromium}=require('playwright-core')
const {port,key,a,b}=JSON.parse(fs.readFileSync(0,'utf8'))
assert.match(port,/^\d+$/)
const site='https://127.0.0.1:'+port

async function exercise(browser,lang,width){
  const ja=lang==='ja', narrow=width<600
  const names=ja?['閲覧（必須）','再現実行','証跡登録']:['View (required)','Run reproduction','Add evidence']
  const labels=ja?['閲覧',...names.slice(1)]:['View',...names.slice(1)]
  const context=await browser.newContext({ignoreHTTPSErrors:true,locale:lang,viewport:{width,height:940},
    colorScheme:narrow?'dark':'light',reducedMotion:narrow?'reduce':'no-preference'})
  context.setDefaultTimeout(15000)
  const sent=[],errors=[]
  const page=await context.newPage()
  page.on('pageerror',e=>errors.push(e.name))
  page.on('dialog',d=>d.accept())
  page.on('request',r=>{
    const url=new URL(r.url())
    if(url.protocol==='https:'&&url.origin!==site)errors.push('external request')
    if(r.method()==='POST'&&url.pathname.endsWith('/clients')){
      const {name,scopes,agentName,minutes}=r.postDataJSON()
      sent.push({name,scopes,agentName,minutes})
    }
  })
  await page.addInitScript(l=>localStorage.setItem('demiglace.language',l),lang)
  const ready=()=>page.waitForSelector('#home:not([inert]):not(.loadingProject)')
  async function open(project){
    await page.goto(site+'/projects/'+project+'/clients/')
    await page.locator('#key:visible,#clientAccess:visible').first().waitFor()
    if(await page.isVisible('#key')){
      await page.fill('#key',key)
      await page.press('#key','Enter')
    }
    await ready()
    await page.waitForSelector('#clientAccess')
  }
  const box=page.locator('#clientAccess')
  const selected=()=>box.locator('input:checked').evaluateAll(items=>items.map(item=>item.value))
  const shot=async name=>{
    if(process.env.DG_SCOPES_SCREENSHOTS){
      fs.mkdirSync('artifacts/204-rights',{recursive:true})
      await page.locator(narrow?'#clientAccess':'#clientForm').screenshot({path:'artifacts/204-rights/'+lang+'-'+width+'-'+name+'.png',animations:'disabled'})
    }
  }
  async function fit(){
    for(const selector of ['html','#clientForm','#clientAccess','#clientAccess label']){
      assert(await page.locator(selector).evaluateAll(nodes=>nodes.length&&nodes.every(n=>n.scrollWidth<=n.clientWidth+1)),selector)
    }
  }
  async function issue(name,scopes,agentName){
    if(!agentName)await page.fill('#clientName',name)
    const before=sent.length
    await page.press('#clientForm button.primary','Enter')
    await page.waitForSelector('#issuedKeyScopes')
    await ready()
    assert.equal(sent.length,before+1)
    assert.deepEqual(sent.at(-1),{name,scopes,agentName,minutes:60})
    const summary=scopes.map(x=>labels[['read','run','evidence'].indexOf(x)]).join(ja?'・':', ')
    assert((await page.innerText('#issuedKeyScopes')).endsWith(summary))
    assert(await page.locator('#issuedKey').evaluate(el=>document.activeElement===el))
    assert.deepEqual(await selected(),['read'])
    await page.press('#dismissKey','Enter')
    assert.equal(await page.textContent('#issuedKeyScopes'),'')
    const entry=page.locator('#clientList [data-client]').filter({hasText:name})
    assert((await entry.innerText()).includes(summary))
    await entry.locator('button').press('Enter')
    await entry.waitFor({state:'detached'})
    await ready()
  }
  try{
    await open(a)
    for(const name of names){
      const option=box.getByRole('checkbox',{name,exact:true})
      assert.equal(await option.count(),1,name)
      assert(await option.isVisible())
      assert(await option.evaluate(node=>document.getElementById(node.getAttribute('aria-describedby').split(' ')[0]).textContent.length>8))
    }
    assert(await page.isDisabled('#clientRead'))
    assert.deepEqual(await selected(),['read'])
    assert.equal(await page.inputValue('#clientMinutes'),'60')
    const animated=await box.locator('label').first().evaluate(node=>parseFloat(getComputedStyle(node).transitionDuration)>0)
    assert.equal(animated,!narrow)
    await fit()
    const cards=await box.locator('label').evaluateAll(nodes=>nodes.map(n=>{
      const {x,y,height}=n.getBoundingClientRect()
      return {x,y,height}
    }))
    assert.equal(new Set(cards.map(c=>narrow?c.x:c.y)).size,1)
    if(!narrow)assert.equal(new Set(cards.map(c=>c.height)).size,1)
    assert(await page.locator('#clientMode').evaluate(node=>{
      const context=document.createElement('canvas').getContext('2d')
      context.font=getComputedStyle(node).font
      return context.measureText(node.selectedOptions[0].text).width<node.clientWidth-36
    }))
    for(const mask of [0,1,2,3]){
      const scopes=['read']
      if(mask&1){await page.press('#clientRun','Space'); scopes.push('run')}
      if(mask&2){await page.press('#clientEvidence','Space'); scopes.push('evidence')}
      assert.deepEqual(await selected(),scopes)
      if(mask===1){
        await page.fill('#clientName','local-ide')
        await shot('selected')
      }
      await issue('scope-'+mask,scopes)
    }
    console.log('PASS G1',lang,width,'four choices, granted scopes, 60 minutes and reset')
    await page.press('#clientRun','Space')
    await page.press('#clientEvidence','Space')
    await page.selectOption('#clientMode','observe')
    assert(await box.isHidden()&&await page.isVisible('#clientReadHint'))
    await page.selectOption('#clientMode','project')
    assert.deepEqual(await selected(),['read'])
    await page.press('#clientRun','Space')
    await page.press('#clientEvidence','Space')
    await page.selectOption('#clientAgent','assistant')
    assert.deepEqual(await selected(),['read'])
    assert(await page.isEnabled('#clientRun')&&await page.isDisabled('#clientEvidence'))
    assert((await page.innerText('#clientEvidenceLimit')).includes(ja?'このAI':'agent'))
    await page.press('#clientRun','Space')
    await page.press('#clientRun','Tab')
    assert(await page.locator('#clientForm button.primary').evaluate(node=>node===document.activeElement))
    await page.locator('#clientEvidence').evaluate(node=>{node.checked=true})
    await issue('assistant',['read','run'],'assistant')
    await page.press('#clientRun','Space')
    await page.selectOption('#clientAgent','')
    assert.deepEqual(await selected(),['read'])
    assert(await page.isEnabled('#clientEvidence'))
    console.log('PASS G3',lang,width,'purpose and user switches, stale disabled choice omitted')
    await open(b)
    assert.deepEqual(await selected(),['read'])
    assert(await page.isDisabled('#clientRun')&&await page.isDisabled('#clientEvidence'))
    for(const id of ['clientRunLimit','clientEvidenceLimit']){
      assert(await page.isVisible('#'+id))
      assert((await page.innerText('#'+id)).includes(ja?'選択中の担当':'selected role'))
    }
    await fit()
    await shot('limited')
    await issue('only-read',['read'])
    console.log('PASS G2',lang,width,'role and AI limits with reasons')
    assert.deepEqual(errors,[])
    console.log('PASS G5',lang,width,'keyboard, layout, appearance, motion and revocation')
  }finally{await context.close()}
}

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    for(const [lang,width] of [['ja',1360],['en',320],['ja',320],['en',1024]])await exercise(browser,lang,width)
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
