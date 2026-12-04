"use strict";

function voiceMarkup() {
  return `<details class="voice"><summary>Voice input</summary>
    <div class="voice-controls"><label>Language<select id="language">
      <option value="en">English</option><option value="te">Telugu</option><option value="hi">Hindi</option>
    </select></label><div class="actions">
      <button class="secondary" type="button" id="record">Record</button>
      <button class="secondary" type="button" id="stop">Stop</button>
      <button class="secondary" type="button" id="voice-cancel">Cancel</button>
    </div></div>
    <label class="spaced">Upload audio<input id="audio-file" type="file" accept="audio/*,.webm,.ogg,.m4a,.wav,.mp3"></label>
    <p class="muted" id="voice-state" role="status">Up to 60 seconds and 8 MB. Check the transcript before you submit it.</p></details>`;
}

function bindVoice({endpoint, csrf, signIn, available}) {
  const $ = selector => document.querySelector(selector);
  const recorderState = {};
  const record=$("#record"),stop=$("#stop"),cancel=$("#voice-cancel"),upload=$("#audio-file"),state=$("#voice-state");
  stop.disabled=true;cancel.disabled=true;
  if (!available) {
    record.disabled=true;upload.disabled=true;
    state.textContent="Voice recognition is unavailable. Type your order or ask the business to enable speech.";
    return;
  }
  function tracks() {
    if(recorderState.timer)clearTimeout(recorderState.timer);
    recorderState.stream?.getTracks().forEach(track=>track.stop());
    recorderState.stream=null;
  }
  function audioState(message){state.textContent=message;}
  async function process(file,name){
    if(file.size>8*1024*1024)throw new Error("Choose audio under 8 MB.");
    const form=new FormData();
    form.append("file",file,name);form.append("language",$("#language").value);
    recorderState.transcription=new AbortController();
    const active=recorderState.transcription;
    record.disabled=true;upload.disabled=true;cancel.disabled=false;audioState("Processing audio…");
    try {
      const response=await fetch(endpoint,{method:"POST",headers:{"X-CSRF-Token":csrf},body:form,signal:active.signal});
      if(response.status===401){location.assign(signIn);return;}
      const payload=await response.json();
      if(!response.ok)throw new Error(payload.detail||"Recognition failed.");
      $("#message").value=payload.text.slice(0,4500);
      $("#message").focus();
      audioState(`Transcript ready via ${payload.provider}${payload.fallback?" (fallback)":""}. Review it before processing.`);
    } catch(error) {
      if(error.name!=="AbortError")audioState(error.message);
    } finally {
      if(recorderState.transcription===active){recorderState.transcription=null;record.disabled=false;upload.disabled=false;cancel.disabled=true;}
    }
  }
  record.addEventListener("click",async ()=>{
    if(!window.MediaRecorder || !navigator.mediaDevices?.getUserMedia){audioState("Recording requires localhost or HTTPS and a supported browser. You can upload audio or type.");return;}
    record.disabled=true;cancel.disabled=false;recorderState.discardAudio=false;
    audioState("Waiting for microphone permission…");
    try {
      recorderState.stream=await navigator.mediaDevices.getUserMedia({audio:true});
      if(recorderState.discardAudio){tracks();record.disabled=false;return;}
      const recorder=new MediaRecorder(recorderState.stream);
      recorderState.recorder=recorder;
      const chunks=[];
      recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};
      recorder.onerror=()=>{recorderState.discardAudio=true;tracks();stop.disabled=true;cancel.disabled=true;record.disabled=false;audioState("Recording failed. Check the microphone or upload audio.");};
      recorder.onstop=async ()=>{
        tracks();stop.disabled=true;recorderState.recorder=null;
        record.disabled=false;upload.disabled=false;cancel.disabled=true;
        if(recorderState.discardAudio){audioState("Recording cancelled.");return;}
        audioState("Recording stopped.");
        const type=recorder.mimeType||"audio/webm";
        const ext=type.includes("mp4")?"m4a":type.includes("ogg")?"ogg":"webm";
        try {await process(new Blob(chunks,{type}),`recording.${ext}`);} catch(error){audioState(error.message);}
      };
      recorder.start(250);stop.disabled=false;upload.disabled=true;
      audioState("Recording… up to 60 seconds.");
      recorderState.timer=setTimeout(()=>{if(recorder.state==="recording")recorder.stop();},59000);
    } catch(error) {
      tracks();record.disabled=false;cancel.disabled=true;
      audioState(error.name==="NotAllowedError"?"Microphone permission was denied. Enable it in your browser or upload audio.":"No microphone available. Upload audio or type the order.");
    }
  });
  stop.addEventListener("click",()=>{if(recorderState.recorder?.state==="recording"){recorderState.recorder.stop();tracks();audioState("Recording stopped.");}});
  cancel.addEventListener("click",()=>{
    recorderState.discardAudio=true;recorderState.transcription?.abort();
    if(recorderState.recorder?.state==="recording")recorderState.recorder.stop();
    tracks();stop.disabled=true;cancel.disabled=true;record.disabled=false;upload.disabled=false;
    audioState("Voice input cancelled.");
  });
  upload.addEventListener("change",async ()=>{
    const file=upload.files[0];
    if(file){try{await process(file,file.name);}catch(error){audioState(error.message);}finally{upload.value="";}}
  });
  window.addEventListener("pagehide",()=>{recorderState.discardAudio=true;recorderState.transcription?.abort();if(recorderState.recorder?.state==="recording")recorderState.recorder.stop();tracks();});
}
