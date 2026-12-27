import {icons} from './brand.mjs'
import fs from 'node:fs'
const html=fs.readFileSync('worker/ui.html','utf8')
const base=fs.readFileSync('worker/handler.mjs','utf8')
if(!html.includes('/list')||html.includes('127.0.0.1')||html.includes('"dialog":[')||html.includes('/save')||html.includes('/transcript'))throw Error('Unexpected contents')
fs.writeFileSync('worker/index.js','const UI = '+JSON.stringify(html)+';\nconst icons = '+JSON.stringify(icons)+';\n'+base)

import {Script} from 'node:vm'
const ui=n=>fs.readFileSync('ui/workbench/'+n,'utf8')
const page=ui('shell.html').replace(/\/\*([\w.-]+\.(?:css|js))\*\//g,(_,file)=>ui(file))
new Script(page.split('<script>')[1].split('</script>')[0])
if(/127\.0\.0\.1|\/Users\/|\/internal\/|99-0000|\/save'|\/assistant'|\/transcript'/.test(page))throw Error('Unexpected private content')
const code=fs.readFileSync('worker/index.js','utf8')
fs.writeFileSync('worker/index.js','const WORKBENCH = '+JSON.stringify(page)+';\n'+fs.readFileSync('worker/media.mjs','utf8')+'\n'+fs.readFileSync('worker/history.mjs','utf8')+'\n'+fs.readFileSync('worker/mobile.mjs','utf8')+'\n'+code)
