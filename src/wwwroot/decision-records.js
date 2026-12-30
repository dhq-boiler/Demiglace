'use strict'
const recordDesk=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const name=t('意思決定記録・ADR','Decision records & ADRs')
  const description=t('課題ごとの判断と設計の経緯を確認','Review decisions and design history by issue')
  const categories={architecture:t('設計判断（ADR）','Architecture (ADR)'),requirements:t('要件','Requirements'),
    ux:'UI / UX',security:t('セキュリティ','Security'),release:t('リリース','Release'),
    cost:t('費用','Cost'),delegation:t('AI権限','AI permissions'),deferred:t('保留・却下','Deferred or rejected')}
  const note=t('メンバー限定。記録内容の確認は、承認・議決や権限付与を行いません。',
    'Members only. Confirming a record does not approve work, cast a vote or grant access.')
  const host=el('records')
  let generation=0,dialog
  const label=kind=>kind==='decisionRecord'?t('意思決定を記録','Decision recorded'):t('判断者が記録内容を確認','Record confirmed by decision maker')
  const ref=(n,category)=> (category==='architecture'?'ADR-':'DR-')+String(n).padStart(3,'0')
  const date=value=>value?new Date(value).toLocaleString(dgPreferences.locale):t('不明','Unknown')
  const link=(text,href)=>{const a=node('a',text);a.href=href;return a}
  const ticket=n=>link('#'+n,projectPath('issues')+'/'+n+'/timeline')
  const recordLink=(text,n)=>link(text,projectPath('records',n))
  function pointer(item,r){
    item.append(recordLink(ref(r.number,r.category)+'　'+r.title,r.number),node('p',r.summary))
  }
  function reset(){
    generation++
    host.replaceChildren()
    if(dialog){dialog.close();dialog.remove();dialog=null}
  }
  function problem(e){
    if(e.status===409)return t('版・記録が変わりました。最新の状態を確認してください。','The record or issue changed. Reload and check the latest version.')
    if(e.status===422)return t('秘密情報や危険な命令を含めることはできません。','Remove sensitive information or unsafe instructions.')
    if(e.status===400)return t('入力内容・長さ・日時を確認してください。','Check values, length and date.')
    return t('権限、参照先、接続を確認してください。','Check permissions, references and connectivity.')
  }
  function categorySelect(all){
    const field=node('select','')
    if(all)field.add(new Option(t('すべての分類','All categories'),''))
    for(const [key,text] of Object.entries(categories))field.add(new Option(text,key))
    return field
  }
  function field(box,title,input){
    const group=node('label',title)
    group.append(input)
    box.append(group)
    return input
  }
  function card(row,detail){
    const d=row.data,box=node('article','','recordCard'),top=node('div','','line')
    const state=row.confirmedAt?t('本人確認済み','Confirmed by decision maker'):t('本人未確認','Unconfirmed')
    top.append(node('strong',ref(row.number,d.category)),node('small',categories[d.category]),
      node('span',state,'recordState'),ticket(row.issueNumber))
    if(row.supersededBy)top.append(recordLink(t('後続の記録 → ','Follow-up → ')+row.supersededBy,row.supersededBy))
    if(d.supersedes)top.append(recordLink(t('← 以前の記録 ','← Previous ')+d.supersedes,d.supersedes))
    const heading=node('h3','')
    heading.append(detail?d.title:recordLink(d.title,row.number))
    box.append(top,heading)
    if(detail)box.append(node('strong',d.source==='manual'?t('判断の要約','Decision summary'):t('記録者による要約','Summary by recorder')))
    box.append(node('p',d.summary,'recordSummary'),
      node('small',t('判断者（申告） ','Decision maker (reported) ')+row.deciderName+'　·　'+date(d.decidedAt)))
    if(!detail)return box
    const dl=node('dl','')
    function add(title,...values){
      const body=node('dd','')
      body.append(...values)
      dl.append(node('dt',title),body)
    }
    add(t('背景','Context'),d.context)
    add(t('提案者','Proposed by'),d.proposer)
    if(d.question)add(t('質問原文','Original question'),d.question)
    if(d.options.length)add(t('記録された選択肢','Recorded options'),d.options.map(x=>'• '+x).join('\n'))
    add(t('回答原文','Original answer'),node('blockquote',d.answer))
    add(t('影響・留意点','Consequences'),d.consequences)
    add(t('出典','Source'),(d.source==='manual'?t('手入力','Manual entry'):d.source==='t3'?'T3 Code':t('外部対話','External conversation'))+' ／ '+d.sourceId)
    if(d.thread){
      const text=node('code',d.thread)
      add(t('作業スレッド','Work thread'),text)
      import('/thread-t3.js').then(m=>m.decode(d.thread)).then(x=>{if(x)text.textContent=x.uri}).catch(()=>{})
    }
    add(t('記録者（申告）','Recorded by (reported)'),d.recordedBy)
    add(t('登録アカウント','Submitted by'),row.recorderName+' ／ '+date(row.recordedAt))
    if(row.confirmedAt)add(t('内容確認','Confirmation'),row.confirmedBy+' ／ '+date(row.confirmedAt))
    add(t('対象課題・記録時の版','Issue at capture'),ticket(row.issueNumber),'　v'+d.revision)
    if(row.relatedNumbers.length)add(t('関連課題','Related issues'),...row.relatedNumbers.flatMap(n=>[ticket(n),'　']))
    for(const doc of d.documents){
      const id=doc.kind==='charter'?'charter':Object.keys(documentPages).find(k=>documentPages[k]===doc.kind)
      add(t('参照版','Referenced revision'),(documentTitles[doc.kind]||dgText('プロジェクト憲章'))+' v'+doc.revision+'　',
        link(t('現行版へ','Current version'),projectPath(id)))
    }
    if(d.commits.length)add(t('関連コミット','Commit references'),node('code',d.commits.join('\n')))
    if(d.tests.length)add(t('試験・証拠の参照','Test and evidence references'),d.tests.join('\n'))
    add('SHA-256',node('code',row.digest))
    box.append(dl)
    const actions=node('div','','line'),status=node('p','')
    status.setAttribute('role','status')
    if(row.canConfirm){
      const confirmButton=button(t('自分の判断として内容を確認','Confirm as my decision'),async()=>{
        if(!window.confirm(t('回答原文と要約を確認しましたか？\n','Have you checked the original answer and summary?\n')+note))return
        confirmButton.disabled=true
        try{
          await api('/'+selected+'/decision-records/'+row.number+'/confirm','POST')
          if(box.isConnected)open(row.number)
        }catch(e){status.textContent=problem(e);confirmButton.disabled=false}
      },'primary')
      actions.append(confirmButton)
    }
    if(row.canCorrect)actions.append(button(t('訂正を追記','Append correction'),()=>compose(row)))
    box.append(actions,status)
    return box
  }
  async function open(number){
    reset()
    const stamp=generation,path='/'+selected+'/decision-records'
    const bar=node('div','','line'),heading=node('h2',name),status=node('p',''),list=node('div','')
    heading.id='recordsHeading'
    status.setAttribute('role','status')
    bar.append(heading)
    if(number)bar.append(recordLink(t('一覧に戻る','Back to list')))
    bar.append(button(dgText('再読み込み'),()=>open(number)))
    host.append(bar,node('small',note))
    const search=node('input',''),kind=categorySelect(true),items=[]
    search.type='search'
    if(!number){
      const controls=node('div','','recordFilters')
      field(controls,t('分類','Category'),kind)
      field(controls,t('課題番号・件名・原文・要約から検索','Search by issue, title, original text or summary'),search)
      host.append(controls)
    }
    host.append(status,list)
    function render(){
      const q=search.value.toLowerCase().trim()
      const matches=items.filter(r=>(!kind.value||r.data.category===kind.value)&&
        ['#'+r.issueNumber,ref(r.number,r.data.category),r.data.title,r.data.summary,r.data.question,r.data.answer,r.deciderName,
          ...r.relatedNumbers.map(n=>'#'+n),...r.data.tests,...r.data.commits].join('\n').toLowerCase().includes(q))
      list.replaceChildren(...matches.map(row=>card(row,!!number)))
      status.textContent=number?'':matches.length+' / '+items.length+t(' 件 ・ 記録の新しい順',' records · Newest first')
    }
    search.oninput=kind.onchange=render
    try{
      let next
      do{
        status.textContent=t('読み込み中…','Loading…')
        const result=await api(path+(number?'?number='+number:next?'?before='+next:''))
        if(stamp!==generation)return
        items.push(...result.items)
        next=result.next
      }while(next)
      render()
    }catch(e){if(stamp===generation){items.length=0;list.replaceChildren();status.textContent=problem(e)}}
  }
  function compose(prior){
    timelinePopup(false)
    const issue=prior?refs.find(r=>r.id===prior.issue):current
    if(!issue||!writable)return
    const old=prior?.data,project=selected,modal=node('dialog','','recordEditor')
    dialog=modal
    const form=node('form',''),status=node('div',''),fields={}
    const heading=node('h2',(prior?t('訂正を追記','Append correction'):t('意思決定を記録','Record decision'))+'　#'+issue.number)
    heading.id='editRecordTitle'
    modal.setAttribute('aria-labelledby',heading.id)
    modal.append(heading,node('p',note),form)
    function input(key,title,max,optional=false){
      const control=field(form,title+(optional?t('（任意）',' (optional)'):''),node(max>160?'textarea':'input',''))
      control.required=!optional
      control.maxLength=max
      control.value=old?.[key]??''
      fields[key]=control
      return control
    }
    const category=field(form,t('分類','Category'),categorySelect(false))
    category.value=old?.category||'requirements'
    input('title',t('件名','Title'),160)
    input('proposer',t('提案者','Proposed by'),120)
    const decider=field(form,t('判断者','Decision maker'),node('select',''))
    decider.add(new Option(t('選択してください','Select a member'),''))
    for(const c of candidates)decider.add(new Option(c.name,c.id))
    decider.required=true
    decider.value=old?.decider||''
    const when=field(form,t('決定日時（不明なら空欄）','Decision time (blank if unknown)'),node('input',''))
    when.type='datetime-local'
    input('context',t('背景','Context'),2000)
    input('question',t('質問原文','Original question'),3000,true)
    const options=input('options',t('選択肢（1行に1件）','Options (one per line)'),6011,true)
    options.value=old?.options.join('\n')||''
    input('answer',t('回答原文','Original answer'),4000)
    input('summary',t('判断の要約','Decision summary'),2000)
    input('consequences',t('影響・留意点','Consequences'),2000)
    input('sourceId',t('出典・訂正根拠','Source or reason for correction'),500).value=''
    const related=input('related',t('関連課題の番号（空白区切り）','Related issue numbers (space separated)'),160,true)
    related.value=prior?.relatedNumbers.join(' ')||''
    const docs=node('fieldset',''),versions={}
    docs.append(node('legend',t('参照する文書の版（任意）','Document revisions (optional)')))
    for(const [kind,title] of Object.entries({charter:dgText('プロジェクト憲章'),...documentTitles})){
      const v=field(docs,title,node('input',''))
      v.type='number';v.min='1'
      v.value=old?.documents.find(b=>b.kind===kind)?.revision||''
      versions[kind]=v
    }
    form.append(docs)
    const commits=input('commits',t('コミットの完全なSHA（1行に1件）','Full commit SHAs (one per line)'),1039,true)
    commits.value=old?.commits.join('\n')||''
    const tests=input('tests',t('試験・証拠の参照（1行に1件）','Test references (one per line)'),3855,true)
    tests.value=old?.tests.join('\n')||''
    const submit=node('button',t('内部記録として保存','Save internal record'),'primary')
    const cancel=button(dgText('キャンセル'),()=>modal.close())
    cancel.type='button'
    status.setAttribute('role','alert')
    form.append(status,submit,cancel)
    let requestId=crypto.randomUUID()
    form.oninput=()=>{requestId=crypto.randomUUID()}
    form.onsubmit=async e=>{
      e.preventDefault()
      if(selected!==project||!modal.isConnected||submit.disabled)return
      const values=Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value]))
      const issues=related.value.trim().split(/[,、\s]+/).filter(Boolean).map(v=>refs.find(r=>String(r.number)===v.replace(/^#/,''))?.id)
      if(issues.some(id=>!id||id===issue.id)){
        status.textContent=t('同じプロジェクトの別の課題番号を指定してください。','Enter another issue number from this project.')
        return
      }
      const lines=control=>control.value.split('\n').map(x=>x.trim()).filter(Boolean)
      const data={...values,requestId,revision:issue.revision,category:category.value,decider:decider.value,
        options:options.value.split('\n').filter(x=>x.trim()),source:'manual',recordedBy:el('user').textContent,
        decidedAt:when.value?new Date(when.value).toISOString():null,supersedes:prior?.number,
        related:issues,documents:Object.entries(versions).filter(([,v])=>v.value).map(([kind,v])=>({kind,revision:Number(v.value)})),
        commits:lines(commits),tests:lines(tests)}
      submit.disabled=true
      try{
        const result=await api('/'+project+'/issues/'+issue.id+'/decision-records','POST',data)
        if(!modal.isConnected)return
        modal.close()
        if(prior)location.assign(projectPath('records',result.number))
        else await loadTimeline()
      }catch(error){status.textContent=problem(error);submit.disabled=false}
    }
    document.body.append(modal)
    modal.onclose=()=>{modal.remove();if(dialog===modal)dialog=null}
    modal.showModal()
  }
  el('newRecord').textContent=t('意思決定を記録','Record decision')
  el('newRecord').onclick=()=>compose(null)
  return {open,reset,label,pointer,name,description}
})()
