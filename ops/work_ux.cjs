const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,key,issue,expired,due}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
assert(Number.isInteger(port))
;(async()=>{
 const b=await chromium.launch({channel:'chrome'})
 const errors=[]
 try{
  for(const [width,reducedMotion] of [[1280,'no-preference'],[390,'reduce']]){
   const p=await b.newPage({ignoreHTTPSErrors:true,viewport:{width,height:800},reducedMotion})
   p.setDefaultTimeout(6000)
   p.on('pageerror',e=>errors.push(e.message))
   await p.goto('https://127.0.0.1:'+port+'/members.html')
   await p.fill('#key',key)
   await p.press('#key','Enter')
   await p.waitForSelector('#home:not([inert])')
   const jump=async id=>{
    await p.waitForSelector('#home:not([inert])')
    if(await p.isVisible('#menuToggle'))await p.click('#menuToggle')
    await p.click('#railNav a[data-page="'+id+'"]')
   }
   await jump('projectHub')
   const project=p.locator('#projects .item').filter({hasText:expired?'DG-004 work orders':'DG-002 workflow'})
   await project.waitFor()
   if(!await project.evaluate(x=>x.classList.contains('selected')))await project.getByText('開く',{exact:true}).click()
   await jump(expired?'decisions':'issues')
   if(expired){
    const card=p.locator('#decisionRows article[data-request="'+expired+'"]')
    await p.locator('#decisionRows article').first().waitFor()
    while(!await card.count() && await p.isVisible('#moreDecisions'))await p.click('#moreDecisions')
    await card.getByText('期限切れ',{exact:true}).waitFor()
    const date=await p.evaluate(t=>new Date(t).toLocaleString('ja-JP',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}),due)
    assert.equal(await card.locator('.decisionLate').textContent(),'期限超過　'+date)
    await card.getByText('課題を開く',{exact:true}).click()
    await p.click('#delegationPanel > summary')
    await p.locator('#delegationBody').getByText('本番への公開 ／ 禁止',{exact:true}).waitFor()
    await p.locator('#delegationBody').getByText('プロジェクトの担当表を設定',{exact:true}).click()
    assert.equal(await p.locator('#delegationBody section details select').count(),5)
    await p.locator('#delegationBody').getByText('隔離環境での実装 ／ 自律実行可',{exact:true}).click()
    assert.equal(await p.locator('#delegationBody > details select').count(),10)
    assert(await p.locator('#delegationPanel').evaluate(x=>x.scrollWidth<=x.clientWidth+1))
    await p.close()
    continue
   }
   await p.click('#results [data-issue="'+issue+'"] .issueLink')
   await p.click('#delegationPanel > summary')
   await p.locator('#delegationBody').getByText('本番への公開 ／ 禁止',{exact:true}).waitFor()
   assert.equal(await p.locator('#delegationBody > details select').count(),10)
   assert(await p.locator('#delegationPanel').evaluate(x=>x.scrollWidth<=x.clientWidth+1))
   await p.click('#delegationPanel > summary')
   await p.click('#workPanel summary')
   await p.click('#workRefresh')
   await p.getByText('着手待ち',{exact:true}).first().waitFor()
   await p.locator('#workSummary').filter({hasText:'gov-do'}).waitFor()
   assert(await p.locator('#workPanel').evaluate(x=>x.scrollWidth<=x.clientWidth+1))
   if(width===390){
    await p.fill('#workCancel input','先行課題を再確認')
    await p.click('#workCancel button')
    await p.locator('#workState').filter({hasText:'中断済み'}).waitFor()
    assert(await p.isHidden('#workCancel'))
   }
   await p.close()
  }
  assert.deepEqual(errors,[])
  console.log(expired?'PASS A22 expired deadline and reason on desktop and mobile':'PASS work status and cancellation, desktop and mobile reduced motion')
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
