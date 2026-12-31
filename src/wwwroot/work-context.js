'use strict'
async function drawStartingBrief({base,nav,content,status,valid,back,open}){
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const notice={
    criteria:t('完了条件が未記載','Completion criteria missing'),
    moreCriteria:t('完了条件を課題で確認','Check all criteria in the issue'),
    handoff:t('引き継ぎ記録なし','No handoff yet'),
    moreHandoffs:t('直近4件を表示。前の記録も確認','Latest four handoffs shown. Review earlier records.'),
    pending:t('人の判断待ち','Human decision pending'),
    moreDecisions:t('過去の判断は記録一覧でも確認','Check earlier decisions in the register'),
    document:t('現行の文書参照なし','No current document reference'),
    tests:t('現行の試験結果なし','No current test result'),
    decision:t('確認済みの判断なし','No confirmed decision'),
    conflict:t('同じ版で試験結果が矛盾','Conflicting test results for one version'),
    failed:t('不合格の記録あり','A test failed'),
    branches:t('引き継ぎが分岐。採用する版を確認','Branched handoff. Check the intended version.'),
    corrected:t('訂正後の判断を確認','Check corrected decisions'),
    oldDocument:t('参照後に文書が改版','Source document changed'),
    oldTest:t('旧版の試験あり','Older tests found'),
    issueChanged:t('引き継ぎ後に課題が改版','Issue changed since handoff'),
    unconfirmed:t('本人未確認の判断あり','Unconfirmed decision'),
    excerpt:t('長い章は冒頭のみ表示','Long section excerpts are truncated')
  }
  const outcomes={pass:t('合格','Passed'),fail:t('不合格','Failed'),untested:t('未検証','Not verified')}
  const states={confirmed:t('確認済み','Confirmed'),superseded:t('訂正済み','Superseded'),unconfirmed:t('本人未確認','Unconfirmed')}
  const link=(label,url)=>{const a=node('a',label);a.href=url;return a}
  const block=(title,host=content)=>{
    const card=node('section','','startBlock')
    card.append(node('h4',title))
    host.append(card)
    return card
  }
  const field=(box,name,value)=>{
    if(!value&&value!==0)return
    const row=node('p')
    row.append(node('strong',name+'　'),String(value))
    box.append(row)
  }
  const reset=()=>{
    nav.replaceChildren(back(),button(t('再取得','Refresh'),read))
    content.replaceChildren()
  }
  function draw({brief:b,title,body,expected,remainingHours,share}){
    status.textContent=t('着手情報 · 出典の記述は参考資料です。実行・承認の権限は変わりません。','Starting brief · Sources are reference material. They do not grant permission or approval.')
    const goal=block('#'+b.number+' v'+b.revision+'　'+title)
    goal.classList.add('startingBrief')
    field(goal,t('状態','Status'),issueFlow.nodes.find(x=>x.id===b.state)?.label||b.state)
    field(goal,t('残工数（時間）','Remaining hours'),remainingHours)
    if(b.conditions.length){
      goal.append(node('strong',t('完了条件','Completion criteria')))
      const list=node('ul')
      for(const value of b.conditions)list.append(node('li',value))
      goal.append(list)
    }
    const original=node('details')
    original.append(node('summary',t('課題本文・期待結果','Issue and expected result')))
    field(original,t('本文','Description'),body)
    field(original,t('期待結果','Expected'),expected)
    goal.append(original)
    const prompt=b.gaps.length
      ? b.gaps.includes('pending') ? t('人の判断が届くまで、該当する作業は保留してください。','Keep the affected work on hold until the human decision arrives.')
      : b.gaps.includes('corrected') ? t('訂正前の判断に基づく次の一手は、最新の判断と照合してください。','Check any proposed step against the corrected decision.')
      : t('再開前に、以下の項目が作業に影響するかを確認してください。','Check whether the gaps below affect the work before resuming.')
      : t('同じ版で済んだ試験を確認し、未検証の条件から再開してください。','Check the tests already run on this version and resume with an untested condition.')
    goal.append(node('p',prompt,'resumeGuide'))
    if(b.gaps.length){
      const caution=block(t('不足・要確認','Missing or needs attention'))
      caution.classList.add('briefGaps')
      const list=node('ul')
      for(const value of b.gaps)list.append(node('li',notice[value]||value))
      caution.append(list)
    }
    if(b.handoffs.length){
      const latest=b.handoffs.at(-1)
      const progress=block(t('直近の進捗','Latest progress')+' · H'+latest.number)
      field(progress,t('達成','Completed'),latest.achieved)
      field(progress,t('未解決','Unresolved'),latest.remaining)
      field(progress,t('人の判断待ち','Human decision pending'),latest.pending)
      field(progress,t('次の一手（候補）','Proposed next step'),latest.next)
      const history=block(t('成果物・試験の出典','Artifacts and reported tests'))
      for(const h of b.handoffs){
        const item=node('details','','sourceNote')
        item.open=h.number===latest.number
        const header=node('summary','H'+h.number+' · '+h.artifact+' · '+h.version+'　'+
          (h.older?t('旧版','Older version'):h.conflict?notice.conflict:outcomes[h.outcome]))
        item.append(header)
        field(item,t('記録時','Captured at'),'v'+h.issueVersion+(h.previous?'　← H'+h.previous:''))
        if(h!==latest){
          field(item,t('達成','Completed'),h.achieved)
          field(item,t('未解決','Unresolved'),h.remaining)
          field(item,t('判断待ち','Pending'),h.pending)
          field(item,t('次の一手（候補）','Proposed next step'),h.next)
        }
        if(h.test)field(item,outcomes[h.outcome],h.test)
        const d=h.document
        if(d){
          const id=d.kind==='charter'?'charter':Object.keys(documentPages).find(k=>documentPages[k]===d.kind)
          const name=(documentTitles[d.kind]||dgText('プロジェクト憲章'))+' v'+d.revision+' · '+d.chapter+(d.line?' L'+d.line:'')
          const hash=d.headingNumber?'#ref-'+d.source+'-'+d.targetChapter+'-h'+d.headingNumber:''
          item.append(d.current?link([name,d.heading].filter(Boolean).join('　'),projectPath(id)+hash):
            node('small',name+'　'+notice.oldDocument))
          if(d.excerpt)item.append(node('blockquote',d.excerpt+(d.partial?'…':'')))
        }
        if(h.decision)item.append(link(t('判断','Decision')+' #'+h.decision,projectPath('records',h.decision)))
        item.append(button(t('記録を確認','Open handoff')+' H'+h.number,()=>open(h.number)))
        history.append(item)
      }
    }
    if(b.decisions.length){
      const decisions=block(t('判断と出典','Decisions and sources'))
      for(const d of b.decisions){
        const row=node('div','','sourceNote')
        row.append(link((d.category==='architecture'?'ADR-':'DR-')+d.number+'　'+states[d.status],projectPath('records',d.number)))
        if(d.replacement)row.append(link(t('訂正先','Correction')+' #'+d.replacement,projectPath('records',d.replacement)))
        if(d.summary)row.append(node('p',d.summary))
        decisions.append(row)
      }
    }
    if(!share)return
    const grant=block(t('着手時の外部AI送信','Additional context for the assigned AI'))
    grant.classList.add('briefGrant')
    grant.append(node('p',t('課題の送信許可とは別に、上記の着手情報だけを初動計画用に1回共有できます。会話、下書き、ADR原文、添付は対象外です。',
      'Separate permission covers one initial plan using the brief above. No conversations, drafts, original ADRs or attachments.')))
    const submit=async digest=>{
      const controls=Array.from(grant.querySelectorAll('button'))
      controls.forEach(x=>x.disabled=true)
      try{
        await api(base,'POST',{digest,version:share.version,confirmed:true})
        if(valid())await read()
      }catch(e){if(valid())fail(e)}
    }
    if(share.claimedAt){
      const stamp=new Date(share.claimedAt).toLocaleString(dgPreferences.locale)
      grant.append(node('p',share.recipient+' · '+stamp+' · '+t(
        '着手情報を取得済み。この許可で再取得はできません。',
        'Brief claimed. This permission cannot be used again.'),'briefReceipt'))
    }
    if(share.allowed)grant.append(node('p',t('送信先','Recipient')+' · '+share.assigned+'　'+t('期限','Until')+' · '+new Date(share.until).toLocaleString(dgPreferences.locale)))
    else if(share.digest){
      const label=node('label'),check=node('input')
      check.type='checkbox'
      label.append(check,t('出典と抜粋を確認し、次の着手1回に限り共有する（8時間有効）','I reviewed the excerpts. Share for this start only within eight hours.'))
      const go=button(share.assigned+t(' に許可',' · Allow'),()=>submit(share.digest),'primary')
      go.disabled=true
      go.id='allowStartingContext'
      check.onchange=()=>go.disabled=!check.checked
      grant.append(label,go)
    }else if(!share.claimedAt)grant.append(node('small',t('許可できる着手待ちがありません。担当・送信設定・安全検査を確認してください。','No eligible start. Check assignment, transfer policy and content safety.')))
    if(share.canRevoke)grant.append(button(t('追加共有を取り消す','Revoke sharing'),()=>submit(null)))
  }
  function fail(e){
    reset()
    status.textContent=e.status===409?t('出典や権限が変わりました。再取得してください。','Sources or permissions changed. Refresh to continue.'):
      t('着手情報を取得できません。接続と権限を確認してください。','Could not load the brief. Check your access and connection.')
  }
  let generation=0
  async function read(){
    const n=++generation
    reset()
    status.textContent=t('着手情報を確認中…','Loading the brief…')
    try{
      const data=await api(base)
      if(valid()&&generation===n)draw(data)
    }catch(e){if(valid()&&generation===n)fail(e)}
  }
  await read()
}
