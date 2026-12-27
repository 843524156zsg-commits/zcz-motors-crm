// Key material only arrives on stdin, never argv or logs.
import {createDecipheriv} from 'node:crypto'
try {
  const data=[]
  for await (const ch of process.stdin)data.push(ch)
  const b=Buffer.concat(data),size=b.readUInt32BE(44)
  if(size>4250 || b.length<=64+size)throw Error()
  const dec=createDecipheriv('aes-256-gcm',b.subarray(0,32),b.subarray(32,44))
  dec.setAAD(b.subarray(48,48+size))
  dec.setAuthTag(b.subarray(-16))
  const body=Buffer.concat([dec.update(b.subarray(48+size,-16)),dec.final()])
  process.stdout.write(body)
} catch {process.exitCode=1}
