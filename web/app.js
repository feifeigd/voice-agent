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
  level: document.getElementById('level'),
  levelVal: document.getElementById('levelVal'),
  ttsText: document.getElementById('ttsText'),
  ttsVoice: document.getElementById('ttsVoice'),
  ttsRate: document.getElementById('ttsRate'),
  ttsRateVal: document.getElementById('ttsRateVal'),
  btnSpeak: document.getElementById('btnSpeak'),
  btnStopSpeak: document.getElementById('btnStopSpeak'),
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
// 本轮电平统计，用于诊断信号是否过弱
let peakLevel = 0;
let sumLevel = 0;
let levelCount = 0;

function log(msg) {
  const line = `[${new Date().toLocaleTimeString()}] ${msg}`;
  console.log(line);
  el.log.textContent += line + '\n';
  el.log.scrollTop = el.log.scrollHeight;
}

// 把 getUserMedia 的异常翻译成可操作的中文提示
function explainMicError(e) {
  const name = (e && e.name) || '';
  const msg = (e && e.message) || '';
  const inIframe = window.self !== window.top;

  if (name === 'NotAllowedError' || name === 'PermissionDeniedError' ||
      /permission denied/i.test(msg)) {
    if (inIframe) {
      return '麦克风权限被拒：当前在内嵌预览窗口，宿主页面未授予麦克风权限。' +
             '请在系统浏览器（Chrome/Edge）打开 http://127.0.0.1:8080 后重试。';
    }
    return '麦克风权限被拒：请点击地址栏左侧的站点信息/锁图标，把麦克风设为“允许”，然后重试。';
  }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
    return '未检测到麦克风设备，请确认麦克风已连接并被系统识别。';
  }
  if (name === 'NotReadableError' || name === 'TrackStartError') {
    return '麦克风被其他程序占用或无法读取，请关闭占用麦克风的程序后重试。';
  }
  if (name === 'SecurityError') {
    return '安全策略禁止访问麦克风：请通过 http://localhost 或 HTTPS 打开本页，不要用 file:// 或普通 http 域名。';
  }
  return `启动录音失败: ${msg || name || e}`;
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
  const speakBtn = document.createElement('button');
  speakBtn.textContent = '朗读';
  speakBtn.style.cssText = 'padding:2px 10px; font-size:12px; margin-left:10px;';
  speakBtn.addEventListener('click', () => speak(text));
  meta.textContent = `时长 ${secs}s `;
  meta.append(speakBtn);
  div.append(body, meta);
  el.rounds.prepend(div);
}

// ---------- 文字朗读（Web Speech API / speechSynthesis） ----------
let voices = [];

function loadVoices() {
  if (typeof speechSynthesis === 'undefined') return;
  const list = speechSynthesis.getVoices();
  // 默认只保留本地语音：网络语音需联网、在当前环境最容易 synthesis-failed。
  // 若一个本地语音都没有，才回退到全部。
  const local = list.filter((v) => v.localService);
  voices = local.length ? local : list;
  if (list.length) {
    log(`语音列表：共 ${list.length} 个，本地可用 ${local.length} 个，已加载 ${voices.length} 个`);
  }

  // 记住当前选择；首次加载时 keepUri 为初始的 "__default__"
  const keepUri = el.ttsVoice.value || '__default__';
  el.ttsVoice.innerHTML = '';

  // 始终提供“系统默认”：朗读时只设 lang、不指定 voice，兼容性最好。
  // 这样即使手机拿不到语音列表，也不会卡在“加载中…”而无法朗读。
  const def = document.createElement('option');
  def.value = '__default__';
  def.textContent = list.length ? '系统默认（推荐）' : '系统默认（推荐，正在检测语音…）';
  el.ttsVoice.append(def);

  // 中文语音排在前面，方便手机/系统默认选择
  const sorted = voices.slice().sort((a, b) => {
    const az = /zh|cmn/i.test(a.lang) ? 0 : 1;
    const bz = /zh|cmn/i.test(b.lang) ? 0 : 1;
    if (az !== bz) return az - bz;
    return a.name.localeCompare(b.name);
  });
  sorted.forEach((v) => {
    const opt = document.createElement('option');
    opt.textContent = `${v.name} (${v.lang})`;
    opt.value = v.voiceURI || v.name;
    el.ttsVoice.append(opt);
  });

  // 恢复选择：之前选的具体语音若还在则保留，否则回到“系统默认”
  const exists = sorted.some((v) => (v.voiceURI || v.name) === keepUri);
  el.ttsVoice.value = (keepUri === '__default__' || !exists) ? '__default__' : keepUri;
}

function setSpeakUI(active) {
  el.btnSpeak.classList.toggle('speaking', active);
  el.btnSpeak.textContent = active ? '朗读中…' : '朗读';
  el.btnStopSpeak.disabled = !active;
}

// 用于服务端 TTS 播放的 <audio>（懒创建，兼容所有浏览器含微信内置）
let serverAudio = null;
function getServerAudio() {
  if (!serverAudio) {
    serverAudio = new Audio();
    serverAudio.onended = () => { setSpeakUI(false); log('朗读结束（服务端语音）'); };
    serverAudio.onerror = (e) => { setSpeakUI(false); log('服务端音频播放失败'); };
  }
  return serverAudio;
}

// 服务端 TTS：不依赖浏览器 speechSynthesis，任何浏览器都能朗读
async function speakServer(content) {
  log('使用服务端语音合成（兼容模式）…');
  setSpeakUI(true);
  try {
    const resp = await fetch('/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: content }),
    });
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const audio = getServerAudio();
    if (audio.src && audio.src.startsWith('blob:')) URL.revokeObjectURL(audio.src);
    audio.src = url;
    await audio.play();
  } catch (err) {
    setSpeakUI(false);
    log(`服务端朗读失败: ${err && err.message ? err.message : err}`);
  }
}

function speak(text) {
  const content = (text || '').trim();
  if (!content) {
    log('没有可朗读的文字');
    return;
  }
  log(`朗读：「${content.slice(0, 20)}${content.length > 20 ? '…' : ''}」`);

  // 浏览器不支持 speechSynthesis → 直接用服务端 TTS（微信内置浏览器等）
  if (typeof speechSynthesis === 'undefined') {
    speakServer(content);
    return;
  }

  const uri = el.ttsVoice.value;
  const chosen = voices.find((v) => (v.voiceURI || v.name) === uri);

  // useVoice=false 时不指定具体 voice，只给 lang，让系统挑一个真正可用的语音
  const startUtterance = (useVoice) => {
    try {
      const u = new SpeechSynthesisUtterance(content);
      if (useVoice && chosen) {
        u.voice = chosen;
        u.lang = chosen.lang;
      } else {
        u.lang = 'zh-CN';
      }
      u.rate = Number(el.ttsRate.value) || 1;
      u.pitch = 1;
      let started = false;
      let fellBack = false;
      u.onstart = () => { started = true; setSpeakUI(true); };
      u.onend = () => { setSpeakUI(false); log('朗读结束'); };
      u.onerror = (e) => {
        if (e.error === 'interrupted' || e.error === 'canceled') {
          setSpeakUI(false);
          return;
        }
        // 浏览器语音失败 → 降级到服务端 TTS（只降一次，避免循环）
        if (!fellBack) {
          fellBack = true;
          try { speechSynthesis.cancel(); } catch (_) {}
          log(`浏览器朗读失败(${e.error})，自动切换到服务端语音…`);
          speakServer(content);
          return;
        }
        setSpeakUI(false);
        log(`朗读出错: ${e.error}`);
      };
      // 立即反馈，不依赖 onstart（部分浏览器不触发该事件）
      setSpeakUI(true);
      speechSynthesis.speak(u);

      // 看门狗：3 秒仍未真正开始 → 降级到服务端 TTS
      setTimeout(() => {
        if (!started && !fellBack && !speechSynthesis.speaking && !speechSynthesis.pending) {
          fellBack = true;
          log('浏览器语音未能启动，自动切换到服务端语音…');
          speakServer(content);
        }
      }, 3000);
    } catch (err) {
      log(`浏览器朗读调用失败(${err && err.message ? err.message : err})，切换到服务端语音…`);
      speakServer(content);
    }
  };

  // Chrome 中 cancel() 后立刻 speak() 会被竞态吞掉 → 只在确实有朗读时才 cancel，并延迟朗读
  if (speechSynthesis.speaking || speechSynthesis.pending) {
    log('停止上一段后重新朗读…');
    speechSynthesis.cancel();
    setTimeout(() => startUtterance(true), 150);
  } else {
    startUtterance(true);
  }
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
        // 开启自动增益：麦克风灵敏度低/距离远时把弱信号放大，
        // 否则信号接近静音，ASR 会幻觉出 "the the the" 这类无意义文本
        autoGainControl: true,
      },
    });

    audioCtx = new AudioContext({ sampleRate: SAMPLE_RATE });
    if (audioCtx.state === 'suspended') await audioCtx.resume();

    if (!workletUrl) {
      const blob = new Blob([WORKLET_SOURCE], { type: 'application/javascript' });
      workletUrl = URL.createObjectURL(blob);
    }
    // 每轮都是新的 AudioContext，其 AudioWorkletGlobalScope 是全新的，
    // 必须在当前 context 上重新注册 processor；blob URL 只创建一次即可复用。
    await audioCtx.audioWorklet.addModule(workletUrl);

    sourceNode = audioCtx.createMediaStreamSource(micStream);
    workletNode = new AudioWorkletNode(audioCtx, 'mic-processor', {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      outputChannelCount: [1],
    });

    workletNode.port.onmessage = (event) => {
      if (!recording || !ws || ws.readyState !== WebSocket.OPEN) return;
      const pcm = event.data; // Float32Array

      // 统计本块电平（RMS）并更新电平条，便于判断信号强弱
      let sumSq = 0;
      for (let i = 0; i < pcm.length; i++) sumSq += pcm[i] * pcm[i];
      const rms = Math.sqrt(sumSq / pcm.length);
      peakLevel = Math.max(peakLevel, rms);
      sumLevel += rms;
      levelCount++;
      const pct = Math.min(100, rms * 400); // 放大显示，0.25 → 满格
      el.level.style.width = pct + '%';
      el.levelVal.textContent = rms.toFixed(3);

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

    // 重置本轮电平统计
    peakLevel = 0;
    sumLevel = 0;
    levelCount = 0;
    el.level.style.width = '0%';
    el.levelVal.textContent = '0.000';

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
    log(explainMicError(e));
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
  // 报告本轮电平诊断：信号过弱会导致识别乱码/空结果
  if (levelCount > 0) {
    const avg = sumLevel / levelCount;
    log(`输入电平: 峰值 ${peakLevel.toFixed(4)} / 平均 ${avg.toFixed(4)}`);
    if (peakLevel < 0.01) {
      log('⚠ 信号极弱（接近静音）：请确认麦克风未静音、靠近说话、并检查系统输入音量');
    } else if (peakLevel < 0.05) {
      log('⚠ 信号偏弱：建议提高系统麦克风音量或靠近一些');
    }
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

// HTTPS 同源访问（局域网手机测试）时，自动推导 wss:// 地址；
// 本地 http:// 访问时保留输入框默认值，不影响原有 8001 测试方式。
if (location.protocol === 'https:') {
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
  el.serverUrl.value = `${scheme}//${location.host}/ws/asr`;
}

// 生成手机扫码用的二维码：地址指向局域网 HTTPS 地址（同源），
// 局域网 IP 由服务端 /lan-info 动态提供，DHCP 换 IP 也能自动适配。
async function renderQrCode() {
  const qrEl = document.getElementById('qrcode');
  const urlEl = document.getElementById('qrUrl');
  if (!qrEl || !urlEl || typeof qrcode === 'undefined') return;

  let url;
  try {
    const res = await fetch('/lan-info');
    if (!res.ok) throw new Error('lan-info failed');
    const info = await res.json();
    url = `https://${info.lan_ip}:${info.https_port}/`;
  } catch (_) {
    // 接口不可用时退回当前页面地址
    url = location.href;
  }

  urlEl.textContent = url;
  try {
    const qr = qrcode(0, 'M');
    qr.addData(url);
    qr.make();
    qrEl.innerHTML = qr.createImgTag(5, 2);
  } catch (e) {
    qrEl.textContent = '二维码生成失败';
    log(`二维码生成失败: ${e.message}`);
  }
}
renderQrCode();

el.btnConnect.addEventListener('click', connect);
el.btnStart.addEventListener('click', startRecording);
el.btnStop.addEventListener('click', () => stopRecording(false));

// TTS 交互
el.btnSpeak.addEventListener('click', () => speak(el.ttsText.value));
el.btnStopSpeak.addEventListener('click', () => {
  if (typeof speechSynthesis !== 'undefined') speechSynthesis.cancel();
  if (serverAudio) { serverAudio.pause(); serverAudio.currentTime = 0; }
  setSpeakUI(false);
});
el.ttsRate.addEventListener('input', () => {
  el.ttsRateVal.textContent = Number(el.ttsRate.value).toFixed(1) + '×';
});
if (typeof speechSynthesis !== 'undefined') {
  loadVoices();
  // 语音列表通常是异步加载的
  speechSynthesis.onvoiceschanged = loadVoices;
  // 兜底：手机浏览器常不触发 voiceschanged，且 getVoices() 首次返回空，
  // 用几次延迟轮询尝试拿到列表（拿得到就用，拿不到也不影响“系统默认”朗读）。
  let tries = 0;
  const poll = setInterval(() => {
    tries += 1;
    if (speechSynthesis.getVoices().length) {
      loadVoices();
      clearInterval(poll);
    } else if (tries >= 10) {
      clearInterval(poll);
    }
  }, 500);
}

// 页面关闭时清理资源
window.addEventListener('beforeunload', () => {
  stopRecording(true);
  disconnectWebSocket();
  if (workletUrl) URL.revokeObjectURL(workletUrl);
});

log('页面就绪。先“连接服务”，再“开始录音”。');
if (window.self !== window.top) {
  log('检测到当前在内嵌预览窗口中：麦克风权限常被宿主拦截。' +
      '若“开始录音”报 Permission denied，请在系统浏览器打开 http://127.0.0.1:8080');
}
