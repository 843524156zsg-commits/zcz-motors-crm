import app from './手机私有版/worker/index.js'
import http from 'node:http'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
const owner=createHash('sha256').update('zcz-view-1/local@example.invalid').digest('hex')
const env={BUCKET:{get:async()=>{const res=await fetch('http://127.0.0.1:28761/list');const raw=await res.json();for(const row of raw.rows){row.phone='';delete row.acts;delete row.stamp;delete row.ver;delete row.revision}return {customMetadata:{owner},body:JSON.stringify(raw)}}}}
http.createServer(async (req,res)=>{
 if(req.headers.host!=='127.0.0.1:28764'||req.method!=='GET'||!['same-origin','none',undefined].includes(req.headers['sec-fetch-site'])&&req.url!=='/'){res.writeHead(403);res.end();return}
 const response=await app.fetch(new Request('http://127.0.0.1:28764'+req.url,{headers:{'oai-authenticated-user-id':'demo','oai-authenticated-user-email':'local@example.invalid'}}),env)
 res.writeHead(response.status,Object.fromEntries(response.headers));res.end(Buffer.from(await response.arrayBuffer()))
}).listen(28764,'127.0.0.1',()=>console.log('http://127.0.0.1:28764/',process.pid))
