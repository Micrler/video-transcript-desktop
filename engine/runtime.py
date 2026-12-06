"""Machine-specific paths intentionally fixed at the user's request."""
import os
import sys
from pathlib import Path

PYTHON = Path(r'C:\Software\Anaconda\envs\video_llm_sum\python.exe')
MODEL = Path(r'C:\Users\heiba\Documents\deepseek-harness\default-workspace\.tools\models\large-v3')
TINY_MODEL = Path(r'C:\Users\heiba\.cache\huggingface\hub\models--Systran--faster-whisper-tiny\snapshots\d90ca5fe260221311c53c58e660288d3deb8d356')
MODELS = {'tiny': TINY_MODEL, 'large-v3': MODEL}
NODE = Path(r'C:\Software\DSH\resources\runtime\primary-runtime\dependencies\node\bin\node.exe')
FFMPEG = Path(r'C:\Software\ffmpeg-6.0-full_build\bin\ffmpeg.exe')
DLL_DIR = PYTHON.parent / 'Library' / 'bin'
_DLL_HANDLES = []


def worker_env():
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUTF8'] = '1'
    env['HF_HUB_OFFLINE'] = '1'
    env['TRANSFORMERS_OFFLINE'] = '1'
    env['PATH'] = str(DLL_DIR) + os.pathsep + str(FFMPEG.parent) + os.pathsep + env.get('PATH', '')
    return env


def prepare_dlls():
    if sys.platform == 'win32' and DLL_DIR.is_dir():
        os.environ['PATH'] = str(DLL_DIR) + os.pathsep + os.environ.get('PATH', '')
        _DLL_HANDLES.append(os.add_dll_directory(str(DLL_DIR)))
