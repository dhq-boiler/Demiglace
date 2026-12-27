'use strict'
let mdSession,mdTemplate
function clearMarkdown(){
  if(mdSession)for(const url of mdSession.urls)URL.revokeObjectURL(url)
  mdSession=null
  el('mdHost').replaceChildren()
  el('mdPicker').value=''
  el('mdStatus').textContent=''
}
function imagePath(id){return '](/issue-images/'+id+')'}
function activeImages(s){
  return [...s.pending].filter(([id])=>s.source.value.includes(imagePath(id)))
}
function updateMarkdown(s){
  const view=s.editor?.isPreview()
  el('mdPreview').textContent=view?'編集に戻る':'プレビュー'
  el('mdImage').disabled=!!view||!s.editor||s.processing
  el('mdPreview').disabled=!s.editor||s.processing
  el('mdMode').disabled=s.processing
  const n=s.source.value.length
  const added=activeImages(s)
  el('mdCount').textContent=n+' / 8000文字'+(added.length?' ・ 未保存の画像 '+added.length+'枚':'')
  el('mdCount').classList.toggle('error',n>8000)
}
async function insertMarkdownImage(s,file,range){
  if(!file||s!==mdSession||!canEditMarkdown()||s.processing||s.editor.isPreview())return
  s.processing=true
  updateMarkdown(s)
  const status=el('mdStatus')
  try{
    if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>16*1024*1024)
      throw Error('16 MiB 以下の PNG・JPEG・WebP を選んでください。')
    status.textContent='画像を準備中…'
    const image=await createImageBitmap(file)
    const canvas=document.createElement('canvas')
    try{
      if(image.width*image.height>16777216)throw Error('画像の解像度を下げてください。')
      canvas.width=image.width
      canvas.height=image.height
      canvas.getContext('2d').drawImage(image,0,0)
    }finally{image.close()}
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'))
    if(s!==mdSession)return
    if(!range.current())throw Error('編集位置が変わりました。もう一度挿入してください。')
    const id=crypto.randomUUID()
    const label=range.text.slice(range.start,range.end).replace(/[\[\]\r\n]/g,' ').trim()||'画像'
    const markdown='!['+label+imagePath(id)
    if(range.text.length-range.end+range.start+markdown.length>8000)throw Error('画像を含めて8000文字以内にしてください。')
    const added=activeImages(s)
    if(!blob||added.length>=12||added.reduce((size,[,b])=>size+b.size,blob.size)>1048576)
      throw Error('今回追加する画像は PNG 変換後の合計で 1 MiB・12枚までです。画像を縮小してください。')
    s.pending.set(id,blob)
    range.insert(range.start,range.end,markdown,0)
    status.textContent='画像を挿入しました。課題を保存すると共有されます。'
  }catch(error){
    if(s===mdSession)status.textContent=error.name==='Error'?error.message:'画像を読み取れませんでした。'
  }finally{
    s.processing=false
    if(s===mdSession)updateMarkdown(s)
  }
}
async function markdownImages(){
  const s=mdSession
  if(!s)return []
  if(s.processing)throw Error('画像の準備が終わってから保存してください。')
  if(s.source.value.length>8000)throw Error('詳細は8000文字以内にしてください。')
  return Promise.all(activeImages(s).map(async([id,blob])=>{
    const data=await new Promise((resolve,reject)=>{
      const reader=new FileReader()
      reader.onload=()=>resolve(reader.result.split(',')[1])
      reader.onerror=reject
      reader.readAsDataURL(blob)
    })
    return {id,data}
  }))
}
async function showMarkdownImage(s,img){
  const id=img.dataset.issueImage
  try{
    let blob=s.pending.get(id)
    if(!blob){
      if(!s.files.has(id))throw Error()
      const file=await api('/'+s.project+'/attachments/'+id,'GET',undefined,true)
      blob=new Blob([file],{type:'image/png'})
    }
    if(s!==mdSession||!img.isConnected)return
    const url=URL.createObjectURL(blob)
    s.urls.push(url)
    img.src=url
    img.onerror=()=>img.replaceWith('画像を表示できません')
  }catch{img.replaceWith('画像を取得できません（期限・権限・接続を確認）')}
}
function mountMarkdown(entries){
  clearMarkdown()
  const s=mdSession={project:selected,source:fields.namedItem('body'),pending:new Map(),urls:[],processing:false,
    files:new Set(entries.filter(e=>e.kind==='normal'&&!e.unavailable).map(e=>e.id))}
  for(const id of ['mdMode','mdImage','mdPreview','mdHelp'])el(id).hidden=!canEditMarkdown()
  el('mdMode').parentElement.hidden=!canEditMarkdown()
  el('mdMode').onchange=()=>openMarkdownFrame(s,s.editor?.isPreview())
  el('mdPreview').onclick=()=>s.editor.setPreview(!s.editor.isPreview())
  el('mdImage').onclick=()=>{
    const range=s.editor.mediaSelection()
    const pick=el('mdPicker')
    pick.value=''
    pick.onchange=()=>insertMarkdownImage(s,pick.files[0],range)
    pick.click()
  }
  openMarkdownFrame(s,!canEditMarkdown()||!!s.source.value)
}
async function openMarkdownFrame(s,preview){
  const frame=document.createElement('iframe')
  frame.title='詳細の Markdown エディタ'
  const host=el('mdHost')
  host.replaceChildren(frame)
  const active=()=>mdSession===s&&host.firstChild===frame
  s.editor=null
  s.source.hidden=true
  updateMarkdown(s)
  function fallback(){
    if(!active())return
    frame.remove()
    s.source.hidden=false
    el('mdStatus').textContent='エディタを読み込めません。Markdown 原文を表示しています。'
  }
  try{
    if(!mdTemplate){
      const response=await fetch('/ponkotsu/index.html')
      if(!response.ok)throw Error()
      mdTemplate=await response.text()
    }
    if(!active())return
    const mode=canEditMarkdown()?el('mdMode').value:'reader'
    frame.onload=()=>{
      if(!active()||frame.contentWindow.location.href==='about:blank')return
      try{
        const win=frame.contentWindow,doc=win.document,editor=win.postwpEditor
        const input=doc.getElementById('editor_content')
        const output=doc.getElementById('markdownPreview')
        const fragment=win.postwpPreviewFragment
        win.postwpPreviewFragment=html=>{
          const content=fragment(html)
          const images=Array.from(content.querySelectorAll('img[data-issue-image]'))
          queueMicrotask(()=>{
            if(!active())return
            for(const url of s.urls)URL.revokeObjectURL(url)
            s.urls=[]
            for(const img of images)showMarkdownImage(s,img)
          })
          return content
        }
        doc.getElementById('toolbar-preview-btn')?.style.setProperty('display','none')
        output.setAttribute('aria-label','詳細のプレビュー')
        input.setAttribute('aria-label','詳細')
        editor.setText(s.source.value)
        editor.setPreview(preview)
        s.editor=editor
        updateMarkdown(s)
        if(!canEditMarkdown())return
        input.addEventListener('keydown',event=>{
          if(active()&&canEditMarkdown()&&!editor.isPreview())handleSubmitKey(event,el('report'),true)
        },true)
        win.addEventListener('postwp-open-media',()=>el('mdImage').click())
        input.addEventListener('paste',event=>{
          const image=Array.from(event.clipboardData?.files||[]).find(f=>f.type.startsWith('image/'))
          if(!image)return
          event.preventDefault()
          event.stopImmediatePropagation()
          insertMarkdownImage(s,image,editor.mediaSelection())
        },true)
        win.addEventListener('postwp-change',()=>{
          if(!active())return
          const value=editor.getText()
          if(value!==s.source.value){
            s.source.value=value
            dirty=true
          }
          updateMarkdown(s)
        })
      }catch{fallback()}
    }
    frame.srcdoc=mdTemplate.replace('<html lang="ja">','<html lang="ja" data-mode="'+mode+'">')
      .replace('<head>',`<head><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src data: 'self'; img-src blob:; frame-src 'self'; form-action 'none'"><base href="/ponkotsu/">`)
  }catch{fallback()}
}

function canEditMarkdown(){return writable&&!approvalLocked(current?.state)}
