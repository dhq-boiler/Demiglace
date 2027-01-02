'use strict'
const assert = require('node:assert/strict')
const {chromium} = require('playwright-core')
const {port,key,auditor,a,b} = JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert.match(port,/^\d+$/)
const site = 'https://127.0.0.1:'+port

async function exercise(browser,lang,width){
  const ja=lang==='ja', reduced=width<600
  const never=ja?'無期限':'No expiration'
  const caution=ja?'不要になったら失効':'revoke them'
  const errors=[], sent=[]
  const context=await browser.newContext({ignoreHTTPSErrors:true,locale:lang,viewport:{width,height:930},
    colorScheme:ja?'light':'dark',reducedMotion:reduced?'reduce':'no-preference'})
  context.setDefaultTimeout(15000)
  await context.addInitScript(l=>localStorage.setItem('demiglace.language',l),lang)
  async function open(project,identity){
    const page=await context.newPage()
    page.on('pageerror',e=>errors.push(e.name))
    page.on('dialog',d=>d.accept())
    page.on('request',req=>{
      const url=new URL(req.url())
      if(url.protocol==='https:'&&url.origin!==site)errors.push('external request')
      if(req.method()==='POST'&&/\/clients(\/mcp-projects)?$/.test(url.pathname)){
        const body=req.postDataJSON()
        sent.push([body.name,body.noExpiry,body.minutes])
      }
    })
    await page.goto(site+'/projects/'+project+'/clients/')
    await page.fill('#key',identity)
    await page.press('#key','Enter')
    await page.waitForSelector('#home:not([inert]):not(.loadingProject)')
    return page
  }
  const page=await open(a,key)
  const ready=()=>page.waitForSelector('#home:not([inert]):not(.loadingProject)')
  const entry=name=>page.locator('#clientList [data-client]').filter({hasText:name})
  const check=async(prefix)=>{
    const choice=page.locator('#'+prefix+'NoExpiry')
    const duration=page.locator('#'+prefix+'Minutes')
    const help=page.locator('#'+prefix+'ExpiryHelp')
    assert(await choice.isVisible()&&!await choice.isChecked())
    assert.equal(await duration.inputValue(),'60')
    assert(await duration.isEnabled()&&await help.isHidden())
    assert((await page.innerText('#'+prefix+'NoExpiryChoice')).includes(ja?'有効期限を設けない':never))
    await choice.press('Space')
    assert(await choice.isChecked()&&await duration.isDisabled()&&await duration.isHidden())
    assert(await help.isVisible()&&(await help.innerText()).includes(caution))
    assert((await help.innerText()).includes(ja?'所属':'membership'))
    assert.equal(await help.evaluate(e=>getComputedStyle(e).animationName),reduced?'none':'reveal')
    await page.evaluate(()=>document.fonts.ready)
    for(const selector of ['html','#'+prefix+'Form','#'+prefix+'ExpiryHelp']){
      assert(await page.locator(selector).evaluate(e=>e.scrollWidth-e.clientWidth<=1),selector)
    }
  }
  const issued=async(prefix)=>{
    await page.waitForSelector('#newKey:not([hidden])')
    await ready()
    assert((await page.inputValue('#issuedKey')).startsWith(prefix))
    const form=prefix==='dg1.'?'client':'mcpClient'
    assert(!await page.isChecked('#'+form+'NoExpiry')&&await page.isEnabled('#'+form+'Minutes'))
    assert(await page.locator('#issuedKey').evaluate(e=>document.activeElement===e))
    assert((await page.innerText('#issuedKeyExpiry')).includes(never))
    assert((await page.innerText('#issuedKeyExpiryWarning')).includes(caution))
    await page.press('#dismissKey','Enter')
    assert.equal(await page.inputValue('#issuedKey'),'')
    assert.equal(await page.textContent('#issuedKeyExpiry'),'')
    assert.equal(await page.textContent('#issuedKeyExpiryWarning'),'')
  }
  await page.waitForSelector('#clientNoExpiry')
  await check('client')
  await page.selectOption('#clientMode','observe')
  assert(!await page.isVisible('#clientNoExpiry')&&!await page.isChecked('#clientNoExpiry'))
  assert(await page.isEnabled('#clientMinutes'))
  await page.selectOption('#clientMode','project')
  await page.press('#clientNoExpiry','Space')
  await page.selectOption('#clientAgent','assistant')
  assert(!await page.isVisible('#clientNoExpiry')&&!await page.isChecked('#clientNoExpiry'))
  assert(await page.isEnabled('#clientMinutes'))
  await page.selectOption('#clientAgent','')
  await check('client')
  const name='ide-'+lang
  await page.fill('#clientName',name)
  if(process.env.DG_LIFETIME_SCREENSHOTS)await page.locator('#clientForm').screenshot({
    path:'artifacts/203-keys/'+lang+'-single.png',animations:'disabled'})
  await page.press('#clientForm button.primary','Enter')
  await issued('dg1.')
  assert((await entry(name).innerText()).includes(never))
  assert((await entry(name).innerText()).includes(caution))
  await entry(name).locator('button').press('Enter')
  await entry(name).waitFor({state:'detached'})
  await ready()
  const panel=page.locator('#mcpClientPanel > summary')
  await panel.press('Enter')
  const select=id=>page.locator('#mcpClientProjects [data-project="'+id+'"] [name=mcpProject]')
  await select(b).waitFor()
  await check('mcpClient')
  const group='editor-'+lang
  await page.fill('#mcpClientName',group)
  await select(a).press('Space')
  await select(b).press('Space')
  if(process.env.DG_LIFETIME_SCREENSHOTS)await page.locator('#mcpClientForm').screenshot({
    path:'artifacts/203-keys/'+lang+'-group.png',animations:'disabled'})
  await page.press('#issueMcpClient','Enter')
  await issued('dg2.')
  assert((await entry(group).innerText()).includes(never))
  await entry(group).locator('[data-revoke=group]').press('Enter')
  await entry(group).waitFor({state:'detached'})
  await ready()
  await panel.press('Enter')
  await page.waitForSelector('#mcpClientForm',{state:'hidden'})
  await page.reload()
  await page.waitForSelector('#clientNoExpiry')
  assert(!await page.isChecked('#clientNoExpiry')&&await page.isEnabled('#clientMinutes'))
  await page.fill('#clientName','finite-'+lang)
  await page.press('#clientForm button.primary','Enter')
  await page.waitForSelector('#newKey:not([hidden])')
  await ready()
  assert(await page.isHidden('#issuedKeyExpiryWarning')&&!(await page.innerText('#issuedKeyExpiry')).includes(never))
  await page.press('#dismissKey','Enter')
  await entry('finite-'+lang).locator('button').press('Enter')
  await entry('finite-'+lang).waitFor({state:'detached'})
  await page.close()
  const capped=await open(b,key)
  await capped.press('#clientNoExpiry','Space')
  await capped.fill('#clientName','limit-'+lang)
  await capped.press('#clientForm button.primary','Enter')
  await capped.waitForSelector('#newKey:not([hidden])')
  assert(!(await capped.innerText('#issuedKeyExpiry')).includes(never))
  assert((await capped.innerText('#issuedKeyExpiryWarning')).includes(ja?'所属の期限':'membership expires'))
  await capped.close()
  const audit=await open(a,auditor)
  const entries=audit.locator('#viewContent .viewEntry')
  await entries.first().waitFor()
  assert((await entries.filter({hasText:'personal'}).innerText()).includes(never))
  assert(!(await audit.innerText('#viewContent')).match(/9999|Invalid Date|dg[12]\./))
  assert.deepEqual(sent,[[name,true,undefined],[group,true,undefined],['finite-'+lang,undefined,60],
    ['limit-'+lang,true,undefined]])
  assert.deepEqual(errors,[])
  await context.close()
  console.log('PASS G5',lang,width,'keyboard, finite defaults, agent restrictions, warnings and auditor view')
}

;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try{
    await exercise(browser,'ja',1360)
    await exercise(browser,'en',320)
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
