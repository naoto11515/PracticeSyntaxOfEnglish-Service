// [common] question screen element
const questionForm = document.getElementById("questionForm");
const submitButton = document.getElementById("submitButton");

// [specific] question screen element
const modal = document.getElementById("modal");
const resultMessage = document.getElementById("result-message");
const correctAnswer = document.getElementById("correct-answer");
const explanationMessage = document.getElementById("explanation-message");
const nextButton = document.getElementById("next-button");
const hint = document.getElementById("hint");

submitButton.addEventListener("click", () => {
  questionForm.classList.add("was-validated");
});

questionForm.addEventListener("submit", async (event) => {

  event.preventDefault();
  
  if (!questionForm.checkValidity()) {
    return; 
  }
  
  document.body.setAttribute('inert', 'true');
  const formData = new FormData(questionForm);

  try{
    const response = await fetch("/answer", {
      method: "POST",
      body: formData
    });

    const result = await response.json();

    nextButton.dataset.finished = result.finished;

    if (result.finished) {
      nextButton.textContent = "結果を見る";
    } else {
      nextButton.textContent = "次へ進む";
    }
    // Display the result message
    resultMessage.textContent = result.result;
    correctAnswer.textContent = result.correct_answer;
    explanationMessage.textContent = result.explanation;

    // Show the modal
    modal.style.display = "block";
  } catch(error){
    alert("通信エラーが発生しました。");
  } finally{
    document.body.removeAttribute('inert');
  }
});

function goToNext() {
  if (nextButton.dataset.finished === "true") {
    window.location.href = "/result";
  } else {
    window.location.href = "/question";
  }
}

function toggeleText() {
  const visible = hint.classList.toggle("is-visible");
  document.getElementById("displayButton").textContent = visible ? "hide hint" : "display hint";
}

// [specific] voice input
//   1st choice: browser speech recognition (Web Speech API, Chrome / Edge / Safari)
//   fallback  : record audio in the browser -> POST /transcribe -> Gemini
const answerInput = document.getElementById("answer");
const voiceButton = document.getElementById("voiceButton");
const voiceStatus = document.getElementById("voiceStatus");
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const canRecord = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
const MAX_RECORD_MS = 30000;

let useServerTranscribe = !SpeechRecognition;
let busy = false;          // listening / recording / transcribing
let baseText = "";
let recognition = null;
let mediaRecorder = null;
let recordTimer = null;

if (!window.isSecureContext) {
  // Browsers only allow the microphone on https:// or localhost
  voiceButton.disabled = true;
  voiceStatus.textContent = "音声入力は https:// か localhost でアクセスした場合のみ使えます。";
} else if (!SpeechRecognition && !canRecord) {
  voiceButton.disabled = true;
  voiceStatus.textContent = "このブラウザは音声入力に対応していません。";
}

function setListening(on, message) {
  busy = on;
  voiceButton.classList.toggle("is-listening", on);
  voiceStatus.textContent = message || "";
}

function putTranscript(text) {
  answerInput.value = (baseText ? baseText + " " : "") + text.trim();
}

voiceButton.addEventListener("click", () => {
  if (busy) {
    if (recognition) recognition.stop();
    if (mediaRecorder && mediaRecorder.state === "recording") mediaRecorder.stop();
    return;
  }
  baseText = answerInput.value.trim();
  if (useServerTranscribe) {
    startRecording();
  } else {
    startRecognition();
  }
});

// ---- 1st choice: Web Speech API ----
function startRecognition() {
  recognition = new SpeechRecognition();
  recognition.lang = "en-US";
  recognition.interimResults = true;
  recognition.continuous = false;
  let failed = false;

  recognition.addEventListener("start", () => {
    setListening(true, "聞き取り中… (もう一度押すと停止)");
  });

  recognition.addEventListener("result", (event) => {
    let transcript = "";
    for (let i = 0; i < event.results.length; i++) {
      transcript += event.results[i][0].transcript;
    }
    putTranscript(transcript);
  });

  recognition.addEventListener("error", (event) => {
    failed = true;
    if ((event.error === "network" || event.error === "service-not-allowed") && canRecord) {
      // The browser has no usable speech service -> switch to server-side transcription
      useServerTranscribe = true;
      voiceStatus.textContent = "ブラウザの音声認識が使えないため、サーバー側の認識に切り替えます…";
      return;
    }
    const messages = {
      "not-allowed": "マイクの使用が許可されていません。",
      "no-speech": "音声が検出されませんでした。",
      "audio-capture": "マイクが見つかりません。",
      "network": "音声認識サービスに接続できません。",
    };
    voiceStatus.textContent = messages[event.error] || `音声入力エラー: ${event.error}`;
  });

  recognition.addEventListener("end", () => {
    const switchToServer = failed && useServerTranscribe;
    busy = false;
    voiceButton.classList.remove("is-listening");
    recognition = null;
    if (!failed) voiceStatus.textContent = "";
    if (switchToServer) {
      startRecording();
    } else {
      answerInput.focus();
    }
  });

  try {
    recognition.start();
  } catch (e) {
    recognition = null;
    if (canRecord) {
      useServerTranscribe = true;
      startRecording();
    } else {
      voiceStatus.textContent = `音声入力を開始できませんでした: ${e.message || e}`;
    }
  }
}

// ---- fallback: record -> /transcribe (Gemini) ----
async function startRecording() {
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (e) {
    voiceStatus.textContent = "マイクの使用が許可されていません。";
    return;
  }

  const chunks = [];
  mediaRecorder = new MediaRecorder(stream);
  mediaRecorder.addEventListener("dataavailable", (e) => {
    if (e.data.size > 0) chunks.push(e.data);
  });
  mediaRecorder.addEventListener("stop", async () => {
    clearTimeout(recordTimer);
    stream.getTracks().forEach((t) => t.stop());
    const recordedType = mediaRecorder.mimeType;
    mediaRecorder = null;
    setListening(true, "文字に変換中…");
    voiceButton.disabled = true;
    try {
      const wav = await toWav16kMono(new Blob(chunks, { type: recordedType }));
      const text = await sendForTranscription(wav);
      if (text) {
        putTranscript(text);
        voiceStatus.textContent = "";
      } else {
        voiceStatus.textContent = "音声が検出されませんでした。";
      }
    } catch (e) {
      voiceStatus.textContent = "音声の文字起こしに失敗しました。";
    } finally {
      busy = false;
      voiceButton.classList.remove("is-listening");
      voiceButton.disabled = false;
      answerInput.focus();
    }
  });

  mediaRecorder.start();
  setListening(true, "録音中… 話し終わったらもう一度押してください");
  recordTimer = setTimeout(() => {
    if (mediaRecorder && mediaRecorder.state === "recording") mediaRecorder.stop();
  }, MAX_RECORD_MS);
}

async function sendForTranscription(wavBlob) {
  const formData = new FormData();
  formData.append("sessionId", document.getElementById("sessionId").value);
  formData.append("audio", wavBlob, "answer.wav");
  const response = await fetch("/transcribe", { method: "POST", body: formData });
  if (!response.ok) throw new Error(`transcribe ${response.status}`);
  const result = await response.json();
  return result.text || "";
}

// Re-encode the recording (webm/ogg/mp4) as 16kHz mono 16-bit WAV, a format Gemini accepts
async function toWav16kMono(blob) {
  const SAMPLE_RATE = 16000;
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const ctx = new AudioCtx();
  let decoded;
  try {
    decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
  } finally {
    ctx.close();
  }

  const length = Math.ceil(decoded.duration * SAMPLE_RATE);
  const offline = new OfflineAudioContext(1, length, SAMPLE_RATE);
  const source = offline.createBufferSource();
  source.buffer = decoded;
  source.connect(offline.destination);
  source.start();
  const samples = (await offline.startRendering()).getChannelData(0);

  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeStr = (offset, s) => { for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i)); };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);              // PCM
  view.setUint16(22, 1, true);              // mono
  view.setUint32(24, SAMPLE_RATE, true);
  view.setUint32(28, SAMPLE_RATE * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}
