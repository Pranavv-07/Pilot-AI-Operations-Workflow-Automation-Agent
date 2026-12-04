import json
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from threading import BoundedSemaphore

from .agent import groq_client
from .db import Problem

AUDIO_LIMIT = 8 * 1024 * 1024
SECONDS = 60
LANGUAGES = {"en":"en-IN","te":"te-IN","hi":"hi-IN"}
LOCAL_CAPACITY = BoundedSemaphore(1)


def transcribe(settings, audio, language):
    if language not in LANGUAGES:
        raise Problem("Choose English, Telugu or Hindi.")
    if not audio or len(audio)>AUDIO_LIMIT:
        raise Problem("Choose an audio recording under 8 MB.")
    providers = settings.providers
    if not settings.voice_ready:
        raise Problem("Voice input needs the local Whisper model or a configured speech provider. For now, type your order.",503)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise Problem("Install ffmpeg for browser and uploaded audio, or type the order.",503)
    failures = []
    with tempfile.TemporaryDirectory(prefix="printpilot-audio-") as tmp:
        incoming, wav = Path(tmp)/"incoming", Path(tmp)/"voice.wav"
        incoming.write_bytes(audio)
        try:
            subprocess.run([ffmpeg,"-nostdin","-hide_banner","-loglevel","error","-protocol_whitelist","file,pipe",
                            "-format_whitelist","matroska,webm,ogg,wav,mp3,mov,flac,aac,mpeg","-i",str(incoming),
                            "-map","0:a:0","-vn","-ac","1","-ar","16000","-c:a","pcm_s16le","-t",str(SECONDS+1),str(wav)],
                           check=True,timeout=15,capture_output=True)
            with wave.open(str(wav),"rb") as stream:
                seconds = stream.getnframes()/stream.getframerate()
            if not 0.2 <= seconds <= SECONDS:
                raise Problem("Record between 0.2 and 60 seconds.")
        except (subprocess.SubprocessError,OSError,wave.Error) as exc:
            raise Problem("Audio could not be decoded. Use WebM, OGG, WAV, MP3 or M4A.") from exc
        if providers["groq"]:
            try:
                with groq_client(settings) as client, wav.open("rb") as stream:
                    result = client.audio.transcriptions.create(file=stream,model="whisper-large-v3-turbo",language=language,temperature=0)
                if result.text.strip():
                    return {"text":result.text.strip(),"provider":"Groq Whisper","fallback":False}
            except Exception:
                failures.append("Groq Whisper")
        if providers["cloud_stt"]:
            try:
                from google.cloud import speech
                if settings.google_application_credentials:
                    client = speech.SpeechClient.from_service_account_file(str(settings.google_application_credentials))
                else:
                    client = speech.SpeechClient()
                with client:
                    result = client.recognize(config=speech.RecognitionConfig(encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
                             sample_rate_hertz=16000,language_code=LANGUAGES[language]), audio=speech.RecognitionAudio(content=wav.read_bytes()),
                             timeout=12,retry=None)
                text = " ".join(part.alternatives[0].transcript for part in result.results if part.alternatives).strip()
                if text:
                    return {"text":text,"provider":"Google Cloud Speech-to-Text","fallback":providers["groq"]}
            except Exception:
                failures.append("Google Cloud Speech-to-Text")
        if providers["local_stt"]:
            if not LOCAL_CAPACITY.acquire(timeout=2):
                raise Problem("Local voice recognition is busy. Wait a moment then try again.",429)
            try:
                completed = subprocess.run(
                    [sys.executable,"-m","printpilot.local_speech",str(settings.offline_speech_model.resolve()),str(wav),language],
                    check=True,timeout=55,capture_output=True,text=True)
                text = json.loads(completed.stdout)["text"].strip()
                if any(char.isalnum() for char in text):
                    return {"text":text,"provider":"Local Whisper","fallback":providers["groq"] or providers["cloud_stt"]}
            except (subprocess.SubprocessError,OSError,KeyError,ValueError):
                failures.append("Local Whisper")
            finally:
                LOCAL_CAPACITY.release()
        if providers["web_stt"]:
            try:
                import speech_recognition as sr
                recognizer = sr.Recognizer()
                recognizer.operation_timeout = 10
                with sr.AudioFile(str(wav)) as source:
                    chunk = recognizer.record(source)
                result = recognizer.recognize_google(chunk,language=LANGUAGES[language]).strip()
                if result:
                    return {"text":result,"provider":"Google speech recognition","fallback":providers["groq"] or providers["cloud_stt"] or providers["local_stt"]}
            except Exception:
                failures.append("Google speech recognition")
    problem = f"Recognition failed with {', '.join(failures)}." if failures else "No clear speech was recognized."
    raise Problem(problem+" Check provider credentials and connectivity, try a clearer recording, or type the order.",502)
