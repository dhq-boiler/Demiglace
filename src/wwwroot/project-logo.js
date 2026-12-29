'use strict'
let logoEpoch=0,logoEdit=0,logoVersion,logoDraft,logoSaving=false
function paintLogo(canvas,pixels){
  canvas.hidden=!pixels
  const ctx=canvas.getContext('2d')
  ctx.clearRect(0,0,96,96)
  if(pixels){
    const bytes=Uint8ClampedArray.from(atob(pixels),c=>c.charCodeAt(0))
    ctx.putImageData(new ImageData(bytes,96,96),0,0)
  }
}
function clearLogos(){
  logoEpoch++
  paintLogo(el('projectLogo'),null)
}
function displayLogo(project,entry,data){
  let canvas=entry.querySelector('canvas')
  if(!canvas&&data.pixels){
    canvas=document.createElement('canvas')
    canvas.width=canvas.height=96
    canvas.className='projectLogo'
    canvas.setAttribute('aria-hidden','true')
    entry.prepend(canvas)
  }
  if(canvas)paintLogo(canvas,data.pixels)
  if(project===selected)paintLogo(el('projectLogo'),data.pixels)
}
async function loadLogo(project,entry){
  const epoch=logoEpoch
  try{
    const data=await api('/'+project+'/logo')
    if(epoch===logoEpoch&&entry.isConnected&&Number(entry.dataset.logoVersion||0)<=data.revision)
      displayLogo(project,entry,data)
  }catch{
    if(epoch===logoEpoch&&entry.isConnected)entry.append(node('small',dgText('ロゴ取得失敗')))
  }
}
function resetLogoSettings(){
  logoEdit++
  logoDraft=logoVersion=null
  logoSaving=false
  el('logoSettings').inert=false
  el('logoSettings').hidden=true
  el('logoFile').value=el('logoStatus').textContent=''
  el('logoFile').disabled=el('saveLogo').disabled=el('removeLogo').disabled=true
  paintLogo(el('logoPreview'),null)
  el('logoEmpty').hidden=false
}
function showLogoSettings(data){
  logoVersion=data.revision
  logoDraft=null
  el('logoFile').value=''
  el('logoFile').disabled=false
  el('saveLogo').disabled=true
  el('removeLogo').disabled=!data.pixels
  el('logoEmpty').hidden=!!data.pixels
  paintLogo(el('logoPreview'),data.pixels)
}
async function openLogoSettings(){
  const generation=++logoEdit
  el('logoSettings').hidden=false
  try{
    const data=await api('/'+selected+'/logo')
    if(generation===logoEdit)showLogoSettings(data)
  }catch(error){
    if(generation===logoEdit)el('logoStatus').textContent=error.message
  }
}
el('logoFile').onchange=async event=>{
  const file=event.target.files[0]
  if(!file||logoSaving)return
  const generation=++logoEdit
  el('saveLogo').disabled=true
  const status=el('logoStatus')
  status.textContent=dgText('プレビューを準備中…')
  try{
    if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>4194304)
      throw Error(dgText('4 MiB 以下の PNG・JPEG・WebP を選んでください。'))
    const bitmap=await createImageBitmap(file)
    try{
      if(generation!==logoEdit)return
      if(bitmap.width*bitmap.height>16777216)throw Error(dgText('画像の解像度を下げてください。'))
      const scale=96/Math.max(bitmap.width,bitmap.height)
      const w=bitmap.width*scale,h=bitmap.height*scale
      const canvas=document.createElement('canvas')
      canvas.width=canvas.height=96
      const ctx=canvas.getContext('2d')
      ctx.drawImage(bitmap,(96-w)/2,(96-h)/2,w,h)
      const pixels=ctx.getImageData(0,0,96,96).data
      logoDraft=btoa(String.fromCharCode(...pixels))
      paintLogo(el('logoPreview'),logoDraft)
      el('logoEmpty').hidden=true
      status.textContent=dgText('プレビューを確認して「ロゴを保存」を押してください。')
      el('saveLogo').disabled=false
    }finally{bitmap.close()}
  }catch(error){
    if(generation!==logoEdit)return
    el('logoFile').value=''
    status.textContent=error.name==='Error'?error.message:dgText('画像を読み取れませんでした。')
    el('saveLogo').disabled=!logoDraft
  }
}
async function saveLogo(remove){
  if(logoSaving||logoVersion===null||(!remove&&!logoDraft))return
  if(remove&&!confirm(dgText('参加者全員の画面からプロジェクトロゴを解除しますか？')))return
  const generation=++logoEdit,project=selected
  logoSaving=true
  el('logoSettings').inert=true
  const status=el('logoStatus')
  status.textContent=dgText('保存中…')
  try{
    const data=await api('/'+project+'/logo','PUT',{revision:logoVersion,pixels:remove?null:logoDraft,remove})
    if(generation!==logoEdit)return
    showLogoSettings(data)
    const entry=el('projects').querySelector('[data-project="'+project+'"]')
    entry.dataset.logoVersion=data.revision
    displayLogo(project,entry,data)
    status.textContent=remove?dgText('ロゴを解除しました。'):dgText('ロゴを保存しました。')
  }catch(error){
    if(generation===logoEdit)status.textContent=error.message
  }finally{
    if(generation===logoEdit){
      logoSaving=false
      el('logoSettings').inert=false
      el('logoFile').focus()
    }
  }
}
el('saveLogo').onclick=()=>saveLogo(false)
el('removeLogo').onclick=()=>saveLogo(true)
