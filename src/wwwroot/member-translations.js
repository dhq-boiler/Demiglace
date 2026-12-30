'use strict'
const issueLanguage=(()=>{
  const ui=document.documentElement.lang
  const language=ui==='ja'?'en':ui
  const t=(ja,en)=>ui==='ja'?ja:en
  const listButton=el('toggleTitles'),detailButton=el('toggleIssueText'),readerButton=el('readerTitles')
  const body=el('translatedBody')
  const placeholder=el('query').placeholder
  let translated=ui!=='ja',titles={},enabled=false,detail,reader,summary
  const alternate=x=>titles[x.number]?.[language]
  const title=(x,rows=titles)=>(translated&&rows[x.number]?.[language])||x.title
  const available=rows=>Object.values(rows||{}).some(row=>row[language])
  const listLabel=()=>translated?t('原文を表示','Show originals'):t('英訳を表示','Show translations')
  function labels(){
    listButton.hidden=!available(titles)
    el('query').placeholder=listButton.hidden?placeholder:t('原文・英訳の件名、番号、タグなど','Title in either language, #, tags…')
    readerButton.hidden=!summary||!available(summary.translatedTitles)
    listButton.textContent=readerButton.textContent=listLabel()
  }
  function clearBody(){
    reader?.clearMarkdown()
    reader=null
    body.replaceChildren()
    body.hidden=true
  }
  function reset(){
    translated=ui!=='ja'
    enabled=false
    titles={}
    summary=detail=null
    labels()
    clearBody()
    el('issueTextControls').hidden=true
    el('issueTextStatus').textContent=''
    el('sourceTitleField').hidden=el('issueMarkdown').hidden=false
  }
  function display(data){
    // A withdrawal can arrive while the list is off screen. Don't flash its old titles on Back.
    if(data&&data.listStamp!==listStamp)clearTitles()
    detail=data
    const stale=data&&data.revision!==current?.revision
    const parts=!stale&&data?.copies?.[language]
    const show=translated&&parts
    const heading=el('issueHeading')
    heading.textContent=current?'#'+current.number+'　'+(show?parts[0]:current.fields.title):dgText('課題を登録')
    if(show)heading.lang=language
    else heading.removeAttribute('lang')
    if(issuePages.includes(page))updateIssueTab(page)
    const edited=current&&(fields.namedItem('title').value!==current.fields.title||
      fields.namedItem('body').value!==(current.fields.body??'').replace(/\r\n?/g,'\n'))
    const writing=el('sourceTitleField').contains(document.activeElement)||el('issueMarkdown').contains(document.activeElement)
    // The editor owns pending images and undo history. Never replace its document with a translation.
    el('sourceTitleField').hidden=!!show&&!edited&&!writing
    el('issueMarkdown').hidden=!!show&&!!parts[1]&&!edited&&!writing
    el('issueTextControls').hidden=!parts&&!stale
    detailButton.hidden=!parts
    detailButton.textContent=show?
      (!el('fields').disabled&&!fields.namedItem('title').readOnly?t('原文を表示して編集','Show original to edit'):t('原文を表示','Show original')):
      t('英訳を表示','Show translation')
    el('issueTextStatus').textContent=stale?
      t('新版があります。入力を控えてから開き直してください。','A newer version is available. Keep a copy of your edits before reopening.'):
      !parts?'':!translated?t('原文','Original'):
      (data.automaticLanguages?.includes(language)?
        (parts[1]?t('AI自動翻訳','AI translation'):t('件名のみAI自動翻訳','AI translation of title only')):
        (parts[1]?t('承認済みの英訳','Approved translation'):t('件名のみ英訳','Translated title only')))+
      (edited?t('（未保存の変更は下の原文にあります）',' · Unsaved edits are in the original below.'):'')
    const text=show&&parts[1]
    if(!text)clearBody()
    else if(reader?.text!==text){
      clearBody()
      body.hidden=false
      body.lang=language
      reader={text,...createMarkdown(false,{host:body,text,language,title:t('詳細の英訳','Translated description'),fullText:true})}
      reader.mountMarkdown([])
    }
  }
  function setList(data,rows){
    enabled=!!data.guest
    titles=rows
    labels()
    if(detail&&detail.listStamp!==data.listStamp)display(null)
  }
  function setSummary(data){
    summary=data
    labels()
  }
  function clearTitles(){
    if(available(titles)){
      titles={}
      labels()
      drawBoard(rememberBoard())
    }
  }
  function unavailable(){
    if(detail)display(null)
    if(summary&&available(summary.translatedTitles))renderView('issues',{...summary,translatedTitles:{}})
    clearTitles()
  }
  function choose(next){
    translated=next
    labels()
    if(current)display(detail)
    if(summary)renderView('issues',summary)
    else if(refs.length)drawBoard(rememberBoard())
  }
  listButton.onclick=readerButton.onclick=detailButton.onclick=()=>choose(!translated)
  async function read(id){
    return id&&enabled?api(issueRoot()+'/'+id+'/published-text'):null
  }
  return {reset,title,alternate,setList,setSummary,display,read,unavailable,
    original(){if(translated&&detail?.copies?.[language])choose(false)},
    watching:()=>enabled&&current&&issuePages.includes(page),
    stamp:()=>detail?.listStamp}
})()
