'use strict'
// Translate the static shell before project data or editor contents enter the DOM.
function dgText(message){
  return document.documentElement.lang==='en'&&Object.hasOwn(dgEnglish,message)?dgEnglish[message]:message
}
function dgState(label){
  return ['未対応','対応中','確認待ち','レビュー待ち','レビュー中（AI）','レビュー中（人間）','完了'].includes(label)?dgText(label):label
}
function dgLocalizeShell(doc){
  if(document.documentElement.lang!=='en')return
  if(doc!==document)doc.documentElement.lang='en'
  const nodes=doc.createTreeWalker(doc,NodeFilter.SHOW_TEXT)
  while(nodes.nextNode()){
    const node=nodes.currentNode
    if(node.parentElement?.closest('style,script,textarea,[translate=no]'))continue
    const key=node.data.trim()
    if(key&&Object.hasOwn(dgEnglish,key)){
      if(node.parentElement?.matches('option:not([value])'))node.parentElement.setAttribute('value',node.parentElement.value)
      node.data=node.data.replace(key,()=>dgText(key))
    }
  }
  for(const attr of ['title','placeholder','alt','aria-label','aria-description','label']){
    for(const element of doc.querySelectorAll('['+attr+']')){
      element.setAttribute(attr,dgText(element.getAttribute(attr)))
    }
  }
}
dgLocalizeShell(document)
