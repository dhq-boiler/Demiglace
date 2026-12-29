const assert=require('node:assert/strict')

module.exports=async function checkDiagrams(page){
  const host=page.locator('#basicDoc .docCurrent .docBody iframe')
  await host.waitFor()
  const sources=[
    'flowchart TB\n subgraph Clients["利用者"]\n A["閲覧者"]\n end\n A -->|HTTPS| B["Web / API"]',
    'erDiagram\n PROJECT ||--o{ ISSUE : contains',
    'flowchart LR\n A --> B'
  ]
  const body=sources.map(s=>'```mermaid\n'+s+'\n```').join('\n\n')
  await page.route('**/api/projects/*/documents',async route=>{
    const response=await route.fetch(),data=await response.json()
    data.current.find(d=>d.kind==='basic').body=body
    await route.fulfill({response,json:data})
  })
  await page.addInitScript(()=>{
    const create=URL.createObjectURL,revoke=URL.revokeObjectURL
    window.urls={created:[],released:[],violations:[]}
    URL.createObjectURL=blob=>{
      const url=create.call(URL,blob)
      if(blob.type.startsWith('image/svg+xml'))urls.created.push(url)
      return url
    }
    URL.revokeObjectURL=url=>{urls.released.push(url);revoke.call(URL,url)}
    addEventListener('securitypolicyviolation',e=>urls.violations.push(e.effectiveDirective))
  })
  await page.evaluate(()=>history.replaceState(null,'',location.pathname+'#history'))
  await page.reload()
  const frame=host.contentFrame(),preview=frame.locator('#markdownPreview')
  await preview.locator('.ponkotsu-diagram').nth(2).waitFor({state:'attached'})
  assert(await host.isHidden())
  assert.equal(await frame.locator('.ponkotsu-render-frame,.ponkotsu-diagram-image,.ponkotsu-render-error').count(),0,
    'G1 a hidden document must wait for layout before measuring Mermaid text')
  await page.getByRole('tab',{name:'現行版'}).click()
  const results=preview.locator('.ponkotsu-diagram-image,.ponkotsu-render-error')
  await results.nth(2).waitFor({state:'attached',timeout:18000})
  const images=await results.evaluateAll(items=>items.map(i=>i.naturalWidth>0&&i.naturalHeight>0&&i.src.startsWith('blob:')))
  assert.deepEqual(images,[true,true,true],'G1 all three diagrams must load in the current document')
  const policy=await frame.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute('content')
  assert.match(policy,/img-src blob:;/)
  assert.deepEqual(await preview.evaluate(()=>urls.violations),[])
  assert.equal(await preview.locator('svg,script').count(),0)
  await page.setViewportSize({width:360,height:780})
  assert(await preview.evaluate(e=>e.scrollWidth<=e.clientWidth+1))
  const checks=await preview.evaluate(async (root,source)=>{
    const renderer=window.PonkotsuRender
    const real=URL.createObjectURL
    async function display(text,lang){
      const box=document.createElement('div'),pre=document.createElement('pre')
      box.lang=lang
      pre.className='ponkotsu-mermaid'
      pre.textContent=text
      box.append(pre)
      root.append(box)
      await renderer.render(box)
      const result={kept:box.querySelector('pre')?.textContent===text,error:box.querySelector('.ponkotsu-render-error')?.textContent}
      box.remove()
      return result
    }
    const invalid=await display('unknownDiagram\n Abc','ja')
    URL.createObjectURL=()=>real(new Blob(['invalid'],{type:'image/svg+xml'}))
    const failed=await display(source,'en')
    const controller=new AbortController()
    URL.createObjectURL=blob=>{
      const url=real(blob)
      queueMicrotask(()=>controller.abort())
      return url
    }
    const abort=await renderer.diagramImage(source,root,{signal:controller.signal}).then(()=>false,e=>e.name==='AbortError')
    URL.createObjectURL=real
    const next=await renderer.diagramImage(source,root)
    return {invalid,failed,abort,recovered:next.naturalWidth>0,...urls}
  },sources[2])
  assert(checks.invalid.kept&&checks.failed.kept)
  assert.match(checks.invalid.error,/図の種類を読み取れません/)
  assert.match(checks.failed.error,/Diagram image unavailable/)
  assert(checks.abort&&checks.recovered)
  assert.equal(checks.created.length,6)
  assert.deepEqual(checks.created,checks.released)
  assert.deepEqual(checks.violations,[])
  const blocked=await preview.evaluate(()=>new Promise(resolve=>{
    const image=new Image()
    image.onload=()=>resolve(false)
    image.onerror=()=>resolve(true)
    image.src='data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'
  }))
  assert(blocked,'G2 direct data images must still be denied')
  await page.setViewportSize({width:1152,height:820})
  await page.goto(new URL('/ponkotsu/index.html',page.url()).href)
  await page.evaluate(()=>{
    window.PonkotsuMermaidCatalog=window.PonkotsuMermaidCatalog.slice(0,1)
    window.PonkotsuMermaidGuide.open({lang:'en',onInsert(){}})
  })
  const sample=page.locator('.pmd-sample'),viewer=page.locator('#ponkotsu-mermaid-viewer')
  await sample.locator('img').waitFor()
  for(let i=0;i<2;i++){
    await sample.click()
    await viewer.locator('img').evaluate(img=>img.decode())
    await viewer.locator('[data-action=close]').click()
    await sample.locator('img').evaluate(img=>img.decode())
  }
  assert(await sample.evaluate(e=>document.activeElement===e))
  assert.deepEqual(await page.evaluate(()=>urls.created),await page.evaluate(()=>urls.released))
  await page.close()
  console.log('PASS #158 G1-G5 history-first Markdown diagrams, blob-only image policy, syntax and image errors, cancellation, recovery, narrow view and guide zoom')
}
