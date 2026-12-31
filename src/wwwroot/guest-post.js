'use strict'
const postScope=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const internal=t('プロジェクト内','Project only'),external=t('一般公開','Public')
  let access,report,draft,publicIssues,restrictedIssues
  function badgeFor(visibility,element=node('span','','visibilityBadge')){
    element.dataset.visibility=visibility
    element.textContent=visibility==='public'?'Public':'Private'
    return element
  }
  function project(visibility,data){
    const canSet=data?.canManage&&dutyRoles.includes('po')||
      data?.canStop&&visibility==='public'&&dutyRoles.includes('manage')
    badgeFor(visibility,el('projectVisibility')).hidden=false
    el('guestSettings').hidden=!canSet
    const label=badgeFor(visibility,el('guestSettings'))
    if(canSet)label.title=t('プロジェクトの公開範囲を変更','Change project visibility')
  }
  function issueLevel(meta,id){
    if(!access)return
    if(access.mode==='live'?!publicIssues.has(id):restrictedIssues.has(id))
      meta.append(node('span',internal,'scopeBadge'))
  }
  const listing=()=>publicIssues?.get(current?.id)
  function reset(){
    access=report=draft=publicIssues=restrictedIssues=null
    guestAdmin.reset()
    window.aiTransfers?.reset()
    moderation.reset()
    guestBooks.reset()
    guestLocales.reset()
    el('guestLocales').hidden=true
    el('documentVisibility').hidden=true
    el('openModeration').hidden=true
    limitedDesk.reset()
    for(const id of ['limitedIssues','limitedNotes','projectVisibility','guestSettings','guestLink','reportScope','commentScope'])el(id).hidden=true
    for(const id of ['guestLink','reportScope','commentScope'])el(id).replaceChildren()
  }
  function init(data){
    access=data
    const manage=data?.canManageDocuments&&dutyRoles.includes('manage')
    el('guestLocales').hidden=!manage||data.mode!=='live'
    el('documentVisibility').hidden=!manage
    el('documentVisibility').textContent=t('文書の公開設定','Document visibility')
    el('openModeration').hidden=!data?.canModerate||data.canManageDocuments&&!manage
    el('openModeration').textContent=t('外部投稿管理','Moderation')
    publicIssues=new Map(data?.published.map(row=>[row.id,row]))
    restrictedIssues=new Set(data?.restricted)
    project(data?.mode==='live'?'public':'private',data)
    el('limitedIssues').hidden=!data
    el('limitedIssues').textContent=t('限定共有','Restricted groups')
    el('limitedNotes').textContent=t('限定コメント','Restricted comments')
  }
  el('openModeration').onclick=()=>moderation.open()
  el('guestSettings').onclick=()=>guestAdmin.open()
  el('limitedIssues').onclick=()=>limitedDesk.open()
  el('limitedNotes').onclick=()=>limitedDesk.open(current.id)

  const isPublic=comment=>!!(comment?draft:report)?.public
  function images(comment,editable){
    for(const id of ['Image','Help'])el((comment?'noteMd':'md')+id).hidden=!editable||isPublic(comment)
  }
  function choose(comment,scope){
    const box=el(comment?'commentScope':'reportScope')
    box.replaceChildren()
    box.hidden=!access
    const buttons=comment?['postComment']:['quickSave','saveIssue']
    const label=comment?t('コメントを追加','Add comment'):dgText('保存')
    for(const id of buttons)el(id).textContent=label
    if(!access)return
    const hint=node('span'),warning=node('span')
    warning.setAttribute('role','status')
    const action=comment?t('投稿先','Post to'):t('課題のセキュリティレベル','Issue security level')
    const inherited=t('プロジェクトに従う','Inherit project visibility')
    const draw=()=>{
      box.classList.toggle('publicPost',scope.public)
      const verb=scope.public?(comment?t('一般公開で投稿','Post publicly'):current?t('一般公開で更新','Update publicly'):t('一般公開で登録','Create publicly')):
        comment?t('内部メモを追加','Post internal note'):current?label:scope.inherit?t('課題を作成','Create issue'):t('内部課題を作成','Create internal issue')
      for(const id of buttons)el(id).textContent=verb
      hint.textContent=scope.inherit?t('現在は Private です。Public に切り替える際の確認対象になります。','Private now. Included in the review when switching to Public.'):scope.public?(comment?t('投稿すると誰でもすぐに読めます。画像・URLは掲載できません。','Anyone can read this immediately. No images or URLs.'):
        t('件名・種別・本文・状態がすぐに公開されます。画像・URLは掲載できません。','Title, type, description and status appear publicly immediately. No images or URLs.')):
        comment?t('課題を閲覧できるメンバーに共有します。','Visible to project readers.'):
        scope.row?t('件名・種別・状態は公開中。本文はプロジェクト内のみです。','Title, type and status are public. Description is internal.'):
        t('件名や状態もプロジェクト内に限定されます。','Only project readers can see this issue, including title and status.')
      if(scope.public&&!comment&&access.publicAi)
        hint.textContent+=t(' 安全検査を通った公開課題の種別・件名・本文は、許可済みの外部AIに送信される場合があります。',
          ' The type, title and description of public issues that pass safety checks may be shared with authorized external AI.')
      if(scope.public&&!comment&&!current&&access.automaticTranslation)
        hint.textContent+=t(' 安全検査後、件名と本文をCodexに1回送信し、検査に通った英訳を自動公開します。',
          ' After safety checks, the title and description go to Codex once. English translations that pass checks are published automatically.')
    }
    if(writable&&(comment?access.canPost&&scope.row:!current&&(access.canPost||access.mode!=='live'))){
      const select=node('select')
      select.id=comment?'commentAudience':'issueAudience'
      const control=node('label',action)
      select.append(access.mode==='live'?new Option(external,'public'):new Option(inherited,'inherit'),new Option(internal,'project'))
      select.value=scope.inherit?'inherit':scope.public?'public':'project'
      select.onchange=()=>{
        const hasDraft=comment?el('note').value:fields.namedItem('title').value||fields.namedItem('body').value
        if(hasDraft&&select.value!=='project'){
          select.value=scope.inherit?'inherit':scope.public?'public':'project'
          warning.textContent=t('公開範囲を広げるには、先に原稿を空にしてください。','Clear the draft before widening its audience.')
          return
        }
        warning.textContent=''
        scope.inherit=select.value==='inherit'
        scope.public=select.value==='public'
        images(comment,true)
        draw()
      }
      control.append(select)
      box.append(control)
    }else box.append(node('strong',scope.inherit?inherited:scope.public?external:internal))
    box.append(hint,warning)
    draw()
  }
  function bind(){
    const row=listing()
    const restricted=restrictedIssues?.has(current?.id)
    report={row,revision:access?.revision,public:current?!!row?.body:!!access?.canPost,
      inherit:!!access&&access.mode!=='live'&&!restricted,locked:!!row&&!access.canPost}
    fields.namedItem('title').readOnly=!!row&&(!row.body||report.locked)
    const links=el('guestLink')
    links.replaceChildren()
    const manage=access?.canManage&&current
    links.hidden=!row&&!manage
    if(manage){
      const hidden=restricted||access.mode==='live'&&!row
      links.append(node('strong',t('セキュリティレベル','Security level')),
        node('span',hidden?internal:t('プロジェクトに従う','Inherit project visibility'),'scopeBadge'))
      if(!hidden){
        const limit=button(t('プロジェクト内に限定','Restrict to project'),()=>guestAdmin.restrict(current,access.revision))
        limit.type='button'
        limit.id='restrictIssue'
        links.append(limit)
      }else{
        const review=button(t('公開範囲を確認','Review visibility'),()=>guestAdmin.open(current.id))
        review.type='button'
        links.append(review)
      }
    }
    el('limitedNotes').hidden=!access||!current
    if(row){
      const link=node('a',t('公開課題 #','Public issue #')+row.number+' ↗')
      link.href=access.path+'#/issues/'+row.number
      link.target='_blank'
      link.rel='noopener noreferrer'
      const copy=node('button',t('公開リンクをコピー','Copy public link'))
      copy.type='button'
      copy.onclick=()=>run(async()=>{
        await navigator.clipboard.writeText(link.href)
        return t('公開リンクをコピーしました。','Public link copied.')
      })
      links.append(link,copy,node('small',t('今後の状態変更は自動公開されます。','Future status changes appear automatically.')))
    }
    choose(false,report)
    if(report.locked&&row.body){
      for(const id of ['quickSave','saveIssue'])el(id).textContent=dgText('保存')
      el('reportScope').replaceChildren(node('strong',external),node('span',t('公開中の件名・種別・本文は公開投稿者だけが変更できます。','Only public authors may change the published title, type and description.')))
    }
  }
  function note(){
    draft={row:listing(),revision:access?.revision,parentRevision:current.revision,public:!!listing()&&!!access.canPost}
    choose(true,draft)
  }
  function payload(comment){
    if(!access)return {}
    const scope=comment?draft:report
    if(scope.inherit)return {audience:'inherit',guestRevision:scope.revision}
    if(!scope.public||scope.locked)return {audience:'project'}
    return {audience:'public',guestRevision:scope.revision,...(comment?{parentRevision:scope.parentRevision}:{})}
  }
  function badge(header,id){
    if(access)header.append(node('small',listing()?.comments.includes(id)?external:internal,'scopeBadge'))
  }
  const reason=value=>value==='外部AIへの送信は未承認'?
    t('外部AIへの送信には公開設定でPOの許可が必要です。','The product owner must allow external AI processing in Public access.'):value
  function reviewPermission(hint,fromTimeline=false,restriction=null){
    if(restriction){
      hint.textContent=restriction==='blocked'?
        t('このプロジェクトでは外部AIへの送信を停止しています。','External AI transfers are blocked for this project.'):
        t('この課題は外部AIへの送信を個別に拒否しています。','This issue is excluded from external AI transfers.')
      if(!current||!dutyRoles.includes('po'))return
      const issue=current,projectId=selected
      const open=button(t('プロジェクトの送信設定を開く','Open project transfer settings'),()=>{
        if(current!==issue||projectId!==selected)return
        if(fromTimeline){timelinePopup(false);timelinePlus.focus()}
        aiTransfers.open(issue.id)
      })
      open.type='button'
      open.classList.add('reviewPermission')
      open.setAttribute('aria-haspopup','dialog')
      hint.after(open)
      return
    }
    if(!current||!access?.canManage||!dutyRoles.includes('po')){
      hint.textContent=t('外部AIへの送信は未許可です。プロダクトオーナー（PO）にこの課題の送信許可を依頼してください。',
        'Ask the product owner (PO) to allow sending this issue to external AI.')
      return
    }
    const issue=current,projectId=selected
    if(access.mode!=='live')hint.textContent=t('Private の間は外部AIへの送信を許可できません。',
      'External AI permissions are unavailable while the project is private.')
    const open=button(access.mode==='live'?t('外部AIの送信設定を開く','Open external AI settings'):
      t('プロジェクトの公開設定を開く','Open project visibility settings'),()=>{
        if(current!==issue||projectId!==selected)return
        if(fromTimeline){timelinePopup(false);timelinePlus.focus()}
        if(access.mode==='live')guestAdmin.openAi(issue.id)
        else guestAdmin.open()
      })
    open.type='button'
    open.classList.add('reviewPermission')
    open.setAttribute('aria-haspopup','dialog')
    hint.after(open)
  }
  function documentRevision(before,next) {
    if(access?.revision===before) access.revision=next
  }
  return {reviewPermission,documentRevision,init,reset,bind,note,badge,badgeFor,project,issueLevel,payload,images,isPublic,reason,lockBody:()=>report?.locked&&report.public}
})()
