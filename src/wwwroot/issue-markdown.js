'use strict'
let mdTemplate
function createMarkdown(comment=false,reader=null){
  let mdSession
  const label=comment?dgText('コメント'):dgText('詳細')
  const limit=comment?4000:8000
  const control=id=>el(comment?'noteMd'+id.slice(2):id)
  const canEditMarkdown=()=>!reader&&writable&&(comment||!approvalLocked(current?.state)&&!postScope.lockBody())
  function clearMarkdown(){
    if(mdSession)for(const url of mdSession.urls)URL.revokeObjectURL(url)
    mdSession?.observer?.disconnect()
    mdSession?.removeOutline?.()
    mdSession=null
    if(reader)return
    control('mdHost').replaceChildren()
    control('mdPicker').value=''
    control('mdStatus').textContent=''
  }
  function imagePath(id){return '](/issue-images/'+id+')'}
  function activeImages(s){
    return [...s.pending].filter(([id])=>s.source.value.includes(imagePath(id)))
  }
  function updateMarkdown(s){
    if(reader)return
    const view=s.editor?.isPreview()
    control('mdPreview').textContent=view?dgText('編集に戻る'):dgText('プレビュー')
    control('mdImage').disabled=!!view||!s.editor||s.processing
    control('mdPreview').disabled=!s.editor||s.processing
    control('mdMode').disabled=s.processing
    const n=s.source.value.length
    const added=activeImages(s)
    control('mdCount').textContent=n+' / '+limit+dgText('文字')+(added.length?dgText(' ・ 未保存の画像 ')+added.length+dgText('枚'):'')
    control('mdCount').classList.toggle('error',n>limit)
  }
  async function insertMarkdownImage(s,file,range){
    if(postScope.isPublic(comment))return
    if(!file||s!==mdSession||!canEditMarkdown()||s.processing||s.editor.isPreview())return
    s.processing=true
    updateMarkdown(s)
    const status=control('mdStatus')
    try{
      if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>16*1024*1024)
        throw Error(dgText('16 MiB 以下の PNG・JPEG・WebP を選んでください。'))
      status.textContent=dgText('画像を準備中…')
      const image=await createImageBitmap(file)
      const canvas=document.createElement('canvas')
      try{
        if(image.width*image.height>16777216)throw Error(dgText('画像の解像度を下げてください。'))
        canvas.width=image.width
        canvas.height=image.height
        canvas.getContext('2d').drawImage(image,0,0)
      }finally{image.close()}
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'))
      if(s!==mdSession)return
      if(!range.current())throw Error(dgText('編集位置が変わりました。もう一度挿入してください。'))
      const id=crypto.randomUUID()
      const label=range.text.slice(range.start,range.end).replace(/[\[\]\r\n]/g,' ').trim()||dgText('画像')
      const markdown='!['+label+imagePath(id)
      if(range.text.length-range.end+range.start+markdown.length>limit)throw Error(dgText('画像を含めて')+limit+dgText('文字以内にしてください。'))
      const added=activeImages(s)
      if(!blob||added.length>=12||added.reduce((size,[,b])=>size+b.size,blob.size)>1048576)
        throw Error(dgText('今回追加する画像は PNG 変換後の合計で 1 MiB・12枚までです。画像を縮小してください。'))
      s.pending.set(id,blob)
      range.insert(range.start,range.end,markdown,0)
      status.textContent=dgText('画像を挿入しました。保存すると共有されます。')
    }catch(error){
      if(s===mdSession)status.textContent=error.name==='Error'?error.message:dgText('画像を読み取れませんでした。')
    }finally{
      s.processing=false
      if(s===mdSession)updateMarkdown(s)
    }
  }
  async function markdownImages(){
    const s=mdSession
    if(!s)return []
    if(s.processing)throw Error(dgText('画像の準備が終わってから保存してください。'))
    if(s.source.value.length>limit)throw Error(label+dgText('は')+limit+dgText('文字以内にしてください。'))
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
      img.onerror=()=>img.replaceWith(dgText('画像を表示できません'))
    }catch{img.replaceWith(dgText('画像を取得できません（期限・権限・接続を確認）'))}
  }
  function mountMarkdown(entries){
    clearMarkdown()
    const s=mdSession={project:selected,source:reader?{value:reader.text}:comment?el('note'):fields.namedItem('body'),pending:new Map(),urls:[],processing:false,
      files:new Set(entries.filter(e=>e.kind==='normal'&&!e.unavailable).map(e=>e.id))}
    if(reader)return openMarkdownFrame(s,true)
    for(const id of ['mdMode','mdImage','mdPreview','mdHelp'])control(id).hidden=!canEditMarkdown()
    postScope.images(comment,canEditMarkdown())
    control('mdMode').parentElement.hidden=!canEditMarkdown()
    control('mdMode').onchange=()=>openMarkdownFrame(s,s.editor?.isPreview())
    control('mdPreview').onclick=()=>s.editor.setPreview(!s.editor.isPreview())
    control('mdImage').onclick=()=>{
      const range=s.editor.mediaSelection()
      const pick=control('mdPicker')
      pick.value=''
      pick.onchange=()=>insertMarkdownImage(s,pick.files[0],range)
      pick.click()
    }
    openMarkdownFrame(s,!canEditMarkdown()||!!s.source.value)
  }
  async function openMarkdownFrame(s,preview){
    const frame=document.createElement('iframe')
    frame.title=reader?(reader.title||dgText('コメント本文')):label+dgText('の Markdown エディタ')
    const host=reader?.host||control('mdHost')
    host.replaceChildren(frame)
    const active=()=>mdSession===s&&frame.parentNode===host
    if(comment&&!reader)frame.focus()
    s.observer?.disconnect()
    s.editor=null
    s.source.hidden=true
    updateMarkdown(s)
    function fallback(){
      if(!active())return
      frame.remove()
      if(reader){host.textContent=reader.text;return}
      s.source.hidden=false
      control('mdStatus').textContent=dgText('エディタを読み込めません。Markdown 原文を表示しています。')
    }
    try{
      if(!mdTemplate){
        const response=await fetch('/ponkotsu/index.html')
        if(!response.ok)throw Error()
        mdTemplate=await response.text()
      }
      if(!active())return
      const mode=canEditMarkdown()?control('mdMode').value:'reader'
      frame.onload=()=>{
        if(!active()||frame.contentWindow.location.href==='about:blank')return
        try{
          const win=frame.contentWindow,doc=win.document,editor=win.postwpEditor
          dgLocalizeShell(doc)
          if(reader?.language)doc.documentElement.lang=reader.language
          const input=doc.getElementById('editor_content')
          const output=doc.getElementById('markdownPreview')
          const fragment=win.postwpPreviewFragment
          win.postwpPreviewFragment=html=>{
            const content=fragment(html)
            if(reader?.scope)passageLinks(doc,content,reader.scope,active)
            if(reader?.fullText && host.matches('.docBody,#currentPrinciples')){
              queueMicrotask(()=>{
                if(!active())return
                s.removeOutline?.()
                s.removeOutline=attachDocumentOutline(host,output,frame)
              })
            }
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
          output.setAttribute('aria-label',reader?.title||label+dgText('のプレビュー'))
          input.setAttribute('aria-label',label)
          editor.setText(s.source.value)
          editor.setPreview(preview)
          s.editor=editor
          updateMarkdown(s)
          if(reader){
            const resize=()=>{
              if(!active()||!output.getClientRects().length)return
              const height=output.scrollHeight
              frame.style.height=(reader.fullText?height+4:Math.min(640,Math.max(72,height+42)))+'px'
            }
            s.observer=new win.ResizeObserver(resize)
            s.observer.observe(output)
            resize()
            return
          }
          if(!canEditMarkdown())return
          if(comment&&!preview&&document.activeElement===frame)input.focus()
          input.addEventListener('input',dgPreferences.markDirty)
          input.addEventListener('keydown',event=>{
            if(active()&&canEditMarkdown()&&!editor.isPreview())handleSubmitKey(event,el(comment?'addNote':'report'),true)
          },true)
          win.addEventListener('postwp-open-media',()=>control('mdImage').click())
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
              if(!comment)dirty=true
            }
            updateMarkdown(s)
          })
        }catch{fallback()}
      }
      frame.dataset.markdown=''
      frame.srcdoc=mdTemplate.replace('<html lang="ja">','<html lang="ja" data-theme="'+document.documentElement.dataset.theme+'" data-mode="'+mode+'">')
        .replace('</head>','<link rel="stylesheet" href="/dark.css"></head>')
        .replace('<head>',`<head><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src data: 'self'; img-src blob:; frame-src 'self'; form-action 'none'"><base href="/ponkotsu/">`)
    }catch{fallback()}
  }

  return {mountMarkdown,clearMarkdown,markdownImages}
}
const {mountMarkdown,clearMarkdown,markdownImages}=createMarkdown()
const noteEditor=createMarkdown(true)
const commentViews=new IntersectionObserver(rows=>{
  for(const {target,isIntersecting} of rows){
    if(!target.isConnected)continue
    if(isIntersecting&&!target.reader){
      target.style.minHeight=""
      target.reader=createMarkdown(true,target.comment)
      target.reader.mountMarkdown(target.comment.files)
    }else if(!isIntersecting&&target.reader){
      target.style.minHeight=target.offsetHeight+'px'
      target.reader.clearMarkdown()
      target.reader=null
      target.replaceChildren()
    }
  }
},{rootMargin:'300px'})
function releaseComment(row){
  const host=row.querySelector('.commentView')
  if(!host)return
  commentViews.unobserve(host)
  host.reader?.clearMarkdown()
}
function releaseComments(){
  for(const row of el('entries').children)releaseComment(row)
}
