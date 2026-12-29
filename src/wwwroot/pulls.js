'use strict'
const prDesk=(()=>{
  const text=node, panel=el('prContent'), tools=el('prTools'), dialog=el('prDialog')
  const states={open:dgText('レビュー中'),draft:dgText('下書き'),merged:dgText('統合済み'),closed:dgText('取り下げ')}
  const actions={create:dgText('作成'),import:dgText('原本の登録'),publish:dgText('原本を作成'),sync:dgText('再照合'),ready:dgText('レビューを開始'),
    edit:dgText('説明を編集'),link:dgText('課題を関連付け'),reviewer:dgText('レビュー担当を指定'),comment:dgText('コメント'),inline:dgText('行コメント'),
    approve:dgText('承認'),changes:dgText('変更を依頼'),dismissed:dgText('承認の取り消し'),pass:dgText('検証合格'),fail:dgText('検証不合格'),
    merge:dgText('統合'),merged:dgText('統合済み'),close:dgText('取り下げ'),reopen:dgText('再開'),reply:dgText('返信'),resolve:dgText('解決'),unresolve:dgText('指摘を再開'),
    bind:dgText('既存番号を指定'),delivered:dgText('原本への反映を確認'),queue:dgText('受付'),failed:dgText('処理を中断'),uncertain:dgText('結果未確認'),acknowledge:dgText('原本を確認'),cancel:dgText('受付を取り消す')}
  const reasons={disconnected:dgText('リポジトリが未接続'),stopped:dgText('プロジェクトの自動処理が停止中'),draft:dgText('レビュー開始前'),
    closed:dgText('取り下げ済み'),merged:dgText('統合済み'),external:dgText('原本の照合が必要'),protected:dgText('原本で統合条件が未達か確認中'),
    checks:dgText('外部チェックが未完了または不合格'),threads:dgText('未解決の指摘あり'),pending:dgText('接続処理の完了待ち'),
    stale:dgText('原本との再照合が必要'),unread:dgText('差分を未取得'),conflict:dgText('ブランチ間に競合あり'),empty:dgText('対象の変更なし'),
    truncated:dgText('長い原文は一部省略。原本で確認が必要'),approval:dgText('現行版の承認が必要'),changes:dgText('変更依頼あり'),proof:dgText('現行版の検証合格が必要'),judgement:dgText('関連課題の判定を確認')}
  const errors={network:dgText('接続できませんでした'),timeout:dgText('受付期限を過ぎました'),cancelled:dgText('受付を取り消しました'),
    unavailable:dgText('処理結果を取得できませんでした'),conflict:dgText('変更の競合を検出しました'),configuration:dgText('接続設定を確認してください'),
    changed:dgText('変更または権限を再確認してください'),duplicate:dgText('同じ変更が原本にあります。既存番号から関連付けてください'),
    denied:dgText('接続先の権限や本人設定を確認してください'),limit:dgText('取得上限を超えています。変更を分割してください'),
    unsupported:dgText('この変更形式には対応していません'),missing:dgText('ブランチまたは原本が見つかりません')}
  const judgement={none:dgText('チェックなし'),pending:dgText('確認待ち'),running:dgText('確認中'),pass:dgText('合格'),fail:dgText('不合格'),unknown:dgText('未確認'),
    inconclusive:dgText('証拠不足'),hold:dgText('保留'),outdated:dgText('旧版'),expired:dgText('期限切れ'),cancelled:dgText('取り消し'),accepted:dgText('受入れ済み')}
  let generation=0, issueGen=0, queueGen=0, timer, active=null, tab='overview', filter='', phrase='', currentPage=0
  let waitingIssue=null, postBusy=false, showFile='', showThreads='all'
  const root=()=>'/'+selected+'/pulls'
  const can=role=>dutyRoles.includes(role)
  const name=r=>r.provider==='github'?'GitHub':'GitLab'
  const label=r=>r.mode==='independent'?dgText('Demiglace 管理'):name(r)+dgText(' 原本')
  const tag=(value,key='')=>text('span',value,'prTag '+key)
  const box=(cls='prBox')=>text('div','',cls)
  const line=(...items)=>{const row=box('prLine');row.append(...items);return row}
  const small=s=>text('span',s,'prSmall')
  const buttonFor=(title,fn,cls='')=>{
    const b=button(title,fn,cls);b.type='button';return b
  }
  const date=at=>new Date(at).toLocaleString(dgPreferences.locale,{dateStyle:'medium',timeStyle:'short'})
  function link(n,title){
    const a=text('a',title)
    a.href=projectPath('pulls',n)
    a.onclick=e=>{
      if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
      e.preventDefault()
      navigate(n)
    }
    return a
  }
  function navigate(n,issue=null){
    if(busy||postBusy)return
    waitingIssue=issue
    history.pushState(null,'',projectPath('pulls',n))
    showPage('pulls','replace',true)
  }
  function issueLink(i,timeline=false){
    const a=text('a','#'+i.number+'　'+i.title)
    a.href='/projects/'+selected+'/issues/'+i.number+(timeline?'/timeline':'')
    return a
  }
  function notice(message='',bad=false){
    const n=el('prNotice')
    n.classList.toggle('prBad',bad)
    n.textContent=message
  }
  function leave(){
    ++generation
    clearTimeout(timer)
    active=null;waitingIssue=null;postBusy=false
    if(dialog.open)dialog.close()
    dialog.replaceChildren()
    panel.replaceChildren();tools.replaceChildren()
    notice()
  }
  function reset(){
    leave()
    issueGen++;queueGen++;filter='';phrase='';currentPage=0
    el('prIssue').replaceChildren();el('prQueue').replaceChildren()
  }
  function open(n){
    tab='overview';showFile='';showThreads='all'
    if(!n&&!waitingIssue){filter='';phrase='';currentPage=0}
    active=n?Number(n):null
    load(true)
  }
  function source(r,row){
    const meta=line(tag(label(r),r.mode),tag(states[row.state],row.state),small(r.path))
    if(row.external)meta.append(small((r.provider==='github'?'PR #':'MR !')+row.external))
    if(row.pending)meta.append(tag(dgText('処理待ち'),'wait'))
    else if(row.uncertain||row.error)meta.append(tag(row.uncertain?dgText('結果未確認'):dgText('要確認'),'wait'))
    return meta
  }
  function branch(r,row){
    const result=box('prBranch')
    if(!row.source){result.append(small(dgText('原本の照合待ち')));return result}
    result.append(text('bdi',row.source),text('span',' → '),text('bdi',r.target))
    result.setAttribute('aria-label',row.source+dgText(' から ')+r.target+dgText(' へ'))
    return result
  }
  function card(row,repo,compact=false){
    const card=box('prRow')
    const intro=box('prRowTitle'),a=link(row.number,row.title)
    a.prepend(text('span','#'+row.number+'　','prNumber'))
    intro.append(source(repo,row),a,branch(repo,row))
    card.append(intro)
    if(!compact){
      const meta=box('prRowMeta')
      meta.append(small(row.name+' ・ '+date(row.updated)),small(dgText('関連課題 ')+row.issues.length+dgText('件')+(row.head?' ・ '+row.head.slice(0,9):'')))
      card.append(meta)
    }
    return card
  }
  function cards(host,result,compact){
    for(const row of result.items)host.append(card(row,result.repositories.find(r=>r.id===row.repository),compact))
  }
  async function issue(item){
    const target=el('prIssue'), gen=++issueGen, p=selected
    target.replaceChildren()
    if(!item||!dutyAccess(dutyRoles).pulls)return
    const count=el('gitCount').textContent
    try{
      const result=await api(root()+'?issue='+item.id)
      if(gen!==issueGen||selected!==p||item.id!==current?.id)return
      const title=line(text('strong',dgText('プルリクエスト')),link(null,dgText('一覧を見る')))
      if(can('write')&&result.canWrite&&!result.stopped)
        title.append(buttonFor(dgText('この課題から PR を作成'),()=>navigate(null,item.id)))
      target.append(title)
      cards(target,result,true)
      if(result.items.length)el('gitCount').textContent=dgText('コード変更 ／ PR ')+result.items.length+(result.more?'+':'')+dgText(' 件 ・ ')+count.replace(dgText('コード変更 ／ '),dgText('従来のリンク '))
      if(result.more)target.append(small(dgText('最新32件を表示中。ほかの変更は一覧から確認できます。')))
      else if(!result.items.length)target.append(small(dgText('この課題に関連付けた PR はありません。')))
    }catch{
      if(gen===issueGen)target.append(link(null,dgText('PR 一覧で記録を再確認')))
    }
  }
  async function queue(){
    const target=el('prQueue'),gen=++queueGen
    target.replaceChildren()
    if(!dutyAccess(dutyRoles).pulls)return
    try{
      const list=await api(root()+'?state=active')
      if(gen!==queueGen||!list.items.length)return
      target.append(line(text('strong',dgText('未統合の変更')),link(null,dgText('PR 一覧を開く'))))
      cards(target,list,true)
      target.append(text('h4',dgText('GitHub リンクの照合記録')))
    }catch{
      if(gen===queueGen)target.append(link(null,dgText('PR 一覧で記録を再確認')))
    }
  }
  async function load(fresh=false,message='',focus=false){
    const gen=++generation
    clearTimeout(timer)
    if(fresh){
      panel.replaceChildren();tools.replaceChildren()
      notice(dgText('登録内容を読み込んでいます…'))
    }
    panel.setAttribute('aria-busy','true')
    try{
      const query=new URLSearchParams({q:phrase,state:filter,page:String(currentPage)})
      const data=await api(root()+(active?'/'+active:'?'+query))
      if(gen!==generation||page!=='pulls')return
      notice(message)
      tools.replaceChildren();panel.replaceChildren()
      if(active)detail(data)
      else list(data)
      if(focus==='tab'&&active&&!data.item.work)el('prTab-'+tab)?.focus({preventScroll:true})
      else if(focus)moveFocus(el('prHeading'))
      if(data.item?.work&&Date.parse(data.item.work.until)>Date.now()){
        const update=()=>{
          if(gen!==generation)return
          if(document.hidden||dialog.open||postBusy||panel.contains(document.activeElement))timer=setTimeout(update,3500)
          else load()
        }
        timer=setTimeout(update,3500)
      }
    }catch(error){
      if(gen!==generation)return
      notice(error.message||dgText('読み込めませんでした。'),true)
      if(!tools.childElementCount)tools.append(link(null,dgText('一覧へ')),buttonFor(dgText('再読み込み'),()=>load(true)))
    }finally{if(gen===generation)panel.removeAttribute('aria-busy')}
  }
  function field(form,caption,type='text',initial='',limit=160,required=true){
    const label=text('label',caption)
    const input=text(type==='select'||type==='textarea'?type:'input','')
    if(input.tagName==='INPUT')input.type=type
    if(type==='select'){
      input.setAttribute('aria-label',caption)
      for(const [v,s] of initial)input.add(new Option(s,v))
    }
    else if(type==='checkbox')input.checked=Boolean(initial)
    else{
      input.value=initial||''
      if(type==='number'){input.min='1';input.max='2147483647'}
      else input.maxLength=limit
    }
    if(type==='checkbox')label.prepend(input)
    else label.append(input)
    input.required=required&&type!=='checkbox'
    form.append(label)
    return input
  }
  function modal(title,accept,render){
    const gen=generation
    const form=text('form','','prForm')
    const h=text('h3',title);h.id='prDialogTitle'
    const message=text('p','','prBad');message.setAttribute('role','alert')
    const cancel=buttonFor(accept?dgText('キャンセル'):dgText('閉じる'),()=>dialog.close())
    const buttons=line(cancel)
    const save=text('button',accept||'','primary')
    save.type='submit'
    if(accept)buttons.append(save)
    form.append(h)
    const submit=render(form,save)
    form.append(message,buttons)
    dialog.replaceChildren(form)
    if(!dialog.open)dialog.showModal()
    const first=form.querySelector('input:not([disabled]),textarea:not([disabled]),select:not([disabled]),button')
    first?.focus()
    dialog.oncancel=e=>{if(postBusy)e.preventDefault()}
    form.onsubmit=async e=>{
      e.preventDefault()
      if(postBusy||!accept||gen!==generation)return
      postBusy=true;save.disabled=cancel.disabled=true
      message.textContent=dgText('処理中…')
      try{
        const after=await submit()
        if(gen!==generation)return
        dialog.close()
        dialog.replaceChildren()
        postBusy=false
        if(after)await after()
      }catch(e){
        if(gen===generation)message.textContent=e.message||dgText('処理結果を確認できませんでした。記録を更新してください。')
      }finally{postBusy=false;save.disabled=cancel.disabled=false}
    }
    dialog.onclose=()=>{if(!dialog.open)dialog.replaceChildren()}
  }
  function settings(data,repo=null){
    modal(repo?dgText('登録内容を編集'):dgText('リポジトリを登録'),dgText('登録する'),form=>{
      const provider=field(form,dgText('Git ホスト'),'select',[['github','GitHub'],['gitlab','GitLab']])
      provider.value=repo?.provider||'github'
      const path=field(form,dgText('リポジトリ名'),'text',repo?.path)
      path.placeholder='owner/repository'
      const target=field(form,dgText('統合先ブランチ'),'text',repo?.target||'main')
      const mode=field(form,dgText('PR の管理方式'),'select',[['independent',dgText('独立型（標準）')],['linked',dgText('Git ホスト連携型')]])
      mode.value=repo?.mode||'independent'
      const hint=text('p','','prHint')
      form.append(hint,small(dgText('登録だけでは接続しません。管理方式と統合先は未接続かつ PR 作成前に変更できます。既存の GitHub 連携先には連携型を選んでください。')))
      mode.onchange=()=>{hint.textContent=mode.value==='independent'?
        dgText('Demiglace だけで会話と承認を管理します。Git ホストには PR を作りません。'):
        dgText('GitHub の PR または GitLab の MR が原本です。コメントとレビューを原本に送信し、再照合します。')}
      mode.onchange()
      return async()=>{
        await api(root()+'/repositories','POST',{path:path.value,provider:provider.value,target:target.value,mode:mode.value,
          repository:repo?.id,revision:repo?.revision||0})
        return ()=>load(false,dgText('リポジトリを登録しました。まだ接続していません。'),true)
      }
    })
  }
  function connection(repo,action){
    const project=selected,enable=action==='enable',title=enable?(repo.enabled?dgText('接続キーを再発行'):dgText('接続キーを発行')):dgText('接続を停止')
    modal(title,title+dgText('する'),form=>{
      form.append(line(tag(label(repo)),text('strong',repo.path)),text('p',enable?
        dgText('このリポジトリの接続処理専用です。キーの表示は今回だけです。再発行すると旧キーと以前の承認は失効します。'):
        dgText('新たな取得と送信を停止します。実行中の送信は原本で結果を確認してください。保存済みの記録は残ります。')))
      const ok=field(form,dgText(' 対象と影響を確認した'),'checkbox');ok.required=true
      return async()=>{
        const result=await api(root()+'/repositories/'+repo.id+'/connection','POST',{revision:repo.revision,action,confirm:ok.checked})
        return async()=>{
          const request=generation+1
          await load(false,enable?dgText('接続キーを発行しました。接続処理の設定が必要です。'):dgText('接続を停止しました。'))
          if(enable&&page==='pulls'&&selected===project&&generation===request)modal(dgText('接続用の設定'),'',box=>{
            box.append(text('p',dgText('運用担当者だけが読める場所に保管してください。Git ホスト側の認証は別途設定してください。')))
            const out=field(box,dgText('接続設定（再表示不可）'),'textarea',JSON.stringify({server:location.origin,project,
              repository:repo.id,provider:repo.provider,path:repo.path,target:repo.target,mode:repo.mode,
              secret:result.secret,allowPost:false,allowMerge:false},null,2),2000)
            out.readOnly=true;out.rows=11;out.spellcheck=false
            box.append(buttonFor(dgText('設定を選択'),()=>{out.focus();out.select()}))
          })
        }
      }
    })
  }
  function ticketSelect(form,exclude=[],chosen=null){
    const options=refs.filter(r=>!exclude.includes(r.id)).sort((a,b)=>b.number-a.number)
    const pick=field(form,dgText('関連課題'),'select',[['',dgText('課題を選択')],...options.map(r=>[r.id,'#'+r.number+'　'+r.title])])
    if(chosen)pick.value=chosen
    return pick
  }
  function create(data,chosen=null){
    modal(dgText('プルリクエストを作成'),dgText('下書きを作成'), (form,submit)=>{
      const pick=field(form,dgText('リポジトリ'),'select',data.repositories.map(r=>[r.id,r.path+'　／　'+label(r)]))
      const first=data.repositories.find(r=>r.mode==='independent')
      if(first)pick.value=first.id
      const hint=text('p','','prHint')
      form.append(hint)
      const ticket=ticketSelect(form,[],chosen)
      const kind=field(form,dgText('原本の指定'),'select',[['existing',dgText('既存の PR・MR を登録')],['new',dgText('新規の提案を準備')]])
      const ext=field(form,dgText('原本の番号'),'number')
      const source=field(form,dgText('作業ブランチ'));source.placeholder='feature/input-check'
      const title=field(form,dgText('タイトル'),'text',refs.find(r=>r.id===chosen)?.title)
      const body=field(form,dgText('変更内容と確認方法（任意）'),'textarea','',6000,false)
      const draft=field(form,dgText(' 下書きで作成'),'checkbox',true)
      const selectRepo=()=>data.repositories.find(r=>r.id===pick.value)
      const update=()=>{
        const repo=selectRepo(),linked=repo.mode==='linked',existing=linked&&kind.value==='existing'
        const show=(input,yes)=>{input.parentElement.hidden=input.disabled=!yes}
        show(kind,linked);show(ext,existing);show(source,!existing);show(title,!existing);show(body,!existing);show(draft,!linked)
        hint.textContent=dgText('統合先 ')+repo.target+'。'+(linked?dgText('原本は ')+name(repo)+dgText(' です。登録後の照合または作成操作まで外部に送信しません。'):
          dgText('レビューは Demiglace 内で行います。外部の PR は作成しません。'))
        submit.textContent=existing?dgText('番号を登録'):linked||draft.checked?dgText('下書きを作成'):dgText('作成してレビューを開始')
      }
      pick.onchange=kind.onchange=draft.onchange=update
      ticket.onchange=()=>{if(!title.value)title.value=refs.find(r=>r.id===ticket.value)?.title||''}
      update()
      return async()=>{
        const repo=selectRepo()
        const result=await api(root(),'POST',{repository:repo.id,repositoryRevision:repo.revision,issues:[ticket.value],
          source:source.disabled?null:source.value,title:title.value,body:body.value,draft:draft.checked,
          external:ext.disabled?null:Number(ext.value)})
        return ()=>navigate(result.number)
      }
    })
  }
  function list(data){
    el('prHeading').textContent=dgText('プルリクエスト')
    const repos=data.repositories.sort((a,b)=>a.path.localeCompare(b.path,'ja'))
    const admin=data.canManage&&can('manage'),write=data.canWrite&&can('write')
    const have=repos.length>0
    if(admin&&have&&!data.stopped)tools.append(buttonFor(dgText('リポジトリを登録'),()=>settings(data)))
    if(write&&have&&!data.stopped)tools.append(buttonFor(dgText('＋ PR を作成'),()=>create(data,waitingIssue),'primary'))
    if(data.stopped)panel.append(text('p',dgText('自動処理の停止中です。保存済みの記録を閲覧できます。'),'prHint'))
    if(!have){
      const intro=box('prBox prIntro')
      intro.append(tag(dgText('標準 ・ 独立型'),'independent'),text('h3',dgText('課題とコードの変更をつなぐ')),
        text('p',dgText('GitHub・GitLab にコードを置いたまま、提案、差分、レビューをここで管理できます。')))
      const choices=box('prChoices')
      for(const [title,body] of [[dgText('Demiglace 管理'),dgText('外部に PR を作らず、会話と承認をこのプロジェクトに残します。')],
        [dgText('Git ホスト連携'),dgText('既存の GitHub PR や GitLab MR を原本にして、レビューを共有します。')]]){
        const part=box('prOption')
        part.append(text('strong',title),text('p',body));choices.append(part)
      }
      intro.append(choices)
      if(admin&&!data.stopped)intro.append(line(buttonFor(dgText('リポジトリを登録'),()=>settings(data),'primary'),small(dgText('登録だけでは外部に接続しません。'))))
      else intro.append(small(dgText('プロジェクト管理者がリポジトリを登録すると利用できます。')))
      panel.append(intro)
      return
    }
    const settingsPanel=text('details','','prBox prSettings')
    settingsPanel.append(text('summary',dgText('リポジトリと管理方式　')+repos.length+dgText('件')))
    for(const repo of repos){
      const row=box('prRow'),meta=box('')
      meta.append(line(text('strong',name(repo)+' ／ '+repo.path),tag(label(repo),repo.mode)),
        small(dgText('統合先 ')+repo.target+' ・ '+(repo.enabled?dgText('接続キー発行済み'):dgText('未接続'))))
      const operations=line()
      if(admin&&!data.stopped&&!repo.enabled)operations.append(buttonFor(dgText('登録内容を編集'),()=>settings(data,repo)))
      if(data.canConnect&&can('environment')&&admin){
        if(!data.stopped)operations.append(buttonFor(repo.enabled?dgText('キーを再発行'):dgText('接続キーを発行'),()=>connection(repo,'enable')))
        if(repo.enabled)operations.append(buttonFor(dgText('接続を停止'),()=>connection(repo,'disable'),'danger'))
      }
      row.append(meta,operations);settingsPanel.append(row)
    }
    settingsPanel.append(small(dgText('管理方式・統合先の変更は最初の PR 作成前まで。接続処理にはリポジトリごとの運用設定が必要です。')))
    const search=text('form','','prSearch')
    const q=field(search,dgText('検索'),'search',phrase,160,false);q.placeholder=dgText('タイトル、作業ブランチ、#番号')
    const state=field(search,dgText('状態'),'select',[['',dgText('すべて')],['active',dgText('未統合')],['draft',dgText('下書き')],['open',dgText('レビュー中')],['merged',dgText('統合済み')],['closed',dgText('取り下げ')]],160,false)
    state.value=filter
    const find=text('button',dgText('絞り込む'),'primary')
    search.append(find)
    search.onsubmit=e=>{
      e.preventDefault()
      phrase=q.value;filter=state.value;currentPage=0;load(false,dgText('検索結果を更新しました。'),true)
    }
    const rows=box('prBox prList')
    rows.append(line(text('strong',dgText('変更の一覧')),small(dgText('PR 番号の新しい順'))))
    cards(rows,data,false)
    if(!data.items.length)rows.append(text('p',filter||phrase?dgText('条件に一致する PR がありません。'):dgText('まだ PR はありません。課題を選び、作業ブランチを登録してください。')))
    if(currentPage||data.more){
      const pager=line()
      if(currentPage)pager.append(buttonFor(dgText('前へ'),()=>{currentPage--;load(false,'',true)}))
      pager.append(small((currentPage+1)+dgText(' ページ')))
      if(data.more)pager.append(buttonFor(dgText('次へ'),()=>{currentPage++;load(false,'',true)}))
      rows.append(pager)
    }
    panel.append(search,rows,settingsPanel)
    if(waitingIssue&&write&&!data.stopped){const id=waitingIssue;waitingIssue=null;create(data,id)}
  }
  function externalLink(repo,n){
    const a=text('a',name(repo)+' '+(repo.provider==='github'?'PR #':'MR !')+n+' ↗')
    a.href=(repo.provider==='github'?'https://github.com/'+repo.path+'/pull/':'https://gitlab.com/'+repo.path+'/-/merge_requests/')+n
    a.target='_blank';a.rel='noopener noreferrer';a.referrerPolicy='no-referrer'
    return a
  }
  function command(d,action,opt={}){
    const {item,repo,gate}=d
    const remote=item.linked&&(action==='publish'||d.data?.origin&&
      ['ready','close','reopen','inline','comment','approve','changes','merge'].includes(action))
    const title=action==='publish'?name(repo)+(repo.provider==='github'?dgText(' に PR を作成'):dgText(' に MR を作成')):actions[action]
    const subject=opt.position?opt.position.path+' ・ '+opt.position.line+dgText(' 行目'):item.title
    const submit=action==='merge'?dgText('この変更を統合'):remote?name(repo)+dgText(' に送信'):title
    modal(title,submit,form=>{
      form.append(line(tag(label(repo),repo.mode),small('PR #'+item.number)),text('strong',subject),branch(repo,item))
      const payload={...opt,action,revision:item.revision,pin:gate.pin}
      const position=opt.position
      if(position)form.append(small(position.side==='left'?dgText('変更前の行'):dgText('変更後の行')))
      if(['merge','approve','pass','fail','changes'].includes(action)&&d.data?.diff){
        const diff=d.data.diff
        form.append(text('p',dgText('統合先 ')+diff.base+dgText(' ／ 作業側 ')+diff.head,'prHash'),
          small(dgText('関連課題　')+gate.issues.map(i=>'#'+i.number+dgText(' 第')+i.revision+dgText('版')).join('、')))
      }
      let read=()=>{}
      if(action==='link'){
        const select=ticketSelect(form,item.issues)
        read=()=>{payload.issue=select.value}
      }else if(action==='bind'){
        const number=field(form,dgText('原本の番号'),'number',item.external)
        form.append(small(dgText('このリポジトリで作られた PR・MR を指定します。再照合でブランチと統合先の一致を確認します。')))
        read=()=>{payload.external=Number(number.value)}
      }else if(action==='edit'){
        const title=field(form,dgText('タイトル'),'text',item.title)
        const body=field(form,dgText('変更内容と確認方法（任意）'),'textarea',item.body,6000,false)
        read=()=>{payload.title=title.value;payload.text=body.value}
      }else if(action==='reviewer'){
        const select=field(form,dgText('レビュー担当'),'select',[['',dgText('指定なし')],...d.reviewers.map(v=>[v.id,v.name])],160,false)
        select.value=item.reviewer||''
        form.append(small(dgText('変更すると現行版の承認と検証結果は失効します。')))
        read=()=>{payload.reviewer=select.value||null}
      }else if(action==='publish'){
        form.append(text('p',item.body||dgText('説明なし'),'prBody'))
        const ready=field(form,dgText(' 原本で直ちにレビューを開始する'),'checkbox')
        form.append(small(dgText('未選択なら原本にも下書きを作成します。重複防止のため説明末尾に受付番号を HTML コメントで付けます。')))
        read=()=>{payload.publishReady=ready.checked}
      }else if(action==='cancel'){
        form.append(text('p',dgText('受付を取り消します。送信済みの変更は元に戻りません。')))
      }else if(action==='sync'){
        form.append(text('p',dgText('運用担当者が設定した接続処理で、ブランチと最新の変更内容を取得します。')))
      }else if(action==='ready'||remote&&['close','reopen'].includes(action)){
        form.append(text('p',dgText('状態を変更します。関連課題の状態は変わりません。')))
      }else if(remote&&repo.provider==='gitlab'&&['approve','changes'].includes(action)){
        form.append(text('p',dgText('GitLab に判定を送信します。理由は別途コメントで伝えてください。')))
        if(action==='changes')payload.text=dgText('GitLab で変更を依頼')
      }else if(!['resolve','unresolve'].includes(action)){
        const verify=['pass','fail'].includes(action)
        const caption=verify?dgText('試験内容と結果・証拠の参照先'):action==='acknowledge'?dgText('原本で照合した結果'):
          ['close','reopen','merge'].includes(action)?dgText('判断理由'):action==='approve'?dgText('コメント（任意）'):dgText('コメント')
        if(item.linked&&!d.data?.origin&&['close','reopen'].includes(action))
          form.append(small(dgText('照合前の提案だけを変更します。Git ホストには送信しません。')))
        const value=field(form,caption,'textarea','',['close','reopen','merge','acknowledge'].includes(action)?500:2000,action!=='approve')
        read=()=>{payload.text=value.value}
      }
      if(remote||action==='merge'||action==='acknowledge'){
        const hint=action==='merge'?dgText('統合先ブランチが更新されます。課題は完了しません。'):
          action==='acknowledge'?dgText('前回の処理を再送せず、結果未確認を解除します。'):dgText('送信先は ')+name(repo)+' ／ '+repo.path+dgText(' です。')
        form.append(text('p',hint,'prHint'))
        const ok=field(form,dgText(' 対象と内容を確認した'),'checkbox');ok.required=true
        payload.confirm=true
      }
      return async()=>{
        read()
        await api(root()+'/'+item.number,'POST',payload)
        return ()=>load(false,remote||['sync','merge'].includes(action)?dgText('接続処理を受け付けました。完了後に結果を表示します。'):dgText('記録を更新しました。'),'tab')
      }
    })
  }
  function act(d,action,label=actions[action],opt={},cls=''){
    const b=buttonFor(label,()=>command(d,action,opt),cls)
    b.dataset.prAction=action
    return b
  }
  function activity(d){
    const {item,repo,data,gate}=d,area=box('prStack')
    const review=box()
    const description=item.linked?item.body.replace(/\s*<!-- demiglace-pr-request:[0-9a-f-]{36} -->\s*$/,''):item.body
    review.append(text('h3',dgText('変更内容')),text('p',description||dgText('説明はありません。'),'prBody'))
    if(d.canEdit&&item.active&&!d.lock&&(!item.linked||!item.external)){
      const edit=line(act(d,'edit'))
      if(!item.linked)edit.append(act(d,'reviewer'))
      review.append(edit)
    }
    area.append(review)
    const list=box()
    const heading=line(text('h3',dgText('会話と履歴')),small(dgText('古い順')))
    list.append(heading)
    if(d.more){
      const earlier=buttonFor(dgText('以前の記録を表示'),async()=>{
        const gen=generation
        earlier.disabled=true
        try{
          const previous=await api(root()+'/'+item.number+'?before='+d.events[0].number)
          if(gen!==generation)return
          if(previous.item.revision!==item.revision){notice(dgText('新しい記録があります。記録を更新してください。'));return}
          d.events=[...previous.events,...d.events];d.more=previous.more
          d.draw('overview')
        }catch(error){notice(error.message,true)}
        finally{earlier.disabled=false}
      })
      list.append(earlier)
    }
    const rows=[...d.events.map(v=>({...v,by:v.name})),...(data?.origin?.remarks||[]).map(v=>({...v,by:v.author,action:v.kind,remote:true}))]
    rows.sort((a,b)=>Date.parse(a.at)-Date.parse(b.at))
    const events=text('ol','','prEvents')
    for(const row of rows){
      const one=text('li','','prEvent')
      const meta=line(text('strong',row.by),tag(actions[row.action]||row.action,row.action),small(date(row.at)))
      if(row.remote)meta.append(small(name(repo)))
      if(row.remote&&row.action==='approve'&&!gate.approved.includes(row.by))meta.append(tag(dgText('現行版の承認対象外'),'wait'))
      else if(row.remote?row.head&&row.head!==data?.diff?.head:row.pin&&row.pin!==gate.pin&&
        ['approve','pass','fail','changes','inline'].includes(row.action))meta.append(tag(dgText('旧版'),'wait'))
      one.append(meta)
      if(row.position){
        const p=row.position
        one.append(small(p.path+' ／ '+(p.side==='left'?dgText('変更前'):dgText('変更後'))+' '+p.line+dgText(' 行目')))
      }
      if(row.thread)one.append(small(dgText('　指摘 ')+row.thread))
      if(row.text)one.append(text('p',row.action==='queue'?(actions[row.text]||row.text):row.text,'prBody'))
      if(row.head)one.append(text('code',row.head.slice(0,9),'prSmall'))
      events.append(one)
    }
    list.append(events)
    if(d.discuss)list.append(act(d,'comment',item.linked?name(repo)+dgText(' にコメント'):dgText('コメントを書く')))
    area.append(list)
    return area
  }
  function commits(d){
    const view=box()
    view.append(line(text('h3',dgText('コミット')),small(dgText('古い順'))))
    for(const commit of d.data?.diff?.commits||[]){
      const card=box('prRow')
      const summary=box('')
      summary.append(text('strong',commit.subject||dgText('件名なし')),small(commit.author))
      card.append(summary,text('code',commit.sha,'prHash'))
      view.append(card)
    }
    if(!d.data?.diff?.commits.length)view.append(small(dgText('表示できるコミットがありません。')))
    return view
  }
  function threadBox(d,t){
    const card=box('prThread')
    const stale=t.remote?t.head!==d.data?.diff?.head:t.edition!==d.version
    const header=line(text('strong',t.remote?t.author:t.name),small(t.position.path+' ・ '+t.position.line+dgText(' 行目')),
      tag(t.resolved?dgText('解決済み'):dgText('未解決'),t.resolved?'pass':'wait'))
    if(stale)header.append(tag(dgText('旧版'),'wait'))
    else if(!d.archive&&!t.remote&&t.pin!==d.gate.pin)header.append(tag(dgText('審査条件の更新前'),'wait'))
    card.append(header)
    if(t.remote)card.append(text('p',t.text,'prBody'))
    else{
      const notes=d.events.filter(e=>e.thread===t.number&&e.text)
      if(!notes.some(e=>e.number===t.number))card.append(small(dgText('本文は「会話と履歴」から以前の記録を表示してください。')))
      for(const e of notes)card.append(text('p',(e.action==='reply'?e.name+'　':'')+e.text,'prBody'))
      const toolbar=line()
      if(d.discuss)toolbar.append(act(d,'reply',dgText('返信'),{thread:t.number}))
      if(d.discuss&&(d.actor===t.actor||d.gate.canReview)){
        const action=t.resolved?'unresolve':'resolve'
        toolbar.append(act(d,action,actions[action],{thread:t.number}))
      }
      if(toolbar.childElementCount)card.append(toolbar)
    }
    return card
  }
  function changes(d){
    const files=d.data?.diff?.files||[],view=box('prStack')
    const threads=d.item.linked?(d.data?.origin?.remarks||[]).filter(r=>r.position).map(r=>({...r,remote:true})):
      (d.item.threads||[]).filter(t=>!d.archive||t.edition===d.version)
    const options=box()
    const label={added:dgText('追加'),modified:dgText('変更'),removed:dgText('削除')}
    const pick=field(options,dgText('変更ファイル'),'select',files.map(f=>[f.path,label[f.status]+'　'+f.path]))
    if(files.some(f=>f.path===showFile))pick.value=showFile
    if(!files.length){options.replaceChildren(small(dgText('照合済みの差分がありません。')))}
    const filter=field(options,dgText('行コメント'),'select',[['all',dgText('すべて')],['open',dgText('未解決のみ')],['done',dgText('解決済みのみ')]])
    filter.value=showThreads
    filter.parentElement.hidden=!threads.length
    const target=box('prStack')
    function draw(){
      showFile=pick.value;showThreads=filter.value
      const file=files.find(f=>f.path===showFile),seen=new Set()
      target.replaceChildren()
      const visible=threads.filter(t=>showThreads==='all'||(showThreads==='done')===!!t.resolved)
      if(file){
        const patch=box('prPatch')
        const summary=line(tag(label[file.status],file.status),text('bdi',file.path))
        const lines=file.patch.split('\n')
        const plus=lines.filter(s=>s[0]==='+').length,minus=lines.filter(s=>s[0]==='-').length
        summary.append(small(dgText('追加 ')+plus+dgText(' 行 ／ 削除 ')+minus+dgText(' 行')))
        patch.append(summary)
        if(!file.patch)patch.append(text('p',file.binary?dgText('バイナリまたは種別変更のため、本文を表示できません。'):dgText('テキスト差分のない変更です。')))
        else{
          const grid=box('prCode')
          grid.setAttribute('role','region')
          grid.setAttribute('aria-label',file.path+dgText(' の差分　左が変更前、右が変更後の行番号'))
          grid.tabIndex=0
          let old=0,next=0
          for(const s of lines){
            if(!s)continue
            const match=/^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(s)
            if(match){old=Number(match[1]);next=Number(match[2]);grid.append(text('code',s,'prHunk'));continue}
            if(s[0]==='\\'){grid.append(text('code',s,'prHunk'));continue}
            const add=s[0]==='+',remove=s[0]==='-'
            const left=add?null:old++,right=remove?null:next++
            const row=box('prCodeRow '+(add?'prAdd':remove?'prDelete':''))
            const ptr={path:file.path,side:remove?'left':'right',line:right||left}
            const pin=d.discuss&&(!d.item.linked||add||remove)?act(d,'inline','＋',{position:ptr},'prAddComment'):text('span','')
            if(pin.tagName==='BUTTON'){
              pin.setAttribute('aria-label',file.path+' '+(remove?dgText('変更前'):dgText('変更後'))+ptr.line+dgText(' 行目にコメント'))
              pin.setAttribute('aria-haspopup','dialog')
            }
            row.append(text('span',left||''),text('span',right||''),pin,text('code',s))
            grid.append(row)
            for(const t of visible){
              if(t.position.path!==file.path||(t.remote?t.head!==d.data.diff.head:t.edition!==d.version))continue
              if(t.position.line===(t.position.side==='left'?left:right)){
                grid.append(threadBox(d,t));seen.add(t)
              }
            }
          }
          patch.append(grid)
        }
        target.append(patch)
      }
      const rest=visible.filter(t=>!seen.has(t))
      if(rest.length){
        const extra=box()
        extra.append(text('h3',dgText('ほかのファイルと旧版の指摘')))
        for(const t of rest)extra.append(threadBox(d,t))
        target.append(extra)
      }
    }
    pick.onchange=filter.onchange=draw
    options.classList.add('prChoices')
    view.append(options,target)
    draw()
    return view
  }
  function verification(d){
    const {item,gate,data}=d,view=box('prStack')
    const form=box()
    form.append(text('h3',dgText('変更の検証')),line(tag(gate.verified?dgText('現行版に合格'):dgText('合格の記録なし'),gate.verified?'pass':'wait'),small(dgText('人による検証記録'))))
    const history=d.events.filter(e=>['pass','fail'].includes(e.action))
    for(const row of history){
      const block=box('prProof')
      block.append(line(tag(actions[row.action],row.action),small(row.name+' ・ '+date(row.at)),
        small(row.pin===gate.pin?dgText('現行版'):dgText('旧版'))),text('p',row.text,'prBody'))
      form.append(block)
    }
    if(d.checkable&&gate.canVerify&&can('run'))form.append(line(act(d,'pass',dgText('合格を記録')),act(d,'fail',dgText('不合格を記録'))))
    else if(!gate.canVerify&&item.active)form.append(small(dgText('変更に関与していない再現実行担当が検証結果を記録できます。')))
    if(data?.origin)form.append(text('p',dgText('原本のチェック　')+judgement[data.origin.checks]))
    const checks=box()
    checks.append(text('h3',dgText('課題ごとの要件適合チェック')),small(dgText('課題の最新の審査記録です。この差分の検証とは別に確認してください。')))
    for(const i of gate.issues)checks.append(line(issueLink(i,true),tag(judgement[i.check]||dgText('審査記録なし')),small(dgText('第')+i.revision+dgText('版'))))
    view.append(form,checks)
    return view
  }
  function editionView(d,section,main,latest){
    const toolbar=box('prEdition')
    const body=box('prStack')
    const last=d.item.edition,gen=generation
    const choice=field(toolbar,dgText('照合した差分の版'),'select',d.recent.map(v=>[v.version,dgText('第')+v.version+dgText('版　')+v.head.slice(0,9)+' ・ '+date(v.at)]))
    choice.value=String(last)
    const status=small('')
    status.setAttribute('role','status')
    toolbar.append(status)
    if(last>d.recent.length){
      const select=field(toolbar,dgText('以前の版番号'),'number','',8,false)
      select.max=last-d.recent.length
      toolbar.append(buttonFor(dgText('指定した版を表示'),()=>{
        if(select.value&&select.reportValidity())loadVersion(Number(select.value))
      }))
    }
    let seq=0
    function render(version,diff){
      const archive=version!==last||!!d.archived
      const copy={...d,version,archive,discuss:d.discuss&&!archive,data:{...d.data,diff}}
      status.textContent=archive?dgText('第')+version+dgText('版の保存記録 ・ 閲覧のみ'):dgText('現行版')
      body.replaceChildren((section==='files'?changes:commits)(copy))
    }
    async function loadVersion(version){
      const id=++seq
      if(version===last){render(last,latest);return}
      body.replaceChildren();status.textContent=dgText('取得中…')
      try{
        const result=await api(root()+'/'+d.item.number+'/editions/'+version)
        if(gen!==generation||!body.isConnected||seq!==id)return
        choice.value=String(version)
        showFile=''
        render(version,result.diff)
      }catch(e){if(gen===generation&&seq===id)status.textContent=e.message}
    }
    choice.onchange=()=>loadVersion(Number(choice.value))
    if(last===1&&!d.archived)main.replaceChildren(body)
    else main.replaceChildren(toolbar,body)
    render(last,latest)
  }
  function sidebar(d){
    const {item,repo,gate,data}=d
    const sidebar=box('prStack prSide')
    const links=box()
    links.append(text('h3',dgText('関連課題')))
    for(const i of gate.issues)links.append(issueLink(i))
    if(d.canWrite&&!d.lock&&item.issues.length<16)links.append(act(d,'link',dgText('＋ 課題を追加')))
    const review=box()
    review.append(text('h3',dgText('レビュー')))
    if(item.reviewer)review.append(text('p',dgText('担当　')+(d.reviewers.find(x=>x.id===item.reviewer)?.name||dgText('担当者を再指定してください'))))
    if(gate.approved.length)review.append(text('p',dgText('承認　')+gate.approved.join('、'),'prPositive'))
    else review.append(small(dgText('現行版の承認なし')))
    if(gate.changes.length)review.append(text('p',dgText('変更依頼　')+gate.changes.join('、'),'prBad'))
    if(d.checkable&&gate.canReview&&can('approve'))review.append(line(act(d,'approve',dgText('承認する'),{},'primary'),act(d,'changes')))
    else if(!gate.canReview&&item.active)review.append(text('p',dgText('作成者・作業担当者以外の検証担当が判定できます。'),'prSmall'))
    const merge=box()
    merge.append(text('h3',item.state==='merged'?dgText('統合済み'):dgText('統合条件')))
    if(item.state==='merged'){
      merge.append(text('code',item.merged,'prHash'),small(dgText('課題の完了は別途判定します。')))
    }else{
      const msg=gate.blockers.length?dgText('条件を確認してください'):dgText('統合条件を満たしています')
      merge.append(tag(msg,gate.blockers.length?'wait':'pass'))
      const missing=text('ul','','prReasons')
      for(const b of gate.blockers)missing.append(text('li',reasons[b]||b))
      merge.append(missing)
      if(gate.canMerge&&can('approve')&&can('environment')){
        const b=act(d,'merge',item.linked?name(repo)+dgText(' で統合'):dgText('変更を統合'),{},'primary')
        b.disabled=gate.blockers.length>0||d.lock
        merge.append(b)
      }else merge.append(small(dgText('統合には変更に関与していない検証・環境管理担当が必要です。')))
    }
    sidebar.append(links,review,merge)
    if(data?.diff){
      const details=text('details','','prBox')
      details.append(text('summary',dgText('照合したコミット')))
      for(const [k,v] of [[dgText('統合先'),data.diff.base],[dgText('作業側'),data.diff.head],[dgText('統合候補ツリー'),data.diff.tree]])
        if(v)details.append(text('p',k),text('code',v,'prHash'))
      sidebar.append(details)
    }
    return sidebar
  }
  function detail(d){
    const {item,repo,data,gate}=d
    d.canWrite=d.canWrite&&can('write')
    d.canEdit=d.canEdit&&d.canWrite
    d.lock=!!(item.work||item.uncertain||d.stopped)
    d.discuss=!d.lock&&item.active&&(d.canWrite||can('approve'))&&(!item.linked||repo.enabled&&data?.origin&&!item.error)
    d.checkable=!d.lock&&!item.error&&item.state==='open'&&!!data?.diff&&repo.enabled&&
      !gate.blockers.some(b=>['conflict','empty','external','truncated'].includes(b))
    const latest=data?.diff||d.archived
    const title='PR #'+item.number+'　'+item.title
    el('prHeading').textContent=title
    document.title=title+' | Demiglace'
    tools.append(link(null,dgText('一覧へ')),buttonFor(dgText('記録を更新'),()=>load(false,dgText('保存済みの記録を更新しました。'),true)))
    const summary=box('prBox prSummary')
    const header=source(repo,item)
    if(item.linked&&item.external)header.append(externalLink(repo,item.external))
    summary.append(header,branch(repo,item),small((data?.origin?dgText('原本の作成者 ')+data.origin.author+dgText(' ／ 登録 '):dgText('作成 '))+item.name+
      ' ・ '+date(item.created)+(item.checkedAt?dgText(' ／ 最終照合 ')+date(item.checkedAt):dgText(' ／ 未照合'))))
    if(data?.origin?.truncated)summary.append(text('p',dgText('一部の長文を省略しています。全文は原本で確認してください。'),'prHint'))
    if(item.error)summary.append(text('p',errors[item.error]||dgText('照合できません。保存済みの記録を表示しています。'),'prBad'))
    if(item.uncertain)summary.append(text('p',dgText('前回の「')+actions[item.uncertain.action]+dgText('」は結果未確認です。再送せず、原本と照合してください。'),'prBad'))
    if(!repo.enabled&&item.active)summary.append(text('p',dgText('未接続です。差分の取得にはリポジトリごとの接続設定が必要です。'),'prHint'))
    const ops=line()
    if(item.work){
      summary.append(text('p',actions[item.work.action]+dgText(' を受付済み ・ ')+date(item.work.until)+dgText(' まで。接続処理を待っています。'),'prHint'))
      if((item.work.actor===d.actor||d.canManage)&&(!item.work.claimed||!repo.enabled||d.stopped||Date.parse(item.work.until)<=Date.now()))
        ops.append(act(d,'cancel'))
    }else if(!d.stopped){
      if(item.state!=='merged'&&repo.enabled&&(!item.linked||item.external||item.uncertain)&&
         (d.canWrite||can('approve')||can('run')))ops.append(act(d,'sync',item.checkedAt?dgText('原本と再照合'):dgText('差分を取得'),{},'primary'))
      if(item.uncertain?.checked&&d.canManage&&can('environment'))ops.append(act(d,'acknowledge',dgText('照合結果を記録')))
      if(!d.lock&&d.canEdit){
        if(item.linked&&!data?.origin&&item.active)ops.append(act(d,'bind'))
        if(item.linked&&!item.external&&item.state==='draft'&&repo.enabled&&item.author===d.actor)
          ops.append(act(d,'publish',name(repo)+dgText(' に作成'),{},'primary'))
        if(!item.linked||!data?.origin||repo.enabled&&!item.error){
          if(item.state==='draft'&&(!item.linked||data?.origin))ops.append(act(d,'ready'))
          if(item.active)ops.append(act(d,'close'))
          else if(item.state==='closed')ops.append(act(d,'reopen'))
        }
      }
    }
    if(ops.childElementCount)summary.append(ops)
    const tabs=box('prTabs'),layout=box('prLayout'),main=box('prMain')
    tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label',dgText('PR の内容'))
    main.id='prTabPanel';main.setAttribute('role','tabpanel');main.tabIndex=0
    const groups=[['overview',dgText('概要・会話'),activity],['commits',dgText('コミット ')+(latest?.commits.length||0),commits],
      ['files',dgText('変更ファイル ')+(latest?.files.length||0),changes],['checks',dgText('検証結果'),verification]]
    d.draw=(name,focus=false)=>{
      tab=name
      for(const b of tabs.children){
        const on=b.dataset.tab===tab
        b.setAttribute('aria-selected',String(on));b.tabIndex=on?0:-1
        if(on){main.setAttribute('aria-labelledby',b.id);if(focus)b.focus()}
      }
      if(['files','commits'].includes(tab)&&latest)editionView(d,tab,main,latest)
      else main.replaceChildren(groups.find(g=>g[0]===tab)[2](d))
    }
    for(const [key,caption] of groups){
      const b=buttonFor(caption,()=>d.draw(key))
      b.id='prTab-'+key;b.dataset.tab=key;b.setAttribute('role','tab');b.setAttribute('aria-controls','prTabPanel')
      tabs.append(b)
    }
    tabs.onkeydown=e=>{
      const n=groups.length,i=groups.findIndex(g=>g[0]===tab)
      const next={Home:0,End:n-1,ArrowRight:(i+1)%n,ArrowLeft:(i+n-1)%n}[e.key]
      if(Number.isInteger(next)){e.preventDefault();d.draw(groups[next][0],true)}
    }
    d.draw(tab)
    layout.append(main,sidebar(d));panel.append(summary,tabs,layout)
  }
  return {open,reset,leave,issue,queue,link}
})()
