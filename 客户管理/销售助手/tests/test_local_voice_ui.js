// node --test tests/test_local_voice_ui.js
// Two isolated JS contexts and synthetic PCM. No browser, mic, or networking.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.join(__dirname, '../static/voice.js'), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));

function harness({rate=48000, delayed=false, denied=false, pending=false} = {}) {
  const ui = {results:[], errors:[], states:[], listeners:{}, timer:new Map(), stopped:0};
  const track = {readyState:'live', stop() { ui.stopped++; this.readyState='ended'; }};
  const stream = {getTracks:()=>[track], getAudioTracks:()=>[track]};
  const origin = 'http://127.0.0.1:18769';
  const window = {location:{origin}, isSecureContext:true};
  const document = {currentScript:{src:origin+'/static/voice.js'}, hidden:false};
  window.addEventListener = document.addEventListener = (key,fn) => { ui.listeners[key]=fn; };
  const navigator = {mediaDevices:{async getUserMedia() {
    if (denied) throw {name:'NotAllowedError'};
    if (delayed) await new Promise(resolve => { ui.grant=resolve; });
    return stream;
  }}};
  let Processor;
  const port = {close(){}, postMessage(data) { ui.processor.port.onmessage({data}); }};
  class AudioWorkletProcessor {
    constructor() {
      this.port = {postMessage(data, transfer=[]) {
        const copy = structuredClone(data, {transfer});
        queueMicrotask(() => port.onmessage?.({data:copy}));
      }};
    }
  }
  class AudioWorkletNode {
    constructor(ctx, name) {
      assert.equal(name, 'zcz-local-pcm');
      this.port=port;
      ui.processor=new Processor();
    }
    connect() {}
    disconnect() {}
  }
  class AudioContext {
    constructor() {
      this.sampleRate = rate;
      this.audioWorklet = {async addModule(url) {
        assert.equal(url, document.currentScript.src);
        vm.runInNewContext(src, {sampleRate:rate, AudioWorkletProcessor,
          registerProcessor(name, cls) { Processor = cls; }});
      }};
    }
    async resume() { this.state='running'; }
    async close() { this.state='closed'; }
    createMediaStreamSource() { return {connect(){},disconnect(){}}; }
  }
  Object.assign(window,{AudioContext, AudioWorkletNode});
  vm.runInNewContext(src, {document, window, URL, navigator, btoa, AbortController, AudioContext, AudioWorkletNode,
    setTimeout(fn, ms) { ui.timer.set(ms,fn); return ms; }, clearTimeout(ms) { ui.timer.delete(ms); }});
  ui.voice = window.ZCZVoice;
  ui.start = () => ui.voice.start({
    onState:s=>ui.states.push(s), onError:s=>ui.errors.push(s),
    onReady:async (base64, signal) => {
      ui.results.push(Buffer.from(base64, 'base64'));
      ui.signal=signal;
      if (pending) await new Promise(resolve => { ui.continue=resolve; });
    }
  });
  ui.push = (samples=rate/2, left=.75, right=-.25) => {
    for (let i=0; i<samples; i+=128) {
      const n=Math.min(samples-i,128);
      ui.processor.process([[new Float32Array(n).fill(left), new Float32Array(n).fill(right)]]);
    }
  };
  ui.hidden = () => { document.hidden = true; ui.listeners.visibilitychange(); };
  ui.mute = () => track.onmute();
  return ui;
}

for (const rate of [16000,44100,48000]) {
  test('Only finish delivers one exact 16-bit LE mono recording from '+rate+' Hz', async () => {
    const h=harness({rate});
    assert.equal(h.voice.state,'idle');
    await h.start(); await h.start();
    h.push(rate/4); h.push(rate/4,-1,-1);
    await tick();
    assert.equal(h.results.length,0);
    h.voice.finish(); h.voice.finish();
    await tick();
    assert.deepEqual(h.states,['starting','recording','processing','idle']);
    assert.equal(h.results.length,1);
    const audio=h.results[0];
    assert.equal(audio.length,16000);
    assert.equal(audio.readInt16LE(0),8192);
    assert.equal(audio.readInt16LE(7998),8192);
    assert.equal(audio.readInt16LE(8000),-32768);
    assert.equal(audio.readInt16LE(15998),-32768);
    assert.equal(h.stopped,1);
    assert.equal(h.timer.size,0);
    assert.equal(h.signal.aborted,false);
  });
}

test('Cancel, background, track mute, interrupted frames and timeout do not submit', async () => {
  for (const abort of [h=>h.voice.cancel(), h=>h.hidden(), h=>h.mute(), h=>h.timer.get(60000)(),
      h=>h.processor.process([[Float32Array.from([NaN])]]), h=>h.listeners.pagehide()]) {
    const h=harness();
    await h.start(); h.push(); await tick();
    abort(h); await tick(); h.voice.finish(); await tick();
    assert.equal(h.voice.state,'idle');
    assert.equal(h.stopped,1);
    assert.equal(h.results.length,0);
  }
});

test('Late permission ignored, denied permission and short capture reported', async () => {
  const h=harness({delayed:true});
  const request=h.start(); h.voice.cancel(); h.grant(); await request;
  assert.equal(h.stopped,1); assert.equal(h.results.length,0); assert.equal(h.voice.state,'idle');
  const denied=harness({denied:true});
  await denied.start(); assert.match(denied.errors[0], /未获允许/);
  const short=harness();
  await short.start(); short.push(1024); short.voice.finish(); await tick();
  assert.match(short.errors[0],/太短/); assert.equal(short.results.length,0);
});

test('Cancellation discards queued frames and aborts in-flight transcription', async () => {
  const h=harness();
  await h.start(); h.push(); h.voice.finish(); h.voice.cancel(); await tick();
  assert.equal(h.results.length,0);
  const sending=harness({pending:true});
  await sending.start(); sending.push(); sending.voice.finish(); await tick();
  assert.equal(sending.voice.state,'processing');
  sending.voice.cancel();
  assert.equal(sending.signal.aborted,true);
  sending.continue(); await tick();
  assert.deepEqual(sending.states,['starting','recording','processing','idle']);
});

function deskUI() {
  const audio=harness();
  const controls={}, note={}, write={value:''}, toast={}, handlers={}, requests=[];
  const form={
    elements:{zh:{name:'zh',value:''},foreign:{name:'foreign',value:''}},
    addEventListener(type,fn){this[type]=fn},
    querySelector(){return note}
  };
  const modal={open:false,addEventListener(){},showModal(){this.open=true},close(){this.open=false}};
  const ids={'#write':write,'#sheet':modal,'#drawer':{open:false},'#sheet-form':form,
    '#compose-tools':controls,'#toast':toast};
  const context=vm.createContext({
    document:{hidden:false,querySelector:k=>ids[k],addEventListener(k,fn){handlers[k]=fn}},
    window:{ZCZVoice:audio.voice,addEventListener(){}},location:{hash:'#desk'},
    AbortController, setInterval(){}, setTimeout(){}, clearTimeout(){},
    fetch(url,options) {
      if(url==='/api/state') return new Promise(()=>{}); // no transport
      assert.equal(url,'/api/action');
      return new Promise(resolve=>{
        const message=JSON.parse(options.body);
        requests.push({message,options,respond(extra={}) {
          resolve({ok:true,json:async()=>({...message,ok:true,zh:message.zh||'请问您的预算是多少？',
            foreign:'What is your budget?',issue:'',seconds:1,engine:'test',warnings:[],...extra})});
        }});
      });
    }
  });
  const run=script=>vm.runInContext(script,context);
  run(fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8'));
  run(`selection='demo'; state={user:{name:'Frank',role:'sales',actor:'sales.1'},
    chats:[{id:'demo',name:'Test',lang:'en',mode:'manual',version:7}],costs:{},stock:[]}`);
  return {audio,controls,note,write,modal,form,requests,run,toast};
}

test('Sales desk turns one explicit stop into a read-only bilingual preview', async () => {
  const d=deskUI();
  await d.run("handle('voice')"); await tick();
  assert.match(d.controls.innerHTML,/结束并预览/);
  d.audio.push(); await d.run("handle('voice-stop')"); await tick();
  assert.equal(d.requests.length,1);
  const {message,options,respond}=d.requests[0];
  assert.equal(options.headers['X-Desk-Actor'],'sales.1');
  assert.equal(message.action,'compose');
  assert.equal(message.version,7);assert.equal(message.lang,'en');assert.equal(message.cid,'demo');
  assert.equal(Buffer.from(message.audio,'base64').length,16000);
  respond({warnings:['核对中文']}); await tick();
  assert.equal(d.modal.open,true);
  assert.match(d.modal.innerHTML,/请问您的预算是多少？/);
  assert.match(d.note.textContent,/核对中文/);
  assert.equal(d.form.elements.foreign.value,'What is your budget?');
  assert.equal(d.requests.length,1);
  d.form.input({target:d.form.elements.zh});
  assert.equal(d.form.elements.foreign.value,'');
});

test('A late result cannot cross a caller, language, actor, draft, version or text change', async () => {
  for(const change of ["selection='other'", "selected().lang='mn'", "state.user.actor='sales.2'", "state.user.epoch=42",
                       "selected().draft={id:'other'}", "selected().version++", "$('#write').value='修改'"]) {
    const d=deskUI();
    await d.run("handle('voice')"); await tick(); d.audio.push();
    await d.run("handle('voice-stop')"); await tick();
    assert.equal(d.requests.length,1);
    d.run(change+'; checkComposer()');
    assert.equal(d.requests[0].options.signal.aborted,true);
    d.requests[0].respond(); await tick();
    assert.equal(d.modal.open,false);
    assert.equal(d.audio.voice.state,'idle');
  }
});

test('Typed local preview never overwrites a manual edit or shows the admin link to sales', async () => {
  const d=deskUI();
  assert.doesNotMatch(d.run('admin()'),/18773|交接版已停用外部接入/);
  d.run('state.user.role="admin"');
  assert.doesNotMatch(d.run('admin()'),/18773/);
  assert.match(d.run('admin()'),/交接版已停用外部接入/);
  d.run('state.user.role="sales"');
  d.write.value='手工中文';
  await assert.rejects(d.run("handle('voice')"), /已输入/);
  d.run("draftForm(selected())");
  d.form.elements.zh.value='请问您的预算是多少？';
  d.run('previewText()');
  assert.equal(d.requests.length,1);
  assert.equal(d.requests[0].message.audio,undefined);
  d.form.elements.foreign.value='My manual draft';
  d.form.input({target:d.form.elements.foreign});
  d.requests[0].respond(); await tick();
  assert.equal(d.form.elements.foreign.value,'My manual draft');
});
