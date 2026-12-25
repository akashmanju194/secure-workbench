import { spawn } from 'node:child_process'
import {writeFileSync, mkdtempSync} from 'node:fs'
import assert from 'node:assert/strict'
import {tmpdir} from 'node:os'
import {join} from 'node:path'

// This only creates jobs in an explicitly automated copy of the app.
const port = Number(process.env.WORKBENCH_PORT || 8091)
assert.ok(Number.isInteger(port) && port > 0 && port < 65536)
const base = 'http://127.0.0.1:' + port + '/'
const status = await fetch(base + 'api/status', {redirect: 'error'})
assert.equal((await status.json()).automated, true, 'Start a separate automated test copy first')
const tmp = mkdtempSync(join(tmpdir(), 'workbench-browser-')) + '/'
console.log('Test screenshots in', tmp)
const child=spawn(process.env.CHROMIUM || '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser',['--headless','--disable-background-networking','--disable-sync','--disable-component-update','--disable-default-apps','--disable-brave-update','--no-first-run','--no-default-browser-check','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--user-data-dir='+mkdtempSync(tmp+'browser-'),'--remote-debugging-pipe','about:blank'],{stdio:['ignore','ignore','pipe','pipe','pipe']})
const timeout = setTimeout(() => {child.kill('SIGTERM'); throw Error('Browser check timed out')}, 360000)
let serial=0, queue=new Map(),buf='',sessionId,exceptions=[]
child.stderr.on('data',chunk=>{if(chunk.toString().includes('FATAL'))console.error(chunk.toString())})
child.stdio[4].setEncoding('utf8')
child.stdio[4].on('data',chunk=>{
 buf+=chunk
 while(buf.includes('\0')){
  const i=buf.indexOf('\0'), msg=JSON.parse(buf.slice(0,i));buf=buf.slice(i+1)
  if(msg.id){queue.get(msg.id)(msg);queue.delete(msg.id)}
  if(msg.method==='Runtime.exceptionThrown')exceptions.push(msg.params.exceptionDetails.exception?.description||msg.params.exceptionDetails.text)
 }
})
function send(method,params={}){return new Promise((resolve,reject)=>{
 let id=++serial;queue.set(id, r=>r.error?reject(Error(JSON.stringify(r.error))):resolve(r.result))
 child.stdio[3].write(JSON.stringify({id,method,params,sessionId})+'\0')
})}
async function js(expression){
 const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true})
 if (r.exceptionDetails) throw Error(r.exceptionDetails.exception.description)
 return r.result.value
}
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
async function wait(test,seconds=8){for(let i=0;i<seconds*10;i++){if(await js(test))return;await sleep(100)}throw Error(test+' '+JSON.stringify(exceptions)+' '+await js('document.body.innerText.slice(-850)'))}
async function snap(name){writeFileSync(tmp+name+'.png',Buffer.from((await send('Page.captureScreenshot')).data,'base64'))}
async function size(width,height){await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false})}
async function click(selector){await js('document.querySelector('+JSON.stringify(selector)+').click();true')}
try{
 const {targetId}=await send('Target.createTarget',{url:'about:blank'})
 sessionId=(await send('Target.attachToTarget',{targetId,flatten:true})).sessionId
 await send('Runtime.enable');await send('Page.enable')
 await size(1400,860)
 await send('Page.navigate',{url:base})
 await wait('document.readyState==="complete" && document.querySelector("#features .tag")!==null')
 assert.equal(await js('$(\'test-label\').hidden'),false)
 await snap('home')
 for(const tab of ['inspection','documents','code','sandbox','packs']){
  await click('#tab-'+tab);await sleep(300);await snap(tab)
  assert.equal(await js('document.querySelector("main:not([hidden])").id'),tab+'-page')
  await size(390,840);await sleep(90)
  assert.equal(await js('document.body.scrollWidth'),390, tab + ' overflows a narrow screen')
  await size(1400,860)
 }
 await wait('document.querySelector(".pack-choice")!==null')
 for(const pack of ['study-pack','college-report','brief-slides']){
   await click('#pack-new');await sleep(300)
   await click('input[value="'+pack+'"]')
   await js('document.querySelector("[name=notes]").value="Invented lab record.\\nThe first sample reached 18 degrees.\\nThe second sample reached 23 degrees.";true')
   await click('.pack-form .primary');await wait('$("pack-title").innerText==="Review draft"')
   if(pack==='study-pack'){
     await click('.practice summary');await click('.practice .answer button');await snap('quiz')
     assert.ok(await js('document.querySelector(".practice .note").innerText'))
   }
   await js('document.querySelector(".pack-form textarea").value+=" This example is invented.";true')
   await click('.pack-form .primary')
   await wait('!!document.querySelector(".download-link")')
   assert.ok(await js('fetch(document.querySelector(".download-link").href).then(async r=>r.ok && (await r.blob()).size>10000)'))
   console.log(pack,'saved and downloaded')
 }
 await click('#tab-code')
 await wait('!!$("code-values")')
 await click('#code-page .primary')
 await wait('!document.querySelector("#code-page .problem").hidden')
 if(process.argv.includes('--live')){
    await js('$("code-values").value="12, 11.8, 11.5, 11.4"; true')
    await click('#code-page .primary'); await wait('!!document.querySelector("#code-page .checked-answer")',180)
    await snap('passed');await click('#code-page .primary');await wait('!!document.querySelector("#code-page a[download]")')
    assert.ok(await js('fetch(document.querySelector("#code-page a[download]").href).then(async r=>(await r.text()).includes("def calculate"))'))
    console.log("program downloaded")
 }
 assert.deepEqual(exceptions,[])
 console.log('No JS errors')
}finally{
 clearTimeout(timeout)
 child.kill('SIGTERM')
}
