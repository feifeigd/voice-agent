'use strict';

// AudioWorklet 处理器源码：把每个 128 帧的麦克风块回传给主线程。
// 用 Blob 内联，避免额外文件与跨路径加载问题。
const WORKLET_SOURCE = `
class MicProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch && ch.length > 0) {
      this.port.postMessage(ch.slice());
    }
    return true; // 保持节点存活
  }
}
registerProcessor('mic-processor', MicProcessor);
`;

const SAMPLE_RATE = 16000;
const MAX_SESSION_MS = 60000; // 与服务端 MAX_SESSION_BYTES(60s) 对齐

const el = {
  serverUrl: document.getElementById('serverUrl'),
  btnConnect: document.getElementById('btnConnect'),
  btnStart: document.getElementById('btnStart'),
  btnStop: document.getElementById('btnStop'),
  status: document.getElementById('status'),
  log: document.getElementById('log'),
  rounds: document.getElementById('rounds'),
};

let ws = null;
let audioCtx = null;
let micStream = null;
let sourceNode = null;
let workletNode = null;
let sinkNode = null;
let workletUrl = null;
let recording = false;
let startedAt = 0;

function log(msg) {
  const line = `[${new Date().toLocaleTimeString()}] ${msg}`;
  console.log(line);
  el.log.textContent += line + '\n';
  el.log.scrollTop = el.log.scrollHeight;
}

function setStatus(text, cls = '') {
  el.status.innerHTML = `<span class="dot ${cls}"></span>${text}`;
}

// float32 [-1,1] → s16le（小端有符号 16bit），对齐服务端 _pcm_to_float32 的 /32768
function float32ToS16le(f32) {
  const out = new Int16Array(f32.length);
  for (let i = 0; i < f32.length; i++) {
    const s = Math.max(-1, Math.min(1, f32[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out.buffer; // ArrayBuffer 可直接作为 WebSocket 二进制帧
}

function disconnectWebSocket() {
  if (ws) {
    ws.onclose = null;
    if (ws.readyState === WebSocket.OPEN ||
        ws.readyState === WebSocket.CONNECTING) {
      ws.close();
    }
    ws = null;
  }
}

function connect() {
  disconnectWebSocket();
  const url = el.serverUrl.value.trim();
  log(`连接 ${url} ...`);
  setStatus('连接中…');

  let socket;
  try {
    socket = new WebSocket(url);
  } catch (e) {
    log(`地址无效: ${e.message}`);
    setStatus('连接失败', 'err');
    return;
  }
  socket.binaryType = 'arraybuffer';
  ws = socket;

  socket.onopen = () => {
    log('WebSocket 已连接，等待服务端 ready');
  };

  socket.onmessage = (event) => {
    if (typeof event.data !== 'string') return; // 忽略非文本帧
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch (_) {
      log(`非 JSON 消息: ${event.data}`);
      return;
    }

    switch (msg.type) {
      case 'ready':
        log(`服务端就绪: ${msg.sample_rate}Hz / ${msg.channels}ch / ${msg.format}`);
        setStatus('已就绪', 'on');
        el.btnConnect.disabled = true;
        el.btnStart.disabled = false;
        break;

      case 'started':
        log('录音开始');
        break;

      case 'result': {
        const secs = Number(msg.duration || 0).toFixed(2);
        log(`识别结果: ${msg.text} (${secs}s)`);
        appendResult(msg.text, secs);
        break;
      }

      case 'error':
        log(`服务端错误: ${msg.message}`);
        setStatus(`错误: ${msg.message}`, 'err');
        break;

      default:
        log(`未知消息: ${event.data}`);
    }
  };

  socket.onerror = () => {
    log('WebSocket 错误');
    setStatus('连接错误', 'err');
  };

  socket.onclose = () => {
    log('WebSocket 已关闭');
    setStatus('未连接');
    el.btnConnect.disabled = false;
    el.btnStart.disabled = true;
    el.btnStop.disabled = true;
    stopRecording(true);
  };
}

function appendResult(text, secs) {
  const div = document.createElement('div');
  div.className = 'result';
  const body = document.createElement('div');
  body.textContent = text;
  const meta = document.createElement('div');
  meta.className = 'meta';
  meta.textContent = `时长 ${secs}s`;
  div.append(body, meta);
  el.rounds.prepend(div);
}

async function startRecording() {
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    log('服务未连接');
    return;
  }

  try {
    log('申请麦克风权限…');
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
    });

    audioCtx = new AudioContext({ sampleRate: SAMPLE_RATE });
    if (audioCtx.state === 'suspended') await audioCtx.resume();

    if (!workletUrl) {
      const blob = new Blob([WORKLET_SOURCE], { type: 'application/javascript' });
      workletUrl = URL.createObjectURL(blob);
      await audioCtx.audioWorklet.addModule(workletUrl);
    }

    sourceNode = audioCtx.createMediaStreamSource(micStream);
    workletNode = new AudioWorkletNode(audioCtx, 'mic-processor', {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      outputChannelCount: [1],
    });

    workletNode.port.onmessage = (event) => {
      if (!recording || !ws || ws.readyState !== WebSocket.OPEN) return;
      const pcm = event.data; // Float32Array
      if (ws.bufferedAmount > 4 * 1024 * 1024) {
        log('网络发送积压，丢弃本块');
        return;
      }
      ws.send(float32ToS16le(pcm));
    };

    // worklet 必须接到 destination 才会被驱动；静音输出避免回授
    sinkNode = audioCtx.createGain();
    sinkNode.gain.value = 0;
    sourceNode.connect(workletNode);
    workletNode.connect(sinkNode);
    sinkNode.connect(audioCtx.destination);

    recording = true;
    startedAt = Date.now();
    ws.send(JSON.stringify({ type: 'start' }));

    el.btnStart.disabled = true;
    el.btnStop.disabled = false;
    setStatus('录音中…', 'on');
    log(`开始采集（${SAMPLE_RATE}Hz 单声道），按“停止并识别”结束`);

    // 超时自动停止，避免超过服务端 60 秒上限
    checkTimeout();
  } catch (e) {
    log(`启动录音失败: ${e.message}`);
    setStatus('录音失败', 'err');
    stopRecording(true);
  }
}

function checkTimeout() {
  if (!recording) return;
  if (Date.now() - startedAt >= MAX_SESSION_MS) {
    log('达到 60 秒上限，自动停止');
    stopRecording();
    return;
  }
  setTimeout(checkTimeout, 1000);
}

function stopRecording(silent = false) {
  if (!recording && !micStream) return;
  recording = false;

  if (workletNode) {
    workletNode.port.onmessage = null;
    workletNode.disconnect();
    workletNode = null;
  }
  if (sourceNode) {
    sourceNode.disconnect();
    sourceNode = null;
  }
  if (sinkNode) {
    sinkNode.disconnect();
    sinkNode = null;
  }
  if (micStream) {
    micStream.getTracks().forEach((t) => t.stop());
    micStream = null;
  }
  if (audioCtx) {
    audioCtx.close();
    audioCtx = null;
  }

  if (!silent && ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: 'end' }));
    log('录音停止，已发送 end，等待识别结果…');
    setStatus('识别中…');
  }

  el.btnStop.disabled = true;
  if (ws && ws.readyState === WebSocket.OPEN) {
    el.btnStart.disabled = false;
    setStatus('已就绪', 'on');
  }
}

el.btnConnect.addEventListener('click', connect);
el.btnStart.addEventListener('click', startRecording);
el.btnStop.addEventListener('click', () => stopRecording(false));

// 页面关闭时清理资源
window.addEventListener('beforeunload', () => {
  stopRecording(true);
  disconnectWebSocket();
  if (workletUrl) URL.revokeObjectURL(workletUrl);
});

log('页面就绪。先“连接服务”，再“开始录音”。');
