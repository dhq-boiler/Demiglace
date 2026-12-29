'use strict'
const postScope=(()=>{
  const t=(ja,en)=>document.documentElement.lang==='en'?en:ja
  const internal=t('プロジェクト内','Project only'),external=t('一般公開','Public')
  let access,report,draft
  const listing=()=>access?.published.find(x=>x.id===current?.id)
  function reset(){
    access=report=draft=null
    guestAdmin.reset()
    limitedDesk.reset()
    for(const id of ['limitedIssues','limitedNotes','guestSettings','guestLink','reportScope','commentScope'])el(id).hidden=true
    for(const id of ['guestLink','reportScope','commentScope'])el(id).replaceChildren()
  }
  function init(data){
    access=data
    el('guestSettings').hidden=!data?.canManage&&!data?.canStop
    el('guestSettings').textContent=data?.canManage?t('公開設定','Public access'):t('公開停止','Stop public access')
    el('limitedIssues').hidden=!data
    el('limitedIssues').textContent=t('限定共有','Restricted groups')
    el('limitedNotes').textContent=t('限定コメント','Restricted comments')
  }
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
    const action=comment?t('投稿先','Post to'):t('課題の公開範囲','Issue visibility')
    const draw=()=>{
      box.classList.toggle('publicPost',scope.public)
      const verb=scope.public?(comment?t('一般公開で投稿','Post publicly'):current?t('一般公開で更新','Update publicly'):t('一般公開で登録','Create publicly')):
        comment?t('内部メモを追加','Post internal note'):current?label:t('内部課題を作成','Create internal issue')
      for(const id of buttons)el(id).textContent=verb
      hint.textContent=scope.public?(comment?t('投稿すると誰でもすぐに読めます。画像・URLは掲載できません。','Anyone can read this immediately. No images or URLs.'):
        t('件名・種別・本文・状態がすぐに公開されます。画像・URLは掲載できません。','Title, type, description and status appear publicly immediately. No images or URLs.')):
        comment?t('課題を閲覧できるメンバーに共有します。','Visible to project readers.'):
        scope.row?t('件名・種別・状態は公開中。本文はプロジェクト内のみです。','Title, type and status are public. Description is internal.'):
        t('件名や状態もプロジェクト内に限定されます。','Only project readers can see this issue, including title and status.')
    }
    if(writable&&access.canPost&&(comment?scope.row:!current)){
      const select=node('select')
      select.id=comment?'commentAudience':'issueAudience'
      const control=node('label',action)
      select.append(new Option(internal,'project'),new Option(external,'public'))
      select.onchange=()=>{
        const hasDraft=comment?el('note').value:fields.namedItem('title').value||fields.namedItem('body').value
        if(hasDraft){
          select.value=scope.public?'public':'project'
          warning.textContent=t('原稿を別の投稿先に移せません。入力を空にしてから切り替えてください。','Clear the draft before changing its audience.')
          return
        }
        warning.textContent=''
        scope.public=select.value==='public'
        images(comment,true)
        draw()
      }
      control.append(select)
      box.append(control)
    }else box.append(node('strong',scope.public?external:internal))
    box.append(hint,warning)
    draw()
  }
  function bind(){
    const row=listing()
    report={row,revision:access?.revision,public:!!row?.body,locked:!!row&&!access.canPost}
    fields.namedItem('title').readOnly=!!row&&(!row.body||report.locked)
    const links=el('guestLink')
    links.replaceChildren()
    links.hidden=!row
    el('limitedNotes').hidden=!access||!current
    if(row){
      const link=node('a',t('公開課題 #','Public issue #')+row.number+' ↗')
      link.href='/public/dogfooding#/issues/'+row.number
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
    draft={row:listing(),revision:access?.revision,parentRevision:current.revision,public:false}
    choose(true,draft)
  }
  function payload(comment){
    if(!access)return {}
    const scope=comment?draft:report
    if(!scope.public||scope.locked)return {audience:'project'}
    return {audience:'public',guestRevision:scope.revision,...(comment?{parentRevision:scope.parentRevision}:{})}
  }
  function badge(header,id){
    if(access)header.append(node('small',listing()?.comments.includes(id)?external:internal,'scopeBadge'))
  }
  const reason=value=>value==='外部AIへの送信は未承認'?
    t('外部AIへの送信には公開設定でPOの許可が必要です。','The product owner must allow external AI processing in Public access.'):value
  return {init,reset,bind,note,badge,payload,images,isPublic,reason,lockBody:()=>report?.locked&&report.public}
})()
