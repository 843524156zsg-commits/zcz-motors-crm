// Health is not proof of a full chat audit. Only four numeric values may leave this module.
import http from 'node:http'
export function reduceApi(d,now=Math.floor(Date.now()/1000)){
 if(!d||d.active!==true||d.route!==true||d.connected!==true||d.configured!==true||d.error)return null
 const {checkAt:checkedAt,lastAt:lastEventAt,testAt,testMs}=d
 if(![checkedAt,lastEventAt,testAt,testMs].every(Number.isSafeInteger)||checkedAt<=0||checkedAt>now||
    now-checkedAt>65||lastEventAt<0||lastEventAt>now||testAt<0||testAt>now||
    (testAt?(testMs< -1||testMs>86400000):testMs!==-1))return null
 return {checkedAt,lastEventAt,testAt,testMs}
}
export function status(){
 return new Promise(resolve=>{
  const req=http.get({hostname:'127.0.0.1',port:28779,path:'/state',agent:false,timeout:1100},r=>{
   if(r.statusCode!==200){r.resume();return resolve(null)}
   let buf=''
   r.setEncoding('utf8')
   r.on('data',b=>{buf+=b;if(buf.length>4096){r.destroy();resolve(null)}})
   r.on('error',()=>resolve(null))
   r.on('aborted',()=>resolve(null))
   r.on('end',()=>{try{resolve(reduceApi(JSON.parse(buf)))}catch{resolve(null)}})
  })
  req.on('timeout',()=>{req.destroy();resolve(null)})
  req.on('error',()=>resolve(null))
 })
}
export function changed(a,b){
 if(!a||!b)return a!==b
 return a.testAt!==b.testAt||a.testMs!==b.testMs||a.lastEventAt!==b.lastEventAt||
    b.checkedAt-a.checkedAt>=23||b.checkedAt<a.checkedAt
}
