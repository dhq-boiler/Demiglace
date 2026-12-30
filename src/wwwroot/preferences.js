'use strict'
const dgPreferences=(()=>{
  const root=document.documentElement
  const publicView=root.hasAttribute('data-dogfooding')
  function read(key){
    try{return localStorage.getItem('demiglace.'+key)}catch{return null}
  }
  function write(key,value){
    try{localStorage.setItem('demiglace.'+key,value);return true}catch{return false}
  }
  const scheme=matchMedia('(prefers-color-scheme: dark)')
  const defaultLanguage=publicView&&!navigator.language.startsWith('ja')?'en':'ja'
  const language=new URLSearchParams(location.search).get('lang')||read('language')
  root.lang=['ja','en'].includes(language)?language:defaultLanguage
  let themeButton,languageButton,dirty=false
  const schemeMode=value=>['light','dark'].includes(value)?value:'system'
  let themeMode=schemeMode(read('theme'))
  function theme(value){
    themeMode=schemeMode(value)
    root.dataset.theme=themeMode==='system'?(scheme.matches?'dark':'light'):themeMode
    for(const frame of document.querySelectorAll('iframe[data-markdown]')){
      const html=frame.contentDocument?.documentElement
      if(html)html.dataset.theme=root.dataset.theme
    }
    labels()
    window.dispatchEvent(new Event('dg-theme'))
  }
  function changeTheme(value){
    theme(value)
    if(themeMode!=='system')return write('theme',themeMode)
    try{localStorage.removeItem('demiglace.theme');return true}catch{return false}
  }
  function labels(){
    if(!themeButton)return
    const dark=root.dataset.theme==='dark',en=root.lang==='en'
    themeButton.title=en?(dark?'Switch to light mode':'Switch to dark mode'):(dark?'ライトモードに切り替え':'ダークモードに切り替え')
    themeButton.setAttribute('aria-label',themeButton.title)
    languageButton.title=en?'Switch to Japanese':'英語に切り替え'
    languageButton.setAttribute('aria-label',languageButton.title)
    languageButton.querySelector('span').textContent=en?'日本語':'EN'
    languageButton.querySelector('span').lang=en?'ja':'en'
  }
  function setup(){
    const bar=document.querySelector('.preferences')
    if(!bar)return
    bar.innerHTML=`<button type="button" class="localeSwitch"><svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5"/><ellipse cx="12" cy="12" rx="4" ry="9.5"/><path d="M3 9h18M3 15h18"/></svg><span></span></button>
      <button type="button" class="themeSwitch"><svg aria-hidden="true" viewBox="0 0 24 24"><g class="sun"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></g><path class="moon" d="M20.6 14A9 9 0 0 1 10 3.4 9 9 0 1 0 20.6 14Z"/></svg></button>`
    themeButton=bar.querySelector('.themeSwitch')
    languageButton=bar.querySelector('.localeSwitch')
    labels()
    themeButton.onclick=()=>changeTheme(root.dataset.theme==='dark'?'light':'dark')
    languageButton.onclick=()=>changeLanguage(root.lang==='en'?'ja':'en')
    if(!publicView)document.addEventListener('input',e=>{
      if(e.target.matches('textarea,input:not([type=search]),[contenteditable]')&&!e.target.closest('#personalSettings,#shortcutDialog'))dirty=true
    },true)
    document.addEventListener('submit',e=>{
      if(e.target.id==='login')dirty=false
    },true)
  }
  function changeLanguage(lang){
    if(!['ja','en'].includes(lang)||lang===root.lang)return false
    if(!publicView&&(dirty||document.querySelector('dialog[open]'))&&
      !confirm(lang==='en'?'言語を切り替えると再読み込みされ、未保存の入力は失われます。続けますか？':
        'Switching languages reloads the page and discards unsaved changes. Continue?'))return false
    const saved=write('language',lang)
    if(publicView){
      root.lang=lang
      labels()
      window.dispatchEvent(new Event('dg-language'))
    }else{
      const url=new URL(location.href)
      if(saved)url.searchParams.delete('lang')
      else url.searchParams.set('lang',lang)
      if(url.href===location.href)location.reload()
      else location.replace(url)
    }
    return true
  }
  theme(themeMode)
  scheme.addEventListener('change',()=>{if(themeMode==='system')theme()})
  window.addEventListener('storage',event=>{if(event.key==='demiglace.theme'||event.key===null)theme(read('theme'))})
  document.addEventListener('DOMContentLoaded',setup)
  return {changeLanguage,changeTheme,themeMode:()=>themeMode,markDirty:()=>{dirty=true},locale:root.lang==='en'?'en-US':'ja-JP'}
})()
