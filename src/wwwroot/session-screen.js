'use strict'
const sessionScreen=(()=>{
  const panel=document.getElementById('sessionRestore')
  const retry=document.getElementById('sessionRetry')
  retry.onclick=()=>location.reload()
  let started=false
  function failed(canSignOut){
    document.getElementById('sessionPending').hidden=true
    document.getElementById('sessionFailure').hidden=false
    document.getElementById('sessionSignOut').hidden=!canSignOut
    retry.focus()
  }
  // A missing application script never reaches resumeSession or its API error handling.
  document.addEventListener('DOMContentLoaded',()=>{if(!started)failed(false)})
  return {
    start(){started=true},
    ready(){
      panel.hidden=true
      document.querySelector('main').inert=false
    },
    failed,
    get pending(){return !panel.hidden}
  }
})()
