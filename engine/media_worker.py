"""One bounded media operation per process. Never installs or loads ASR."""
import json
import sys
from pathlib import Path

from pipeline import parse_subtitle
from runtime import NODE
from youtube_support import douyin_cookies, youtube_cookies

VENDOR = Path(__file__).resolve().parents[1] / 'vendor'


def emit(ok, result=None, error=None):
    print(json.dumps(dict(video_digest=1, ok=ok, result=result, error=error), ensure_ascii=False), flush=True)


class Logger:
    def __init__(self):
        self.warnings = []

    def debug(self, msg): pass
    def info(self, msg): print(msg, file=sys.stderr, flush=True)
    def warning(self, msg):
        self.warnings.append(msg)
        print(msg, file=sys.stderr, flush=True)
    def error(self, msg): print(msg, file=sys.stderr, flush=True)


def base_options(op):
    return dict(quiet=True, no_warnings=False, logger=Logger(), noplaylist=True,
                socket_timeout=10, retries=1, fragment_retries=1, extractor_retries=1,
                skip_download=True, cachedir=False, listsubtitles=(op == 'inspect'))


def main(request):
    if (VENDOR / 'yt_dlp').is_dir():
        sys.path.insert(0, str(VENDOR))
    import yt_dlp
    op = request['op']
    opts = base_options(op)
    if request.get('youtube'):
        if NODE.is_file():
            opts['js_runtimes'] = {'node': {'path': str(NODE)}}
        opts['extractor_args'] = {'youtube': {'skip': ['translated_subs']}}
        if op == 'inspect':
            opts['ignore_no_formats_error'] = True
        if request.get('cookies'):
            opts['cookiefile'] = youtube_cookies(request['cookies'])
    elif request.get('douyin'):
        opts['http_headers'] = {'Referer': 'https://www.douyin.com/'}
        if request.get('cookies'):
            opts['cookiefile'] = douyin_cookies(request['cookies'])
    elif request.get('cookies'):
        opts['cookiefile'] = request['cookies']
    if op == 'subtitle':
        track = request['track']
        if track.get('data'):
            text = track['data']
        else:
            from yt_dlp.networking import Request
            headers = dict(request.get('headers') or {})
            headers.update(track.get('http_headers') or {})
            with yt_dlp.YoutubeDL(opts) as ydl:
                with ydl.urlopen(Request(track['url'], headers=headers)) as response:
                    raw = response.read(10 * 1024 * 1024 + 1)
                    if len(raw) > 10 * 1024 * 1024: raise ValueError('字幕超过10MB上限')
                    text = raw.decode('utf-8-sig')
        return parse_subtitle(text, track.get('ext', 'vtt'))
    if op == 'audio':
        opts.update(skip_download=False, format=request['format_id'], overwrites=True,
                    outtmpl=str(Path(request['job']) / 'audio.%(ext)s'),
                    progress_hooks=[lambda data: print(json.dumps(dict(stage='audio_download',
                        status=data['status'], downloaded=data.get('downloaded_bytes'),
                        total=data.get('total_bytes') or data.get('total_bytes_estimate'))), file=sys.stderr, flush=True)])
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(request['url'], download=(op == 'audio'))
        if info.get('_type') in ('playlist', 'multi_video'):
            raise ValueError('请提供单集/分P地址，不处理整个播放列表')
        if op == 'audio':
            path = Path(ydl.prepare_filename(info))
            if not path.is_file() or path.stat().st_size == 0: raise ValueError('未生成有效音频文件')
            return str(path.resolve())
        metadata = ydl.sanitize_info({key: info.get(key) for key in (
            'id', 'title', 'duration', 'language', 'subtitles', 'automatic_captions', 'formats', 'http_headers')})
        metadata['media_warnings'] = opts['logger'].warnings
        return metadata


if __name__ == '__main__':
    try: emit(True, main(json.loads(sys.stdin.readline())))
    except Exception as exc: emit(False, error=f'{type(exc).__name__}: {exc}；不会自动安装依赖。')
