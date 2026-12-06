"""Self-contained transcript and chat sessions stored as atomic JSON files."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile

import app_core

MAX_MESSAGES = 200
SESSION_FIELDS = ('version', 'id', 'created_at', 'updated_at', 'video', 'transcript', 'messages', 'analysis', 'chat_issue')


def _now():
    return datetime.now(timezone.utc).isoformat()


def session_key(link, model):
    return hashlib.sha256(f'{link}|{model}'.encode()).hexdigest()[:16]


def dir_for(data_dir):
    return Path(data_dir) / 'sessions'


def new_session(key, video: dict, transcript: dict):
    now = _now()
    return {'version': 1, 'id': key, 'created_at': now, 'updated_at': now,
            'video': deepcopy(video), 'transcript': deepcopy(transcript), 'messages': []}


def _valid_number(value):
    # Rendering converts timestamps to float; reject integers too large for that.
    if type(value) is int:
        return abs(value) <= sys.float_info.max
    return type(value) is float and math.isfinite(value)


def _valid_range(value):
    return (isinstance(value, dict)
            and all(_valid_number(value.get(name))
                    for name in ('start', 'end')))


def _valid_session(session):
    if not isinstance(session, dict):
        return False
    if not (type(session.get('version')) is int
            and all(isinstance(session.get(name), str) for name in ('id', 'created_at', 'updated_at'))
            and isinstance(session.get('video'), dict)
            and isinstance(session.get('transcript'), dict)
            and isinstance(session.get('messages'), list)):
        return False
    video = session['video']
    if not all(isinstance(video.get(name), str) for name in
               ('title', 'link', 'model', 'source', 'extracted_at', 'fingerprint')):
        return False
    if not _valid_number(video.get('duration')) or video['duration'] < 0:
        return False
    if 'chat_issue' in session and not isinstance(session['chat_issue'], str):
        return False
    if 'analysis' in session:
        analysis = session['analysis']
        if not isinstance(analysis, dict) or not isinstance(analysis.get('text'), str):
            return False
        if not isinstance(analysis.get('fingerprint'), str):
            return False
    transcript = session['transcript']
    if not all(isinstance(transcript.get(name), str) for name in ('title', 'status')):
        return False
    if not all(isinstance(transcript.get(name), list)
               for name in ('segments', 'failed_ranges', 'suspected_ranges')):
        return False
    if not all(_valid_range(segment) and isinstance(segment.get('text'), str)
               for segment in transcript['segments']):
        return False
    if not all(_valid_range(gap) and ('reason' not in gap or isinstance(gap['reason'], str))
               for gap in transcript['failed_ranges']):
        return False
    if not all(_valid_range(value) for value in transcript['suspected_ranges']):
        return False
    return all(isinstance(message, dict)
               and message.get('role') in ('user', 'assistant', 'system', 'error')
               and all(isinstance(message.get(name), str) for name in ('role', 'content', 'created_at'))
               for message in session['messages'])


def load_session(path):
    try:
        session = json.loads(Path(path).read_text(encoding='utf-8'))
        if not _valid_session(session):
            return None
        return session
    except Exception:
        # A damaged session must never interrupt opening or listing other files.
        return None


def save_session(path, session):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    session['messages'] = session['messages'][-MAX_MESSAGES:]
    stored = {name: session[name] for name in SESSION_FIELDS if name in session}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name + '.', suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(stored, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def list_sessions(dir_path):
    sessions = [session for path in Path(dir_path).glob('*.json')
                if (session := load_session(path)) is not None]
    ordered = sorted(sessions, key=lambda session: session['updated_at'], reverse=True)
    unique = {}
    for session in ordered:
        unique.setdefault(session['id'], session)
    return list(unique.values())


def delete_session(path):
    Path(path).unlink(missing_ok=True)


def append_message(session, role, content, now=None):
    timestamp = _now() if now is None else now
    session['messages'].append({'role': role, 'content': content, 'created_at': timestamp})
    session['messages'] = session['messages'][-MAX_MESSAGES:]
    session['updated_at'] = timestamp


def render_text(session):
    transcript = session['transcript']
    raw = {name: transcript[name] for name in ('title', 'status', 'segments', 'failed_ranges')}
    report = {'suspected_hallucination_ranges': transcript.get('suspected_ranges', [])}
    return app_core.display_text(raw, report)
