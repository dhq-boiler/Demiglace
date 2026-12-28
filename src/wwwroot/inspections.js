'use strict'
issueTool('inspectionPanel','inspections',({root,data,status,add,button,refresh})=>{
  const {texts,run:job,write,latest,revision,digest,block}=data
  const states={none:'未依頼',stale:'旧版・権限変更あり',unknown:'未確認',answered:'分析済み',expired:'未確認・期限切れ',pending:'分析待ち'}
  const categories={conflict:'矛盾',ambiguous:'曖昧さ',missing:'記載漏れ'}
  const choices={adopt:'採用',dismiss:'見送り',hold:'保留'}
  const title=t=>(documentTitles[t.kind]||'課題')+' v'+t.revision+'　'+t.chapter
  const source=id=>texts.find(t=>t.id===id)
  status.textContent=[states[data.status],block,job?.failure,data.agent].filter(Boolean).join(' ／ ')
  if(job){
    const nav=add(root,'div','')
    nav.className='line'
    if(job.number>1)button(nav,'前の依頼',()=>refresh('?number='+(job.number-1)))
    add(nav,'strong','第'+job.number+'回 ／ 課題 v'+job.revision)
    if(job.number<latest)button(nav,'次の依頼',()=>refresh('?number='+(job.number+1)))
    if(job.commit)add(root,'p','参照コミット '+job.commit)
    if(data.status==='pending')add(root,'code','課題 '+current.id+' ／ 依頼 '+job.id)
    if(job.findings?.length===0)add(root,'p','指摘なし。要件の承認や試験合格を意味しません。')
    const cite=(host,key,quote)=>{
      const label=job.references?.find(t=>t.id===key)
      add(host,'small',label?title(label):key)
      add(host,'blockquote',quote)
    }
    job.findings?.forEach((f,index)=>{
      const box=add(root,'article','')
      add(box,'h4',categories[f.category]+'　'+f.question)
      cite(box,f.source,f.quote)
      add(box,'p','解釈別のテスト　'+f.test)
      if(f.answerSource){
        add(box,'strong','既存の記述')
        cite(box,f.answerSource,f.answerQuote)
      }
      const vote=job.choices?.[index]
      if(vote)add(box,'p',choices[vote.choice]+'　'+vote.reason)
      if(!write||data.status!=='answered')return
      if(!vote||vote.choice==='hold'){
        const choice=toolField(box,'判断',choices,'hold')
        const reason=toolField(box,'理由',null,vote?.reason)
        button(box,'判断を記録',()=>{
          if(!reason.value.trim())throw Error('判断の理由を入力してください。')
          return refresh('/decisions',{requestId:job.id,index,choice:choice.value,reason:reason.value})
        })
      }else if(vote.choice==='adopt'){
        button(box,'発議の理由に引き継ぐ',async()=>{
          const path=issueRoot()+'/'+current.id+'/inspections'
          const [check,doc]=await Promise.all([api(path),api(docPath())])
          if(!current||issueRoot()+'/'+current.id+'/inspections'!==path||check.status!=='answered'||check.run.id!==job.id)
            throw Error('参照版が変わりました。再確認してください。')
          if(!doc.canPropose||doc.change?.status==='pending'||doc.stopped||doc.git?.current&&!doc.git?.feed?.fresh)
            throw Error('発議の権限、審議中の案、Gitの取得状況を確認してください。')
          const draft=('#'+current.number+' v'+job.revision+' 要件確認 '+job.number+'-'+(index+1)+' '+title(source(f.source))+'「'+f.quote.slice(0,90)+'」 '+vote.reason.slice(0,160)+' ／ '+f.question).slice(0,500)
          showPage(Object.keys(documentPages).find(k=>documentPages[k]===source(f.source).kind)||'specDoc')
          if(documentPages[page])(doc.git?.current?gitBooks.compose:composeDocuments)(doc,false,draft)
        })
      }
    })
  }
  const group=add(root,'fieldset','')
  add(group,'legend','現在の原文と依頼範囲')
  const inputs=[]
  for(const t of texts){
    const line=add(group,'div','')
    const wrap=add(line,'label','')
    const check=add(wrap,'input','')
    check.type='checkbox'
    check.checked=t.id==='issue'
    check.disabled=check.checked||!write||!!block
    inputs.push([t.id,check])
    add(wrap,'span',title(t))
    const preview=add(line,'details','')
    add(preview,'summary','原文を見る')
    add(preview,'pre',t.text)
  }
  if(write&&!block&&!current.resolution&&(!job||job.number===latest&&data.status!=='pending')){
    add(root,'small','課題と選んだ章を専用AIが参照します。機密情報が含まれていないことを確認してください。')
    button(root,'選択した章で分析を依頼',()=>{
      const sources=inputs.filter(([,check])=>check.checked).map(([id])=>id)
      if(sources.length<2)throw Error('文書を1章以上選択してください。')
      return refresh('',{revision,digest,latest,sources})
    })
  }
})
