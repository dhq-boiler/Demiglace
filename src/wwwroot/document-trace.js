'use strict'

const documentTrace=(()=>{
  const columns={
    requirements:['要求','出所','目的','要件','受入れ基準'],
    basic:['設計','制約・例外','判断理由'],
    detailed:['検証方法','期待結果','反例','運用・再評価']
  }
  const review=['実装箇所・版','検証証拠','AIの寄与と採否','未確認・残るリスク']
  const ai=['入力データと利用制限','人が判断する範囲','誤り・停止時の対応']
  const kinds=Object.keys(columns)
  const missing=value=>!value||/^(未記入|未定|要確認|TBD)$/i.test(value)
  function read(docs){
    const records=new Map()
    for(const {kind,body,path} of docs.flatMap(d=>d.chapters?d.chapters.map(c=>({...c,kind:d.kind})):[d])){
      let block,fence
      for(const [i,line] of body.split(/\r\n?|\n/).entries()){
        if(fence){
          if(fence.test(line))fence=null
          continue
        }
        const start=line.match(/^ {0,3}(\x60{3,}|~{3,})/)
        if(start){
          fence=new RegExp('^ {0,3}'+start[1][0]+'{'+start[1].length+',}\\s*$')
          continue
        }
        if(/^ {0,3}#{1,6}(?:\s|$)/.test(line)){
          block=null
          const id=line.match(/^### 要求 (R-[0-9]{3,6})\s*$/)?.[1]
          if(!id)continue
          if(!records.has(id))records.set(id,{})
          block={path,line:i+1,values:new Map(),duplicates:new Set(),lines:[]}
          const row=records.get(id)
          row[kind]??=[]
          row[kind].push(block)
        }else if(block){
          block.lines.push(line)
          const field=line.match(/^- ([^：:]{1,32})[：:](.*)$/)
          if(!field)continue
          const key=field[1].trim()
          if(block.values.has(key))block.duplicates.add(key)
          else block.values.set(key,field[2].trim())
        }
      }
    }
    return records
  }
  function inspect(before,changes){
    const old=read(before)
    const next=changes?read(before.map(doc=>changes.find(c=>c.kind===doc.kind)??doc)):old
    const rows=[]
    for(const id of new Set([...next.keys(),...old.keys()])){
      const prior=old.get(id),current=next.get(id)
      const issues=[],changed=[]
      for(const kind of kinds){
        const blocks=current?.[kind],label=documentTitles[kind]
        const signature=list=>list?.map(b=>[b.path,b.lines.join('\n').trim()])
        if(changes&&JSON.stringify(signature(prior?.[kind]))!==JSON.stringify(signature(blocks)))
          changed.push(label+(!blocks?dgText('を削除'):prior?.[kind]?dgText('を変更'):dgText('を追加')))
        if(!current)continue
        if(!blocks){issues.push(label+dgText('に記載なし'));continue}
        if(blocks.length>1)issues.push(label+dgText('でIDが重複'))
        for(const block of blocks){
          const fields=[...columns[kind]]
          if(kind==='basic'&&ai.some(k=>block.values.has(k)))fields.push(...ai)
          const blanks=fields.filter(k=>missing(block.values.get(k)))
          if(blanks.length)issues.push(label+' '+block.line+dgText('行目の未確定項目　')+blanks.join('、'))
          if(block.duplicates.size)issues.push(label+dgText('で項目が重複　')+[...block.duplicates].join('、'))
        }
      }
      if(!current)issues.push(dgText('全ての文書から削除。関連する実装・テストの扱いを確認してください。'))
      else if(prior&&changed.length&&changed.length<3)
        issues.push(dgText('変更していない文書への影響を確認してください。'))
      const evidence=current?.detailed?.[0]?.values
      const openReview=evidence&&review.some(k=>evidence.has(k))?review.filter(k=>missing(evidence.get(k))):[]
      if(openReview.length)issues.push(dgText('実装レビューで補う項目　')+openReview.join('、'))
      const risk=evidence?.get('未確認・残るリスク')
      rows.push({id,prior,current,changed,issues,risk})
    }
    return rows
  }
  function explain(parent,row){
    const detail=row.current?.detailed
    if(detail?.length!==1||detail[0].duplicates.size)return
    const fields=detail[0].values
    const scenario=fields.get('検証方法')
    if(missing(scenario))return
    const reviewBox=node('section','','traceCheck')
    reviewBox.append(node('strong',dgText('実装を読む前に、結果を予想する')),node('p',scenario))
    const answer=node('details')
    answer.append(node('summary',dgText('期待結果・反例・根拠を見る')))
    for(const key of ['期待結果','反例',...review]){
      answer.append(node('strong',dgText(key)),node('p',fields.get(key)||dgText('未記入')))
    }
    answer.append(node('p',dgText('どの条件を外すと反例を見逃しますか。参照先のコードと試験結果を開き、説明と一致するか確かめてください。'),'docMuted'))
    reviewBox.append(answer)
    parent.append(reviewBox)
    return true
  }
  function describe(parent,record){
    for(const kind of kinds){
      for(const block of record?.[kind]??[]){
        parent.append(node('strong',[documentTitles[kind],block.path,block.line+dgText('行目')].filter(Boolean).join('　')))
        const list=node('dl')
        const names=new Set([...columns[kind],...block.values.keys()])
        for(const name of names){
          const value=block.values.get(name)
          list.append(node('dt',name),node('dd',value||dgText('未記入'),missing(value)?'docCaution':''))
        }
        parent.append(list)
      }
    }
  }
  function report(before,changes,title,request){
    const rows=inspect(before,changes)
    if(!rows.length)return null
    const box=node('details','','docTrace')
    const flagged=rows.filter(r=>r.issues.length).length
    box.append(node('summary',title+'　'+rows.length+dgText('件')+(changes?dgText(' ／ 変更 ')+rows.filter(r=>r.changed.length).length+dgText('件'):'')+
      dgText(' ／ 記載・変更の確認 ')+flagged+dgText('件')))
    box.addEventListener('toggle',()=>{
      if(!box.open||box.children.length>1)return
      const body=node('div','','traceBody')
      body.append(node('p',dgText('「### 要求 R-001」形式の項目だけを照合します。記載の有無を示す目安です。内容や証拠は原文と照らしてください。'),'docMuted'))
      const search=node('input')
      search.type='search'
      search.placeholder=dgText('ID・要求・実装箇所などで検索')
      search.setAttribute('aria-label',dgText('要求の対応表を検索'))
      search.onkeydown=e=>{if(e.key==='Enter')e.preventDefault()}
      const count=node('span')
      count.setAttribute('role','status')
      const list=node('div')
      const more=documentButton(dgText('さらに20件表示'),()=>render(limit+20,true))
      let limit=20
      function render(n,append=false){
        const start=append?limit:0
        limit=n
        const query=search.value.trim().toLowerCase()
        const matches=query?rows.filter(r=>r.id.toLowerCase().includes(query)||
          [r.current,r.prior].some(row=>Object.values(row??{}).flat().some(b=>b.lines.join('\n').toLowerCase().includes(query)))):rows
        count.textContent=matches.length+dgText('件中 ')+Math.min(n,matches.length)+dgText('件を表示')
        if(!append)list.replaceChildren()
        for(const row of matches.slice(start,n)){
          const item=node('details','','traceRow')
          const name=(row.current??row.prior).requirements?.[0].values.get('要求')
          const summary=node('summary')
          summary.append(node('strong',row.id),node('span',name||dgText('要求名なし')))
          if(row.changed.length)summary.append(node('span',row.changed.join('、'),'traceChange'))
          if(row.issues.length)summary.append(node('span',dgText('確認 ')+row.issues.length+dgText('点'),'docCaution'))
          if(!missing(row.risk))summary.append(node('span',dgText('残るリスク　')+row.risk,'traceRisk'))
          item.append(summary)
          item.addEventListener('toggle',()=>{
            if(!item.open||item.children.length>1)return
            if(row.issues.length){
              const warnings=node('ul','','traceIssues')
              for(const issue of row.issues)warnings.append(node('li',issue))
              item.append(warnings)
            }
            if(explain(item,row)){
              const full=node('details','','traceSources')
              full.append(node('summary',dgText('文書ごとの記載と行番号を見る')))
              describe(full,row.current)
              item.append(full)
            }else if(row.current)describe(item,row.current)
            if(request&&row.current)item.append(documentButton(dgText('この要求のコードを説明'),()=>request(row)))
            if(row.prior&&row.changed.length){
              const old=node('details')
              old.append(node('summary',dgText('変更前の記載')))
              describe(old,row.prior)
              item.append(old)
            }
          })
          list.append(item)
        }
        more.hidden=matches.length<=limit
        if(append)moveFocus(list.children[start].firstChild)
      }
      search.oninput=()=>render(20)
      body.append(search,count,list,more)
      box.append(body)
      render(20)
    })
    return box
  }
  function editor(content,before,fields){
    const tools=node('details','','docTrace')
    tools.append(node('summary',dgText('要求IDで設計・検証をつなぐ（任意）')),
      node('p',dgText('同じIDのひな形を選択中の文書の末尾に追加します。既にあるIDはその文書では飛ばします。')))
    const label=node('label',dgText('要求ID')),id=node('input')
    id.maxLength=8
    id.onkeydown=e=>{if(e.key==='Enter')e.preventDefault()}
    label.append(id)
    const option=node('label'),include=node('input')
    include.type='checkbox'
    option.append(include,dgText('基本設計にAIの利用条件を含める'))
    const drafts=()=>fields.filter(f=>f.box.checked).map(f=>({kind:f.kind,body:f.input.value}))
    const message=node('p')
    message.setAttribute('role','status')
    const preview=node('div')
    const refresh=()=>{
      const trace=report(before,drafts(),dgText('発議前の対応表'))
      preview.replaceChildren(trace??node('p',dgText('対象の見出しがありません。例　### 要求 R-001')))
      if(trace)trace.open=true
      moveFocus(preview.firstChild.querySelector('summary')??preview.firstChild)
    }
    const add=documentButton(dgText('ひな形を追加'),()=>{
      const key=id.value.trim()
      if(!/^R-[0-9]{3,6}$/.test(key)){message.textContent=dgText('R- に続けて半角数字を3〜6桁入力してください。');id.focus();return}
      const existing=read(drafts()).get(key)
      const additions=[]
      for(const {box,input,kind} of fields){
        if(!box.checked||existing?.[kind])continue
        const names=[...columns[kind]]
        if(kind==='basic'&&include.checked)names.push(...ai)
        if(kind==='detailed')names.push(...review)
        const body=input.value+(input.value?'\n\n':'')+'### 要求 '+key+'\n'+names.map(k=>'- '+k+'：未記入').join('\n')
        if(body.length>input.maxLength){message.textContent=documentTitles[kind]+dgText('が文字数上限を超えるため、追加しませんでした。');return}
        const parsed=read([{kind,body}]).get(key)
        if(!parsed){message.textContent=documentTitles[kind]+dgText('のコードブロックを閉じてください。');return}
        additions.push({input,body,kind})
      }
      if(!additions.length){message.textContent=dgText('選択中の文書に ')+key+dgText(' は追加済みです。');return}
      for(const {input,body} of additions)input.value=body
      documentDirty=true
      preview.replaceChildren()
      message.textContent=key+dgText(' を追加しました。')+additions.map(a=>documentTitles[a.kind]).join('、')
      const {input,body}=additions[0]
      moveFocus(input)
      const pos=body.indexOf('未記入',body.lastIndexOf('### 要求 '))
      input.setSelectionRange(pos,pos+3)
      input.scrollTop=input.scrollHeight
    })
    function suggest(){
      const used=read([...before,...fields.map(f=>({kind:f.kind,body:f.input.value}))])
      let i=1
      while(used.has('R-'+String(i).padStart(3,'0')))i++
      id.value='R-'+String(i).padStart(3,'0')
    }
    suggest()
    tools.append(label,option,add,documentButton(dgText('次の未使用IDを選ぶ'),suggest),message)
    content.insertBefore(tools,fields[0].box.closest('.docField'))
    content.append(documentButton(dgText('要求の対応表を確認'),refresh),preview)
    content.oninput=e=>{
      if(e.target.closest('.docField'))preview.replaceChildren()
    }
  }
  return {report,editor,inspect}
})()
