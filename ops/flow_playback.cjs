const {chromium}=require('playwright-core')
const {X509Certificate,createHash}=require('node:crypto')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const [server,cert,mode]=process.argv.slice(2)
const key=fs.readFileSync(0,'utf8').trim()
;(async()=>{
 const pin=createHash('sha256').update(new X509Certificate(fs.readFileSync(cert)).publicKey.export({type:'spki',format:'der'})).digest('base64')
 const browser=await chromium.launch({channel:'chrome',args:['--ignore-certificate-errors-spki-list='+pin]})
 const p=await browser.newPage()
 p.setDefaultTimeout(10000)
 const errors=[]
 p.on('pageerror',err=>errors.push(err.message))
 const writes=[]
 p.on('request',req=>{if(req.method()!=='GET')writes.push(req.url())})
 const idle=async()=>{
   await p.waitForSelector('#home:not([inert])')
   assert.equal(await p.locator('#message.error').count(),0,await p.innerText('#message'))
 }
 const click=async selector=>{await p.click(selector);await idle()}
 const version=async v=>{await p.selectOption('#playVersion',String(v));await idle()}
 try{
   await p.goto(server+'/members.html#issues')
   await p.fill('#key',key)
   await click('#login button')
   if(mode==='guest-trace')await p.locator('#results .issueLink').filter({hasText:'録画 Original'}).click()
   else await click('#results .ticket:first-child .issueLink')
   await idle()
   await click('#issueNav .displayToggle')
   await click('#issueNav a[data-target="playVersion"]')
   if(mode==='enqueue'){
     await p.selectOption('#playMode','ai')
     await idle()
     await p.dblclick('#enqueue')
     await idle()
     assert.equal(writes.filter(url=>url.endsWith('/queue')).length,1)
     assert.match(await p.innerText('#batchInfo'),/AIで調査/)
     console.log('PASS AI double click submitted once')
     return
   }
   const vault=mode==='session-vault'||mode==='guest-trace'
   for(const [v,count] of (vault?[[1,1]]:[[1,1],[2,1],[3,2]])){
     await version(v)
     if(mode==='guest-trace'){
       const info=await p.innerText('#batchInfo')
       assert.match(info,/Original\/Draft.cs 4 行/)
       assert.match(info,/Original\.Draft\.Save/)
       assert.doesNotMatch(info,/Program.cs|\\Users\\|\/tmp\//)
       console.log('PASS original save frame and mapped document after Web restart')
     }
     assert.equal(await p.locator('#batchInfo .movie').count(),count)
     for(let i=0;i<count;i++){
       const panel=p.locator('#batchInfo .movie').nth(i)
       await panel.getByText('録画を見る',{exact:true}).click()
       await idle()
       const video=panel.locator('video')
       await video.evaluate(async el=>{
          if(!el.readyState)await new Promise(resolve=>el.addEventListener('loadedmetadata',resolve,{once:true}))
          el.pause()
       })
       await panel.getByRole('button',{name:/手順 1/}).click()
       const t=await video.evaluate(el=>el.currentTime)
       assert(t>0 && Math.abs(1000*t-Number(await video.getAttribute('data-step-ms')))<2)
       console.log('seek',v,i,t)
     }
   }
   if(vault){
     await p.waitForFunction(()=>document.querySelector('#batchInfo video')?.readyState>=2)
     assert.deepEqual(writes,[server+'/api/projects/session'])
     assert.deepEqual(errors,[])
     console.log('PASS session vault movie opened and seeked without replay')
     return
   }
   await version(1)
   await click('#olderBatch')
   assert.match(await p.innerText('#batchInfo'),/Program.cs 28 行/)
   assert.match(await p.innerText('#batchInfo'),/原因の仮説/)
   await click('#batchInfo .movie button')
   await p.waitForFunction(()=>document.querySelector('video')?.currentTime>0)
   await click('#batchInfo .movie button:first-child')
   await p.waitForFunction(()=>document.querySelector('video')?.currentTime>0)
   await click('#runHistory summary')
   await p.waitForSelector('#runRows button')
   assert.equal(await p.locator('#runGroup option').count(),2)
   for(const [v,pattern] of [[4,/2 \/ 8（25%）/],[5,/判定可能な試行なし/]]){
     await version(v)
     await click('#runHistory summary')
     await p.selectOption('#runSource','manual')
     await idle()
     const text=await p.innerText('#runRate')
     console.log(text)
     assert.match(text,pattern)
     assert.match(text,v===4?/録画設定あり/:/録画設定なし/)
   }
   assert.deepEqual(writes,[server+'/api/projects/session'])
   assert.deepEqual(errors,[])
   console.log('PASS playback only, AI separation, manual mixed outcomes and invalid-only group')
 }finally{await browser.close()}
})()
