"""Single entry point; always uses the user's existing ASR environment."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from runtime import MODELS, PYTHON, worker_env
from youtube_support import needs_douyin_login, needs_youtube_login


def main():
    if Path(sys.executable).resolve() != PYTHON.resolve():
        if not PYTHON.is_file():
            print(f'固定Python路径不存在: {PYTHON}；停止，不安装。', file=sys.stderr); return 1
        return subprocess.call([str(PYTHON), '-u', str(Path(__file__).resolve()), *sys.argv[1:]],
                               env=worker_env())
    from pipeline import PipelineError, run
    parser = argparse.ArgumentParser(description='代码规则提取文稿：AI字幕优先、本地GPU转写、禁止模型下载/安装')
    parser.add_argument('input', help='视频URL、本地音视频、txt/md文稿')
    parser.add_argument('-o', '--out', default='transcript.md')
    parser.add_argument('--lang', default='zh')
    parser.add_argument('--model', choices=MODELS, default='large-v3')
    parser.add_argument('--allow-audio-download', action='store_true', help='仅在用户已授权音频下载时使用')
    parser.add_argument('--cookies', type=Path, help='用户明确提供的Netscape cookie文件（仅YouTube/抖音会做域名过滤）；不自动读取浏览器')
    parser.add_argument('--refresh', action='store_true')
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--asr-budget', type=float, default=600, help='总转写时间预算秒，默认600')
    args = parser.parse_args()
    if not 0 < args.asr_budget <= 3600: parser.error('--asr-budget 必须在0–3600秒之间')
    try:
        result = run(args.input, Path(args.out), args.lang, args.allow_audio_download,
                     args.refresh, args.cookies, args.cache_dir, args.asr_budget, model=MODELS[args.model])
        return 0 if result['status'] == 'complete' else 3 if result['status'] == 'needs_audio_permission' else 2
    except (PipelineError, OSError, ValueError) as exc:
        message = str(exc)
        print(json.dumps(dict(stage='stopped', error=message,
                              youtube_login_required=needs_youtube_login(args.input, message),
                              douyin_login_required=needs_douyin_login(args.input, message)),
                         ensure_ascii=False), flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
