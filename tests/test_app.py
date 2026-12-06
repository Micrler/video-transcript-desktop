import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sessions
import chat_client
import time
try:
    import app_core as core
except ImportError:
    core = None



class FakeClient:
    def __init__(self, parts, error=None, stop_after_first=False):
        self.parts, self.error, self.stop_after_first = parts, error, stop_after_first
    def stream(self, messages, on_delta=None, cancel=None):
        if self.error: raise self.error
        for part in self.parts:
            if on_delta: on_delta(part)
            if self.stop_after_first:
                cancel.wait(2)
                return dict(text=part, usage={}, stopped=True)
        return dict(text=''.join(self.parts), usage={}, stopped=False)

class AppTests(unittest.TestCase):
    def setUp(self): self.assertIsNotNone(core, 'Missing desktop application controller')

    def test_pasted_bilibili_share_text(self):
        self.assertEqual(core.parse_link('【视频标题】 https://www.bilibili.com/video/BV123/。'),
                         'https://www.bilibili.com/video/BV123/')

    def test_non_web_input_is_rejected(self):
        for value in ('', 'C:/foo.wav', 'javascript:alert(1)', 'https://'):
            with self.assertRaises(ValueError): core.parse_link(value)

    def test_uppercase_url_scheme_is_normalized(self):
        self.assertEqual(core.parse_link('HTTPS://example.com/v'),'https://example.com/v')

    def test_taskkill_timeout_still_terminates_process(self):
        import queue,subprocess
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            runner=core.JobRunner(queue.Queue(),Path(folder)/'log.txt')
            runner.start([sys.executable,'-u','-c','import time; time.sleep(30)'])
            try:
                with patch.object(core.os,'name','nt'), patch.object(core.subprocess,'run',side_effect=subprocess.TimeoutExpired('taskkill',5)):
                    runner.cancel()
                self.assertIsNotNone(runner.process.poll())
            finally:
                if runner.process.poll() is None:runner.process.kill()
                runner.thread.join(5)

    def test_document_keeps_timestamps_and_marks_gaps(self):
        raw = dict(title='示例', source='local_asr', status='partial',
                   segments=[dict(start=65,end=70,text='内容')], failed_ranges=[dict(start=0,end=30)])
        text = core.display_text(raw, {})
        self.assertIn('[01:05 - 01:10] 内容', text)
        self.assertIn('缺失', text)
        self.assertNotIn('外部数据', text)

    def test_suspicious_text_is_not_presented_as_speech(self):
        raw=dict(status='complete',segments=[dict(start=0,end=30,text='错误幻觉原文')])
        report=dict(suspected_hallucination_ranges=[dict(start=0,end=30)])
        text=core.display_text(raw,report)
        self.assertNotIn('错误幻觉原文',text)
        self.assertIn('需核对',text)

    def test_download_prompt_displays_size_and_no_model_download(self):
        text=core.audio_question(dict(estimated_audio_bytes=25*1024*1024))
        self.assertIn('25.0 MB',text)
        self.assertIn('本地模型',text)

    def test_command_uses_fixed_python_and_explicit_download_flag(self):
        args=core.build_command('https://example.com/v',Path('out.md'),Path('cache'),False)
        self.assertNotIn('--allow-audio-download',args)
        self.assertIn('video_llm_sum',args[0])
        self.assertIn('--allow-audio-download',core.build_command('https://example.com/v',Path('out.md'),Path('cache'),True))

    def test_youtube_uses_auto_language_and_selected_model(self):
        args = core.build_command('https://youtu.be/fixture', Path('out.md'), Path('cache'), False,
                                  'large-v3', Path('private.txt'))
        self.assertEqual(args[args.index('--lang') + 1], 'auto')
        self.assertEqual(args[args.index('--model') + 1], 'large-v3')
        self.assertEqual(args[args.index('--cookies') + 1], 'private.txt')
        other = core.build_command('https://youtube.com.example.com/v', Path('out.md'), Path('cache'), False,
                                   cookies=Path('private.txt'))
        self.assertNotIn('--cookies', other)

    def test_cookie_import_keeps_only_youtube_domains(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'cookies.txt'
            source = ('# Netscape HTTP Cookie File\n'
                      '#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t0\tSESSION\tfixture\n'
                      '.example.com\tTRUE\t/\tTRUE\t0\tSESSION\tother\n')
            path.write_text(source, encoding='utf-8')
            with core.youtube_cookies(path) as stream:
                self.assertIn('#HttpOnly_.youtube.com', stream.getvalue())
                self.assertNotIn('example.com', stream.getvalue())
            self.assertEqual(path.read_text(encoding='utf-8'), source)

    def test_no_formats_keeps_youtube_login_reason(self):
        import pipeline
        from youtube_support import needs_youtube_login
        class Backend:
            def inspect(self, url):
                return {'formats': [], 'media_warnings': ['Sign in to confirm you’re not a bot']}
        url = 'https://www.youtube.com/watch?v=fixture'
        with self.assertRaises(pipeline.PipelineError) as raised:
            pipeline.run_url(url, Path('cache'), 'auto', False, Backend())
        self.assertTrue(needs_youtube_login(url, str(raised.exception)))

    def test_douyin_command_uses_chinese_language_and_cookies(self):
        args=core.build_command('https://v.douyin.com/fixture/',Path('out.md'),Path('cache'),False,
                                'tiny',Path('cookies.txt'))
        self.assertEqual(args[args.index('--lang')+1],'zh')
        self.assertEqual(args[args.index('--cookies')+1],'cookies.txt')
        plain=core.build_command('https://www.douyin.com/video/123',Path('out.md'),Path('cache'),False)
        self.assertNotIn('--cookies',plain)

    def test_credential_platform_maps_known_links(self):
        self.assertEqual(core.credential_platform('https://youtu.be/fixture'),'youtube')
        self.assertEqual(core.credential_platform('https://www.douyin.com/video/123'),'douyin')
        self.assertIsNone(core.credential_platform('https://www.bilibili.com/video/BV1'))

    def test_cookie_files_roundtrip_and_drop_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder);cred=base/'credentials.json'
            youtube=base/'yt.txt';youtube.write_text('# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tS\tx\n',encoding='utf-8')
            douyin=base/'dy.txt';douyin.write_text('# Netscape HTTP Cookie File\n.douyin.com\tTRUE\t/\tTRUE\t0\tS\tx\n',encoding='utf-8')
            core.save_cookie_files(cred,{'youtube':youtube,'douyin':douyin})
            self.assertEqual(core.load_cookie_files(cred),{'youtube':youtube,'douyin':douyin})
            douyin.unlink()
            self.assertEqual(core.load_cookie_files(cred),{'youtube':youtube})
            self.assertEqual(core.load_cookie_files(base/'missing.json'),{})

    def test_douyin_cookie_import_keeps_only_douyin_domains(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'cookies.txt'
            source=('# Netscape HTTP Cookie File\n'
                    '#HttpOnly_.douyin.com\tTRUE\t/\tTRUE\t0\ts_v_web_id\tfixture\n'
                    '.example.com\tTRUE\t/\tTRUE\t0\tSESSION\tother\n')
            path.write_text(source,encoding='utf-8')
            with core.douyin_cookies(path) as stream:
                self.assertIn('#HttpOnly_.douyin.com',stream.getvalue())
                self.assertNotIn('example.com',stream.getvalue())
            self.assertEqual(path.read_text(encoding='utf-8'),source)

    def test_cookie_platform_detection_accepts_either_platform(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'cookies.txt'
            path.write_text('# Netscape HTTP Cookie File\n.douyin.com\tTRUE\t/\tTRUE\t0\ts_v_web_id\tfixture\n',encoding='utf-8')
            self.assertEqual(core.cookie_platforms(path),['douyin'])
            path.write_text('# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tTRUE\t0\tSESSION\tother\n',encoding='utf-8')
            with self.assertRaises(ValueError):core.cookie_platforms(path)

    def test_douyin_login_error_maps_to_credentials_hint(self):
        from youtube_support import needs_douyin_login
        message="DownloadError: ERROR: [Douyin] 696: Fresh cookies (not necessarily logged in) are needed"
        self.assertTrue(needs_douyin_login('https://www.douyin.com/video/696',message))
        self.assertFalse(needs_douyin_login('https://www.douyin.com/video/696','HTTP Error 404: Not Found'))

    def test_audio_selection_falls_back_to_smallest_combined_video(self):
        import pipeline
        audio_only=dict(format_id='a1',vcodec='none',acodec='aac',filesize=1000,abr=64)
        best=pipeline.select_audio(dict(formats=[dict(format_id='v1',vcodec='h264',acodec='aac',filesize=5000),audio_only]))
        self.assertEqual((best['format_id'],best['kind']),('a1','audio_only'))
        fallback=pipeline.select_audio(dict(formats=[dict(format_id='v2',vcodec='h264',acodec='aac',filesize=9000),
                                                     dict(format_id='v1',vcodec='h264',acodec='aac',filesize=5000)]))
        self.assertEqual((fallback['format_id'],fallback['kind']),('v1','combined'))
        with self.assertRaises(pipeline.PipelineError):
            pipeline.select_audio(dict(formats=[dict(format_id='v3',vcodec='h264',acodec='none')]))

    def test_douyin_audio_selection_prefers_complete_download_format(self):
        import pipeline
        formats = [
            dict(format_id='bytevc1_720p_1', vcodec='h265', acodec='aac', filesize=3_340_587,
                 format_note='Playback video'),
            dict(format_id='download_addr-0', vcodec='h264', acodec='aac', filesize=16_414_204,
                 format_note='Download video, watermarked'),
        ]
        chosen = pipeline.select_audio(dict(formats=formats), prefer_audio_rich=True)
        self.assertEqual(chosen['format_id'], 'download_addr-0')
        self.assertEqual(pipeline.select_audio(dict(formats=formats))['format_id'], 'bytevc1_720p_1')

    def test_audio_download_tries_next_format_when_probe_finds_no_audio(self):
        import pipeline
        from unittest.mock import patch
        class Backend:
            douyin = False
            def __init__(self): self.downloads = []
            def inspect(self, url):
                return dict(title='fixture', duration=10, formats=[
                    dict(format_id='small-silent', vcodec='h264', acodec='aac', filesize=1000),
                    dict(format_id='next-with-audio', vcodec='h264', acodec='aac', filesize=2000),
                ])
            def download(self, url, format_id):
                self.downloads.append(format_id)
                return f'{format_id}.mp4'
        backend = Backend()
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(pipeline, 'require_model'), \
                patch.object(pipeline, 'has_audio_stream', side_effect=[False, True]):
            result = pipeline.run_url('https://example.com/video', Path(folder), 'zh', True, backend)
        self.assertEqual(result['status'], 'audio_ready')
        self.assertEqual(result['audio'], 'next-with-audio.mp4')
        self.assertEqual(backend.downloads, ['small-silent', 'next-with-audio'])

    def test_combined_download_prompt_mentions_video_only_shows_size(self):
        text=core.audio_question(dict(estimated_audio_bytes=5*1024*1024,downloads_video=True))
        self.assertIn('5.0 MB',text)
        self.assertIn('视频',text)
        self.assertIn('本地模型',text)

    def test_job_cleanup_removes_audio_keeps_text_files(self):
        import pipeline
        with tempfile.TemporaryDirectory() as folder:
            job=Path(folder)
            (job/'audio.m4a').write_bytes(b'x'*100)
            (job/'normalized.wav').write_bytes(b'y'*200)
            (job/'chunks.json').write_text('{}')
            removed=pipeline.cleanup_job_audio(job)
            self.assertEqual(removed,300)
            self.assertFalse((job/'audio.m4a').exists())
            self.assertFalse((job/'normalized.wav').exists())
            self.assertTrue((job/'chunks.json').exists())

    def test_startup_cleanup_skips_partial_and_running_jobs(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            done=root/'done';done.mkdir()
            (done/'audio.mp4').write_bytes(b'a'*10)
            (done/'result.json').write_text(json.dumps({'status':'complete'}))
            partial=root/'partial';partial.mkdir()
            (partial/'normalized.wav').write_bytes(b'b'*10)
            (partial/'chunks.json').write_text('{}')
            running=root/'running';running.mkdir()
            (running/'audio.mp4').write_bytes(b'c'*10)
            (running/'result.json').write_text(json.dumps({'status':'complete'}))
            (running/'running.lock').write_text('1')
            removed=core.cleanup_finished_jobs(root)
            self.assertEqual(removed,10)
            self.assertFalse((done/'audio.mp4').exists())
            self.assertTrue((partial/'normalized.wav').exists())
            self.assertTrue((running/'audio.mp4').exists())

    def test_cached_run_cleans_audio_and_keeps_result_json(self):
        import pipeline
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)/'cache';dest=Path(folder)/'out.md'
            job=base/pipeline.job_key('https://example.com/v','zh',pipeline.MODEL);job.mkdir(parents=True)
            (job/'audio.m4a').write_bytes(b'x'*10)
            (job/'normalized.wav').write_bytes(b'y'*20)
            (job/'result.json').write_text(json.dumps(dict(status='complete',source='local_asr',
                segments=[dict(start=0,end=1,text='内容')]),ensure_ascii=False),encoding='utf-8')
            result=pipeline.run('https://example.com/v',dest,'zh',False,False,None,base,600,model=pipeline.MODEL)
            self.assertEqual(result['status'],'complete')
            self.assertFalse((job/'audio.m4a').exists())
            self.assertFalse((job/'normalized.wav').exists())
            self.assertTrue((job/'result.json').exists())
            self.assertTrue(dest.exists())

    def gui(self):
        import importlib.machinery,tkinter
        loader=importlib.machinery.SourceFileLoader('tested_gui',str(ROOT/'app.pyw'))
        spec=importlib.util.spec_from_loader(loader.name,loader)
        module=importlib.util.module_from_spec(spec);loader.exec_module(module)
        root=tkinter.Tk();root.withdraw()
        def destroy():
            try:root.destroy()
            except tkinter.TclError:pass
        self.addCleanup(destroy)
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        return module,module.TranscriptApp(root,folder.name)

    def test_gui_can_retry_after_process_start_failure(self):
        from unittest.mock import patch
        gui,app=self.gui();app.link.set('https://example.com/v')
        with patch.object(gui.JobRunner,'start',side_effect=OSError('fixture failure')),patch.object(gui.messagebox,'showerror'):
            app.start();app.start()
        self.assertIsNone(app.runner)

    def test_gui_keeps_one_cookie_file_per_platform(self):
        from unittest.mock import patch
        gui,app=self.gui()
        with tempfile.TemporaryDirectory() as folder:
            youtube=Path(folder)/'www.youtube.com_cookies.txt'
            youtube.write_text('# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tS\tx\n'
                               '.example.com\tTRUE\t/\tTRUE\t0\tS\ty\n',encoding='utf-8')
            douyin=Path(folder)/'www.douyin.com_cookies.txt'
            douyin.write_text('# Netscape HTTP Cookie File\n.douyin.com\tTRUE\t/\tTRUE\t0\tS\tx\n',encoding='utf-8')
            with patch.object(gui.filedialog,'askopenfilename',return_value=str(youtube)):app.choose_cookies()
            with patch.object(gui.filedialog,'askopenfilename',return_value=str(douyin)):app.choose_cookies()
            managed_youtube=Path(app.data)/'credentials'/'youtube.txt'
            managed_douyin=Path(app.data)/'credentials'/'douyin.txt'
            self.assertEqual(app.cookies['youtube'],managed_youtube)
            self.assertEqual(app.cookies['douyin'],managed_douyin)
            self.assertNotIn('example.com',managed_youtube.read_text(encoding='utf-8'))
            self.assertEqual(app.cookie_state.get(),'已登录（YouTube、抖音）')
            saved=json.loads((Path(app.data)/'credentials.json').read_text(encoding='utf-8'))
            self.assertEqual(saved,{'cookie_files':{'youtube':str(managed_youtube),
                                                    'douyin':str(managed_douyin)}})
            youtube.unlink(); douyin.unlink()
            self.assertTrue(managed_youtube.is_file())
            self.assertTrue(managed_douyin.is_file())

    def test_gui_imports_cookies_from_clipboard(self):
        from unittest.mock import patch
        gui,app=self.gui()
        text=('# Netscape HTTP Cookie File\n'
              '.douyin.com\tTRUE\t/\tTRUE\t0\tttwid\tfixture\n')
        with patch.object(app.root,'clipboard_get',return_value=text):
            self.assertTrue(app.paste_cookies())
        managed=Path(app.data)/'credentials'/'douyin.txt'
        self.assertEqual(app.cookies['douyin'],managed)
        self.assertIn('ttwid\tfixture',managed.read_text(encoding='utf-8'))
        self.assertEqual(app.cookie_state.get(),'已登录（抖音）')

    def test_gui_credentials_dialog_opens_with_login_workflow(self):
        gui,app=self.gui()
        app.open_credentials_dialog()
        app.root.update_idletasks()
        self.assertTrue(app.credentials_dialog.winfo_exists())
        self.assertEqual(app.credentials_status.get(),'尚未登录。')
        self.assertEqual(app.login_buttons['douyin'].cget('text'),'登录抖音')
        app.credentials_dialog.destroy()

    def test_gui_browser_login_result_imports_cookies(self):
        gui,app=self.gui()
        app.open_credentials_dialog()
        text=('# Netscape HTTP Cookie File\n'
              '#HttpOnly_.douyin.com\tTRUE\t/\tTRUE\t0\tsessionid\tfixture\n')
        app._browser_login_result(('douyin',text,None))
        managed=Path(app.data)/'credentials'/'douyin.txt'
        self.assertEqual(app.cookies['douyin'],managed)
        self.assertIn('#HttpOnly_.douyin.com',managed.read_text(encoding='utf-8'))
        self.assertEqual(app.cookie_state.get(),'已登录（抖音）')
        self.assertIn('登录成功',app.credentials_status.get())
        app.credentials_dialog.destroy()

    def test_gui_browser_login_thread_returns_to_imported_state(self):
        from unittest.mock import patch
        gui,app=self.gui()
        app.open_credentials_dialog()
        text=('# Netscape HTTP Cookie File\n'
              '#HttpOnly_.douyin.com\tTRUE\t/\tTRUE\t0\tsessionid\tfixture\n')
        with patch.object(gui,'capture_browser_login',return_value=text):
            app.start_browser_login('douyin')
            app.browser_login_thread.join(3)
        self.assertFalse(app.browser_login_thread.is_alive())
        app.poll()
        self.assertFalse(app.browser_login_active)
        self.assertEqual(app.cookie_state.get(),'已登录（抖音）')
        self.assertIn('登录成功',app.credentials_status.get())
        app.credentials_dialog.destroy()

    def test_gui_restores_cookie_files_on_start(self):
        import tkinter
        gui,app=self.gui()
        folder=Path(app.data)
        douyin=folder/'www.douyin.com_cookies.txt'
        douyin.write_text('# Netscape HTTP Cookie File\n.douyin.com\tTRUE\t/\tTRUE\t0\tS\tx\n',encoding='utf-8')
        core.save_cookie_files(folder/'credentials.json',{'douyin':douyin})
        root=tkinter.Tk();root.withdraw()
        def destroy():
            try:root.destroy()
            except tkinter.TclError:pass
        self.addCleanup(destroy)
        restarted=gui.TranscriptApp(root,folder)
        self.assertEqual(restarted.cookies.get('douyin'),douyin)
        self.assertEqual(restarted.cookie_state.get(),'已登录（抖音）')

    def test_gui_close_cleans_lock_for_exited_cancelled_runner(self):
        from unittest.mock import Mock,patch
        gui,app=self.gui();app.current_link='https://example.com/v'
        app.job_metadata = ('k', None, app.current_link, 'tiny')
        app.runner=Mock();app.runner.process.poll.return_value=0;app.runner.process.pid=1234
        with patch.object(gui,'cleanup_own_lock') as clean:
            app.close();clean.assert_called_once_with(app.cache,app.current_link,1234,'tiny')

    def test_real_child_stdout_and_exit_are_delivered(self):
        import queue
        with tempfile.TemporaryDirectory() as folder:
            events=queue.Queue()
            runner=core.JobRunner(events,Path(folder)/'log.txt')
            runner.start([sys.executable,'-u','-c','import json; print(json.dumps({"stage":"cache_hit"}))'])
            runner.thread.join(5)
            received=[]
            while not events.empty():received.append(events.get())
            self.assertTrue(any(kind=='progress' and value['stage']=='cache_hit' for kind,value in received))
            self.assertTrue(any(kind=='finished' and value==0 for kind,value in received))

    def test_queue_continues_after_failure_and_preserves_input(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('正在读的稿'))
        with patch.object(gui.JobRunner, 'start', return_value=12345) as launch:
            for link in ('https://example.com/a', 'https://example.com/b'):
                app.link.set(link)
                app.start()
                self.assertEqual(app.link.get(), '')
                self.assertFalse(app.entry.instate(['disabled']))
            self.assertEqual(launch.call_count, 1)
            self.assertIn('--allow-audio-download', launch.call_args.args[0])
            app.link.set('下一条草稿')
            app.events.put(('finished', 1))
            app.poll()
            self.assertEqual(launch.call_count, 2)
            self.assertIn('https://example.com/b', launch.call_args.args[0])
        self.assertEqual(app.link.get(), '下一条草稿')
        self.assertIn('正在读的稿', app.output.get('1.0', 'end'))

    def test_restart_recovers_queue_after_abrupt_exit(self):
        import os
        import subprocess
        from task_queue import TaskQueue
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'queue.sqlite3'
            store = TaskQueue(path)
            first = store.add('https://example.com/a', 'tiny')
            second = store.add('https://example.com/b', 'large-v3')
            self.assertEqual(store.add('https://example.com/b', 'large-v3'), second)
            # The child owns the running row and exits without executing cleanup.
            subprocess.run([sys.executable, '-c',
                'import os,sys; from task_queue import TaskQueue; '
                'assert TaskQueue(sys.argv[1]).take(); os._exit(0)', str(path)],
                cwd=ROOT, check=True, timeout=10)
            restarted = TaskQueue(path)
            self.assertEqual(restarted.take()['id'], second)
            states = {row['id']:row['state'] for row in restarted.visible()}
            self.assertEqual(states, {first:'interrupted', second:'running'})
            restarted.record_worker(second, os.getpid())
            self.assertIsNone(store.take())
            restarted.finish(second, 'done', '完成')
            retry = restarted.add('https://example.com/a', 'tiny')
            self.assertEqual(restarted.take()['id'], retry)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows delete-on-close lock')
    def test_worker_crash_releases_cache_lock(self):
        import subprocess
        import pipeline
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / 'running.lock'
            subprocess.run([sys.executable, '-c',
                'import os,sys; from pathlib import Path; from pipeline import job_lock; '
                'lock=job_lock(Path(sys.argv[1])); lock.__enter__(); os._exit(0)', str(lock)],
                cwd=ROOT/'engine', check=True, timeout=10)
            with pipeline.job_lock(lock):
                self.assertTrue(lock.exists())
            self.assertFalse(lock.exists())

    def test_cancel_terminates_real_child(self):
        import queue
        with tempfile.TemporaryDirectory() as folder:
            runner=core.JobRunner(queue.Queue(),Path(folder)/'log.txt')
            runner.start([sys.executable,'-u','-c','import time; time.sleep(30)'])
            runner.cancel(); runner.thread.join(5)
            self.assertIsNotNone(runner.process.poll())


    def session_with_transcript(self, text):
        return sessions.new_session('k1', dict(title='旧视频', link='https://a/v', model='tiny',
            duration=60, source='local_asr', extracted_at='t', fingerprint='f'),
            dict(status='complete', title='旧视频', segments=[dict(start=0, end=5, text=text)],
                 failed_ranges=[], suspected_ranges=[]))

    def test_gui_lists_and_opens_saved_sessions(self):
        gui, app = self.gui()
        path = sessions.dir_for(Path(app.data)) / 'k1.json'
        saved = sessions.new_session('k1', dict(title='旧视频', link='https://a/v', model='tiny',
                                       duration=60, source='local_asr', extracted_at='t', fingerprint='f'),
                                     {'status': 'complete', 'title': '旧视频',
                                      'segments': [{'start': 0, 'end': 5, 'text': '老内容'}],
                                      'failed_ranges': [], 'suspected_ranges': []})
        sessions.save_session(path, saved)
        app.refresh_sessions()
        self.assertIn('k1', app.session_list.get_children())
        app.open_session(saved)
        self.assertIn('老内容', app.output.get('1.0', 'end'))
        self.assertEqual(app.session['id'], 'k1')

    def test_gui_opens_history_while_extracting(self):
        gui, app = self.gui()
        app.runner = Mock()
        app.runner.process.poll.return_value = None
        with patch.object(gui.messagebox, 'showinfo') as info:
            app.open_session(self.session_with_transcript('历史文字稿'))
        info.assert_not_called()
        self.assertIn('历史文字稿', app.text_value)

    def test_gui_delete_removes_file_after_confirm(self):
        gui, app = self.gui()
        path = sessions.dir_for(Path(app.data)) / 'k1.json'
        sessions.save_session(path, sessions.new_session('k1', dict(title='t', link='l', model='tiny',
            duration=1, source='s', extracted_at='t', fingerprint='f'),
            {'status': 'complete', 'title': 't', 'segments': [], 'failed_ranges': [], 'suspected_ranges': []}))
        app.refresh_sessions()
        with patch.object(gui.messagebox, 'askyesno', return_value=True):
            app.delete_session_by_id('k1')
        self.assertFalse(path.exists())

    def test_gui_new_session_clears_panes(self):
        gui, app = self.gui()
        app.open_session(sessions.new_session('k1', dict(title='t', link='l', model='tiny', duration=1,
            source='s', extracted_at='t', fingerprint='f'),
            {'status': 'complete', 'title': 't', 'segments': [{'start': 0, 'end': 1, 'text': 'x'}],
             'failed_ranges': [], 'suspected_ranges': []}))
        app.status.set('待清理的旧会话状态')
        app.new_session()
        self.assertIsNone(app.session)
        self.assertNotIn('x', app.output.get('1.0', 'end'))
        self.assertEqual(app.link.get(), '')
        self.assertNotIn('待清理', app.status.get())

    def test_gui_new_session_preserves_active_extraction(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('正在重新提取的稿件'))
        app.extraction_active = True
        app.busy(True)
        self.assertFalse(app.new_session_button.instate(['disabled']))
        app.new_session()
        self.assertIsNone(app.current_key)
        self.assertTrue(app.extraction_active)

    def test_gui_retry_leaves_history_intact_until_request_is_ready(self):
        gui, app = self.gui()
        saved = self.session_with_transcript('原文')
        sessions.append_message(saved, 'user', '原问题')
        sessions.append_message(saved, 'assistant', '原回答')
        app.open_session(saved)
        cfg = dict(chat_client.DEFAULT_CONFIG, api_key='offline')
        with patch.object(app, 'ai_config', return_value=cfg), patch.object(app, '_launch_chat') as launch:
            app.extraction_active = True
            app.retry_chat()
            self.assertEqual([m['content'] for m in app.session['messages']], ['原问题', '原回答'])
            app.extraction_active = False
            with patch.object(gui.chat_context, 'build_context', side_effect=ValueError('broken')):
                app.retry_chat()
            self.assertEqual([m['content'] for m in app.session['messages']], ['原问题', '原回答'])
        launch.assert_not_called()

    def test_gui_quote_shortcut_prepares_input_without_sending(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('可定位的原文'))
        with patch.object(app, 'send_chat') as send:
            quote_button = self._buttons_with_text(app.chat, {'定位原文'})['定位原文']
            quote_button.invoke()
            self.assertIn('时间戳', app.chat_input.get('1.0', 'end'))
            self.assertIn('再发送', app.chat_status.get())
            app.chat_input.delete('1.0', 'end')
            app.chat_input.insert('1.0', '现有草稿')
            quote_button.invoke()
        send.assert_not_called()
        self.assertEqual(app.chat_input.get('1.0', 'end-1c'), '现有草稿')

    def test_gui_search_filters_title_and_link_case_insensitively(self):
        gui, app = self.gui()
        saved = self.session_with_transcript('内容')
        saved['video'].update(title='VIDEO Title', link='https://a/Example')
        sessions.save_session(sessions.dir_for(app.data) / 'k1.json', saved)
        for query in ('video', 'EXAMPLE'):
            app.session_search.set(query)
            self.assertEqual(app.session_list.get_children(), ('k1',))
        app.session_search.set('missing')
        self.assertEqual(app.session_list.get_children(), ())

    def test_gui_delete_current_and_cancel_delete(self):
        gui, app = self.gui()
        saved = self.session_with_transcript('待删除')
        sessions.append_message(saved, 'assistant', '待清除的对话')
        path = sessions.dir_for(app.data) / 'k1.json'
        sessions.save_session(path, saved)
        app.open_session(saved)
        with patch.object(gui.messagebox, 'askyesno', return_value=False):
            app.delete_session_by_id('k1')
        self.assertTrue(path.exists())
        with patch.object(gui.messagebox, 'askyesno', return_value=True):
            app.delete_session_by_id('k1')
        self.assertIsNone(app.session)
        self.assertIsNone(app.session_file)
        self.assertIsNone(app.current_key)
        self.assertEqual(app.text_value, '')
        self.assertEqual(app.chat_messages.get('1.0', 'end').strip(), '')

    def test_gui_persist_handles_disk_error(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        with patch.object(gui.sessions, 'save_session', side_effect=OSError('disk')):
            self.assertFalse(app.persist_session())
        self.assertIn('重试', app.status.get())

    def test_gui_finished_merges_changed_transcript_and_preserves_messages(self):
        gui, app = self.gui()
        app.current_link, app.current_model = 'https://a/v', 'tiny'
        key = sessions.session_key(app.current_link, app.current_model)
        saved = self.session_with_transcript('旧正文')
        saved['id'] = key
        saved['analysis'] = dict(text='旧分析', fingerprint='f')
        sessions.append_message(saved, 'user', '历史问题')
        path = sessions.dir_for(app.data) / f'{key}.json'
        sessions.save_session(path, saved)
        app.dest = Path(app.data) / 'result.md'
        raw = dict(status='partial', title='新视频', duration=60, source='local_asr',
                   segments=[dict(start=0, end=5, text='新正文')], failed_ranges=[dict(start=5, end=10)])
        report = dict(analysis_ready=True, suspected_hallucination_ranges=[dict(start=20, end=25)])
        app.dest.with_suffix('.raw.json').write_text(json.dumps(raw), encoding='utf-8')
        app.dest.with_suffix('.status.json').write_text(json.dumps(report), encoding='utf-8')
        metadata = (key, app.dest, app.current_link, app.current_model)
        app.job_metadata = metadata
        app.runner = Mock(cancelled=False)
        generation = app._chat_generation
        app.finished(2)
        app._chat_event('chat_done', dict(generation=generation, text='过期回答'))
        self.assertNotIn('analysis', app.session)
        stored = sessions.load_session(path)
        self.assertEqual(stored['updated_at'], saved['updated_at'])
        self.assertEqual(stored['messages'], saved['messages'])
        self.assertEqual(stored['transcript']['suspected_ranges'], report['suspected_hallucination_ranges'])
        self.assertEqual(stored['video']['fingerprint'], core.transcript_fingerprint(raw, report))
        self.assertIn('文字稿已更新，历史对话基于旧稿', app.status.get())
        self.assertEqual(app.session_list.selection(), (key,))
        app.job_metadata = metadata
        app.runner = Mock(cancelled=False)
        app.finished(2)
        self.assertEqual(len(sessions.list_sessions(sessions.dir_for(app.data))), 1)
        self.assertEqual(sessions.load_session(path)['messages'], saved['messages'])


    def test_gui_exited_job_pending_completion_preserves_session_switch(self):
        gui, app = self.gui()
        app.link.set('https://example.com/a')
        runner = Mock(cancelled=False)
        runner.start.return_value = 12345
        runner.process.poll.return_value = 0
        with patch.object(gui, 'JobRunner', return_value=runner):
            app.start()
        app.events.put(('finished', 0))
        with patch.object(gui.messagebox, 'showinfo') as info:
            app.open_session(self.session_with_transcript('B'))
        info.assert_not_called()
        self.assertEqual(app.job_metadata[2], 'https://example.com/a')
        self.assertTrue(app.extraction_active)
        app.poll()
        self.assertIn('B', app.text_value)
        self.assertFalse(app.extraction_active)

    def test_gui_sidebar_switch_while_extracting(self):
        gui, app = self.gui()
        first = self.session_with_transcript('A')
        other = self.session_with_transcript('B')
        other['id'] = 'k2'
        for saved in (first, other):
            sessions.save_session(sessions.dir_for(app.data) / f"{saved['id']}.json", saved)
        app.refresh_sessions()
        app.open_session(first)
        app.runner = Mock()
        app.runner.process.poll.return_value = None
        app.session_list.selection_set('k2')
        with patch.object(gui.messagebox, 'showinfo'):
            app._select_session()
        self.assertEqual(app.session_list.selection(), ('k2',))

    def test_gui_completion_reveals_session_and_uses_job_metadata(self):
        gui, app = self.gui()
        app.link.set('https://example.com/a')
        runner = Mock(cancelled=False)
        runner.start.return_value = 12345
        runner.process.poll.return_value = 0
        with patch.object(gui, 'JobRunner', return_value=runner):
            app.start()
        job_dest = app.dest
        raw = dict(status='complete', title='Video A', source='local_asr', duration=1,
                   segments=[dict(start=0, end=1, text='正文')], failed_ranges=[])
        job_dest.with_suffix('.raw.json').write_text(json.dumps(raw), encoding='utf-8')
        job_dest.with_suffix('.status.json').write_text('{}', encoding='utf-8')
        app.current_link, app.current_model = 'https://example.com/b', 'large-v3'
        app.dest = Path(app.data) / 'wrong.md'
        app.session_search.set('excluding search')
        app.events.put(('finished', 0))
        app.poll()
        key = sessions.session_key('https://example.com/a', 'tiny')
        saved = sessions.load_session(sessions.dir_for(app.data) / f'{key}.json')
        self.assertIsNotNone(saved)
        self.assertEqual(saved['video']['link'], 'https://example.com/a')
        self.assertEqual(saved['video']['model'], 'tiny')
        self.assertEqual(app.session_search.get(), 'excluding search')
        self.assertEqual(app.current_key, key)


    def test_gui_analysis_cached_report_is_reused(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        app.session['analysis'] = {'text': '【分析】要点A', 'model': 'deepseek-flash',
                                   'fingerprint': app.session['video']['fingerprint'], 'created_at': 't'}
        app.chat_client_factory = Mock(side_effect=AssertionError('cached analysis must not call API'))
        app.run_analysis()
        app.chat_client_factory.assert_not_called()
        self.assertEqual(app.chat_status.get(), '已使用上次的分析报告')
        self.assertIn('要点A', app.chat_messages.get('1.0', 'end'))
        self.assertTrue(app.analysis_busy is False)

    def test_gui_clear_chat_also_clears_analysis(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        app.session['analysis'] = {'text': 'x', 'model': 'm', 'fingerprint': 'f', 'created_at': 't'}
        with patch.object(gui.messagebox, 'askyesno', return_value=True):
            app.clear_chat()
        self.assertNotIn('analysis', app.session)
        self.assertEqual(app.session['messages'], [])

    def test_gui_analysis_maps_reduces_and_persists_verbatim(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('长内容' * 200))
        cfg = dict(chat_client.DEFAULT_CONFIG, api_key='test-key', max_context_chars=300)
        calls = []
        class Client:
            def stream(self, messages, on_delta=None, cancel=None):
                calls.append(messages)
                text = '原样报告\n[00:00] 要点' if '合并' in messages[-1]['content'] else '[00:00] 片段要点'
                on_delta(text)
                return dict(text=text, stopped=False)
        app.chat_client_factory = lambda cfg: Client()
        with patch.object(app, 'ai_config', return_value=cfg):
            app.run_analysis()
            self.assertTrue(app.session_list.item('k1', 'image'))
            self._drain_events(app)
        self.assertGreater(len(calls), 2)
        self.assertIn('片段要点', calls[-1][0]['content'])
        self.assertEqual(app.session['analysis']['text'], '原样报告\n[00:00] 要点')
        self.assertIn('原样报告\n[00:00] 要点', app.chat_messages.get('1.0', 'end'))
        self.assertEqual(app.session['analysis']['fingerprint'], 'f')
        self.assertFalse(app.analysis_busy)
        self.assertEqual(app.session_list.item('k1', 'image'), (str(app.chat_done_icon),))

    def test_gui_analysis_failure_does_not_keep_partial_report(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        class Client:
            def stream(self, messages, on_delta=None, cancel=None):
                on_delta('半写报告')
                raise RuntimeError('private detail')
        app.chat_client_factory = lambda cfg: Client()
        with patch.object(app, 'ai_config', return_value=dict(chat_client.DEFAULT_CONFIG, api_key='test-key')):
            app.run_analysis()
            self._drain_events(app)
        self.assertNotIn('analysis', app.session)
        self.assertNotIn('半写报告', app.chat_messages.get('1.0', 'end'))
        self.assertIn('重新分析', app.chat_status.get())
        self.assertFalse(app.analysis_busy)

    def test_gui_analysis_stop_keeps_streamed_text_without_cache(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        app.chat_client_factory = lambda cfg: FakeClient(['已收到的分析'], stop_after_first=True)
        with patch.object(app, 'ai_config', return_value=dict(chat_client.DEFAULT_CONFIG, api_key='test-key')):
            app.run_analysis()
            deadline = time.monotonic() + 2
            while '已收到的分析' not in app.chat_messages.get('1.0', 'end') and time.monotonic() < deadline:
                app.poll()
                time.sleep(.01)
            app.stop_chat()
            self._drain_events(app)
        self.assertIn('已收到的分析', app.chat_messages.get('1.0', 'end'))
        self.assertIn('已停止', app.chat_messages.get('1.0', 'end'))
        self.assertNotIn('analysis', app.session)

    def test_gui_chat_large_analysis_is_budgeted_once(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        app.session['analysis'] = dict(text='报告唯一标记\n' * 1000)
        calls = []
        class Client:
            def stream(self, messages, on_delta=None, cancel=None):
                calls.append(messages)
                return dict(text='回答', stopped=False)
        app.chat_client_factory = lambda cfg: Client()
        with patch.object(app, 'ai_config', return_value=dict(chat_client.DEFAULT_CONFIG, api_key='test-key', max_context_chars=300)):
            app.send_chat('问题')
            self._drain_events(app)
        content = calls[0][0]['content']
        self.assertLessEqual(len(content), len(gui.chat_context.SYSTEM_PROMPT) + 340)
        self.assertLessEqual(content.count('报告唯一标记'), 15)

    def test_gui_analysis_oversized_merge_is_rejected_locally(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容' * 300))
        calls = []
        class Client:
            def stream(self, messages, on_delta=None, cancel=None):
                calls.append(messages)
                return dict(text='片段结果' * 500, stopped=False)
        app.chat_client_factory = lambda cfg: Client()
        with patch.object(app, 'ai_config', return_value=dict(chat_client.DEFAULT_CONFIG, api_key='test-key', max_context_chars=120)):
            app.run_analysis()
            self._drain_events(app)
        self.assertFalse(any('合并' in batch[-1]['content'] for batch in calls))
        self.assertIn('过长', app.chat_status.get())
        self.assertIn('更短的视频', app.chat_status.get())
        self.assertNotIn('analysis', app.session)

    def test_gui_analysis_then_chat_sends_stored_report_once(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        report = '这是模型输出的唯一分析报告 [00:00] 要点'
        calls = []
        class Client:
            def stream(self, messages, on_delta=None, cancel=None):
                calls.append(messages)
                text = report if len(calls) == 1 else '回答'
                on_delta(text)
                return dict(text=text, stopped=False)
        app.chat_client_factory = lambda cfg: Client()
        with patch.object(app, 'ai_config', return_value=dict(chat_client.DEFAULT_CONFIG, api_key='test-key')):
            app.run_analysis()
            self._drain_events(app)
            self.assertEqual(app.session['analysis']['text'], report)
            self.assertEqual(app.session['messages'][-1]['content'], report)
            app.send_chat('接着解释')
            self._drain_events(app)
        self.assertEqual(sum(message['content'].count(report) for message in calls[-1]), 1)
        self.assertIn(report, app.chat_messages.get('1.0', 'end'))

    def test_gui_send_without_key_opens_settings_and_sends_nothing(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        with patch.dict('os.environ', {'DEEPSEEK_API_KEY': ''}), patch.object(gui.messagebox, 'showinfo'), patch.object(app, 'open_settings') as settings:
            app.chat_input.insert('1.0', '问题')
            app.send_chat()
        settings.assert_called_once()
        self.assertFalse(app.chat_busy)

    def test_gui_streams_answer_into_pane_and_store(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        chat_client.save_config(chat_client.config_path(app.data), dict(chat_client.DEFAULT_CONFIG, api_key='test-key-1234567890'))
        app.chat_client_factory = lambda cfg: FakeClient(['答', '案'])
        app.chat_input.insert('1.0', '问题')
        app.send_chat()
        self._drain_events(app)
        self.assertIn('答案', app.chat_messages.get('1.0', 'end'))
        self.assertEqual(app.session['messages'][-1]['content'], '答案')

    def test_gui_chat_error_keeps_question_for_retry(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        chat_client.save_config(chat_client.config_path(app.data), dict(chat_client.DEFAULT_CONFIG, api_key='test-key-1234567890'))
        app.chat_client_factory = lambda cfg: FakeClient([], error=chat_client.ChatError('连接大模型失败', hint='检查网络'))
        app.chat_input.insert('1.0', '问题')
        app.send_chat()
        self._drain_events(app)
        self.assertIn('检查网络', app.chat_status.get())
        self.assertIn('问题', app.chat_input.get('1.0', 'end'))
        self.assertFalse(app.session_list.item('k1', 'image'))
        saved = sessions.load_session(app.session_file)
        app.open_session(saved)
        self.assertIn('检查网络', app.chat_messages.get('1.0', 'end'))

    def test_gui_chat_indicator_tracks_generation_and_acknowledgement(self):
        gui, app = self.gui()
        saved = self.session_with_transcript('内容')
        sessions.save_session(sessions.dir_for(app.data) / 'k1.json', saved)
        app.refresh_sessions()
        app.open_session(saved)
        cfg = dict(chat_client.DEFAULT_CONFIG, api_key='offline')
        with patch.object(app, 'ai_config', return_value=cfg), patch.object(app, '_launch_chat'):
            app.send_chat('总结')
        spinning = app.session_list.item('k1', 'image')
        self.assertTrue(spinning)
        with patch.object(gui.time, 'monotonic', return_value=0):
            app._update_session_indicator('k1')
            first_frame = app.session_list.item('k1', 'image')
        with patch.object(gui.time, 'monotonic', return_value=0.1):
            app._update_session_indicator('k1')
            self.assertNotEqual(app.session_list.item('k1', 'image'), first_frame)
        app._chat_event('chat_done', dict(text='总结完成', generation=app._chat_generation))
        self.assertEqual(app.session_list.item('k1', 'image'), (str(app.chat_done_icon),))
        app.open_session(app.session)
        self.assertFalse(app.session_list.item('k1', 'image'))

    def test_gui_chat_keeps_running_and_saves_answer_when_switching_sessions(self):
        gui, app = self.gui()
        first = self.session_with_transcript('当前文字稿')
        other = self.session_with_transcript('另一份文字稿')
        other['id'] = 'k2'
        app.open_session(first)
        cfg = dict(chat_client.DEFAULT_CONFIG, api_key='offline')
        with patch.object(app, 'ai_config', return_value=cfg), patch.object(app, '_launch_chat'):
            app.send_chat('总结')
        cancel, generation = app.chat_cancel, app._chat_generation
        self.assertIn('等待模型', app.chat_messages.get('1.0', 'end'))
        with patch.object(gui.time, 'monotonic', return_value=app.chat_started + 4):
            app._update_chat_progress()
            self.assertIn('4 秒', app.chat_status.get())
        app.open_session(other)
        self.assertFalse(cancel.is_set())
        self.assertTrue(app.session_list.item('k1', 'image'))
        app._chat_event('chat_delta', dict(text='生成中的文字', generation=generation))
        app.open_session(first)
        self.assertIn('生成中的文字', app.chat_messages.get('1.0', 'end'))
        self.assertIn('正在输出正文', app.chat_status.get())
        app.open_session(other)
        app._chat_event('chat_done', dict(text='背景回答', generation=generation))
        self.assertEqual(app.current_key, 'k2')
        self.assertNotIn('背景回答', app.chat_messages.get('1.0', 'end'))
        self.assertEqual(app.session_list.item('k1', 'image'), (str(app.chat_done_icon),))
        saved = sessions.load_session(sessions.dir_for(app.data) / 'k1.json')
        self.assertEqual(saved['messages'][-1]['content'], '背景回答')
        app.open_session(saved)
        self.assertIn('背景回答', app.chat_messages.get('1.0', 'end'))

    def test_gui_reopening_legacy_unanswered_request_explains_interruption(self):
        _, app = self.gui()
        saved = self.session_with_transcript('文字稿')
        sessions.append_message(saved, 'user', '总结')
        app.open_session(saved)
        self.assertIn('未完成', app.chat_messages.get('1.0', 'end'))
        self.assertIn('重试', app.chat_status.get())

    def test_gui_stop_keeps_partial_text(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        chat_client.save_config(chat_client.config_path(app.data), dict(chat_client.DEFAULT_CONFIG, api_key='test-key-1234567890'))
        app.chat_client_factory = lambda cfg: FakeClient(['半'], stop_after_first=True)
        app.chat_input.insert('1.0', '问题')
        app.send_chat()
        app.stop_chat()
        self._drain_events(app)
        self.assertIn('半', app.chat_messages.get('1.0', 'end'))
        self.assertIn('已停止', app.chat_status.get())

    def test_gui_settings_saves_config_with_masked_display(self):
        gui, app = self.gui()
        with patch.dict('os.environ', {'DEEPSEEK_API_KEY': 'fixture-environment-key'}):
            app.open_settings()
            self.assertEqual(app.settings_key.get(), '')
            self.assertIn('DEEPSEEK_API_KEY', app.settings_key_source.get())
            app.settings_key.set('test-key-1234567890')
            self.assertIn('手动', app.settings_key_source.get())
            app.save_settings()
        saved = chat_client.load_config(chat_client.config_path(app.data))
        self.assertEqual(saved['api_key'], 'test-key-1234567890')

    def test_gui_chat_log_never_contains_key(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        chat_client.save_config(chat_client.config_path(app.data), dict(chat_client.DEFAULT_CONFIG, api_key='test-key-1234567890'))
        app.chat_client_factory = lambda cfg: FakeClient(['答'])
        app.chat_input.insert('1.0', '问题')
        app.send_chat()
        self._drain_events(app)
        log = (Path(app.data) / 'application.log').read_text(encoding='utf-8')
        self.assertNotIn('test-key-1234567890', log)
        self.assertIn('deepseek-flash', log)

    def _drain_events(self, app, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.poll()
            if app.events.empty() and not app.chat_busy: return
            time.sleep(.01)
        self.fail('chat worker timed out')



    def test_gui_400_retries_once_with_half_context(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        chat_client.save_config(chat_client.config_path(app.data), dict(chat_client.DEFAULT_CONFIG, api_key='fixture-key'))
        app.session['analysis'] = {'text': '既有分析内容', 'fingerprint': 'f'}
        client = Mock()
        client.stream.side_effect = [chat_client.ChatError('过长', status=400), dict(text='重试答案', usage={'total_tokens': 3}, stopped=False)]
        app.chat_client_factory = lambda cfg: client
        with patch.object(gui.chat_context, 'build_context', wraps=gui.chat_context.build_context) as context:
            app.send_chat('问题')
            self._drain_events(app)
        self.assertEqual([call.kwargs['budget'] for call in context.call_args_list], [50000, 25000])
        self.assertEqual(client.stream.call_count, 2)
        self.assertEqual([call.kwargs['analysis'] for call in context.call_args_list], ['既有分析内容'] * 2)
        log = (app.data / 'application.log').read_text(encoding='utf-8')
        self.assertEqual(len(log.splitlines()), 2)
        self.assertIn('status=http_400', log)
        self.assertNotIn('既有分析内容', log)
        self.assertIn('3 tokens', app.chat_status.get())
        self.assertEqual(app.session['messages'][-1]['content'], '重试答案')

    def test_gui_clear_retry_and_restore_chat(self):
        gui, app = self.gui()
        saved = self.session_with_transcript('内容')
        sessions.append_message(saved, 'user', '问题')
        sessions.append_message(saved, 'assistant', '旧答（已停止）')
        app.open_session(saved)
        self.assertIn('旧答', app.chat_messages.get('1.0', 'end'))
        chat_client.save_config(chat_client.config_path(app.data), dict(chat_client.DEFAULT_CONFIG, api_key='fixture-key'))
        app.chat_client_factory = lambda cfg: FakeClient(['新答'])
        app.retry_chat()
        self._drain_events(app)
        self.assertEqual([m['content'] for m in app.session['messages']], ['问题', '新答'])
        app.session['analysis'] = {'text': '保留分析'}
        with patch.object(gui.messagebox, 'askyesno', return_value=True):
            app.clear_chat()
        self.assertEqual(app.session['messages'], [])
        self.assertNotIn('analysis', app.session)
        self.assertEqual(app.chat_messages.get('1.0', 'end').strip(), '')
        app.new_session()
        self.assertFalse(app.chat_busy)
        self.assertIsNone(app.chat_cancel)



    def test_gui_settings_masks_replacement_and_toggles_display(self):
        gui, app = self.gui()
        app.open_settings()
        app.settings_key.set('replacement-key-value')
        self.assertEqual(app.settings_key_entry.cget('show'), '•')
        toggle = next(w for w in app.settings_dialog.winfo_children() if isinstance(w, gui.ttk.Button) and w.cget('text') == '显示/隐藏')
        toggle.invoke()
        self.assertEqual(app.settings_key_entry.cget('show'), '')
        self.assertEqual(app.settings_key.get(), 'replacement-key-value')
        toggle.invoke()
        self.assertEqual(app.settings_key_entry.cget('show'), '•')
        app.save_settings()
        self.assertEqual(app.ai_config()['api_key'], 'replacement-key-value')

    def test_gui_retry_without_key_preserves_exchange(self):
        gui, app = self.gui()
        saved = self.session_with_transcript('内容')
        sessions.append_message(saved, 'user', '原问题')
        sessions.append_message(saved, 'assistant', '原回答（已停止）')
        app.open_session(saved)
        original = list(saved['messages'])
        pane = app.chat_messages.get('1.0', 'end')
        with patch.dict('os.environ', {'DEEPSEEK_API_KEY': ''}), patch.object(gui.messagebox, 'showinfo'), patch.object(app, 'open_settings') as settings:
            app.retry_chat()
        settings.assert_called_once()
        self.assertFalse(app.chat_busy)
        self.assertEqual(saved['messages'], original)
        self.assertEqual(app.chat_messages.get('1.0', 'end'), pane)

    def test_gui_connection_test_logs_each_request_without_key(self):
        gui, app = self.gui()
        app.open_settings()
        app.settings_key.set('connection-private-key')
        response = Mock(status_code=200)
        with patch.object(gui.chat_client.requests, 'post', return_value=response) as post:
            app.test_connection()
            deadline = time.monotonic() + 5
            while app.settings_status.get() == '正在测试连接…' and time.monotonic() < deadline:
                app.poll()
                time.sleep(.01)
        self.assertIn('连接成功', app.settings_status.get())
        self.assertEqual(post.call_args.kwargs['json']['max_tokens'], 1)
        log = (app.data / 'application.log').read_text(encoding='utf-8')
        self.assertEqual(len(log.splitlines()), 1)
        self.assertIn('deepseek-flash', log)
        self.assertNotIn('connection-private-key', log)
        self.assertNotIn('Authorization', log)
        self.assertNotIn('你好', log)

    def test_final_stale_analysis_and_extraction_guard(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('原文'))
        app.session['analysis'] = dict(text='过期分析', fingerprint='old')
        sessions.append_message(app.session, 'assistant', '过期分析')
        app.extraction_active = True
        app.send_chat('问题'); app.run_analysis()
        self.assertIn('提取结束', app.chat_status.get())
        app.extraction_active = False
        with patch.object(app, 'ai_config', return_value=dict(chat_client.DEFAULT_CONFIG, api_key='offline')), patch.object(app, '_launch_chat') as launch:
            app.send_chat('问题')
        self.assertNotIn('过期分析', str(launch.call_args.args[0]))

    def test_final_context_notice_failure_and_draft(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('很长的内容' * 1000))
        with patch.object(app, 'ai_config', return_value=dict(chat_client.DEFAULT_CONFIG, api_key='offline', max_context_chars=100)), patch.object(app, '_launch_chat'):
            app.send_chat('问题')
        self.assertIn('按预算', app.chat_status.get())
        app.chat_input.delete('1.0', 'end'); app.chat_input.insert('1.0', '等待时的新草稿')
        app._chat_event('chat_done', dict(text='答案', generation=app._chat_generation))
        self.assertIn('新草稿', app.chat_input.get('1.0', 'end'))
        self.assertIn('按预算', app.chat_status.get())
        self.assertIn('按预算', sessions.load_session(app.session_file)['messages'][-1]['context_notice'])
        with patch.object(app, 'ai_config', return_value=dict(chat_client.DEFAULT_CONFIG, api_key='offline')), patch.object(gui.chat_context, 'build_context', side_effect=ValueError('broken')):
            app.send_chat('问题二')
        self.assertFalse(app.chat_busy)
        self.assertEqual(str(app.chat_send_button['state']), 'normal')
        self.assertEqual(str(app.chat_stop_button['state']), 'disabled')
        self.assertIn('准备文字稿上下文失败', app.chat_status.get())

    def test_final_session_freshness_recency_and_list_failure(self):
        gui, app = self.gui()
        older = self.session_with_transcript('保存的稿')
        newer = self.session_with_transcript('其它稿'); newer['id'] = 'k2'
        older['updated_at'] = '2000'; newer['updated_at'] = '2001'
        folder = sessions.dir_for(app.data)
        sessions.save_session(folder / 'k1.json', older); sessions.save_session(folder / 'k2.json', newer)
        results = app.data / 'results'; results.mkdir()
        (results / 'k1.raw.json').write_text(json.dumps(dict(status='complete', segments=[dict(start=0, end=1, text='新稿')])), encoding='utf-8')
        app.refresh_sessions()
        app.session_list.selection_set('k1')
        app._select_session()
        self.assertIn('与最新提取不同', app.status.get())
        self.assertIn('保存的稿', app.text_value)
        self.assertEqual(sessions.load_session(folder / 'k1.json')['updated_at'], '2000')
        self.assertEqual(app.session_list.get_children(), ('k2', 'k1'))
        cfg = dict(chat_client.DEFAULT_CONFIG, api_key='offline')
        with patch.object(app, 'ai_config', return_value=cfg), patch.object(app, '_launch_chat'):
            app.send_chat('这段文字稿说了什么？')
        self.assertGreater(sessions.load_session(folder / 'k1.json')['updated_at'], '2001')
        self.assertEqual(app.session_list.get_children(), ('k1', 'k2'))
        before = app.session_list.get_children()
        with patch.object(gui.sessions, 'list_sessions', side_effect=OSError('disk')):
            app.refresh_sessions()
            another_root = gui.tk.Toplevel(app.root)
            another = gui.TranscriptApp(another_root, app.data)
            self.assertIn('重试', another.status.get())
            another_root.destroy()
        self.assertEqual(app.session_list.get_children(), before)
        self.assertIn('重试', app.status.get())

    def test_final_panes_shortcut_roles_and_metadata(self):
        gui, app = self.gui()
        saved = self.session_with_transcript('内容')
        sessions.save_session(sessions.dir_for(app.data) / 'k1.json', saved)
        app.refresh_sessions()
        app.open_session(saved)
        for name, parent, pane in [('sidebar', app.outer, app.sidebar), ('chat', app.panes, app.chat)]:
            self.assertIn(str(pane), parent.panes())
            app.toggle_pane(name); self.assertNotIn(str(pane), parent.panes())
            app.toggle_pane(name); self.assertIn(str(pane), parent.panes())
        with patch.object(app, 'send_chat') as send:
            import re
            command = re.search(r'\[([^ ]+)', app.chat_input.bind('<Control-Return>')).group(1)
            app.root.tk.call(command, *(['0'] * 19))
            send.assert_called_once()
        app.append_chat('user', '问题')
        self.assertTrue(app.chat_messages.tag_ranges('user'))
        row = app.session_list.item('k1')['values'][0]
        self.assertIn('01:00 · t', row)
        self.assertIn('\n', row)

    def test_final_close_persists_displayed_partial(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        app.chat_busy = True; app.chat_cancel = gui.threading.Event()
        app.append_chat('assistant', '')
        app._chat_event('chat_delta', dict(text='已显示半句', generation=app._chat_generation))
        path = app.session_file
        app.close()
        self.assertIn('已显示半句（已停止）', sessions.load_session(path)['messages'][-1]['content'])

    def test_final_analysis_preserves_mapped_hint(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        app.chat_client_factory = lambda cfg: FakeClient([], error=chat_client.map_http_error(402, ''))
        with patch.object(app, 'ai_config', return_value=dict(chat_client.DEFAULT_CONFIG, api_key='offline')):
            app.run_analysis(); self._drain_events(app)
        self.assertIn('余额', app.chat_status.get())
        self.assertIn('重试', app.chat_status.get())

    def _option(self, widget, name):
        try:
            return widget.cget(name)
        except Exception:
            return None

    def _walk(self, widget):
        for child in widget.winfo_children():
            yield child
            yield from self._walk(child)

    def _buttons_with_text(self, parent, labels):
        found = {}
        for child in self._walk(parent):
            value = self._option(child, 'text')
            if value is not None and str(value) in labels and str(value) not in found:
                found[str(value)] = child
        return found

    def _label_for(self, parent, variable):
        target = str(variable)
        for child in self._walk(parent):
            if str(self._option(child, 'textvariable') or '') == target:
                return child
        return None

    def visible_gui(self, size):
        """Like self.gui(), but with a mapped window: a withdrawn window never lays out."""
        import importlib.machinery,tkinter
        loader=importlib.machinery.SourceFileLoader('tested_gui_visible',str(ROOT/'app.pyw'))
        spec=importlib.util.spec_from_loader(loader.name,loader)
        module=importlib.util.module_from_spec(spec);loader.exec_module(module)
        try:
            root=tkinter.Tk()
        except tkinter.TclError as exc:
            self.skipTest(f'无法创建 Tk 窗口：{exc}')
        def destroy():
            try:root.destroy()
            except tkinter.TclError:pass
        self.addCleanup(destroy)
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        root.deiconify();root.geometry(size)
        app=module.TranscriptApp(root,folder.name)
        root.geometry(size);root.deiconify()
        for _ in range(6):
            root.update();time.sleep(0.02)
        root.update_idletasks();root.update()
        return module,root,app

    def test_chat_input_and_footers_stay_visible_at_both_window_sizes(self):
        for size in ('1400x820', '1024x640'):
            with self.subTest(window=size):
                gui, root, app = self.visible_gui(size)
                app.cookie_state.set('已登录（YouTube、抖音）')
                app.status.set('会话里的文字稿与最新提取不同，可重新提取或继续用会话内的版本。' * 2)
                for name in ('sidebar', 'chat'):
                    app.toggle_pane(name)
                    root.update()
                    app.toggle_pane(name)
                    root.update()
                send = app.chat_send_button
                self.assertTrue(send.winfo_ismapped(), f'{size}: 发送按钮没有显示出来')
                self.assertTrue(app.chat_input.winfo_ismapped(), f'{size}: 输入框没有显示出来')
                self.assertGreaterEqual(app.chat_input.winfo_height(), 50,
                                        f'{size}: 输入框被压到 {app.chat_input.winfo_height()}px')
                self.assertLessEqual(send.winfo_rooty() + send.winfo_height(),
                                     app.chat.winfo_rooty() + app.chat.winfo_height(),
                                     f'{size}: 发送按钮落在对话面板之外，被裁掉了')
                status = self._label_for(app.chat, app.chat_status)
                self.assertIsNotNone(status, f'{size}: 找不到对话状态标签')
                self.assertTrue(status.winfo_ismapped(), f'{size}: 对话状态标签没有显示出来')
                footer = self._buttons_with_text(app.left, {'保存为 TXT', '复制全文', 'AI 分析全文'})
                self.assertEqual(sorted(footer), ['AI 分析全文', '保存为 TXT', '复制全文'],
                                 f'{size}: 文字稿面板的底部按钮不全')
                for label, button in footer.items():
                    self.assertTrue(button.winfo_ismapped(), f'{size}: {label} 没有显示出来')
                    self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                         app.left.winfo_rooty() + app.left.winfo_height(),
                                         f'{size}: {label} 落在文字稿面板之外，被裁掉了')
                    self.assertGreaterEqual(button.winfo_rootx(), app.left.winfo_rootx(),
                                            f'{size}: {label} 横向溢出文字稿面板左边界')
                    self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                         app.left.winfo_rootx() + app.left.winfo_width(),
                                         f'{size}: {label} 横向溢出文字稿面板，压到对话面板上了')
                self.assertTrue(app.session_list.winfo_ismapped(), f'{size}: 会话列表没有显示出来')
                self.assertTrue(app.output.winfo_ismapped(), f'{size}: 文字稿没有显示出来')
                self.assertGreater(app.output.winfo_height(), 100, f'{size}: 文字稿区域被压得太小')
                quote = self._buttons_with_text(app.chat, {'定位原文'})['定位原文']
                for panel, control in ((app.chat, quote), (app.left, app.cookie_button),
                                       (app.left, app.extract_button), (app.left, app.model_picker)):
                    self.assertTrue(control.winfo_ismapped(), f'{size}: {control} 没有显示出来')
                    self.assertLessEqual(control.winfo_rootx() + control.winfo_width(),
                                         panel.winfo_rootx() + panel.winfo_width())

    def test_streamed_answer_keeps_delta_order_in_chat_pane(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        app.append_chat('assistant', '')
        for part in ('第一', '第二', '第三'):
            app._chat_event('chat_delta', dict(text=part, generation=app._chat_generation))
        text = app.chat_messages.get('1.0', 'end')
        self.assertIn('第一第二第三', text)
        self.assertIn('助手\n第一第二第三', text)

    def test_transcript_leading_timestamps_get_the_stamp_tag(self):
        gui, app = self.gui()
        app.open_session(self.session_with_transcript('内容'))
        ranges = app.output.tag_ranges('stamp')
        self.assertTrue(ranges, '时间戳没有打上 stamp 标签')
        self.assertEqual(app.output.get(ranges[0], ranges[1]), '[00:00 - 00:05]')

    def test_gui_theme_toggle_persists_and_switches_palette(self):
        import tkinter
        gui, app = self.gui()
        self.assertEqual(app.theme_name, 'dark')
        app.toggle_theme()
        self.assertEqual(app.theme_name, 'light')
        self.assertEqual(app.root.cget('bg'), gui.ui_theme.THEMES['light']['bg'])
        reopened_root = tkinter.Tk(); reopened_root.withdraw()
        self.addCleanup(lambda: reopened_root.destroy() if reopened_root.winfo_exists() else None)
        reopened = gui.TranscriptApp(reopened_root, app.data)
        self.assertEqual(reopened.theme_name, 'light')

    def test_gui_markdown_tags_are_lossless_and_tag_clickable_stamps(self):
        gui, app = self.gui()
        sample = '1. **核心观点**\n- 重点说明 **低密度脂蛋白** 指标[01:05-01:10]。'
        app.append_chat('assistant', sample)
        self.assertIn(sample, app.chat_messages.get('1.0', 'end'))
        self.assertTrue(app.chat_messages.tag_ranges('md-h'))
        self.assertTrue(app.chat_messages.tag_ranges('md-bold'))
        self.assertTrue(app.chat_messages.tag_ranges('md-hide'))
        stamp_ranges = app.chat_messages.tag_ranges('chat-stamp')
        self.assertTrue(stamp_ranges)
        self.assertEqual(app.chat_messages.get(stamp_ranges[0], stamp_ranges[1]), '[01:05-01:10]')

    def test_gui_jump_to_timestamp_highlights_closest_segment(self):
        gui, app = self.gui()
        saved = sessions.new_session(
            'k1',
            dict(title='测试视频', link='https://a/v', model='tiny', duration=120,
                 source='local_asr', extracted_at='t', fingerprint='f'),
            dict(status='complete', title='测试视频',
                 segments=[
                     dict(start=0, end=5, text='开头句'),
                     dict(start=65, end=70, text='目标片段内容'),
                 ],
                 failed_ranges=[], suspected_ranges=[]),
        )
        app.open_session(saved)
        app.jump_to_timestamp(65, '[01:05]')
        flash = app.output.tag_ranges('jump-flash')
        self.assertTrue(flash)
        self.assertIn('目标片段内容', app.output.get(flash[0], flash[1]))
        self.assertIn('[01:05]', app.status.get())

    def test_gui_queue_drawer_starts_collapsed_and_expands_on_task_or_toggle(self):
        gui, app = self.gui()
        self.assertFalse(app.queue_expanded)
        app.toggle_queue_drawer()
        self.assertTrue(app.queue_expanded)
        app.toggle_queue_drawer()
        self.assertFalse(app.queue_expanded)
        app.link.set('https://example.com/v1')
        runner = Mock(cancelled=False)
        runner.start.return_value = 43210
        runner.process.poll.return_value = None
        with patch.object(gui, 'JobRunner', return_value=runner):
            app.start()
        self.assertTrue(app.queue_expanded)
        self.assertIn('处理中', app.queue_toggle_var.get())

    def test_gui_inline_find_bar_highlights_and_steps_matches(self):
        gui, app = self.gui()
        saved = sessions.new_session(
            'k1',
            dict(title='测试视频', link='https://a/v', model='tiny', duration=120,
                 source='local_asr', extracted_at='t', fingerprint='f'),
            dict(status='complete', title='测试视频',
                 segments=[
                     dict(start=0, end=5, text='这里讲血脂指标'),
                     dict(start=10, end=15, text='后面再次提到血脂管理'),
                 ],
                 failed_ranges=[], suspected_ranges=[]),
        )
        app.open_session(saved)
        app._open_find_bar()
        app.find_query.set('血脂')
        self.assertEqual(app.find_count_var.get(), '1 / 2')
        self.assertEqual(len(app.output.tag_ranges('find-match')) // 2, 2)
        app._step_find(1)
        self.assertEqual(app.find_count_var.get(), '2 / 2')
        app._close_find_bar()
        self.assertFalse(app.output.tag_ranges('find-match'))
        self.assertEqual(app.find_count_var.get(), '')

    def test_gui_reader_banner_tracks_active_session_and_clears_on_new_session(self):
        gui, app = self.gui()
        self.assertEqual(app.reader_title_var.get(), '')
        app.open_session(self.session_with_transcript('测试正文'))
        self.assertEqual(app.reader_title_var.get(), '旧视频')
        self.assertIn('tiny', app.reader_source_var.get())
        app.new_session()
        self.assertEqual(app.reader_title_var.get(), '')
        self.assertEqual(app.reader_source_var.get(), '')

    def test_gui_chat_copy_selection_strips_hidden_markdown_and_falls_back_to_reply(self):
        gui, app = self.gui()
        saved = self.session_with_transcript('测试正文')
        sessions.append_message(saved, 'user', '总结')
        sessions.append_message(saved, 'assistant', '1. **核心观点**\n重点内容 **加粗词** [00:05]。')
        app.open_session(saved)
        # Select across the formatted assistant line and copy via Ctrl+C handler
        app.chat_messages.tag_add('sel', '4.0', '6.end')
        self.assertTrue(app._copy_widget_selection(app.chat_messages, app.chat_status))
        copied = app.root.clipboard_get()
        self.assertIn('核心观点', copied)
        self.assertIn('加粗词', copied)
        self.assertNotIn('**', copied)
        # Clear selection and verify header Copy button falls back to latest reply
        app.chat_messages.tag_remove('sel', '1.0', 'end')
        self.assertTrue(app.copy_chat())
        self.assertIn('核心观点', app.root.clipboard_get())
        self.assertEqual(app.chat_status.get(), '已复制最新回复')

    def test_gui_sidebar_indicator_layout_omits_tree_disclosure_and_fits_column(self):
        gui, app = self.gui()
        layout = str(app.style.layout('Treeview.Item'))
        self.assertNotIn('Treeitem.indicator', layout)
        self.assertLessEqual(app.chat_done_icon.width(), int(app.session_list.column('#0', 'width')))


if __name__=='__main__': unittest.main()

