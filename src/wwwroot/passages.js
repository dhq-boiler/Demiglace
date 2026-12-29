'use strict'
function passageTarget(id){
  if(route().id!==id)return
  const m=/^#ref-(\d{1,9})-(\d{1,4})-([hp][1-9]\d{0,5})$/.exec(location.hash)
  return m&&{version:Number(m[1]),chapter:Number(m[2]),block:m[3]}
}
function passageScope(id,version,chapter=0){
  if(!version)return
  const ref=passageTarget(id)
  return {base:new URL(projectPath(id),location.origin).href+'#ref-'+version+'-'+chapter+'-',
    target:ref?.version===version&&ref.chapter===chapter?ref.block:null}
}
// The editor emits inline runs separated by <br> for ordinary Markdown paragraphs.
function passageParagraphs(doc,content){
  let run=[],lineBreak
  function flush(){
    if(run.some(n=>n.textContent.trim())){
      const p=doc.createElement('p')
      run[0].before(p)
      for(const n of run)p.append(n)
    }
    run=[]
    lineBreak=null
  }
  for(const n of Array.from(content.childNodes)){
    if(n.nodeName==='BR'){
      if(lineBreak){lineBreak.remove();flush();n.remove()}
      else if(run.length)lineBreak=n
      else n.remove()
      continue
    }
    if(n.nodeType===3||n.matches?.('a,em,strong,b,i,span,u,s,del,img,code,sub,sup,mark,kbd')){
      if(lineBreak){run.push(lineBreak);lineBreak=null}
      run.push(n)
    }else{lineBreak?.remove();flush()}
  }
  flush()
}
function passageLinks(doc,content,scope,active){
  passageParagraphs(doc,content)
  if(!doc.getElementById('dgPassageStyle')){
    const style=doc.createElement('style')
    style.id='dgPassageStyle'
    style.textContent=`
      #markdownPreview .dgPassage{position:relative;padding-inline-start:2rem;scroll-margin-block:3rem}
      #markdownPreview .dgPassage:focus{outline:2px solid #168778;outline-offset:2px;border-radius:.25rem}
      #markdownPreview .dgLink{position:absolute;left:0;top:0;display:grid;place-items:center;
        width:1.7rem;height:1.7rem;padding:0;border:0;border-radius:.35rem;cursor:pointer;
        color:#137263;background:#e9f6f4;opacity:.8;transition:background .16s,opacity .16s}
      #markdownPreview .dgLink::before{content:'¶';font:600 1rem/1 system-ui}
      #markdownPreview .dgLink:hover,#markdownPreview .dgLink:focus-visible,
      #markdownPreview .dgPassage:hover>.dgLink{opacity:1;background:#bcf0df}
      #markdownPreview .dgLink.copied::before{content:'✓'}
      @media(prefers-reduced-motion:reduce){#markdownPreview .dgLink{transition:none}}
    `
    doc.head.append(style)
  }
  const counts={h:0,p:0}
  let destination
  for(const item of content.querySelectorAll('h1,h2,h3,h4,h5,h6,p')){
    if(item.closest('pre,code,a,button')||!item.textContent.trim())continue
    const type=item.tagName==='P'?'p':'h',block=type+(++counts[type])
    const url=scope.base+block
    item.classList.add('dgPassage')
    const label=(type==='h'?dgText('見出し'):dgText('段落'))+counts[type]+dgText('へのリンクをコピー')
    const copy=doc.createElement('button')
    copy.type='button'
    copy.className='dgLink'
    copy.title=label
    copy.setAttribute('aria-label',label)
    copy.onclick=async event=>{
      event.preventDefault()
      event.stopPropagation()
      if(!active())return
      try{
        await navigator.clipboard.writeText(url)
        if(!active())return
        copy.classList.add('copied')
        copy.title=dgText('コピーしました')
        setNotice(dgText('リンクをコピーしました。閲覧には対象プロジェクトへの参加が必要です。'))
        setTimeout(()=>{copy.classList.remove('copied');copy.title=label},1800)
      }catch{
        if(active())window.prompt(dgText('リンクを選択してコピーしてください。'),url)
      }
    }
    item.prepend(copy)
    if(block===scope.target)destination=item
  }
  if(scope.target)requestAnimationFrame(()=>requestAnimationFrame(()=>{
    if(!active())return
    if(!destination?.isConnected){
      setNotice(dgText('指定された見出しまたは段落が見つかりません。'))
      return
    }
    destination.tabIndex=-1
    destination.focus({preventScroll:true})
    destination.scrollIntoView({block:'center',behavior:'instant'})
  }))
}
