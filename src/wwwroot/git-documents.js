'use strict'

const gitBooks=(()=>{
  const readers=new Set()
  const kinds=()=>Object.keys(documentTitles)
  const short=sha=>sha.slice(0,12)
  function clear(){
    for(const r of readers)r.clearMarkdown()
    readers.clear()
  }
  function pin(p,current=false){
    const box=node('details','','gitPin')
    const rev=current?p.integratedCommit:p.commit
    box.append(node('summary',(current?p.target:p.branch)+'　'+short(rev)+dgText('　版と参照先')),
      node('div',dgText('リポジトリ　')+p.label),
      node('div',dgText('発議　')+p.branch+'　'+p.commit+'　'+localDate(p.fetchedAt)))
    if(p.integratedCommit)box.append(node('div',dgText('統合　')+p.target+'　'+p.integratedCommit+'　'+localDate(p.integratedAt)))
    for(const [i,kind] of kinds().entries())box.append(node('div',documentTitles[kind]+'　'+p.paths[i]))
    return box
  }
  function status(data,canPropose){
    const {feed,current,manage}=data.git
    const box=node('aside','','gitStatus line')
    const info=node('div')
    box.append(info)
    if(!feed?.fresh){
      box.classList.add('gitOffline')
      info.append(node('strong',feed?dgText('Git の最終取得 ')+localDate(feed.fetchedAt)+dgText('（15分以上経過）'):dgText('Git の参照先を確認できません')),
        node('div',current?dgText('承認済みの保存版を表示中　取得 ')+localDate(current.integratedAt):
          dgText('取得を再開してから、最新の状態に更新してください。')))
      return box
    }
    const changes=feed.trees.filter(t=>t.changed)
    const initial=data.git.match?dgText('Git 連携を審議中'):dgText('Git 連携の候補')
    info.append(node('strong',feed.label+'　'+(current?(changes.length?dgText('Git に変更あり'):dgText('現行版と一致')):initial)),
      node('div',dgText('取得 ')+localDate(feed.fetchedAt)+'　'+feed.trees.map(t=>t.branch+' '+short(t.commit)).join(' ／ ')))
    if(canPropose&&(manage||changes.length))
      box.append(documentButton(current?dgText('Git から発議'):dgText('Git の参照先を設定'),()=>compose(data,false),'primary'))
    return box
  }
  function reader(parent,chapters,title,source){
    const box=node('div','','gitReader'),toc=node('nav','','gitToc'),area=node('div','','gitPage')
    toc.setAttribute('aria-label',title+dgText('の目次'))
    toc.append(node('strong',dgText('目次　')+chapters.length+dgText('章')))
    let active,reader
    function choose(index){
      if(active===index)return
      active=index
      if(reader){reader.clearMarkdown();readers.delete(reader)}
      links.forEach((link,i)=>link.setAttribute('aria-current',i===index?'page':'false'))
      const chapter=chapters[index],view=node('div','','docBody'),raw=node('details')
      raw.append(node('summary',dgText('原文を見る')),node('pre',chapter.body))
      const file=node('div',chapter.path,'gitFile')
      file.setAttribute('role','status')
      area.replaceChildren(file,view,raw)
      reader=createMarkdown(true,{host:view,fullText:true,text:chapter.body,title:title+'　'+chapter.path,scope:passageScope(page,source,index+1)})
      readers.add(reader)
      reader.mountMarkdown([])
    }
    const links=chapters.map((ch,i)=>{
      const label=ch.body.match(/^#\s+(.+)$/m)?.[1]?.trim().slice(0,72)
      const name=ch.path.split('/').at(-1)
      const link=documentButton(label||name,()=>choose(i))
      if(label)link.append(node('small',name))
      link.title=ch.path
      toc.append(link)
      return link
    })
    box.append(toc,area)
    parent.append(box)
    const ref=passageTarget(page)
    const which=ref?.version===source&&source?ref.chapter-1:null
    if(which!=null&&!chapters[which])box.prepend(node('p',dgText('指定された章が見つかりません。'),'docAlert'))
    choose(chapters[which]?which:Math.max(0,chapters.findIndex(ch=>/(^|\/)README\.md$/i.test(ch.path))))
  }
  function diff(parent,title,before,after){
    const row=node('details','','gitDiff')
    row.append(node('summary',title))
    row.addEventListener('toggle',()=>{
      if(!row.open||row.children.length>1)return
      const grid=node('div','','docCompare')
      row.append(grid)
      compareDocumentText(grid,before,after)
    })
    parent.append(row)
  }
  function compare(section,old,edit,preview=false){
    const prev=new Map(old.chapters?.map(c=>[c.path,c.body]))
    if(old.body)diff(section,dgText('移行前の本文を確認'),old.body,'')
    const next=new Map(edit.chapters.map(c=>[c.path,c.body]))
    let count=0
    for(const path of new Set([...next.keys(),...prev.keys()])){
      if(prev.get(path)===next.get(path))continue
      count++
      diff(section,(!next.has(path)?dgText('削除'):!prev.has(path)?dgText('追加'):dgText('変更'))+'　'+path,prev.get(path)??'',next.get(path)??'')
    }
    if(!count)section.append(node('p',dgText('章の内容は同じです。参照先を確認してください。'),'docMuted'))
    if(preview)return
    const detail=node('details')
    detail.append(node('summary',dgText('この版を読む　')+edit.chapters.length+dgText('章')))
    detail.ontoggle=()=>{
      if(detail.open&&detail.children.length===1)reader(detail,edit.chapters,documentTitles[edit.kind]+dgText('の変更案'))
    }
    section.append(detail)
  }
  function review(panel,data){
    const c=data.change
    panel.append(pin(c.git))
    if(c.status!=='pending')return
    const match=data.git.match
    if(!match.valid){
      panel.append(node('p',dgText('Git の取得状態か対象コミットが変わったため、承認を保留しています。再取得後に確認し、内容が変わった場合は再発議してください。'),'docAlert'))
      return
    }
    if(!match.integrated){
      panel.append(node('p',c.git.target+dgText(' への統合待ちです。承認後も全章が一致するまで現行版を維持します。'),'docMuted'))
      return
    }
    panel.append(node('p',c.git.target+dgText(' の ')+short(match.commit)+dgText(' と全章が一致しています。'),'docMuted'))
    if(!data.canPropose||!['pm','po'].every(role=>c.approvals.some(a=>a.role===role&&a.valid)))return
    panel.append(documentButton(dgText('統合を確認して反映'),()=>{
      const body=documentForm(dgText('発議 ')+c.number+dgText(' を現行版に反映'),
        dgText('PM と PO の承認と統合先の全章をもう一度照合します。Git には書き込みません。'),dgText('現行版に反映'),()=>
          api(docPath()+'/decisions','POST',{requestId:c.id,action:'publish',integratedCommit:match.commit,followup:permission()}))
      body.append(pin(c.git),node('p',dgText('統合先　')+c.git.target+'　'+match.commit))
      const permission=decisionFollowups.permission(body,c.followup,'publish')
    },'primary'))
  }
  function compose(data,replace,draftReason=''){
    const {feed,manage,current}=data.git,prior=replace?data.change:null
    const controls=node('div','','gitSettings'),results=node('div','','gitPreview')
    const reason=documentArea(dgText('変更の理由'),prior?.reason??draftReason,500,2)
    let ticket=0,approval
    const form=documentForm(current?dgText('Git の変更を発議'):dgText('Git の参照先を設定'),
      dgText('Git で編集した3文書を一緒に審議します。承認・統合後は Git のみで本文を編集します。')+
      (replace?dgText(' 以前の分析・承認は引き継ぎません。'):''),dgText('発議して影響分析を依頼'),()=>{
        if(!approval)throw Error(dgText('先に変更点を確認してください。'))
        return api(docPath()+'/git','POST',{...approval,reason:reason.lastChild.value})
      })
    function select(parent,text){
      const label=node('label',text),s=node('select')
      label.append(s)
      parent.append(label)
      return s
    }
    const branch=select(form,feed.label+dgText('　発議するブランチ'))
    for(const t of feed.trees)branch.add(new Option(t.branch+'　'+short(t.commit)+(t.branch===feed.target?dgText('（統合先）'):''),t.branch))
    branch.value=(feed.trees.find(t=>t.branch===prior?.git.branch)??feed.trees.find(t=>t.changed)??feed.trees[0]).branch
    const preview=documentButton(dgText('変更点を確認'),check)
    const send=el('sendDoc')
    form.append(controls,preview,results,reason,node('p',dgText('発議すると、現行版・変更案と理由を専用AIが取得できます。全章に機密や外部に送れない情報がないか確認してください。'),'docCaution'))
    function reset(){
      ticket++
      results.replaceChildren()
      send.disabled=true
      approval=null
    }
    function showPaths(){
      reset()
      controls.replaceChildren()
      const tree=feed.trees.find(t=>t.branch===branch.value)
      for(const [i,k] of kinds().entries()){
        if(!manage){controls.append(node('div',documentTitles[k]+'　'+feed.paths[i]));continue}
        const s=select(controls,documentTitles[k]),root=feed.roots[i]
        const paths=new Set([root])
        for(const f of tree.files.filter(f=>f.kind===k)){
          let path=f.path
          while(path.length>root.length){
            paths.add(path)
            path=path.slice(0,Math.max(0,path.lastIndexOf('/')))
          }
        }
        for(const path of paths)s.add(new Option(path,path))
        const preferred=prior?.git.paths[i]??feed.paths[i]
        if(paths.has(preferred))s.value=preferred
        s.onchange=reset
      }
    }
    branch.onchange=showPaths
    showPaths()
    async function check(){
      reset()
      const now=ticket,tree=feed.trees.find(t=>t.branch===branch.value)
      const input={latest:data.latest,repository:feed.repository,target:feed.target,branch:tree.branch,
        commit:tree.commit,replace:prior?.id,paths:manage?[...controls.querySelectorAll('select')].map(s=>s.value):feed.paths}
      const msg=node('p',dgText('変更点を取得中…'))
      msg.setAttribute('role','status')
      results.append(msg)
      try{
        const info=await api(docPath()+'/git/preview','POST',input)
        if(now!==ticket||!results.isConnected)return
        results.replaceChildren(pin(info.pin))
        for(const edit of info.changes){
          results.append(node('strong',documentTitles[edit.kind]+dgText('　全')+edit.chapters.length+dgText('章')))
          compare(results,data.current.find(d=>d.kind===edit.kind),edit,true)
        }
        const trace=documentTrace.report(data.current,info.changes,dgText('発議前の対応表'))
        if(trace)results.append(trace)
        approval={...input,digests:info.pin.digests}
        send.disabled=false
        moveFocus(results.querySelector('summary'))
      }catch(e){
        msg.textContent=e.constructor===Error?e.message:dgText('取得に失敗しました。再読み込みしてください。')
      }
    }
  }
  return {clear,reader,status,pin,compare,review,compose}
})()
