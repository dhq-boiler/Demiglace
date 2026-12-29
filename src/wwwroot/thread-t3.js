// A thread reference is data, never an arbitrary navigation target.
export async function decode(id){
  const match=/^t3-v2\.([A-Za-z0-9_-]{43}|[A-Za-z0-9_-]{64})\.([A-F0-9]{64})$/.exec(id)
  if(!match)return null
  const encoded=match[1].replaceAll('-','+').replaceAll('_','/')
  const bytes=atob(encoded)
  if(btoa(bytes).replace(/=+$/,'')!==encoded)return null
  const hex=Array.from(bytes,c=>c.charCodeAt(0).toString(16).padStart(2,'0')).join('')
  const ids=hex.match(/.{32}/g).map(s=>s.replace(/(.{8})(.{4})(.{4})(.{4})(.{12})/,'$1-$2-$3-$4-$5'))
  if(ids.includes('00000000-0000-0000-0000-000000000000'))return null
  const [environment,parent,child]=ids
  const thread=child?'thread:delegated-task:command%3Amcp%3A'+parent+'%3Adelegate-task%3A'+child:parent
  const uri='t3-thread://v2/'+environment+'/'+thread
  const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(uri))
  if(Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('').toUpperCase()!==match[2])return null
  return {id,uri,source:'T3 Code',label:(child?dgText('子スレッド '):dgText('スレッド '))+(child||parent).slice(0,8)+dgText(' ／ 環境 ')+environment.slice(0,8)}
}
