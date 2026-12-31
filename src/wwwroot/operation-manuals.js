'use strict'
;(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const kinds={design:t('運用設計','Operations design'),routine:t('日常作業','Daily tasks'),incident:t('障害対応','Incidents'),
    maintenance:t('保守','Maintenance'),infrastructure:t('インフラ構成','Infrastructure'),recovery:t('災害復旧','Disaster recovery')}
  const reasons={
    backup:[t('バックアップ','Backup'),t('変更するデータと保存対象・保持期間の整合を確認してください。','Match new data to backup coverage and retention.')],
    restore:[t('復元','Restore'),t('復元先の形式と復元試験の成功条件を確認してください。','Check format compatibility and restore test criteria.')],
    monitor:[t('監視','Monitoring'),t('監視項目と警告のしきい値が変更後の動作に合うかを確認してください。','Compare checks and alert thresholds with the new behaviour.')],
    rollback:[t('切り戻し','Rollback'),t('旧版に戻せる範囲と切り戻し条件を確認してください。','Check rollback triggers and backward compatibility.')],
    notify:[t('周知','Communications'),t('利用者への影響に合わせて連絡先・時期と案内を確認してください。','Check recipients, timing and notices against user impact.')]
  }
  function reader(h,host,chapter,tag){
    const heading=node('h4',chapter.title)
    heading.tabIndex=-1
    const target=node('div','','docBody')
    host.replaceChildren(heading,node('p',tag,'opsHint'),node('code',chapter.path),target)
    const raw=node('details')
    raw.append(node('summary',t('原文を見る','View source')),node('pre',chapter.body))
    host.append(raw)
    const view=createMarkdown(true,{host:target,fullText:true,text:chapter.body,title:chapter.title})
    view.mountMarkdown([])
    return {clear:()=>view.clearMarkdown(),focus:()=>moveFocus(heading)}
  }
  const version=(h,s)=>s.branch+' · '+s.commit+' · '+t('取得 ','Fetched ')+h.date(s.fetchedAt)
  const label=c=>c.service+' · '+c.environment+' ／ '+kinds[c.kind]+' ／ '+c.title
  function browse(root,h,data){
    const top=node('div','','opsLine')
    top.append(node('h3',t('Git 手順書','Git runbooks')),h.button(t('再読み込み','Refresh'),()=>h.open('manuals')))
    root.replaceChildren(top)
    const current=t('承認・統合済み','Approved and integrated')
    const options={
      approved:[current,data.source,data.approved],
      target:[t('統合先・未承認','Target · unapproved'),data.target,data.target?.chapters],
      proposal:[t('作業ブランチ・変更案','Working branch · proposal'),data.proposal,data.proposal?.chapters]
    }
    if(!data.live||data.invalid)root.append(node('p',data.invalid?t('読めない章があります。保存済みの承認版を表示します。','An invalid chapter was found. Showing the stored approved version.'):
      data.source?t('Gitを取得できません。保存済みの承認版を表示します。','Git unavailable. Using the stored approved version.'):
      t('手順書を取得できません。管理者にGitの取得設定を確認してください。','No runbooks available. Check Git export settings with an administrator.'),'opsHint'))
    else if(data.changed)root.append(node('p',t('統合先は確認待ちです。運用では承認済みの手順だけを参照します。','The target awaits review. Incident guidance uses approved chapters only.'),'opsHint'))
    else if(data.fetchedAt)root.append(node('small',t('統合先と照合済み　','Last matched ')+h.date(data.fetchedAt)))
    const tabs=node('div','','opsLine opsEditions'),tools=node('div','','opsTools'),details=node('div','','opsCard')
    const advisory=node('details','','opsCard opsImpact'),chapters=node('div','','opsChapters')
    const content=node('section','','opsCard opsReader')
    let view,edition,service,env
    h.clean(()=>view?.clear())
    function openChapter(row,bring=true){
      view?.clear()
      for(const b of chapters.children)b.setAttribute('aria-pressed',String(b.dataset.path===row.path))
      const [tag,source]=options[edition]
      view=reader(h,content,row,tag+' · '+version(h,source))
      if(bring)view.focus()
    }
    function choose(key,ref){
      edition=key
      view?.clear()
      for(const b of tabs.children)b.setAttribute('aria-pressed',String(b.dataset.edition===key))
      const [tag,source,all]=options[key]
      tools.replaceChildren()
      chapters.replaceChildren()
      content.replaceChildren()
      details.replaceChildren(node('strong',tag))
      advisory.hidden=key!=='approved'||!advisory.childElementCount
      content.hidden=!all?.length
      if(!all?.length){
        details.append(node('p',t('承認済みの手順書はありません。','No approved runbooks.')))
        return
      }
      details.append(node('code',version(h,source)))
      if(key==='approved')details.append(node('small',source.approvals.map(v=>v.role.toUpperCase()+' · '+v.name+' · '+h.date(v.at)).join(' ／ ')))
      if(key==='target'){
        details.append(node('p',t('全サービス・環境の全章を確認してください。PM・PO両方の承認で、このコミットを運用の参照版にします。','Check every service, environment and chapter. Both PM and PO must approve this commit for operational use.')))
        const row=node('div','','opsLine')
        const msg=node('p')
        msg.setAttribute('role','alert')
        for(const role of source.confirmed)row.append(h.badge(role.toUpperCase()+t(' 確認済み',' approved'),'restored'))
        for(const role of source.roles){
          const b=h.button(role.toUpperCase()+t('として承認',' approval'),()=>{
            const box=node('div','','opsLine')
            const confirm=h.button(t('全章を確認してこの版を承認','Approve this commit after checking all chapters'),async()=>{
              if(!h.valid())return
              confirm.disabled=true
              try{
                await h.api('/manuals/approve','POST',{revision:data.source?.revision||0,digest:source.digest,role})
                if(h.valid())await h.open('manuals')
              }catch(e){if(h.valid()){msg.textContent=h.failure(e);confirm.disabled=false}}
            },true)
            box.append(node('span',role.toUpperCase()+' · '+all.length+t('章',' chapters')+' · '+source.commit),
              confirm,h.button(t('キャンセル','Cancel'),()=>{box.remove();row.hidden=false;b.focus()}))
            row.hidden=true
            details.append(box)
            confirm.focus()
          })
          b.dataset.role=role
          row.append(b)
        }
        details.append(row,msg)
      }
      function select(list,name,title,pref){
        const values=Object.fromEntries([...new Set(list.map(c=>c[name]))].sort().map(x=>[x,x]))
        return h.field(tools,title,name,'select',{values,value:Object.hasOwn(values,pref)?pref:null})
      }
      const a=select(all,'service',t('サービス','Service'),ref?.service||service)
      let b
      function group(){
        service=a.value
        b?.closest('label').remove()
        b=select(all.filter(x=>x.service===a.value),'environment',t('環境','Environment'),ref?.environment||env)
        b.onchange=render
        render()
      }
      function render(){
        env=b.value
        chapters.replaceChildren()
        const rows=all.filter(x=>x.service===a.value&&x.environment===b.value)
        for(const c of rows){
          const pick=h.button(kinds[c.kind]+'　'+c.title,()=>openChapter(c))
          pick.dataset.path=c.path
          chapters.append(pick)
        }
        openChapter(ref||rows[0],!!ref)
        ref=null
      }
      a.onchange=group
      group()
    }
    for(const [key,[title,source]] of Object.entries(options)){
      if(!source&&key!=='approved')continue
      const b=h.button(title,()=>choose(key))
      b.dataset.edition=key
      tabs.append(b)
    }
    if(data.impact){
      const impact=data.impact
      const title=t('影響分析AI · 文書発議 第','Impact analysis · Proposal ')+impact.number+t('号','')
      advisory.append(node('summary',title+' · '+(impact.status==='pending'?t('審議中','Pending'):t('承認済み','Approved'))))
      advisory.append(node('p',t('変更前後の差と章をローカルで照合した確認候補です。影響の有無は担当者が判断してください。','Local comparison of changed text and approved chapters. A reviewer decides applicability.')))
      for(const suggestion of data.impact.suggestions){
        const [topic,why]=reasons[suggestion.topic]
        const part=node('details')
        part.open=suggestion.related
        part.append(node('summary',topic+' · '+(suggestion.related?t('関連候補','Possible impact'):t('要確認','Check manually'))),node('p',why))
        if(suggestion.triggers.length)part.append(node('p',t('変更に含まれる語　','In the change · ')+suggestion.triggers.join(' · '),'opsHint'))
        if(!suggestion.paths.length)part.append(node('small',t('対応する承認章を特定できません。','No matching approved chapter.')))
        for(const path of suggestion.paths){
          const c=data.approved.find(x=>x.path===path)
          part.append(h.button(label(c),()=>choose('approved',c)))
        }
        advisory.append(part)
      }
    }
    if(data.stopped)advisory.append(node('summary',t('AI支援は停止中です。','AI assistance paused.')))
    root.append(tabs,details,advisory,tools,chapters,content)
    choose(data.source?'approved':data.target?'target':'approved')
  }
  function guide(parent,data,h){
    const item=data.item
    const details=node('details','','opsCard opsGuide')
    const box=node('div','','opsBody')
    details.append(node('summary',t('復旧支援AIと承認済みの手順','Recovery guidance and approved runbooks')),box)
    parent.append(details)
    let loaded=false,view
    h.clean(()=>view?.clear())
    details.ontoggle=async()=>{
      if(!h.valid()||!details.open||loaded)return
      loaded=true
      box.replaceChildren(node('p',t('照合中…','Checking…')))
      try{
        const info=await h.api('/manuals?incident='+item.number)
        if(!h.valid())return
        if(item.revision!==info.revision)throw Object.assign(new Error(),{status:409})
        const title=node('p',item.service+' · '+item.environment+' · '+(item.version||t('発生版は不明','Unknown affected version')))
        const body=node('div','','opsCard opsReader')
        body.hidden=true
        const msg=node('p')
        msg.setAttribute('role','alert')
        box.replaceChildren(title)
        if(!info.live&&info.source)box.append(node('p',t('取得障害のため保存済みの承認版を参照します。','Git unavailable. Using stored approved chapters.'),'opsHint'))
        if(info.stopped)box.append(node('p',t('AI支援は停止中です。','AI assistance paused.')))
        if(!info.approved.length)box.append(node('p',t('このサービス・環境の承認済み手順がありません。条件を確認してください。','No approved runbooks for this service and environment. Check applicability.')))
        function preview(c,source,archived){
          view?.clear()
          body.hidden=false
          view=reader(h,body,c,(archived?t('当時の参照版','Historical reference'):t('承認・統合済み','Approved and integrated'))+' · '+version(h,source))
          if(info.canRecord&&!archived){
            const requestId=crypto.randomUUID()
            const use=h.button(t('この章の参照を対応履歴に記録','Record this reference in the incident history'),async()=>{
              if(!h.valid())return
              use.disabled=true
              try{
                await h.api('/incidents/'+item.number+'/manuals','POST',{requestId,revision:item.revision,edition:source.revision,path:c.path,commit:source.commit})
                if(h.valid()){
                  await h.open(item.number)
                  const last=document.querySelector('#operations .opsEvents li:last-child')
                  if(last){last.tabIndex=-1;moveFocus(last)}
                }
              }catch(e){if(h.valid()){msg.textContent=h.failure(e);use.disabled=false}}
            },true)
            use.classList.add('opsCite')
            body.append(use)
          }
          view.focus()
        }
        if(info.source&&info.approved.length){
          box.append(node('p',version(h,info.source)),node('p',t('照合結果は案内のみです。適用条件と承認を確認してください。操作は実行しません。','Guidance only. Verify conditions and approvals. No operations are executed.')))
          const used=new Set()
          for(const g of info.guidance||[]){
            const c=info.approved.find(x=>x.path===g.path)
            const match=g.applicability==='matched'?t('対象版と一致','Version matches'):g.applicability==='unknown'?
              t('適用条件は不明','Applicability unknown'):t('対象版が異なります。適用不可','Version mismatch. Do not apply')
            const panel=node('div','','opsBody opsSuggestion')
            panel.append(node('strong',match+' · '+(c.versions.join(', ')||t('版指定なし','Unspecified'))),node('p',g.quote),
              h.button(kinds[c.kind]+' ／ '+c.title,()=>preview(c,info.source,false)))
            box.append(panel)
            used.add(c.path)
          }
          for(const c of info.approved.filter(x=>!used.has(x.path)))box.append(h.button(label(c),()=>preview(c,info.source,false)))
        }
        for(const ref of info.citations)box.append(h.button(h.date(ref.at)+' · '+ref.title+' @ '+ref.commit,async()=>{
          try{
            const old=await h.api('/incidents/'+item.number+'/manuals/'+ref.step)
            if(h.valid())preview(old.chapter,old.source,true)
          }catch(e){if(h.valid())msg.textContent=h.failure(e)}
        }))
        box.append(body,msg)
      }catch(e){if(h.valid()){loaded=false;box.replaceChildren(node('p',h.failure(e)))}}
    }
  }
  operationsDesk.register('manuals',t('手順書','Runbooks'),async(root,h)=>{
    const data=await h.api('/manuals')
    if(h.valid())browse(root,h,data)
  })
  operationsDesk.extend(guide)
})()
