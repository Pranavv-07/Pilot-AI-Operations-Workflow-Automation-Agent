"""Single-request Whisper worker for bounded, isolated CPU inference."""

import json
import sys
from pathlib import Path


def main():
    from pywhispercpp.model import Model

    model_path, audio, language = sys.argv[1:]
    if language not in ("en","te","hi") or not Path(model_path).is_file() or not Path(audio).is_file():
        raise SystemExit("Missing local model or audio.")
    model = Model(model_path,n_threads=4,print_progress=False,print_realtime=False,print_timestamps=False,
                  redirect_whispercpp_logs_to=None,context_params={"use_gpu":False})
    segments = model.transcribe(audio,language=language,translate=False,suppress_nst=True)
    text = " ".join(segment.text.strip() for segment in segments).strip()
    print(json.dumps({"text":text},ensure_ascii=False))


if __name__=="__main__":
    main()
