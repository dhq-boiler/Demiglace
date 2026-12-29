'use strict'
window.limitedDesk=(()=>{
  const t=(ja,en)=>dgPreferences.locale==='ja-JP'?ja:en
  let scope

  function action(text,handle,style=''){
    const control=node('button',text,style)
    control.type='button'
    control.onclick=handle
    return control
  }

  function label(text,control){
    const field=node('label',text)
    field.append(control)
    return field
  }

  function optionsFor(items,value,onChange){
    const select=node('select','')
    for(const item of items)select.add(new Option(item.name,item.id))
    select.value=value
    select.onchange=()=>onChange(select.value)
    return select
  }

  function submit(form,text,handle){
    const control=node('button',text,'primary')
    control.type='submit'
    form.onsubmit=event=>{event.preventDefault();handle()}
    form.append(control)
  }

  function reset(){
    if(!scope)return
    const {dialog}=scope
    scope=null
    dialog.replaceChildren()
    if(dialog.open)dialog.close()
    dialog.remove()
  }

  function live(view){
    return scope===view&&view.project===selected&&view.session===token&&view.dialog.open
  }

  function request(view,path,method='GET',body){
    if(!live(view))throw new Error()
    return api('/'+view.project+'/limited'+path,method,body,false,'Session '+view.session)
  }

  async function update(view,work,message=''){
    if(!live(view)||view.pending)return
    view.pending=true
    view.reload.disabled=true
    view.status.textContent=t('読み込み中…','Loading…')
    view.status.classList.remove('limitedError')
    view.content.setAttribute('aria-busy','true')
    view.content.replaceChildren()
    try{
      const render=await work()
      if(!live(view))return
      render()
      view.status.textContent=message
      view.content.querySelector('[data-limited-focus]')?.focus()
    }catch(error){
      if(!live(view))return
      view.directory=null
      view.trail=[]
      view.content.replaceChildren()
      const messages={
        400:t('入力内容を確認してください。','Check your input.'),
        409:t('班の構成または案件の権限が変わりました。更新してから操作してください。','The group or project permissions changed. Refresh before trying again.'),
        422:t('投稿の内容を確認してください。秘密情報は取り除いてください。','Review the post and remove any secrets.')
      }
      view.status.textContent=messages[error.status]||t('限定共有を取得または保存できませんでした。閲覧権や接続を確認して更新してください。','Limited sharing could not be loaded or saved. Check your access and connection, then refresh.')
      view.status.classList.add('limitedError')
      view.status.focus()
    }finally{
      if(live(view)){
        view.pending=false
        view.reload.disabled=false
        view.content.removeAttribute('aria-busy')
      }else if(scope===view){
        reset()
      }
    }
  }

  function controls(view){
    const management=view.directory.management
    if(view.issue||!management)return
    const nav=node('div','','limitedRow')
    const posts=action(t('限定課題','Limited issues'),()=>{
      view.managing=false
      browse(view)
    })
    const groups=action(t('班を管理','Manage groups'),()=>{
      view.managing=true
      view.trail=[]
      update(view,()=>directory(view))
    })
    posts.setAttribute('aria-pressed',String(!view.managing))
    groups.setAttribute('aria-pressed',String(view.managing))
    nav.append(posts,groups)
    view.content.append(nav)
  }

  function focusHeading(host,text){
    const heading=node('h3',text)
    heading.tabIndex=-1
    heading.dataset.limitedFocus=''
    host.append(heading)
  }

  function postPath(view,before){
    const query=new URLSearchParams()
    if(view.issue)query.set('issue',view.issue)
    if(view.trail.length)query.set('parent',view.trail.at(-1))
    if(before)query.set('before',before)
    return '/groups/'+view.group+'/posts?'+query
  }

  async function listing(view,before=null,focusGroup=false){
    if(!view.directory.groups.some(g=>g.id===view.group)){
      view.group=view.directory.groups[0]?.id
      view.trail=[]
      before=null
    }
    const posts=view.group?await request(view,postPath(view,before)):null
    return ()=>{
      controls(view)
      if(posts)showPosts(view,posts,before,focusGroup)
      else focusHeading(view.content,t('閲覧できる班がありません','No groups available'))
    }
  }

  async function directory(view){
    view.directory=await request(view,'/groups')
    if(!live(view))return
    if(view.managing&&view.directory.management)return ()=>showManagement(view)
    view.managing=false
    return listing(view)
  }

  function browse(view,before){
    return update(view,()=>view.directory?listing(view,before):directory(view))
  }

  function postCard(post,openReplies){
    const card=node('article','','limitedCard')
    if(post.title)card.append(node('h4',post.title))
    const meta=node('p',post.author+' · '+new Date(post.at).toLocaleString(dgPreferences.locale),'limitedMeta')
    card.append(meta,node('p',post.text,'limitedText'))
    if(openReplies)card.append(action(t('返信を開く','Open replies'),openReplies))
    return card
  }

  function showPosts(view,posts,before,focusGroup){
    const body=view.content
    const select=optionsFor(view.directory.groups,view.group,id=>{
      view.group=id
      view.trail=[]
      update(view,()=>listing(view,null,true))
    })
    if(focusGroup)select.dataset.limitedFocus=''
    body.append(label(t('共有先の班','Sharing group'),select))
    if(posts.parent){
      focusHeading(body,t('返信','Replies'))
      body.append(action(t('一つ前の投稿一覧へ','Back to the previous list'),()=>{
        view.trail.pop()
        browse(view)
      }),postCard(posts.parent))
    }else{
      focusHeading(body,view.issue?t('限定コメント','Limited comments'):t('限定課題','Limited issues'))
    }
    const cards=node('div','','limitedCards')
    const conversation=!!(view.issue||posts.parent)
    const rows=conversation?[...posts.items].reverse():posts.items
    for(const post of rows)cards.append(postCard(post,()=>{
      view.trail.push(post.id)
      browse(view)
    }))
    body.append(cards)
    if(!posts.items.length)body.append(node('p',t('表示できる投稿はありません。','There are no visible posts.')))
    if(before||posts.next){
      const pagination=node('div','','limitedRow')
      if(before)pagination.append(action(t('最新の投稿','Newest posts'),()=>browse(view)))
      if(posts.next)pagination.append(action(t('以前の投稿','Older posts'),()=>browse(view,posts.next)))
      if(conversation)body.insertBefore(pagination,cards)
      else body.append(pagination)
    }
    if(!posts.canWrite)return

    const form=node('form','','limitedForm')
    form.autocomplete='off'
    const title=node('input','')
    if(!view.issue&&!posts.parent){
      title.required=true
      title.maxLength=160
      title.spellcheck=false
      form.append(label(t('件名','Title'),title))
    }
    const text=node('textarea','')
    text.rows=4
    text.required=true
    text.maxLength=8000
    text.spellcheck=false
    form.append(label(t('本文','Message'),text),
      node('p',t('パスワード、秘密鍵、アクセストークンは入力しないでください。','Leave passwords, private keys and access tokens out of posts.'),'limitedMeta'))
    const caption=posts.parent?t('返信を投稿','Post reply'):view.issue
      ?t('限定コメントを投稿','Post limited comment'):t('限定課題を作成','Create limited issue')
    submit(form,caption,()=>{
      const input={groupRevision:posts.revision,title:title.isConnected?title.value:null,text:text.value}
      const path=postPath(view)
      update(view,async()=>{
        await request(view,path,'POST',input)
        if(live(view))return listing(view)
      },t('投稿しました。','Posted.'))
    })
    body.append(form)
  }

  function showManagement(view){
    controls(view)
    const body=view.content
    const management=view.directory.management
    focusHeading(body,t('班の構成','Group membership'))
    const group=management.groups.find(g=>g.id===view.editGroup)
    const groups=[{id:'',name:t('新しい班','New group')},...management.groups]
    body.append(label(t('編集する班','Group to edit'),optionsFor(groups,group?.id||'',id=>{
      view.editGroup=id
      body.replaceChildren()
      showManagement(view)
      body.querySelector('select')?.focus()
    })))
    const form=node('form','','limitedForm')
    form.autocomplete='off'
    const name=node('input','')
    if(!group){
      name.required=true
      name.maxLength=80
      name.spellcheck=false
      form.append(label(t('班の名前','Group name'),name))
    }
    const people=node('fieldset','','limitedPeople')
    people.append(node('legend',t('班員','Members')),
      node('p',t('加入後の投稿を閲覧できます。班の管理者は自分を追加できません。','Membership grants access to future posts. Group managers cannot add themselves.'),'limitedMeta'))
    const candidates=management.candidates.slice().sort((a,b)=>a.name.localeCompare(b.name,dgPreferences.locale))
    for(const member of candidates){
      const checked=group?.members.includes(member.id)===true
      const input=node('input','')
      input.type='checkbox'
      input.value=member.id
      input.checked=checked
      input.disabled=member.self&&!checked
      const field=node('label','','limitedPerson')
      field.append(input,node('span',member.name))
      people.append(field)
    }
    form.append(people)
    submit(form,group?t('班員を保存','Save members'):t('班を作成','Create group'),()=>{
      const input={
        projectRevision:management.projectRevision,accountRevision:management.accountRevision,
        revision:group?.revision||0,name:group?null:name.value,
        members:Array.from(people.querySelectorAll('input:checked'),item=>item.value)
      }
      update(view,async()=>{
        const saved=await request(view,group?'/groups/'+group.id:'/groups',group?'PUT':'POST',input)
        if(!live(view))return
        view.editGroup=saved.id
        return directory(view)
      },t('班の構成を保存しました。','Group membership saved.'))
    })
    body.append(form)
    if(group)body.append(action(t('班員の変更履歴','Membership history'),()=>audit(view,group.id)))
  }

  function audit(view,group,before=null){
    return update(view,async()=>{
      const data=await request(view,'/groups/'+group+'/audit'+(before?'?before='+before:''))
      return ()=>{
        focusHeading(view.content,t('班員の変更履歴','Membership history'))
        view.content.append(action(t('班の構成へ戻る','Back to group membership'),()=>update(view,()=>directory(view))))
        const rows=node('ul','','limitedHistory')
        for(const event of [...data.items].reverse()){
          const entry=node('li',event.by+' · '+new Date(event.at).toLocaleString(dgPreferences.locale))
          if(event.revision===1)entry.append(node('div',t('班を作成','Group created')))
          if(event.added.length)entry.append(node('div',t('追加','Added')+' · '+event.added.join(', ')))
          if(event.removed.length)entry.append(node('div',t('解除','Removed')+' · '+event.removed.join(', ')))
          rows.append(entry)
        }
        if(data.next)view.content.append(action(t('以前の変更','Older changes'),()=>audit(view,group,data.next)))
        if(before)view.content.append(action(t('最新の変更','Newest changes'),()=>audit(view,group)))
        view.content.append(rows)
      }
    })
  }

  function open(issueId=null){
    reset()
    if(!selected||!token)return
    const title=node('h2',issueId?t('この課題の限定共有','Limited sharing for this issue'):t('限定共有','Limited sharing'))
    title.id='limitedDeskTitle'
    const dialog=node('dialog','','limitedDesk')
    dialog.setAttribute('aria-labelledby',title.id)
    dialog.addEventListener('cancel',event=>{event.preventDefault();reset()})
    dialog.addEventListener('close',()=>{if(scope?.dialog===dialog)reset()})
    const content=node('section','','limitedContent')
    const status=node('p','','limitedStatus')
    status.tabIndex=-1
    status.setAttribute('role','status')
    const view={project:selected,session:token,issue:issueId,dialog,content,status,trail:[]}
    const close=action(t('閉じる','Close'),reset)
    close.autofocus=true
    view.reload=action(t('最新の状態に更新','Refresh'),()=>{
      view.trail=[]
      update(view,()=>directory(view))
    })
    const header=node('div','','limitedHeader')
    const actions=node('div','','limitedRow')
    actions.append(view.reload,close)
    header.append(title,actions)
    dialog.append(header,status,content)
    document.body.append(dialog)
    scope=view
    dialog.showModal()
    browse(view)
  }

  window.addEventListener('pagehide',reset)
  return {open,reset}
})()
