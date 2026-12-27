const {chromium}=require('playwright-core')
const assert=require('assert/strict')
const {X509Certificate,createHash}=require('crypto')
const {execFileSync}=require('child_process')
const fs=require('node:fs')
const [project,port,dir]=process.argv.slice(2)
assert(/^dgux[a-f0-9]{32}$/.test(project)&&dir&&port,'Run python ops/ux_test.py')
const exec=(...args)=>execFileSync('docker',['compose','-p',project,'exec','-T','web',...args],{encoding:'utf8'}).trim()
;(async()=>{
const pin=createHash('sha256').update(new X509Certificate(exec('cat','/vault/server.pem')).publicKey.export({type:'spki',format:'der'})).digest('base64')
fs.mkdirSync(dir+'/Default')
fs.writeFileSync(dir+'/Default/Preferences',JSON.stringify({partition:{default_zoom_level:{x:Math.log(2)/Math.log(1.2)}}}))
const b=await chromium.launchPersistentContext(dir,{channel:'chrome',viewport:null,args:['--window-size=1280,960','--ignore-certificate-errors-spki-list='+pin]})
let p=b.pages()[0]
const errors=[]
try{
const key=exec('dotnet','Demiglace.dll','user','create-admin','u'+Date.now())
p.on('pageerror',e=>errors.push(e.message))
p.on('dialog',d=>d.accept())
p.setDefaultTimeout(12000)
await p.goto('https://127.0.0.1:'+port+'/members.html')
const press=k=>p.keyboard.press(k)
const active=selector=>p.evaluate(sel=>document.activeElement.matches(sel),selector)
async function tab(selector,reverse=false){
 for(let i=0;i<60;i++){
   if(await active(selector))return
   await press(reverse?'Shift+Tab':'Tab')
 }
 throw Error('Tab could not reach '+selector)
}
async function enter(){
 await press('Enter')
 await p.waitForSelector('#home:not([inert])')
 if(await p.locator('#message.error').count())throw Error(await p.innerText('#message'))
}
console.log('Chrome',await p.evaluate(()=>[innerWidth,devicePixelRatio]))
assert.equal(await p.evaluate(()=>devicePixelRatio),2)
await tab('#key')
await p.keyboard.insertText(key)
await enter()
await tab('#title')
await p.keyboard.insertText('検証用')
await enter()
await tab('#newIssue')
await enter()
assert(await active('[name=title]'))
await p.keyboard.insertText('保存時に例外')
await enter()
await p.evaluate(async()=>{
 const path=issueRoot()+'/'+current.id
 const rp=path+'/recipes'
 const template=await api(rp+'/fixture')
 const recipe={...template,steps:[{...template.steps[0],target:'保存',expected:'保存成功',symptom:'保存失敗',evidenceRequired:true}]}
 for(const v of [1,2]){
   recipe.environment.buildHash=(v===1?'a':'b').repeat(40)
   await api(rp+'/draft','PUT',{generation:(v-1)*2,recipe})
   await api(rp+'/publish','POST',{generation:v*2-1})
   const canvas=document.createElement('canvas')
   canvas.width=250;canvas.height=70
   const c=canvas.getContext('2d')
   c.fillStyle='#fff';c.fillRect(0,0,250,70);c.font='18px sans-serif';c.fillStyle=v===1?'#921d20':'#195443'
   c.fillText(v===1?'保存失敗':'保存成功',20,40)
   const img=await api(path+'/attachments','POST',{name:'画面.png',kind:'normal',data:canvas.toDataURL().split(',')[1]})
   const log=await api(path+'/attachments','POST',{name:'result.txt',kind:'normal',data:btoa(v===1?'Error at save':'OK')})
   for(const evidence of [log.id,img.id]){
    await api(rp+'/'+v+'/manual','POST',{status:'completed',restored:true,environment:recipe.environment,observations:[
      {step:1,actual:v===1?'保存失敗':'保存成功',start:'2026-01-01T00:00:00Z',end:'2026-01-01T00:00:0'+v+'Z',matches:1,ready:true,evidence}]})
   }
 }
 for(const [i,action] of ['start','review'].entries())await api(path+'/transition','POST',{revision:i+1,action})
 clearRecipe()
 await openReport(current.id)
})
assert(await active('#issueHeading'))
await tab('#issueNav a[data-target="playVersion"]')
await enter()
assert(await active('#playVersion'))
await tab('#enqueue')
await b.setOffline(true)
await press('Enter')
await p.waitForSelector('#backToAction:visible')
assert(await active('#message'))
await b.setOffline(false)
await tab('#backToAction')
await enter()
assert(await active('#enqueue'))
await enter()
assert(await active('#playStatus'))
const cdp=await b.newCDPSession(p)
const tree=async()=> (await cdp.send('Accessibility.getFullAXTree')).nodes
const live=async text=>{
 const nodes=await tree()
 assert(nodes.some(n=>n.role.value==='status' && n.properties.some(a=>a.name==='live'&&a.value.value==='polite') &&
  nodes.some(c=>c.parentId===n.nodeId && c.name.value.includes(text))),text)
}
await live('実行待ち')
assert.equal(await p.evaluate(()=>shownBatch.number),1)
assert((await tree()).some(n=>n.role.value==='timer'))
await b.setOffline(true)
await p.waitForSelector('#syncWarning:visible')
await live('通信が途切れ')
await b.setOffline(false)
await p.waitForFunction(()=>document.querySelector('#playUpdates').textContent.includes('通信が復旧'))
await live('通信が復旧')
assert(await active('#playStatus'))
await tab('#cancelBatch',true)
await enter()
assert(await active('#playStatus'))
await live('取消済み')
const capture=async name=>{
 await p.evaluate(async()=>{await Promise.all(document.getAnimations().map(a=>a.finished.catch(()=>{})))})
 const shot=await cdp.send('Page.captureScreenshot',{fromSurface:true})
 fs.writeFileSync('artifacts/ux-'+name+'.png',Buffer.from(shot.data,'base64'))
}
await capture('play')
await tab('#compareSummary')
await enter()
await p.waitForSelector('#beforeTrial option',{state:'attached'})
await tab('#previewPair')
await enter()
assert(await active('#candidate'))
assert.match(await p.innerText('#candidate'),/修正確認候補/)
await tab('#changes a')
await enter()
assert(await active('#compare-step-0'))
await tab('#stepPairs button')
await enter()
assert(await active('#stepPairs img'))
await tab('#stepPairs button')
await enter()
await p.waitForFunction(()=>[...document.querySelectorAll('#stepPairs img')].filter(x=>x.naturalWidth>0).length===2)
await capture('compare')
await p.emulateMedia({reducedMotion:'reduce'})
await p.setViewportSize({width:640,height:920})
assert.equal(await p.evaluate(()=>innerWidth),320)
assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),320)
assert(await p.evaluate(()=>{
 const [a,b]=document.querySelectorAll('#stepPairs section .compareGrid>div')
 return a.getBoundingClientRect().bottom<=b.getBoundingClientRect().top
}))
await p.locator('#compare-step-0').scrollIntoViewIfNeeded()
await capture('mobile')
await tab('#sendBack')
await enter()
assert(await active('#reviewReason'))
await p.keyboard.insertText('再確認をお願いします')
await tab('#sendBack')
await enter()
assert(await active('#reviewLog'))
assert.match(await p.innerText('#workflow'),/対応中/)
assert.match(await p.innerText('#reviewLog'),/再確認をお願いします/)
assert.equal(await p.evaluate(()=>document.getAnimations().length),0)
const batch=await p.evaluate(async()=>{
  await submitReplay()
  return shownBatch
})
const lease=require('crypto').randomUUID()
let runId
function dispatch(action,sequence){
 const input=JSON.stringify({action,sequence,lease,run:runId})
 const [status,reply]=execFileSync('docker',['compose','-p',project,'exec','-T','web','dotnet','Demiglace.dll','dispatch'],{input,encoding:'utf8'}).trim().split(/\r?\n/)
 assert.equal(status,'200',action)
 return JSON.parse(reply)
}
const job=dispatch('claim',0)
assert.equal(job.batchId,batch.id)
runId=job.run.id
await p.close()
dispatch('restored',1)
dispatch('played',2)
dispatch('failed',3)
assert.equal(dispatch('released',4).state,'failed')
p=await b.newPage()
p.on('pageerror',e=>errors.push(e.message))
p.setDefaultTimeout(12000)
await p.goto('https://127.0.0.1:'+port+'/members.html')
await tab('#key')
await p.keyboard.insertText(key)
await enter()
await tab('#projects button')
await enter()
await tab('#results .ticket:first-child .issueLink')
await enter()
await p.waitForFunction(()=>shownBatch?.state==='failed')
assert.equal(await p.evaluate(()=>shownBatch.runs[0].id),runId)
await tab('#issueNav a[data-target="playVersion"]')
await enter()
await tab('#runHistory summary')
await enter()
await p.waitForSelector('#runRows button')
assert.match(await p.innerText('#runRows'),new RegExp('第'+batch.number+'群'))
console.log('PASS closed tab during execution, restored failure and trial history',runId)
assert.deepEqual(errors,[])
console.log('PASS keyboard replay, reconnect, live regions, cancel, evidence comparison, return, 200% and reduced motion')
}catch(e){
 console.log(await p.evaluate(()=>[document.activeElement.id,document.activeElement.tagName,document.querySelector('#message').textContent,innerWidth]),errors)
 throw e
}finally{await b.close()}
})()
