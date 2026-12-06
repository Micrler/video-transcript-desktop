"""Desktop controller; extraction remains in the existing deterministic engine."""
import json
import hashlib
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'engine'))
from runtime import MODELS, PYTHON, worker_env
from youtube_support import (
    cookie_platforms, cookie_platforms_text, cookie_text_for_platform, douyin_cookies,
    is_douyin, is_youtube, youtube_cookies,
)

MODEL_LABELS = {'快速 · tiny': 'tiny', '准确 · large-v3': 'large-v3'}


def transcript_fingerprint(raw, report):
    """Identify transcript content, timing, gaps and completion status without I/O."""
    content = '\n'.join(f'{s["start"]}|{s["end"]}|{s["text"]}' for s in raw['segments'])
    content += '|' + json.dumps(raw.get('failed_ranges', []), ensure_ascii=False, sort_keys=True)
    content += '|' + json.dumps(report.get('suspected_hallucination_ranges', []), ensure_ascii=False, sort_keys=True)
    content += '|' + str(raw['status'])
    return hashlib.sha256(content.encode('utf-8')).hexdigest()[:16]


def parse_link(value):
    match = re.search(r'https?://[^\s<>"\u3000]+', value.strip(), re.I)
    link = match.group(0).rstrip('。，、；;！!？?）)]】}“”\'') if match else ''
    parsed = urlsplit(link)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('请粘贴完整的视频链接（以 https:// 或 http:// 开头）。')
    return parsed.scheme.lower() + link[link.index(':'):]


def input_language(link):
    return 'auto' if is_youtube(link) else 'zh'


def credential_platform(link):
    if is_youtube(link): return 'youtube'
    if is_douyin(link): return 'douyin'
    return None


COOKIE_PLATFORM_NAMES = {'youtube': 'YouTube', 'douyin': '抖音'}
CREDENTIAL_TEXT_LIMIT = 2 * 1024 * 1024


def cookie_state_label(cookies):
    shown = '、'.join(COOKIE_PLATFORM_NAMES[name] for name in ('youtube', 'douyin') if name in cookies)
    return f'已登录（{shown}）' if shown else ''


def load_cookie_files(path):
    """Read remembered per-platform cookie file paths; drop entries whose file no longer exists."""
    try:
        saved = json.loads(Path(path).read_text(encoding='utf-8')).get('cookie_files', {})
    except (OSError, ValueError):
        return {}
    if not isinstance(saved, dict):
        return {}
    return {name: Path(value) for name, value in saved.items()
            if name in COOKIE_PLATFORM_NAMES and isinstance(value, str) and Path(value).is_file()}


def save_cookie_files(path, cookies):
    """Persist only the chosen file paths, never cookie contents."""
    target = Path(path); target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + '.tmp')
    temp.write_text(json.dumps({'cookie_files': {name: str(value) for name, value in cookies.items()}},
                               ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, target)


def import_credential_text(data_dir, text):
    """Copy only supported platform cookies into app-managed files and return their paths."""
    if len(text.encode('utf-8')) > CREDENTIAL_TEXT_LIMIT:
        raise ValueError('请使用小于 2 MB 的 cookies.txt 文件。')
    platforms = cookie_platforms_text(text)
    folder = Path(data_dir) / 'credentials'
    folder.mkdir(parents=True, exist_ok=True)
    imported = {}
    for name in platforms:
        target = folder / f'{name}.txt'
        temp = target.with_suffix(target.suffix + '.tmp')
        temp.write_text(cookie_text_for_platform(text, name), encoding='utf-8')
        os.replace(temp, target)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        imported[name] = target
    return imported


def import_credential_file(data_dir, source):
    """Import an exported file, or clipboard text that contains a file path."""
    source = str(source).strip()
    try:
        candidate = Path(source.strip('"'))
        exists = candidate.is_file()
    except (OSError, ValueError):
        exists = False
    if exists:
        data = candidate.read_bytes()
        if len(data) > CREDENTIAL_TEXT_LIMIT:
            raise ValueError('请使用小于 2 MB 的 cookies.txt 文件。')
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            raise ValueError('cookies.txt 不是 UTF-8 文本，请重新导出。') from None
        return import_credential_text(data_dir, text)
    return import_credential_text(data_dir, source)


def build_command(link, output, cache, allow_audio, model='tiny', cookies=None):
    command = [str(PYTHON), '-u', str(ROOT/'engine'/'extract.py'), link,
               '--lang', input_language(link), '--model', model, '-o', str(output), '--cache-dir', str(cache)]
    if allow_audio: command.append('--allow-audio-download')
    if cookies and (is_youtube(link) or is_douyin(link)): command.extend(['--cookies', str(cookies)])
    return command


def stamp(value):
    value=int(value); return f'{value//60:02d}:{value%60:02d}'


def display_rows(raw, report):
    suspect = {(r['start'], r['end']) for r in report.get('suspected_hallucination_ranges', [])}
    rows = [{'start': float(row['start']), 'end': float(row['end']),
             'text': '〔此区间识别结果需核对〕' if (row['start'], row['end']) in suspect else row['text'].strip(),
             'gap': False} for row in raw.get('segments', [])]
    rows.extend({'start': float(gap['start']), 'end': float(gap['end']),
                 'text': gap.get('reason', '原因未知'), 'gap': True}
                for gap in raw.get('failed_ranges', []))
    return rows


def display_text(raw, report):
    rows = display_rows(raw, report)
    lines=[]
    if raw.get('title'): lines += [str(raw['title']), '']
    if raw.get('status') == 'partial':
        lines += ['【部分文字稿】以下区间未能完成：']
        for gap in rows:
            if gap['gap']:
                lines.append(f"缺失 [{stamp(gap['start'])} - {stamp(gap['end'])}]")
        lines.append('')
    for row in rows:
        if not row['gap']:
            lines += [f"[{stamp(row['start'])} - {stamp(row['end'])}] {row['text']}", '']
    return '\n'.join(lines).strip()


def audio_question(plan):
    size=plan.get('estimated_audio_bytes')
    amount=f"约 {size/1048576:.1f} MB" if size else '大小暂时未知'
    if plan.get('downloads_video'):
        return (f'没有找到可用字幕。\n\n该平台未提供纯音频轨，需要下载体积最小的视频文件（{amount}），'
                f'只提取其中的声音用于本地模型转写。\n不会下载模型或安装软件。\n\n是否继续？')
    return f'没有找到可用字幕。\n\n需要下载音频（{amount}），再用已有本地模型转写。\n不会下载视频画面、模型或安装软件。\n\n是否继续？'


class JobRunner:
    def __init__(self, events, log):
        self.events=events; self.log=Path(log); self.process=None; self.thread=None
        self.cancelled=False

    def start(self, command):
        self.log.parent.mkdir(parents=True,exist_ok=True)
        handle=self.log.open('a',encoding='utf-8')
        try:
            self.process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=handle,
                text=True,encoding='utf-8',errors='replace',env=worker_env(),
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except BaseException:
            handle.close(); raise
        def read():
            try:
                for line in self.process.stdout:
                    try:
                        data=json.loads(line)
                        if isinstance(data,dict) and data.get('stage'):self.events.put(('progress',data))
                    except ValueError:
                        handle.write(line);handle.flush()
            finally:
                self.process.stdout.close()
                try:
                    handle.close()
                finally:
                    self.events.put(('finished',self.process.wait()))
        self.thread=threading.Thread(target=read,daemon=True);self.thread.start()
        return self.process.pid

    def cancel(self):
        self.cancelled=True
        if self.process is not None and self.process.poll() is None:
            if os.name=='nt':
                try:
                    subprocess.run(['taskkill','/PID',str(self.process.pid),'/T','/F'],
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                except (OSError, subprocess.TimeoutExpired):pass
            if self.process.poll() is None:self.process.kill()
            self.process.wait(timeout=5)


def cleanup_own_lock(cache, link, pid, model='tiny'):
    from pipeline import job_key
    lock=Path(cache)/job_key(link,input_language(link),MODELS[model])/'running.lock'
    try:
        if lock.read_text().strip()==str(pid):lock.unlink()
    except FileNotFoundError:pass


def cleanup_finished_jobs(cache):
    """Drop leftover audio of finished jobs; text, reports, resume data and running jobs stay."""
    from pipeline import cleanup_job_audio
    cache=Path(cache)
    if not cache.is_dir(): return 0
    removed=0
    for job in cache.iterdir():
        if not job.is_dir() or (job/'running.lock').exists(): continue
        try:
            status=json.loads((job/'result.json').read_text(encoding='utf-8')).get('status')
        except (OSError, ValueError):
            continue
        if status=='complete': removed+=cleanup_job_audio(job)
    return removed
