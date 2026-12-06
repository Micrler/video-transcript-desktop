"""Persistent, killable GPU-first worker, fixed local model only."""
import json
import sys
import wave
from pathlib import Path

from runtime import MODEL, prepare_dlls
from pipeline import ASR_OPTIONS, choose_device, require_model


def emit(ok, result=None, error=None):
    print(json.dumps(dict(video_digest=1, ok=ok, result=result, error=error), ensure_ascii=False), flush=True)


def serve(wav, language, model_path=MODEL):
    require_model(model_path)
    prepare_dlls()
    import ctranslate2
    import numpy as np
    from faster_whisper import WhisperModel

    count = ctranslate2.get_cuda_device_count()
    device, compute = choose_device(count, ctranslate2.get_supported_compute_types('cuda' if count else 'cpu'))
    model = WhisperModel(str(model_path), device=device, compute_type=compute,
                         local_files_only=True, cpu_threads=8)
    with wave.open(wav, 'rb') as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, 16000):
            raise ValueError('Expected mono 16kHz PCM16 WAV')
        sr = f.getframerate()
        audio = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    emit(True, dict(device=device, compute_type=compute, model=str(model_path),
                    model_download=False, cpu_reason=None if count else '未检测到可用CUDA设备'))
    if language == 'auto':
        language = None
    for line in sys.stdin:
        try:
            req = json.loads(line)
            block = audio[int(req['start']*sr):int(req['end']*sr)]
            segments, info = model.transcribe(block, language=language, **ASR_OPTIONS)
            rows = [dict(start=s.start, end=s.end, text=s.text.strip()) for s in segments]
            if language is None and rows and info.language_probability >= 0.55:
                language = info.language
            emit(True, rows)
        except Exception as exc: emit(False, error=f'{type(exc).__name__}: {exc}')


if __name__ == '__main__':
    try: serve(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'zh',
               Path(sys.argv[3]) if len(sys.argv) > 3 else MODEL)
    except Exception as exc:
        emit(False, error=f'{type(exc).__name__}: {exc}；停止，不会下载模型、修环境或替换引擎。')
