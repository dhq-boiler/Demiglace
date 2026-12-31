'use strict'
// Only the test fixture can choose the region and exact, non-personal texts.
async function captureRegion(page,region,safeText){
  if(!/^https:\/\/127\.0\.0\.1:\d+\//.test(page.url())||await region.count()!==1)throw Error('Use one local fixture region')
  await region.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}))
  await region.scrollIntoViewIfNeeded()
  const rect=await region.boundingBox()
  if(!rect||rect.width*rect.height>375000||rect.width>1023||rect.height>719)throw Error('Check the capture area')
  const allowed=await region.evaluate((e,labels)=>{
    if(!e.isConnected||e.querySelector('input,textarea,select,canvas,picture,img,video,object,iframe,svg,embed,form,[contenteditable]'))return 'control'
    for(const item of [e,...e.querySelectorAll('*')]){
      const css=getComputedStyle(item)
      if(css.backgroundImage!=='none'||css.listStyleImage!=='none')return 'image'
      for(const pseudo of ['::before','::after']){
        const c=getComputedStyle(item,pseudo)
        if(c.backgroundImage!=='none'||!['none','normal','""'].includes(c.content))return 'generated content'
      }
      for(const n of item.childNodes)if(n.nodeType===3&&n.textContent.trim()&&!labels.includes(n.textContent.trim()))return 'unexpected label'
    }
    return true
  },safeText)
  if(allowed!==true)throw Error('Unapproved region: '+allowed)
  const cls='dg-safe-'+require('node:crypto').randomUUID()
  const style='body *:not(.'+cls+'):not(.'+cls+' *):not(:has(.'+cls+')) {visibility:hidden!important}'
  let png
  await region.evaluate((e,id)=>e.classList.add(id),cls)
  try{
    png=await region.screenshot({animations:'disabled',scale:'css',type:'png',style})
  }finally{
    await region.evaluate((e,id)=>e.classList.remove(id),cls)
  }
  return page.evaluate(async raw=>{
    const file=new Blob([Uint8Array.from(atob(raw),v=>v.charCodeAt(0))],{type:'image/png'})
    const img=await createImageBitmap(file),{width,height}=img
    if(width*height>390000||width>1024||height>720)throw Error('Capture dimensions changed')
    const canvas=new OffscreenCanvas(width,height),ctx=canvas.getContext('2d')
    ctx.drawImage(img,0,0)
    img.close()
    const pixels=ctx.getImageData(0,0,width,height).data
    let values=''
    for(let i=0;i<pixels.length;i+=4)values+=String.fromCharCode((pixels[i]&224)|((pixels[i+1]>>3)&28)|(pixels[i+2]>>6))
    return {width,height,pixels:btoa(values),masked:true}
  },png.toString('base64'))
}
async function submitRegion(key,page,region,labels){
  const image=await captureRegion(page,region,labels)
  if(new Set(Buffer.from(image.pixels,'base64')).size<3)throw Error('Empty fixture image')
  if(process.env.DG_CAPTURE_OUTPUT)require('node:fs').writeFileSync(process.env.DG_CAPTURE_OUTPUT,
    JSON.stringify([{key,image}]),{flag:'wx'})
}
module.exports={captureRegion,submitRegion}
