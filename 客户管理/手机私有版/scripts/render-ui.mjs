import {readFileSync,writeFileSync, mkdirSync} from 'node:fs'
import {Script} from 'node:vm'
const read=name=>readFileSync(new URL('../ui/'+name,import.meta.url),'utf8')
let page=read('shell.html')
for(const name of ['style.css','insights.css','mobile.css','markets.js','insights.js','history.js','history.css','app.js']){
 const token='/*'+name+'*/'
 if(page.split(token).length!==2)throw Error(name)
 page=page.replace(token,()=>read(name.startsWith('history.')?'workbench/'+name:name))
}
const code=page.match(/<script>([\s\S]+)<\/script>/)[1]
new Script(code)
if(/\/save\b|\/transcript\b|\bPOST\b|SNAPSHOT|127\.0\.0\.1|https?:\/\//i.test(page)) throw Error('Unexpected route in UI')
if(!code.includes("fetch('/list'"))throw Error('No remote data route')
mkdirSync(new URL('../worker',import.meta.url),{recursive:true})
writeFileSync(new URL('../worker/ui.html',import.meta.url),page)
console.log('Read-only UI ready')
