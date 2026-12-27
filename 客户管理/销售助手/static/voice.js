// One same-origin script serves both the page and its private audio worklet.
// The worklet emits mono PCM only. Only an explicit finish() hands that PCM
// to the page's onReady callback. No storage, speech service or transport here.
(() => {
  'use strict';
  const RATE = 16000, MAX_BYTES = RATE * 2 * 60, NAME = 'zcz-local-pcm';
  if (typeof AudioWorkletProcessor !== 'undefined') {
    class MandarinPCM extends AudioWorkletProcessor {
      constructor() {
        super();
        this.bytes = new Uint8Array(2048);
        this.used = this.offset = this.sum = this.weight = 0;
        this.closed = false;
        this.port.onmessage = ({data}) => {
          if (this.closed || data !== 'finish') return;
          this.closed = true;
          this.flush();
          this.port.postMessage({type:'done', size:this.offset});
        };
      }
      flush() {
        if (!this.used) return;
        const chunk = this.bytes.subarray(0, this.used);
        this.port.postMessage({type:'pcm', offset:this.offset, chunk}, [chunk.buffer]);
        this.offset += this.used;
        this.used = 0;
        this.bytes = new Uint8Array(2048);
      }
      process(inputs) {
        if (this.closed) return false;
        const channels = inputs[0];
        if (!channels?.length) return true;
        // Carry the fractional sample across render blocks, including 44.1 kHz.
        for (let i=0; i<channels[0].length; i++) {
          let value = 0;
          for (const channel of channels) value += channel[i];
          value /= channels.length;
          if (!Number.isFinite(value)) {
            this.closed = true;
            this.port.postMessage({type:'invalid'});
            return false;
          }
          let remaining = RATE;
          while (remaining > 0) {
            const take = Math.min(sampleRate - this.weight, remaining);
            this.sum += value * take;
            remaining -= take;
            this.weight += take;
            if (this.weight < sampleRate) continue;
            if (this.offset + this.used >= MAX_BYTES) {
              this.closed = true;
              this.port.postMessage({type:'limit'});
              return false;
            }
            const pcm = Math.max(-32768, Math.min(32767, Math.round(this.sum / sampleRate * 32768)));
            this.bytes[this.used++] = pcm & 255;
            this.bytes[this.used++] = (pcm >> 8) & 255;
            this.sum = this.weight = 0;
            if (this.used === this.bytes.length) this.flush();
          }
        }
        // Never copy input to the default zero-filled output.
        return true;
      }
    }
    registerProcessor(NAME, MandarinPCM);
    return;
  }

  const script = document.currentScript?.src;
  const LIMIT = '已到 60 秒，未提交。请分段说。';
  const INTERRUPTED = '录音中断，未提交。请重试。';
  let current = null;
  const state = () => current?.phase || 'idle';
  function phase(job, next) {
    job.phase = next;
    job.onState?.(next);
  }
  function stopInput(job) {
    if (job.stream) {
      for (const track of job.stream.getTracks()) {
        track.onended = track.onmute = null;
        track.stop();
      }
      job.stream = null;
    }
    job.source?.disconnect();
    job.source = null;
  }
  function release(job) {
    clearTimeout(job.timer);
    stopInput(job);
    if (job.node) {
      job.node.onprocessorerror = job.node.port.onmessage = null;
      job.node.port.close();
      job.node.disconnect();
      job.node = null;
    }
    if (job.context) {
      job.context.onstatechange = null;
      job.context.close().catch(() => {});
      job.context = null;
    }
    job.parts.length = 0;
  }
  function end(job, message, abort = true) {
    if (!job || job !== current) return;
    current = null;
    if (abort) job.controller.abort();
    release(job);
    phase(job, 'idle');
    if (message) job.onError?.(message);
  }
  async function received(job, data) {
    if (current !== job || job.delivered) return;
    if (data.type === 'limit') return end(job, LIMIT);
    if (data.type === 'pcm') {
      if (data.offset !== job.size || !data.chunk?.length || data.chunk.length % 2 ||
          job.size + data.chunk.length > MAX_BYTES) return end(job, INTERRUPTED);
      job.parts.push(data.chunk);
      job.size += data.chunk.length;
      return;
    }
    if (data.type !== 'done' || job.phase !== 'processing' || data.size !== job.size)
      return end(job, INTERRUPTED);
    if (job.size < 6400) return end(job, '录音太短，未提交。请重说。');
    job.delivered = true;
    try {
      const encoded = btoa(job.parts.map(part => String.fromCharCode(...part)).join(''));
      release(job);
      await job.onReady(encoded, job.controller.signal);
      end(job, '', false);
    } catch (err) {
      end(job, err?.message || '本机听写失败，请重新录音或输入中文。');
    }
  }
  async function start(options = {}) {
    if (current || typeof options.onReady !== 'function') return;
    const job = { ...options, controller:new AbortController(), parts:[], size:0, delivered:false };
    current = job;
    phase(job, 'starting');
    if (job !== current) return;
    if (document.hidden || !window.isSecureContext || !navigator.mediaDevices?.getUserMedia ||
        !window.AudioContext || !window.AudioWorkletNode || !script ||
        new URL(script).origin !== window.location.origin)
      return end(job, '当前页面无法本机录音，请使用本机试用页或直接输入中文。');
    job.timer = setTimeout(() => end(job, '录音准备超时，未提交。请重试。'), 30000);
    try {
      // Resume and request access inside the same explicit user gesture.
      const context = job.context = new AudioContext();
      if (!context.audioWorklet || !Number.isInteger(context.sampleRate) ||
          context.sampleRate < RATE || context.sampleRate > 192000)
        return end(job, '本机音频格式暂不支持，请直接输入中文。');
      const microphone = navigator.mediaDevices.getUserMedia({audio:{channelCount:1}, video:false})
        .then(stream => {
          if (current !== job) {
            stream.getTracks().forEach(track => track.stop());
            return;
          }
          job.stream = stream;
          for (const track of stream.getTracks())
            track.onended = track.onmute = () => end(job, INTERRUPTED);
        });
      await Promise.all([microphone, context.resume(), context.audioWorklet.addModule(script)]);
      if (current !== job) return;
      const track = job.stream.getAudioTracks()[0];
      if (context.state !== 'running' || document.hidden || !track || track.muted ||
          track.readyState !== 'live') return end(job, INTERRUPTED);
      const node = job.node = new AudioWorkletNode(context, NAME, {outputChannelCount:[1]});
      node.port.onmessage = ({data}) => received(job, data);
      node.onprocessorerror = () => end(job, INTERRUPTED);
      context.onstatechange = () => {
        if (context.state !== 'running' && !job.delivered) end(job, INTERRUPTED);
      };
      job.source = context.createMediaStreamSource(job.stream);
      job.source.connect(node);
      node.connect(context.destination);
      clearTimeout(job.timer);
      job.timer = setTimeout(() => end(job, LIMIT), 60000);
      phase(job, 'recording');
    } catch (err) {
      end(job, err?.name === 'NotAllowedError'
        ? '麦克风未获允许，未提交。可直接输入中文。' : '无法启动本机录音，请检查麦克风或输入中文。');
    }
  }
  function finish() {
    if (state() !== 'recording') return;
    const job = current;
    clearTimeout(job.timer);
    const track=job.stream?.getAudioTracks()[0];
    if (document.hidden || job.context.state !== 'running' || !track || track.muted ||
        track.enabled===false || track.readyState!=='live') return end(job, INTERRUPTED);
    stopInput(job);
    job.timer = setTimeout(() => end(job, INTERRUPTED), 4000);
    phase(job, 'processing');
    if (current === job) job.node.port.postMessage('finish');
  }
  const cancel = () => end(current);
  window.addEventListener('pagehide', cancel);
  document.addEventListener('visibilitychange', () => { if (document.hidden) cancel(); });
  window.ZCZVoice = Object.freeze({start, finish, cancel, get state() { return state(); }});
})();
