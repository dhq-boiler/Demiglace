const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const {port,project,key,reader}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const server='https://127.0.0.1:'+port
const flowUrl=server+'/api/projects/'+project+'/issue-flow'

;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
  async function openCharter(apiKey,lang='ja',width=1360){
   const page=await browser.newPage({ignoreHTTPSErrors:true,viewport:{width,height:870},
     reducedMotion:width<500?'reduce':'no-preference'})
   page.setDefaultTimeout(9000)
   await page.addInitScript(value=>localStorage.setItem('demiglace.language',value),lang)
   await page.goto(server+'/projects/'+project+'/charter')
   await page.fill('#key',apiKey)
   await page.press('#key','Enter')
   await page.waitForSelector('#charterGraph .flowState')
   return page
  }
  async function readFlow(page){
   const response=await page.request.get(flowUrl,{headers:{Authorization:'Bearer '+key}})
   assert.equal(response.status(),200)
   return response.json()
  }
  async function openEditor(page){
   await page.click('#configureFlow')
   await page.waitForSelector('#flowEditor[open]')
  }
  const graphOrder=(page,id='flowGraph')=>page.locator('#'+id+' .flowState').evaluateAll(nodes=>nodes.map(n=>n.dataset.id))
  const graphState=(page,id)=>page.locator('#flowGraph .flowState[data-id="'+id+'"]')
  const stateLabels=(page,id)=>page.locator(id).allTextContents()
  const discard=async page=>{
   page.once('dialog',dialog=>dialog.accept())
   await page.click('#closeFlow')
   await page.waitForSelector('#flowEditor',{state:'hidden'})
  }
  const save=async(page,status)=>{
   const response=page.waitForResponse(r=>r.url()===flowUrl&&r.request().method()==='PUT')
   await page.click('#saveFlow')
   const result=await response
   assert.equal(result.status(),status)
   return result
  }

  const page=await openCharter(key)
  const initial=await readFlow(page)
  const original=initial.nodes.map(n=>n.id)
  assert(Number.isInteger(initial.orderRevision))
  assert(original.length>=7&&['open','working','review','done'].every(id=>original.includes(id)))
  assert(initial.nodes.some(n=>n.approver))
  assert(initial.nodes.some(n=>n.terminal&&n.id!=='done'))
  assert(initial.nodes.some(n=>!n.approver&&!n.terminal&&!['open','working','review','done'].includes(n.id)))
  const automatic=initial.aiCompletion.routes[0]
  await page.locator('#handoffCharter .assignmentDiagram>summary').click()
  await page.waitForSelector('#handoffCharter .handoffStage')
  const handoffLabels=await stateLabels(page,'#handoffCharter .handoffStageName strong')

  // G1 · Every state can move, including built-in, approval and terminal states.
  await openEditor(page)
  const left=page.locator('#moveFlowLeft'),right=page.locator('#moveFlowRight')
  assert.equal(await left.textContent(),'← 左へ移動')
  assert.equal(await right.textContent(),'右へ移動 →')
  assert(await left.isDisabled()&&await right.isDisabled())
  for(const [index,id] of original.entries()){
   const state=graphState(page,id)
   const step=index===0?1:-1
   await state.click()
   const move=step===1?right:left
   const reverse=step===1?left:right
   await move.click()
   const adjacent=original.slice()
   ;[adjacent[index],adjacent[index+step]]=[adjacent[index+step],adjacent[index]]
   assert.deepEqual(await graphOrder(page),adjacent)
   assert.equal(await state.getAttribute('aria-pressed'),'true')
   assert(await move.evaluate(n=>n===document.activeElement))
   await reverse.click()
   assert.deepEqual(await graphOrder(page),original)
   assert(await page.locator('#saveFlow').isDisabled())
   await page.click('#clearNode')
  }

  // G3 · Neither endpoint wraps, and rejecting or accepting discard preserves the saved order.
  for(const [id,blocked] of [[original[0],left],[original.at(-1),right]]){
   await graphState(page,id).click()
   assert(await blocked.isDisabled())
   await blocked.focus()
   await page.keyboard.press('Enter')
   assert.deepEqual(await graphOrder(page),original)
   await page.click('#clearNode')
  }
  await graphState(page,original[0]).click()
  await right.click()
  const reordered=await graphOrder(page)
  page.once('dialog',dialog=>dialog.dismiss())
  await page.click('#closeFlow')
  assert(await page.isVisible('#flowEditor'))
  assert.deepEqual(await graphOrder(page),reordered)
  await discard(page)
  await openEditor(page)
  assert.deepEqual(await graphOrder(page),original)
  assert(await page.locator('#saveFlow').isDisabled())

  // G4 · The reader sees the saved diagram but cannot change it, even through the API.
  const readerPage=await openCharter(reader)
  assert(await readerPage.isHidden('#configureFlow'))
  assert.equal(await readerPage.locator('#charterGraph button').count(),0)
  const forbidden=await readerPage.request.put(flowUrl,{headers:{Authorization:'Bearer '+reader},
    data:{...initial,nodes:reordered.map(id=>initial.nodes.find(n=>n.id===id))}})
  assert.equal(forbidden.status(),403)
  await readerPage.close()

  // G5 · English and Japanese controls work by keyboard, and a narrow viewport scrolls to the selection.
  const narrow=await openCharter(key,'en',375)
  await openEditor(narrow)
  assert.equal(await narrow.locator('#moveFlowLeft').innerText(),'← Move left')
  assert.equal(await narrow.locator('#moveFlowRight').innerText(),'Move right →')
  assert.match(await narrow.locator('#flowOrderHelp').innerText(),/Left or Right Arrow/)
  assert(await narrow.locator('#flowEditor').evaluate(n=>n.scrollWidth<=n.clientWidth))
  const selected=graphState(narrow,original[0])
  await selected.focus()
  await narrow.keyboard.press('Space')
  await narrow.keyboard.press('ArrowRight')
  assert.match(await narrow.locator('#flowStatus').innerText(),/position 2 of /)
  assert(await selected.evaluate(n=>n===document.activeElement&&getComputedStyle(n).animationName==='none'))
  await narrow.waitForFunction(()=>document.querySelector('#flowViewport').scrollLeft>0)
  assert.deepEqual(await graphOrder(narrow),reordered)

  // G2 · A display-only save leaves the rules and AI completion intact and refreshes both views.
  const priorConditions=await stateLabels(page,'#charterEdges .line')
  await graphState(page,original[0]).click()
  await page.keyboard.press('ArrowRight')
  assert.match(await page.locator('#flowStatus').innerText(),/左から2番目/)
  assert.deepEqual(await graphOrder(page),reordered)
  const result=await save(page,200)
  const saved=await result.json()
  assert.equal(result.request().postDataJSON().orderRevision,initial.orderRevision)
  assert.equal(saved.orderRevision,initial.orderRevision+1)
  assert.equal(saved.revision,initial.revision)
  assert.deepEqual(saved.nodes,reordered.map(id=>initial.nodes.find(n=>n.id===id)))
  assert.deepEqual(saved.edges,initial.edges)
  assert.deepEqual(saved.aiCompletion,initial.aiCompletion)
  assert.deepEqual(saved.reviewStages,initial.reviewStages)
  await page.waitForSelector('#home:not([inert]) #handoffCharter .assignmentDiagram:not([open])>summary')
  await page.locator('#handoffCharter .assignmentDiagram>summary').click()
  await page.waitForSelector('#handoffCharter .handoffStage')
  assert.deepEqual((await graphOrder(page,'charterGraph')).filter(id=>original.includes(id)),reordered)
  assert.deepEqual(await stateLabels(page,'#charterEdges .line'),priorConditions)
  assert.deepEqual(await stateLabels(page,'#handoffCharter .handoffStageName strong'),
    reordered.map(id=>handoffLabels[original.indexOf(id)]))

  // G4 · A stale draft cannot overwrite the newer order and can reload the saved version.
  await narrow.keyboard.press('ArrowRight')
  const stale=await graphOrder(narrow)
  assert.notDeepEqual(stale,reordered)
  await save(narrow,409)
  await narrow.waitForSelector('#flowStatus.error')
  assert.match(await narrow.locator('#flowStatus').innerText(),/Settings changed/)
  assert.deepEqual(await graphOrder(narrow),stale)
  narrow.once('dialog',dialog=>dialog.accept())
  await narrow.click('#reloadFlow')
  await narrow.waitForSelector('#flowEditor[open] #saveFlow:disabled')
  assert.deepEqual(await graphOrder(narrow),reordered)

  // G2 · An AI completion edit and a reorder save in the same PUT.
  await narrow.click('#flowCompletion summary')
  await narrow.selectOption('#flowCompletionRoutes select[data-from="'+automatic.from+'"]','')
  await graphState(narrow,original[0]).click()
  await narrow.click('#moveFlowLeft')
  await save(narrow,200)
  await narrow.waitForSelector('#flowEditor',{state:'hidden'})
  const combined=await readFlow(narrow)
  assert.deepEqual(combined.nodes,initial.nodes)
  assert.deepEqual(combined.edges,initial.edges)
  assert.equal(combined.revision,initial.revision)
  assert.equal(combined.orderRevision,saved.orderRevision+1)
  assert.deepEqual(combined.aiCompletion.routes,initial.aiCompletion.routes.filter(r=>r.from!==automatic.from))
  console.log('PASS #207 G1–G5')
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
