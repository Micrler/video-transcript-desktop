from datetime import datetime, timezone
import sessions
import chat_client
import chat_context
import re
import threading
import json
import os
import queue
import sqlite3
import time
import tkinter as tk
from task_queue import TaskQueue
from pathlib import Path
from tkinter import ttk, filedialog, messagebox

from app_core import (
    transcript_fingerprint, MODEL_LABELS, PYTHON, JobRunner, parse_link, build_command, display_text,
    cleanup_own_lock, cleanup_finished_jobs, credential_platform,
    COOKIE_PLATFORM_NAMES, cookie_state_label, import_credential_file, import_credential_text,
    load_cookie_files, save_cookie_files, stamp,
)
from browser_login import BrowserLoginCancelled, capture_browser_login
import ui_theme


# --- design tokens (live palette comes from ui_theme.THEMES) -----------------
_DEFAULT_THEME = ui_theme.THEMES['dark']
BG = _DEFAULT_THEME['bg']
SURFACE = _DEFAULT_THEME['surface']
BORDER = _DEFAULT_THEME['border']
TEXT = _DEFAULT_THEME['text']
TEXT_SUB = _DEFAULT_THEME['text_sub']
TEXT_MUTED = _DEFAULT_THEME['text_muted']
PRIMARY = _DEFAULT_THEME['primary']
PRIMARY_ACTIVE = _DEFAULT_THEME['accent_cyan']
PRIMARY_DISABLED = _DEFAULT_THEME['primary_disabled_bg']
PRIMARY_SOFT = _DEFAULT_THEME['secondary_bg']
HOVER = _DEFAULT_THEME['tree_hover']
DANGER = _DEFAULT_THEME['danger']
TROUGH = _DEFAULT_THEME['trough']
STAMP = _DEFAULT_THEME['stamp_fg']
CHIP_ACTIVE = _DEFAULT_THEME['chip_hover']

FONT_FAMILY = ui_theme.FONT_FAMILY
FONT_TITLE = (FONT_FAMILY, 16, 'bold')
FONT_DOC_TITLE = (FONT_FAMILY, 13, 'bold')
FONT_SECTION = (FONT_FAMILY, 11, 'bold')
FONT_BODY = (FONT_FAMILY, 10)
FONT_READER = (FONT_FAMILY, 11)
FONT_META = (FONT_FAMILY, 9)
FONT_BUBBLE = (FONT_FAMILY, 10)
FONT_BUBBLE_BOLD = (FONT_FAMILY, 10, 'bold')
FONT_BUBBLE_H = (FONT_FAMILY, 11, 'bold')

ROLE_LABELS = {'user': '你', 'assistant': '助手', 'error': '错误', 'system': '系统'}
ROLE_BODY_TAGS = {'user': 'user', 'assistant': 'assistant', 'error': 'error', 'system': 'system'}
TIMESTAMP_PATTERN = re.compile(r'^\[\d+:\d{2}( - \d+:\d{2})?\]')
EMPTY_TRANSCRIPT = '第一份文字稿完成后会显示在这里。也可以从左侧打开历史会话。'
IDLE_STATUS = '无字幕时自动下载并转写。'
TASK_STATES = dict(waiting='排队中', running='处理中', done='已完成', partial='部分完成',
                   failed='失败', cancelled='已停止', interrupted='已中断')
CHAT_SHORTCUTS = 'Enter 发送 · Shift+Enter 换行 · 点击 [mm:ss] 定位原文'


class TranscriptApp:
    def __init__(self, root, data_dir=None):
        self.root=root; self.events=queue.Queue(); self.runner=None; self.text_value=''
        self.plan={}; self.last_error=''; self.started=0
        self.current_model = 'tiny'
        self.session = self.session_file = self.current_key = None
        self.extraction_active = False
        self.job_metadata = None
        self.login_platform = None
        self.browser_login_active = False
        self.browser_login_cancel = None
        self.browser_login_thread = None
        self.login_buttons = {}
        self.credential_import_buttons = []
        self.cleaned_bytes = 0
        self.data=Path(data_dir or Path(__file__).resolve().parent/'data')
        self.cache=self.data/'cache'; self.data.mkdir(parents=True,exist_ok=True)
        self.prefs_file = self.data / 'ui_prefs.json'
        self.theme_name = self._load_theme_name()
        self.theme = ui_theme.THEMES[self.theme_name]
        self.mono_font = ui_theme.pick_mono_font(root)
        self._anim_tick = 0
        self._jump_after_ids = []
        self._placeholders = []
        self.tasks = TaskQueue(self.data / 'queue.sqlite3')
        self.active_task = None
        self.pending_finish = None
        self.active_stage = '处理中'
        self.queue_rows = {}
        self.queue_expanded = False
        self._queue_user_override = None
        self._last_outer_width = 0
        self._initial_layout_done = False
        self._reader_full_title = ''
        self._find_matches = []
        self._find_index = -1
        self.next_queue_check = 0
        self.closing = False
        self.credentials_file=self.data/'credentials.json'
        self.cookies=load_cookie_files(self.credentials_file)
        try: cleaned=cleanup_finished_jobs(self.cache)
        except OSError: cleaned=0
        root.title('视频文字稿 · AI Studio');root.geometry('1400x820');root.minsize(1024,640)
        root.configure(bg=self.theme['bg'])
        self._app_icon = ui_theme.make_app_icon(root, 48)
        self._header_icon = ui_theme.make_app_icon(root, 26)
        try:
            root.iconphoto(False, self._app_icon)
        except tk.TclError:
            pass
        self.style = ttk.Style(root)
        self._apply_theme(self.style)
        ui_theme.apply_window_chrome(root, self.theme)
        self._chrome_applied = False
        root.bind('<Map>', self._ensure_window_chrome, add='+')
        start_note=(f'已清理历史音频缓存 {cleaned/1048576:.1f} MB（文字稿均已保留）。'
                    if cleaned else IDLE_STATUS)
        self.status=tk.StringVar(value=start_note)

        # --- Hero top bar ----------------------------------------------------
        self.header_bar = tk.Frame(root, bg=self.theme['header_bg'], padx=14, pady=5)
        self.header_bar.pack(fill='x')
        brand = tk.Frame(self.header_bar, bg=self.theme['header_bg'])
        brand.pack(side='left')
        self.brand_icon_label = tk.Label(brand, image=self._header_icon, bg=self.theme['header_bg'], bd=0)
        self.brand_icon_label.pack(side='left', padx=(0, 9))
        self.brand_title_label = ttk.Label(brand, text='视频文字稿', style='Header.TLabel')
        self.brand_title_label.pack(side='left')
        self.brand_badge = tk.Label(
            brand, text='AI STUDIO', font=(self.mono_font, 8, 'bold'),
            bg=self.theme['chip_bg'], fg=self.theme['accent_cyan'],
            padx=7, pady=2, bd=0,
            highlightthickness=1, highlightbackground=self.theme['chip_border'],
        )
        self.brand_badge.pack(side='left', padx=(9, 10))
        self.waveform = ui_theme.WaveformPulse(brand, self.theme, bars=7, width=42, height=18)
        self.waveform.pack(side='left')
        self.activity_text = tk.StringVar(value='就绪')
        self.activity_badge = tk.Label(
            brand, textvariable=self.activity_text, font=FONT_META,
            bg=self.theme['header_bg'], fg=self.theme['text_muted'], padx=8,
        )
        self.activity_badge.pack(side='left')

        self.pane_buttons = {}
        for name, label in (('sidebar', '隐藏会话'), ('chat', '隐藏对话')):
            button = ttk.Button(self.header_bar, text=label, style='Ghost.TButton',
                                command=lambda pane=name: self.toggle_pane(pane))
            self.pane_buttons[name] = button
        ttk.Button(self.header_bar, text='AI 设置', style='HeaderSecondary.TButton',
                   command=self.open_settings).pack(side='right')
        self.theme_button = ttk.Button(self.header_bar, text=self.theme['toggle_text'],
                                       style='Ghost.TButton', command=self.toggle_theme)
        self.theme_button.pack(side='right', padx=(0, 6))
        self.header_divider = tk.Frame(self.header_bar, width=1, height=18, bg=self.theme['border'])
        self.header_divider.pack(side='right', padx=(4, 9), pady=4)
        for name in ('chat', 'sidebar'):
            self.pane_buttons[name].pack(side='right', padx=(0, 5))

        self.header_aurora = ui_theme.GradientLine(
            root,
            (self.theme['primary_grad_start'], self.theme['accent_cyan'], self.theme['accent_violet']),
            height=2,
            bg=self.theme['bg'],
        )
        self.header_aurora.pack(fill='x')

        main = ttk.Frame(root, padding=(10, 7, 10, 9))
        main.pack(fill='both', expand=True)
        outer = self.outer = ttk.PanedWindow(main, orient='horizontal')
        outer.pack(fill='both', expand=True)
        self.sidebar = ttk.Frame(outer, width=246)
        outer.add(self.sidebar, weight=0)
        panes = self.panes = ttk.PanedWindow(outer, orient='horizontal')
        outer.add(panes, weight=1)
        self.left = ttk.Frame(panes, width=620)
        self.chat = ttk.Frame(panes, width=460)
        panes.add(self.left, weight=3)
        panes.add(self.chat, weight=2)
        self._build_sidebar()
        self._build_transcript()
        self._build_chat()
        outer.bind('<Configure>', self._on_outer_configure)
        root.bind('<Control-f>', self._open_find_bar)
        root.bind('<Control-F>', self._open_find_bar)
        self.refresh_sessions()
        self.refresh_queue()
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(100,self.poll);self.entry.focus_set()

    def _load_theme_name(self):
        try:
            saved = json.loads(self.prefs_file.read_text(encoding='utf-8')).get('theme')
            if saved in ui_theme.THEMES:
                return saved
        except (OSError, ValueError, AttributeError):
            pass
        return 'dark'

    def _save_theme_name(self):
        try:
            self.prefs_file.write_text(json.dumps({'theme': self.theme_name}, indent=2), encoding='utf-8')
        except OSError:
            pass

    def _ensure_window_chrome(self, _event=None):
        if not self._chrome_applied:
            self._chrome_applied = True
            ui_theme.apply_window_chrome(self.root, self.theme)

    def _apply_theme(self, style):
        ui_theme.apply_ttk_theme(self.root, style, self.theme, self.mono_font)

    def toggle_theme(self):
        self.theme_name = 'light' if self.theme_name == 'dark' else 'dark'
        self.theme = ui_theme.THEMES[self.theme_name]
        self._save_theme_name()
        self._refresh_theme_widgets()

    def _refresh_theme_widgets(self):
        t = self.theme
        self._apply_theme(self.style)
        self.root.configure(bg=t['bg'])
        ui_theme.apply_window_chrome(self.root, t)
        self.theme_button.configure(text=t['toggle_text'])
        # Header
        self.header_bar.configure(bg=t['header_bg'])
        self.brand_icon_label.master.configure(bg=t['header_bg'])
        self.brand_icon_label.configure(bg=t['header_bg'])
        self.brand_badge.configure(bg=t['chip_bg'], fg=t['accent_cyan'], highlightbackground=t['chip_border'])
        self.waveform.set_theme(t)
        self.activity_badge.configure(bg=t['header_bg'], fg=t['accent_cyan'] if self._is_studio_busy() else t['text_muted'])
        self.header_divider.configure(bg=t['border'])
        self.header_aurora.configure(bg=t['bg'])
        self.header_aurora.set_colors((t['primary_grad_start'], t['accent_cyan'], t['accent_violet']))
        # Cards & accent hairlines
        for card in (self.sidebar_card, self.form_card, self.paper_card, self.chat_card):
            card.configure(bg=t['surface'], highlightbackground=t['border'])
        self.sidebar_accent.set_colors(t['card_accent_sidebar'])
        self.form_accent.set_colors(t['card_accent_form'])
        self.reader_accent.set_colors(t['card_accent_reader'])
        self.chat_accent.set_colors(t['card_accent_chat'])
        self.sidebar_dot.configure(bg=t['surface'], fg=t['accent_indigo'])
        self.form_dot.configure(bg=t['surface'], fg=t['accent_cyan'])
        self.reader_dot.configure(bg=t['surface'], fg=t['accent_cyan'])
        self.chat_dot.configure(bg=t['surface'], fg=t['accent_violet'])
        self.session_count_badge.configure(bg=t['chip_bg'], fg=t['chip_fg'])
        self.cookie_badge.configure(bg=t['chip_bg'], fg=t['accent_emerald'])
        self.reader_meta_badge.configure(bg=t['chip_bg'], fg=t['chip_fg'])
        self.reader_banner.configure(bg=t['surface_alt'])
        self.reader_title_label.configure(bg=t['surface_alt'], fg=t['text'])
        self.reader_source_badge.configure(bg=t['chip_bg'], fg=t['chip_fg'])
        self.reader_banner_sep.configure(bg=t['border_soft'])
        self.find_bar.configure(bg=t['surface'])
        self.find_count_label.configure(bg=t['surface'], fg=t['text_muted'])
        self.find_bar_sep.configure(bg=t['border_soft'])
        self.queue_box.configure(bg=t['surface_deep'], highlightbackground=t['border_soft'])
        # Sidebar icons & menu
        self.chat_done_icon = ui_theme.make_done_icon(self.root, t)
        self.chat_spinner_frames = ui_theme.make_spinner_frames(self.root, t)
        self.session_list.tag_configure('hover', background=t['tree_hover'])
        for menu in (self.session_menu, self.output_menu, self.chat_menu):
            menu.configure(bg=t['surface_alt'], fg=t['text'],
                           activebackground=t['primary'], activeforeground='#FFFFFF')
        for iid in self.session_list.get_children():
            self._update_session_indicator(iid)
        # Queue tags
        self._configure_queue_tags()
        # Transcript reader
        self.output.configure(bg=t['surface'], fg=t['text'], insertbackground=t['accent_cyan'],
                              selectbackground=t['select_bg'], selectforeground=t['select_fg'])
        self._configure_output_tags()
        # Chat messages & unified composer
        self.chat_messages.configure(bg=t['surface'], fg=t['assistant_fg'], insertbackground=t['accent_cyan'],
                                     selectbackground=t['select_bg'], selectforeground=t['select_fg'])
        self._configure_chat_tags()
        self.chat_empty_overlay.configure(bg=t['surface'])
        self.chat_empty_glyph.configure(bg=t['surface'], fg=t['accent_violet'])
        self.chat_empty_title.configure(bg=t['surface'], fg=t['text'])
        self.chat_empty_hint.configure(bg=t['surface'], fg=t['text_muted'])
        focused_chat = (self.root.focus_get() is self.chat_input)
        self.chat_composer_box.configure(
            bg=t['surface_deep'],
            highlightbackground=t['border_focus'] if focused_chat else t['border'],
        )
        self.chat_composer_bar.configure(bg=t['surface_deep'])
        self.chat_shortcut_hint.configure(bg=t['surface_deep'], fg=t['text_muted'])
        self.chat_input.configure(bg=t['surface_deep'], fg=t['text'],
                                  insertbackground=t['accent_cyan'],
                                  selectbackground=t['select_bg'], selectforeground=t['select_fg'])
        for placeholder in self._placeholders:
            placeholder.apply_theme(t)
        for dlg_attr in ('settings_dialog', 'credentials_dialog'):
            dlg = getattr(self, dlg_attr, None)
            if dlg and dlg.winfo_exists():
                dlg.configure(bg=t['surface'])
                ui_theme.apply_window_chrome(dlg, t)

    def _is_studio_busy(self):
        return bool(self.extraction_active or self.chat_busy or self.background_chat)

    def _sync_activity_visuals(self):
        busy = self._is_studio_busy()
        self.waveform.set_active(busy)
        if self.extraction_active and (self.chat_busy or self.background_chat):
            label = f'{self.active_stage} · AI 生成中'
        elif self.extraction_active:
            label = f'提取中 · {self.active_stage}'
        elif self.chat_busy or self.background_chat:
            label = 'AI 思考生成中'
        else:
            label = '就绪'
        if self.activity_text.get() != label:
            self.activity_text.set(label)
        self.activity_badge.configure(fg=self.theme['accent_cyan'] if busy else self.theme['text_muted'])

    def _build_sidebar(self):
        t = self.theme
        self.completed_chats = set()
        self.chat_done_icon = ui_theme.make_done_icon(self.root, t)
        self.chat_spinner_frames = ui_theme.make_spinner_frames(self.root, t)
        card = self.sidebar_card = tk.Frame(self.sidebar, bg=t['surface'],
                                            highlightbackground=t['border'], highlightthickness=1)
        card.pack(fill='both', expand=True)
        self.sidebar_accent = ui_theme.GradientLine(card, t['card_accent_sidebar'], height=2, bg=t['surface'])
        self.sidebar_accent.pack(fill='x')
        head = ttk.Frame(card, style='Card.TFrame', padding=(10, 7, 8, 5))
        head.pack(fill='x')
        self.sidebar_dot = tk.Label(head, text='●', font=(FONT_FAMILY, 7), bg=t['surface'], fg=t['accent_indigo'])
        self.sidebar_dot.pack(side='left', padx=(0, 5))
        ttk.Label(head, text='会话', style='CardSection.TLabel').pack(side='left')
        self.session_count_var = tk.StringVar(value='0')
        self.session_count_badge = tk.Label(head, textvariable=self.session_count_var,
                                            font=(self.mono_font, 8, 'bold'),
                                            bg=t['chip_bg'], fg=t['chip_fg'], padx=6, pady=1)
        self.session_count_badge.pack(side='left', padx=(6, 0))
        self.new_session_button = ttk.Button(head, text='＋ 新会话', style='CardAction.TButton',
                                             command=self.new_session)
        self.new_session_button.pack(side='right')
        self.session_search = tk.StringVar()
        self.session_search_entry = ttk.Entry(card, textvariable=self.session_search, width=1)
        self.session_search_entry.pack(fill='x', padx=8, pady=(2, 7))
        self._placeholders.append(
            ui_theme.PlaceholderOverlay(self.session_search_entry, self.session_search, '搜索标题或链接', t)
        )
        ttk.Separator(card).pack(fill='x')
        sidebar_footer = ttk.Frame(card, style='Card.TFrame', padding=(10, 5, 10, 5))
        sidebar_footer.pack(side='bottom', fill='x')
        ttk.Label(sidebar_footer, text='右键会话可删除', style='CardMeta.TLabel').pack(side='left')
        ttk.Separator(card).pack(side='bottom', fill='x')
        history = ttk.Frame(card, style='Card.TFrame', padding=(5, 4, 2, 4))
        history.pack(fill='both', expand=True)
        history.rowconfigure(0, weight=1)
        history.columnconfigure(0, weight=1)
        scroll = ttk.Scrollbar(history)
        scroll.grid(row=0, column=1, sticky='ns')
        self.session_list = ttk.Treeview(history, columns=('title',), show='tree', selectmode='browse',
                                         yscrollcommand=scroll.set)
        self.session_list.column('#0', width=22, minwidth=22, stretch=False)
        self.session_list.column('title', width=165, minwidth=0)
        self.session_list.grid(row=0, column=0, sticky='nsew')
        scroll.configure(command=self.session_list.yview)
        self.session_empty = ttk.Label(history, style='CardMeta.TLabel')
        self.session_list.bind('<<TreeviewSelect>>', self._select_session)
        self.session_list.bind('<ButtonRelease-1>', self._acknowledge_chat_click)
        self.session_menu = tk.Menu(self.sidebar, tearoff=False, bg=t['surface_alt'], fg=t['text'],
                                    activebackground=t['primary'], activeforeground='#FFFFFF', bd=0)
        self.session_menu.add_command(label='删除会话', command=self._delete_selected_session)
        self.session_list.bind('<Button-3>', self._session_context_menu)
        self.session_list.tag_configure('hover', background=t['tree_hover'])
        self.session_list.bind('<Motion>', self._hover_session)
        self.session_list.bind('<Leave>', self._leave_session)
        self.session_search.trace_add('write', lambda *_: self.refresh_sessions())

    def _configure_queue_tags(self):
        t = self.theme
        self.queue_view.tag_configure('waiting', foreground=t['accent_amber'])
        self.queue_view.tag_configure('running', foreground=t['accent_cyan'])
        self.queue_view.tag_configure('done', foreground=t['accent_emerald'])
        self.queue_view.tag_configure('partial', foreground=t['accent_amber'])
        self.queue_view.tag_configure('failed', foreground=t['danger'])
        self.queue_view.tag_configure('interrupted', foreground=t['danger'])
        self.queue_view.tag_configure('cancelled', foreground=t['text_muted'])

    def _configure_output_tags(self):
        t = self.theme
        self.output.tag_configure('doc-title', foreground=t['heading_fg'], font=FONT_DOC_TITLE,
                                  spacing1=2, spacing3=6)
        self.output.tag_configure('stamp', foreground=t['stamp_fg'], background=t['stamp_bg'],
                                  font=(self.mono_font, 9, 'bold'))
        self.output.tag_configure('warn-gap', foreground=t['warn_fg'], background=t['warn_bg'],
                                  font=(FONT_FAMILY, 10, 'bold'))
        self.output.tag_configure('find-match', background=t['find_match_bg'], foreground=t['text'])
        self.output.tag_configure('find-current', background=t['find_current_bg'], foreground=t['find_current_fg'])
        self.output.tag_configure('jump-flash', background=t['stamp_flash_bg'], foreground=t['heading_fg'])
        self.output.tag_configure('empty', foreground=t['text_muted'], font=FONT_BODY)

    def _build_transcript(self):
        t = self.theme
        # --- Compact Omni Command Dock + Collapsible Queue Drawer ------------
        form_card = self.form_card = tk.Frame(self.left, bg=t['surface'],
                                              highlightbackground=t['border'], highlightthickness=1)
        form_card.pack(fill='x', pady=(0, 8))
        self.form_accent = ui_theme.GradientLine(form_card, t['card_accent_form'], height=2, bg=t['surface'])
        self.form_accent.pack(fill='x')
        form = self.form_body = ttk.Frame(form_card, style='Card.TFrame', padding=(11, 8, 11, 7))
        form.pack(fill='x')

        # Row 1: Full-width URL entry + primary CTA
        row = ttk.Frame(form, style='Card.TFrame')
        row.pack(fill='x')
        row.columnconfigure(0, weight=1)
        self.link = tk.StringVar()
        self.entry = ttk.Entry(row, textvariable=self.link, width=1)
        self.entry.grid(row=0, column=0, sticky='ew', padx=(0, 8))
        self._placeholders.append(
            ui_theme.PlaceholderOverlay(self.entry, self.link, '粘贴 B站 / YouTube / 抖音 链接或分享文案，按 Enter 提取…', t)
        )
        self.entry.bind('<Return>', lambda event: self.start())
        self.extract_button = ttk.Button(row, text='加入提取队列', style='Primary.TButton', command=self.start)
        self.extract_button.grid(row=0, column=1)

        # Row 2: Compact controls strip (Model + Login + Queue drawer toggle pill)
        options = ttk.Frame(form, style='Card.TFrame')
        options.pack(fill='x', pady=(6, 0))
        ttk.Label(options, text='模型', style='CardMeta.TLabel').pack(side='left', padx=(0, 5))
        self.model_label = tk.StringVar(value=next(iter(MODEL_LABELS)))
        self.model_picker = ttk.Combobox(options, textvariable=self.model_label, values=list(MODEL_LABELS),
                                         width=11, state='readonly')
        self.model_picker.pack(side='left')
        self.cookie_button = ttk.Button(options, text='登录平台…', style='CardAction.TButton',
                                        command=self.open_credentials_dialog)
        self.cookie_button.pack(side='left', padx=(6, 0))
        self.queue_toggle_var = tk.StringVar(value='队列 ▾')
        self.queue_toggle_button = ttk.Button(options, textvariable=self.queue_toggle_var,
                                              style='QueuePill.TButton', command=self.toggle_queue_drawer)
        self.queue_toggle_button.pack(side='right')

        # Row 3: Slim live status strip + inline logged-in credential badge
        status_row = self.status_row = ttk.Frame(form, style='Card.TFrame')
        status_row.pack(fill='x', pady=(6, 0))
        status_row.columnconfigure(1, weight=1, minsize=60)
        self.form_dot = tk.Label(status_row, text='●', font=(FONT_FAMILY, 7), bg=t['surface'], fg=t['accent_cyan'])
        self.form_dot.grid(row=0, column=0, sticky='nw', padx=(0, 5), pady=(2, 0))
        self.status_detail = ttk.Label(status_row, textvariable=self.status, style='CardMeta.TLabel',
                                       wraplength=320, justify='left', anchor='w')
        self.status_detail.grid(row=0, column=1, sticky='ew')
        self.cookie_state = tk.StringVar(value=cookie_state_label(self.cookies))
        self.cookie_badge = tk.Label(status_row, textvariable=self.cookie_state, font=(FONT_FAMILY, 8),
                                     bg=t['chip_bg'], fg=t['accent_emerald'], padx=6, pady=1)

        def show_credentials(*_):
            if self.cookie_state.get():
                self.cookie_badge.grid(row=0, column=2, sticky='ne', padx=(8, 0))
            else:
                self.cookie_badge.grid_remove()
            self._sync_status_wrap()

        self.cookie_state.trace_add('write', show_credentials)
        status_row.bind('<Configure>', self._sync_status_wrap)
        show_credentials()

        self.bar = ttk.Progressbar(form, mode='determinate', style='Thin.Horizontal.TProgressbar')

        # Collapsible Queue Drawer (hidden when idle, auto-expands when tasks run/wait)
        drawer = self.queue_drawer = ttk.Frame(form, style='Card.TFrame')
        ttk.Separator(drawer).pack(fill='x', pady=(7, 5))
        queue_head = ttk.Frame(drawer, style='Card.TFrame')
        queue_head.pack(fill='x', pady=(0, 4))
        self.queue_caption = tk.StringVar(value='提取队列')
        ttk.Label(queue_head, textvariable=self.queue_caption, style='CardSection.TLabel').pack(side='left')
        self.queue_action = ttk.Button(queue_head, text='打开文字稿', style='CardAction.TButton',
                                       command=self.selected_task_action)
        self.queue_action.pack(side='right')
        self.queue_box = tk.Frame(drawer, bg=t['surface_deep'],
                                  highlightbackground=t['border_soft'], highlightthickness=1)
        self.queue_box.pack(fill='x')
        self.queue_view = ttk.Treeview(self.queue_box, show='headings', columns=('status', 'video'),
                                       style='Queue.Treeview', height=3, selectmode='browse')
        for name, label, width in (('status', '状态', 74), ('video', '视频', 180)):
            self.queue_view.heading(name, text=label, anchor='w')
            self.queue_view.column(name, width=width, minwidth=45, stretch=name == 'video')
        qscroll = ttk.Scrollbar(self.queue_box, command=self.queue_view.yview)
        qscroll.pack(side='right', fill='y')
        self.queue_view.configure(yscrollcommand=qscroll.set)
        self.queue_view.pack(fill='x', expand=True)
        self._configure_queue_tags()
        self.queue_view.bind('<<TreeviewSelect>>', self.queue_selection)
        self.queue_view.bind('<Double-1>', self.open_queue_result)
        self.queue_detail = tk.StringVar()
        self.queue_detail_label = ttk.Label(drawer, style='CardMeta.TLabel', textvariable=self.queue_detail,
                                            anchor='w', wraplength=360, justify='left')
        self.queue_detail_label.bind('<Configure>', self._wrap_status)

        # --- Elevated Editorial Transcript Workspace -------------------------
        paper = self.paper_card = tk.Frame(self.left, bg=t['surface'],
                                           highlightbackground=t['border'], highlightthickness=1)
        paper.pack(fill='both', expand=True)
        self.reader_accent = ui_theme.GradientLine(paper, t['card_accent_reader'], height=2, bg=t['surface'])
        self.reader_accent.pack(fill='x')
        head = self.reader_head = ttk.Frame(paper, style='Card.TFrame', padding=(12, 6, 8, 6))
        head.pack(fill='x')
        self.reader_dot = tk.Label(head, text='●', font=(FONT_FAMILY, 7), bg=t['surface'], fg=t['accent_cyan'])
        self.reader_dot.pack(side='left', padx=(0, 5))
        ttk.Label(head, text='文字稿', style='CardSection.TLabel').pack(side='left')
        self.reader_meta = tk.StringVar()
        self.reader_meta_badge = tk.Label(head, textvariable=self.reader_meta, font=(self.mono_font, 8),
                                          bg=t['chip_bg'], fg=t['chip_fg'], padx=6, pady=1)
        head.bind('<Configure>', self._sync_reader_meta_visibility)
        self.save_button = ttk.Button(head, text='保存为 TXT', style='CardAction.TButton',
                                      command=self.save, state='disabled')
        self.save_button.pack(side='right')
        self.copy_button = ttk.Button(head, text='复制全文', style='CardAction.TButton',
                                      command=self.copy, state='disabled')
        self.copy_button.pack(side='right', padx=(0, 3))
        self.find_toggle_button = ttk.Button(head, text='查找', style='CardAction.TButton',
                                             command=self.toggle_find_bar)
        self.find_toggle_button.pack(side='right', padx=(0, 3))
        self.reader_head_sep = ttk.Separator(paper)
        self.reader_head_sep.pack(fill='x')

        # Pinned single-line current-video banner (packed only when a session is open)
        self.reader_banner = tk.Frame(paper, bg=t['surface_alt'], padx=12, pady=5)
        self.reader_source_var = tk.StringVar()
        self.reader_source_badge = tk.Label(self.reader_banner, textvariable=self.reader_source_var,
                                            font=(FONT_FAMILY, 8), bg=t['chip_bg'], fg=t['chip_fg'],
                                            padx=6, pady=1)
        self.reader_source_badge.pack(side='right', padx=(8, 0))
        self.reader_title_var = tk.StringVar()
        self.reader_title_label = tk.Label(self.reader_banner, textvariable=self.reader_title_var,
                                           font=(FONT_FAMILY, 9, 'bold'), bg=t['surface_alt'], fg=t['text'],
                                           anchor='w', width=1)
        self.reader_title_label.pack(side='left', fill='x', expand=True)
        self.reader_title_label.bind('<Configure>', self._truncate_reader_title)
        self.reader_banner_sep = tk.Frame(paper, height=1, bg=t['border_soft'])

        # Collapsible 1-row inline find bar (Ctrl+F / 查找 button)
        self.find_bar = tk.Frame(paper, bg=t['surface'], padx=10, pady=5)
        self.find_query = tk.StringVar()
        self.find_entry = ttk.Entry(self.find_bar, textvariable=self.find_query, width=1)
        self.find_entry.pack(side='left', fill='x', expand=True, padx=(0, 6))
        self._placeholders.append(
            ui_theme.PlaceholderOverlay(self.find_entry, self.find_query, '在文字稿中查找关键字 (Enter 下一个)…', t)
        )
        self.find_count_var = tk.StringVar(value='')
        self.find_count_label = tk.Label(self.find_bar, textvariable=self.find_count_var,
                                         font=(self.mono_font, 8), bg=t['surface'], fg=t['text_muted'], padx=4)
        self.find_count_label.pack(side='left', padx=(0, 4))
        ttk.Button(self.find_bar, text='↑', style='CardAction.TButton',
                   command=lambda: self._step_find(-1)).pack(side='left', padx=(0, 2))
        ttk.Button(self.find_bar, text='↓', style='CardAction.TButton',
                   command=lambda: self._step_find(1)).pack(side='left', padx=(0, 2))
        ttk.Button(self.find_bar, text='✕', style='CardAction.TButton',
                   command=self._close_find_bar).pack(side='left')
        self.find_entry.bind('<Return>', lambda _e: self._step_find(1))
        self.find_entry.bind('<Shift-Return>', lambda _e: self._step_find(-1))
        self.find_entry.bind('<Escape>', self._close_find_bar)
        self.find_query.trace_add('write', lambda *_: self._run_find())
        self.find_bar_sep = tk.Frame(paper, height=1, bg=t['border_soft'])

        reader = self.reader_container = ttk.Frame(paper, style='Card.TFrame')
        reader.pack(fill='both', expand=True)
        scroll = ttk.Scrollbar(reader)
        scroll.pack(side='right', fill='y')
        self.output = tk.Text(reader, width=1, height=1, wrap='word', font=FONT_READER,
                              bg=t['surface'], fg=t['text'], relief='flat', highlightthickness=0,
                              padx=20, pady=12, spacing1=0, spacing2=2, spacing3=1, cursor='xterm',
                              insertbackground=t['accent_cyan'],
                              selectbackground=t['select_bg'], selectforeground=t['select_fg'],
                              yscrollcommand=scroll.set)
        self.output.pack(fill='both', expand=True)
        scroll.configure(command=self.output.yview)
        self._configure_output_tags()
        self._bind_readonly_copy(self.output, self.status)
        self.output_menu = tk.Menu(self.output, tearoff=False, bg=t['surface_alt'], fg=t['text'],
                                   activebackground=t['primary'], activeforeground='#FFFFFF', bd=0)
        self.output_menu.add_command(
            label='复制选中', command=lambda: self._copy_widget_selection(self.output, self.status))
        self.output_menu.add_command(label='复制全文', command=self.copy)
        self.output_menu.add_separator()
        self.output_menu.add_command(label='全选', command=lambda: self._select_all_text(self.output))
        self.output.bind('<Button-3>', self._output_context_menu)
        self.show(EMPTY_TRANSCRIPT)
        ttk.Separator(paper).pack(fill='x')
        footer = ttk.Frame(paper, style='Card.TFrame', padding=(10, 5, 12, 5))
        footer.pack(fill='x')
        self.analysis_button = ttk.Button(footer, text='AI 分析全文', style='Secondary.TButton',
                                          command=self.run_analysis)
        self.analysis_button.pack(side='left', padx=(0, 4))
        self.reanalyze_button = ttk.Button(footer, text='重新分析', style='CardAction.TButton',
                                           command=lambda: self.run_analysis(force=True))
        self.reanalyze_button.pack(side='left')
        self.count = tk.StringVar()
        ttk.Label(footer, textvariable=self.count, style='CardAccent.TLabel').pack(side='right')

    @staticmethod
    def _wrap_status(event):
        width = max(1, event.width)
        if int(event.widget.cget('wraplength')) != width:
            event.widget.configure(wraplength=width)

    def _sync_status_wrap(self, _event=None):
        row_w = self.status_row.winfo_width()
        if row_w <= 1:
            return
        badge_w = (self.cookie_badge.winfo_reqwidth() + 10) if self.cookie_state.get() else 0
        avail = max(100, row_w - 22 - badge_w)
        if int(self.status_detail.cget('wraplength')) != avail:
            self.status_detail.configure(wraplength=avail)

    def _on_outer_configure(self, event=None):
        width = event.width if event is not None else self.outer.winfo_width()
        if width < 400:
            return
        if not self._initial_layout_done:
            self._apply_sash_layout(width, force=True)
        elif abs(width - self._last_outer_width) >= 24:
            self._apply_sash_layout(width, force=False)

    def _apply_sash_layout(self, width, force=False):
        if width < 400:
            return
        outer_panes = self.outer.panes()
        sidebar_shown = str(self.sidebar) in outer_panes
        target_sidebar = 248 if width >= 1240 else max(198, min(232, int(width * 0.205)))
        if sidebar_shown and len(outer_panes) >= 2:
            try:
                cur_sidebar = self.outer.sashpos(0)
                if force or cur_sidebar <= 1:
                    self.outer.sashpos(0, target_sidebar)
                elif width < 1240 and cur_sidebar > target_sidebar + 10:
                    self.outer.sashpos(0, target_sidebar)
                elif width >= 1240 and cur_sidebar < 240:
                    self.outer.sashpos(0, target_sidebar)
            except tk.TclError:
                pass
        inner_panes = self.panes.panes()
        if str(self.left) in inner_panes and str(self.chat) in inner_panes and len(inner_panes) >= 2:
            try:
                sidebar_used = (self.outer.sashpos(0) + 8) if sidebar_shown else 0
                rem = max(320, width - sidebar_used)
                left_w = int(rem * 0.57)
                if rem >= 710:
                    left_w = max(395, min(rem - 315, left_w))
                self.panes.sashpos(0, left_w)
            except tk.TclError:
                pass
        self._initial_layout_done = True
        self._last_outer_width = width

    def set_queue_expanded(self, expanded, *, user=False):
        expanded = bool(expanded)
        if user:
            self._queue_user_override = expanded
        if self.queue_expanded != expanded:
            self.queue_expanded = expanded
            if expanded:
                self.queue_drawer.pack(fill='x')
            else:
                self.queue_drawer.pack_forget()
        self._update_queue_toggle_button(list(self.queue_rows.values()))

    def toggle_queue_drawer(self):
        self.set_queue_expanded(not self.queue_expanded, user=True)

    def _update_queue_toggle_button(self, rows):
        arrow = '▴' if self.queue_expanded else '▾'
        waiting = sum(r['state'] == 'waiting' for r in rows)
        running = sum(r['state'] == 'running' for r in rows)
        total = len(rows)
        if running:
            suffix = f' +{waiting}' if waiting else ''
            self.queue_toggle_var.set(f'处理中{suffix} {arrow}')
            self.queue_toggle_button.configure(style='QueueActive.TButton')
        elif waiting:
            self.queue_toggle_var.set(f'排队 {waiting} {arrow}')
            self.queue_toggle_button.configure(style='QueueActive.TButton')
        elif total:
            self.queue_toggle_var.set(f'队列 · {total} {arrow}')
            self.queue_toggle_button.configure(style='QueuePill.TButton')
        else:
            self.queue_toggle_var.set(f'队列 {arrow}')
            self.queue_toggle_button.configure(style='QueuePill.TButton')

    def _sync_queue_detail_visibility(self):
        if self.queue_detail.get().strip():
            if not self.queue_detail_label.winfo_ismapped():
                self.queue_detail_label.pack(fill='x', pady=(4, 0))
        else:
            self.queue_detail_label.pack_forget()

    def _truncate_reader_title(self, _event=None):
        title = self._reader_full_title
        if not title:
            self.reader_title_var.set('')
            return
        avail = self.reader_title_label.winfo_width() - 6
        if avail <= 24:
            self.reader_title_var.set(title)
            return
        try:
            from tkinter import font as tkfont
            fnt = tkfont.Font(root=self.root, font=self.reader_title_label.cget('font'))
            if fnt.measure(title) <= avail:
                self.reader_title_var.set(title)
                return
            lo, hi = 1, len(title)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if fnt.measure(title[:mid] + '…') <= avail:
                    lo = mid
                else:
                    hi = mid - 1
            self.reader_title_var.set(title[:lo] + '…')
        except Exception:
            self.reader_title_var.set(title)

    def _open_find_bar(self, _event=None):
        if not self.find_bar.winfo_ismapped():
            self.find_bar.pack(fill='x', before=self.reader_container)
            self.find_bar_sep.pack(fill='x', before=self.reader_container)
        self.find_entry.focus_set()
        self.find_entry.selection_range(0, 'end')
        self._run_find()
        return 'break'

    def toggle_find_bar(self):
        if self.find_bar.winfo_ismapped():
            self._close_find_bar()
        else:
            self._open_find_bar()

    def _close_find_bar(self, _event=None):
        self.find_bar.pack_forget()
        self.find_bar_sep.pack_forget()
        self.output.tag_remove('find-match', '1.0', 'end')
        self.output.tag_remove('find-current', '1.0', 'end')
        self._find_matches = []
        self._find_index = -1
        self.find_count_var.set('')
        return 'break'

    def _run_find(self):
        widget = self.output
        widget.tag_remove('find-match', '1.0', 'end')
        widget.tag_remove('find-current', '1.0', 'end')
        self._find_matches = []
        self._find_index = -1
        query = self.find_query.get().strip()
        if not query or self.text_value == '':
            self.find_count_var.set('')
            return
        start = '1.0'
        count_var = tk.IntVar()
        while True:
            pos = widget.search(query, start, stopindex='end', nocase=True, count=count_var)
            if not pos:
                break
            length = max(1, count_var.get())
            end = f'{pos}+{length}c'
            widget.tag_add('find-match', pos, end)
            self._find_matches.append((pos, end))
            start = end
        if self._find_matches:
            self._find_index = 0
            self._highlight_current_find()
        else:
            self.find_count_var.set('0 / 0')

    def _step_find(self, delta):
        if not self._find_matches:
            self._run_find()
            return 'break'
        self._find_index = (self._find_index + delta) % len(self._find_matches)
        self._highlight_current_find()
        return 'break'

    def _highlight_current_find(self):
        widget = self.output
        widget.tag_remove('find-current', '1.0', 'end')
        if not self._find_matches or self._find_index < 0:
            return
        pos, end = self._find_matches[self._find_index]
        widget.tag_add('find-current', pos, end)
        widget.tag_raise('find-current', 'find-match')
        widget.see(pos)
        self.find_count_var.set(f'{self._find_index + 1} / {len(self._find_matches)}')

    def toggle_pane(self, name):
        parent, pane = (self.outer, self.sidebar) if name == 'sidebar' else (self.panes, self.chat)
        if str(pane) in parent.panes():
            parent.forget(pane)
            self.pane_buttons[name].configure(text='显示会话' if name == 'sidebar' else '显示对话')
        elif name == 'sidebar':
            parent.insert(0, pane, weight=0)
            self.pane_buttons[name].configure(text='隐藏会话')
        else:
            parent.add(pane, weight=2)
            self.pane_buttons[name].configure(text='隐藏对话')
        self.root.update_idletasks()
        self._apply_sash_layout(self.outer.winfo_width(), force=True)

    def _send_shortcut(self, event=None):
        self.send_chat()
        return 'break'

    def _newline_shortcut(self, event=None):
        return None

    def _build_chat(self):
        t = self.theme
        self._partial_text = ''
        self._context_notice = ''
        self.chat_busy = False
        self.analysis_busy = False
        self.chat_cancel = None
        self._chat_generation = 0
        self.background_chat = None
        self.chat_started = 0
        self.chat_phase = ''
        self.chat_status = tk.StringVar(value='打开文字稿后即可提问')
        self.chat_client_factory = lambda cfg: chat_client.ChatClient(cfg)
        panel = self.chat_card = tk.Frame(self.chat, bg=t['surface'],
                                          highlightbackground=t['border'], highlightthickness=1)
        panel.pack(fill='both', expand=True)
        self.chat_accent = ui_theme.GradientLine(panel, t['card_accent_chat'], height=2, bg=t['surface'])
        self.chat_accent.pack(fill='x')
        head = ttk.Frame(panel, style='Card.TFrame', padding=(12, 6, 8, 6))
        head.pack(fill='x')
        self.chat_dot = tk.Label(head, text='●', font=(FONT_FAMILY, 7), bg=t['surface'], fg=t['accent_violet'])
        self.chat_dot.pack(side='left', padx=(0, 5))
        ttk.Label(head, text='AI 助手', style='CardSection.TLabel').pack(side='left')
        ttk.Button(head, text='清空', style='CardAction.TButton',
                   command=self.clear_chat).pack(side='right')
        ttk.Button(head, text='重试', style='CardAction.TButton',
                   command=self.retry_chat).pack(side='right', padx=(0, 2))
        self.chat_copy_button = ttk.Button(head, text='复制', style='CardAction.TButton',
                                           command=self.copy_chat)
        self.chat_copy_button.pack(side='right', padx=(0, 2))
        ttk.Separator(panel).pack(fill='x')
        composer = ttk.Frame(panel, style='Card.TFrame', padding=(10, 7, 10, 7))
        composer.pack(side='bottom', fill='x')
        ttk.Separator(panel).pack(side='bottom', fill='x')
        conversation = ttk.Frame(panel, style='Card.TFrame')
        conversation.pack(fill='both', expand=True)
        scroll = ttk.Scrollbar(conversation)
        scroll.pack(side='right', fill='y')
        self.chat_messages = tk.Text(conversation, width=1, height=1, wrap='char', state='disabled',
                                     font=FONT_BUBBLE, bg=t['surface'], fg=t['assistant_fg'],
                                     relief='flat', highlightthickness=0, cursor='xterm',
                                     padx=14, pady=10, spacing1=1, spacing2=3,
                                     insertbackground=t['accent_cyan'],
                                     selectbackground=t['select_bg'], selectforeground=t['select_fg'],
                                     yscrollcommand=scroll.set)
        self.chat_messages.pack(fill='both', expand=True)
        scroll.configure(command=self.chat_messages.yview)
        self._bind_readonly_copy(self.chat_messages, self.chat_status)
        self.chat_menu = tk.Menu(self.chat_messages, tearoff=False, bg=t['surface_alt'], fg=t['text'],
                                 activebackground=t['primary'], activeforeground='#FFFFFF', bd=0)
        self.chat_menu.add_command(
            label='复制选中', command=lambda: self._copy_widget_selection(self.chat_messages, self.chat_status))
        self.chat_menu.add_command(label='复制最新回复', command=self.copy_last_reply)
        self.chat_menu.add_command(label='复制全部对话', command=self.copy_all_chat)
        self.chat_menu.add_separator()
        self.chat_menu.add_command(label='全选', command=lambda: self._select_all_text(self.chat_messages))
        self.chat_messages.bind('<Button-3>', self._chat_context_menu)
        self.chat_empty_overlay = tk.Frame(conversation, bg=t['surface'])
        self.chat_empty_glyph = tk.Label(self.chat_empty_overlay, text='✦',
                                         font=(FONT_FAMILY, 22), bg=t['surface'], fg=t['accent_violet'])
        self.chat_empty_glyph.pack(pady=(0, 4))
        self.chat_empty_title = tk.Label(self.chat_empty_overlay, text='AI 视频洞察助手',
                                         font=FONT_SECTION, bg=t['surface'], fg=t['text'])
        self.chat_empty_title.pack(pady=(0, 4))
        self.chat_empty_hint = tk.Label(
            self.chat_empty_overlay,
            text='打开文字稿后点击下方指令，或直接提问\n点击回复中的 [mm:ss] 时间戳可一键定位原文',
            font=FONT_META, bg=t['surface'], fg=t['text_muted'], justify='center',
        )
        self.chat_empty_hint.pack()
        self._configure_chat_tags()
        self._sync_chat_empty()
        quick = ttk.Frame(composer, style='Card.TFrame')
        quick.pack(fill='x', pady=(0, 6))
        for question in ('总结', '要点', '时间线'):
            ttk.Button(quick, text=question, style='Chip.TButton',
                       command=lambda q=question: self.send_chat(q)).pack(side='left', padx=(0, 4))
        ttk.Button(quick, text='定位原文', style='Chip.TButton',
                   command=self.compose_quote_question).pack(side='left')
        # Modern unified input dock (full-width input + integrated bottom action bar)
        self.chat_composer_box = tk.Frame(composer, bg=t['surface_deep'],
                                          highlightbackground=t['border'], highlightthickness=1)
        self.chat_composer_box.pack(fill='x')
        self.chat_input = tk.Text(self.chat_composer_box, width=1, height=3, wrap='word', font=FONT_BODY,
                                  bg=t['surface_deep'], fg=t['text'], relief='flat', highlightthickness=0,
                                  padx=10, pady=6, insertbackground=t['accent_cyan'],
                                  selectbackground=t['select_bg'], selectforeground=t['select_fg'])
        self.chat_input.pack(fill='x')
        self.chat_input.bind('<Control-Return>', self._send_shortcut)
        self.chat_input.bind('<Return>', self._send_shortcut)
        self.chat_input.bind('<Shift-Return>', self._newline_shortcut)
        self.chat_input.bind('<FocusIn>', lambda _e: self.chat_composer_box.configure(
            highlightbackground=self.theme['border_focus']))
        self.chat_input.bind('<FocusOut>', lambda _e: self.chat_composer_box.configure(
            highlightbackground=self.theme['border']))
        self.chat_composer_bar = tk.Frame(self.chat_composer_box, bg=t['surface_deep'], padx=8, pady=5)
        self.chat_composer_bar.pack(fill='x')
        self.chat_shortcut_hint = tk.Label(self.chat_composer_bar, text='Enter 发送 · Shift+Enter 换行',
                                           font=(FONT_FAMILY, 8), bg=t['surface_deep'], fg=t['text_muted'])
        self.chat_shortcut_hint.pack(side='left', padx=(2, 0))
        self.chat_send_button = ttk.Button(self.chat_composer_bar, text='发送', style='ComposerPrimary.TButton',
                                           command=self.send_chat)
        self.chat_send_button.pack(side='right')
        self.chat_stop_button = ttk.Button(self.chat_composer_bar, text='停止', style='ComposerDanger.TButton',
                                           command=self.stop_chat, state='disabled')
        self.chat_stop_button.pack(side='right', padx=(0, 6))
        self.chat_composer_bar.bind('<Configure>', self._sync_composer_hint_visibility)
        self.chat_status_label = ttk.Label(composer, textvariable=self.chat_status, style='CardMeta.TLabel',
                                           wraplength=260, justify='left')
        self.chat_status_label.pack(fill='x', pady=(5, 0))
        self.chat_status_label.bind('<Configure>', self._wrap_status)

    def _sync_composer_hint_visibility(self, _event=None):
        width = self.chat_composer_bar.winfo_width()
        if width <= 1 or width >= 295:
            if not self.chat_shortcut_hint.winfo_ismapped():
                self.chat_shortcut_hint.pack(side='left', padx=(2, 0))
        else:
            self.chat_shortcut_hint.pack_forget()

    def _sync_chat_empty(self):
        has_text = bool(self.chat_messages.get('1.0', 'end').strip())
        if has_text:
            self.chat_empty_overlay.place_forget()
        else:
            self.chat_empty_overlay.place(relx=0.5, rely=0.45, anchor='center')

    def compose_quote_question(self):
        if not self.session or not self.session['transcript']['segments']:
            self.chat_status.set('先提取或打开一个会话')
            return
        if not self.chat_input.get('1.0', 'end').strip():
            self.chat_input.insert('1.0', '请定位这段原文的时间戳：\n')
            self.chat_input.mark_set('insert', 'end-1c')
        self.chat_input.focus_set()
        self.chat_status.set('在输入框里补上需要定位的文字，再发送。')

    def _configure_chat_tags(self):
        t = self.theme
        widget = self.chat_messages
        widget.tag_configure('chat-role', foreground=t['assistant_role'], font=(FONT_FAMILY, 8, 'bold'),
                             spacing1=10, spacing3=3)
        widget.tag_configure('user-role', foreground=t['user_role'], justify='right', rmargin=6)
        widget.tag_configure('error-role', foreground=t['danger'])
        widget.tag_configure('user', font=FONT_BUBBLE, foreground=t['user_bubble_fg'],
                             background=t['user_bubble_bg'], justify='right',
                             lmargin1=36, lmargin2=36, rmargin=6, spacing1=4, spacing3=6)
        widget.tag_configure('assistant', font=FONT_BUBBLE, foreground=t['assistant_fg'],
                             background=t['assistant_bg'], lmargin1=8, lmargin2=8, rmargin=8,
                             spacing1=2, spacing3=6)
        widget.tag_configure('error', font=FONT_BUBBLE, foreground=t['danger'],
                             background=t['danger_bg'], lmargin1=8, lmargin2=8, rmargin=8,
                             spacing1=3, spacing3=6)
        widget.tag_configure('pending', foreground=t['text_muted'])
        widget.tag_configure('system', font=FONT_BUBBLE, foreground=t['text_muted'],
                             justify='left', lmargin1=8, lmargin2=8, rmargin=48, spacing1=4, spacing3=10)
        # Rich lossless Markdown & clickable timestamp pill tags
        widget.tag_configure('md-hide', elide=True)
        widget.tag_configure('md-h', foreground=t['heading_fg'], font=FONT_BUBBLE_H, spacing1=6, spacing3=3)
        widget.tag_configure('md-num', foreground=t['accent_cyan'], font=(self.mono_font, 10, 'bold'))
        widget.tag_configure('md-bold', foreground=t['bold_fg'], font=FONT_BUBBLE_BOLD)
        widget.tag_configure('md-code', foreground=t['code_fg'], background=t['code_bg'],
                             font=(self.mono_font, 9))
        widget.tag_configure('md-bullet-line', lmargin1=14, lmargin2=24)
        widget.tag_configure('md-bullet', foreground=t['accent_cyan'], font=FONT_BUBBLE_BOLD)
        widget.tag_configure('md-warn', foreground=t['warn_fg'], background=t['warn_bg'],
                             font=(self.mono_font, 9, 'bold'))
        widget.tag_configure('chat-stamp', foreground=t['stamp_fg'], background=t['stamp_bg'],
                             font=(self.mono_font, 9, 'bold'))
        widget.tag_bind('chat-stamp', '<Enter>', self._on_chat_stamp_enter)
        widget.tag_bind('chat-stamp', '<Leave>', self._on_chat_stamp_leave)
        widget.tag_bind('chat-stamp', '<Button-1>', self._on_chat_stamp_click)

    def _on_chat_stamp_enter(self, _event=None):
        self.chat_messages.configure(cursor='hand2')

    def _on_chat_stamp_leave(self, _event=None):
        self.chat_messages.configure(cursor='xterm')

    @staticmethod
    def _visible_text(widget, start, end):
        if not widget.tag_ranges('md-hide'):
            return widget.get(start, end)
        elided = 'md-hide' in widget.tag_names(start)
        chunks = []
        for key, value, _idx in widget.dump(start, end, text=True, tag=True):
            if key == 'tagon' and value == 'md-hide':
                elided = True
            elif key == 'tagoff' and value == 'md-hide':
                elided = False
            elif key == 'text' and not elided:
                chunks.append(value)
        return ''.join(chunks)

    def _copy_to_clipboard(self, content, status_var, ok_message):
        if not content:
            return False
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        if status_var is not None:
            status_var.set(ok_message)
        return True

    def _copy_widget_selection(self, widget, status_var=None):
        try:
            start, end = widget.index('sel.first'), widget.index('sel.last')
        except tk.TclError:
            return False
        content = self._visible_text(widget, start, end)
        return self._copy_to_clipboard(content, status_var, '已复制选中内容')

    @staticmethod
    def _select_all_text(widget):
        widget.focus_set()
        widget.tag_add('sel', '1.0', 'end-1c')
        return 'break'

    def _bind_readonly_copy(self, widget, status_var):
        widget.bind('<Button-1>', lambda _e, w=widget: w.focus_set(), add='+')
        for seq in ('<Control-c>', '<Control-C>', '<<Copy>>'):
            widget.bind(seq, lambda _e, w=widget, sv=status_var: (self._copy_widget_selection(w, sv), 'break')[1])
        for seq in ('<Control-a>', '<Control-A>'):
            widget.bind(seq, lambda _e, w=widget: self._select_all_text(w))

    def _chat_context_menu(self, event):
        self.chat_messages.focus_set()
        has_sel = bool(self.chat_messages.tag_ranges('sel'))
        has_any = bool(self.chat_messages.get('1.0', 'end-1c').strip())
        has_reply = bool(self._latest_assistant_reply())
        self.chat_menu.entryconfigure(0, state='normal' if has_sel else 'disabled')
        self.chat_menu.entryconfigure(1, state='normal' if has_reply else 'disabled')
        self.chat_menu.entryconfigure(2, state='normal' if has_any else 'disabled')
        self.chat_menu.entryconfigure(4, state='normal' if has_any else 'disabled')
        try:
            self.chat_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.chat_menu.grab_release()

    def _output_context_menu(self, event):
        self.output.focus_set()
        has_sel = bool(self.output.tag_ranges('sel'))
        has_doc = bool(self.text_value)
        self.output_menu.entryconfigure(0, state='normal' if has_sel else 'disabled')
        self.output_menu.entryconfigure(1, state='normal' if has_doc else 'disabled')
        self.output_menu.entryconfigure(3, state='normal' if has_doc else 'disabled')
        try:
            self.output_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.output_menu.grab_release()

    def _latest_assistant_reply(self):
        for msg in reversed((self.session or {}).get('messages', [])):
            if msg.get('role') == 'assistant' and msg.get('content', '').strip():
                return msg['content']
        if self._partial_text.strip():
            return self._partial_text
        return ''

    def copy_last_reply(self):
        reply = self._latest_assistant_reply()
        if not reply:
            self.chat_status.set('暂无可复制的 AI 回复')
            return False
        return self._copy_to_clipboard(reply, self.chat_status, '已复制最新回复')

    def copy_all_chat(self):
        content = self._visible_text(self.chat_messages, '1.0', 'end-1c').strip()
        if not content:
            self.chat_status.set('暂无可复制的对话内容')
            return False
        return self._copy_to_clipboard(content, self.chat_status, '已复制全部对话')

    def copy_chat(self):
        if self._copy_widget_selection(self.chat_messages, self.chat_status):
            return True
        if self._latest_assistant_reply():
            return self.copy_last_reply()
        return self.copy_all_chat()

    def _on_chat_stamp_click(self, event):
        widget = self.chat_messages
        idx = widget.index(f'@{event.x},{event.y}')
        rng = widget.tag_prevrange('chat-stamp', f'{idx}+1c')
        if not rng:
            return
        token = widget.get(rng[0], rng[1])
        seconds = ui_theme.parse_timestamp_seconds(token)
        if seconds is not None:
            self.jump_to_timestamp(seconds, token)

    def jump_to_timestamp(self, seconds, label=''):
        """Scroll transcript reader to the closest segment and pulse-highlight the line."""
        widget = self.output
        lines = widget.get('1.0', 'end-1c').split('\n')
        best_line = None
        best_diff = None
        for number, line in enumerate(lines, start=1):
            match = TIMESTAMP_PATTERN.match(line)
            if not match:
                continue
            line_sec = ui_theme.parse_timestamp_seconds(match.group(0))
            if line_sec is None:
                continue
            diff = abs(line_sec - seconds)
            if best_diff is None or diff < best_diff or (diff == best_diff and line_sec <= seconds):
                best_diff = diff
                best_line = number
        if best_line is None:
            return
        for after_id in self._jump_after_ids:
            try:
                self.root.after_cancel(after_id)
            except tk.TclError:
                pass
        self._jump_after_ids.clear()
        widget.tag_remove('jump-flash', '1.0', 'end')
        widget.tag_add('jump-flash', f'{best_line}.0', f'{best_line}.end')
        widget.see(f'{max(1, best_line - 2)}.0')
        widget.see(f'{best_line}.0')
        t = self.theme
        widget.tag_configure('jump-flash', background=t['stamp_flash_bg'], foreground=t['heading_fg'])
        self._jump_after_ids.append(self.root.after(
            450, lambda: widget.tag_configure('jump-flash', background=t['stamp_bg'], foreground=t['text'])))
        self._jump_after_ids.append(self.root.after(
            1200, lambda: widget.tag_remove('jump-flash', '1.0', 'end')))
        self.status.set(f'已定位到文字稿 {label or stamp(seconds)} 附近。')

    def ai_config(self):
        return chat_client.load_config(chat_client.config_path(self.data))

    def append_chat(self, role, text):
        widget = self.chat_messages
        widget.configure(state='normal')
        if role == 'user':
            label_tags = ('chat-role', 'user-role')
        elif role == 'error':
            label_tags = ('chat-role', 'error-role')
        else:
            label_tags = ('chat-role',)
        widget.insert('end', ROLE_LABELS.get(role, '助手') + '\n', label_tags)
        body_start = widget.index('end-1c')
        widget.insert('end', text, ROLE_BODY_TAGS.get(role, 'assistant'))
        body_end = widget.index('end-1c')
        if role == 'assistant' and text:
            ui_theme.apply_markdown_tags(widget, body_start, body_end)
        widget.insert('end', '\n\n')
        widget.mark_set('stream', body_end)
        widget.mark_gravity('stream', 'right')
        widget.configure(state='disabled')
        widget.see('end')
        self._sync_chat_empty()

    def _restore_chat(self):
        self.chat_messages.configure(state='normal')
        self.chat_messages.delete('1.0', 'end')
        self.chat_messages.mark_set('stream', 'end-1c')
        self.chat_messages.mark_gravity('stream', 'right')
        self.chat_messages.configure(state='disabled')
        for message in (self.session or {}).get('messages', []):
            self.append_chat(message['role'], message['content'])
        self._sync_chat_empty()
        messages = (self.session or {}).get('messages', [])
        if messages and messages[-1].get('context_notice'):
            self.chat_status.set(messages[-1]['context_notice'])
        elif self.session and self.session['transcript']['segments']:
            self.chat_status.set(CHAT_SHORTCUTS)

    def _reset_chat(self):
        if self.chat_cancel: self.chat_cancel.set()
        self._chat_generation += 1
        self._partial_text = ''
        self._context_notice = ''
        self.analysis_busy = False
        self.chat_cancel = None
        self._set_chat_busy(False)
        self.chat_send_button.configure(state='normal')
        self.chat_stop_button.configure(state='disabled')
        self.chat_messages.configure(state='normal')
        self.chat_messages.delete('1.0', 'end')
        self.chat_messages.mark_set('stream', 'end-1c')
        self.chat_messages.mark_gravity('stream', 'right')
        self.chat_messages.configure(state='disabled')
        self._sync_chat_empty()
        self.chat_input.delete('1.0', 'end')
        self.chat_status.set('打开文字稿后即可提问')

    def _show_chat_progress(self, phase):
        self.chat_phase = phase
        self._update_chat_progress()

    def _update_chat_progress(self):
        elapsed = int(time.monotonic() - self.chat_started)
        notice = f' · {self._context_notice}' if self._context_notice else ''
        self.chat_status.set(f'{self.chat_phase} · {elapsed} 秒{notice}')

    def _show_pending_reply(self):
        self.append_chat('assistant', '')
        widget = self.chat_messages
        widget.configure(state='normal')
        widget.insert('stream', '正在等待模型返回正文…', ('assistant', 'pending'))
        widget.configure(state='disabled')

    def _save_chat_issue(self, message):
        self.session['chat_issue'] = message
        self.persist_session()
        self.append_chat('error', message)
        self.chat_status.set(message)

    def _leave_chat(self):
        if self.chat_busy and self.session and self.chat_cancel:
            self.background_chat = dict(
                session=self.session, path=self.session_file, cancel=self.chat_cancel,
                generation=self._chat_generation, analysis=self.analysis_busy,
                started=self.chat_started, phase=self.chat_phase, text=self._partial_text,
                notice=self._context_notice, question=getattr(self, '_submitted_question', None),
                draft=self.chat_input.get('1.0', 'end-1c'),
            )
            self.chat_cancel = None
        self._reset_chat()

    def _show_session_chat(self):
        task = self.background_chat
        if task and task['session']['id'] == self.current_key:
            self.background_chat = None
            self.session = task['session']
            self._restore_chat()
            self.chat_cancel = task['cancel']
            self._chat_generation = task['generation']
            self.analysis_busy = task['analysis']
            self.chat_started = task['started']
            self._context_notice = task['notice']
            self._submitted_question = task['question']
            self._partial_text = task['text']
            self._set_chat_busy(True)
            self.chat_send_button.configure(state='disabled')
            self.chat_stop_button.configure(state='normal')
            self.chat_input.insert('1.0', task['draft'])
            if self._partial_text:
                self.append_chat('assistant', self._partial_text)
            else:
                self._show_pending_reply()
            self._show_chat_progress(task['phase'])
            return
        self._restore_chat()
        messages = self.session['messages']
        issue = self.session.get('chat_issue')
        if not issue and messages and messages[-1]['role'] == 'user':
            issue = '上次请求未完成。点击「重试」再次发送。'
        if issue:
            self.append_chat('error', issue)
            self.chat_status.set(issue)

    def _receive_background_chat(self, kind, value):
        task = self.background_chat
        if not task or value.get('generation') != task['generation']:
            return
        if kind in ('chat_delta', 'analysis_delta'):
            task['text'] += value['text']
            task['phase'] = '正在输出正文'
            return
        if kind == 'chat_retry':
            task.update(text='', phase='正在缩短上下文后重试')
            return
        if kind == 'chat_context':
            task['notice'] = value['notice']
            return
        if kind == 'analysis_progress':
            task['phase'] = value['text']
            return
        if kind == 'analysis_preview':
            task['phase'] = '正在等待分析正文'
            return
        self.background_chat = None
        session = task['session']
        session_id = session['id']
        if kind in ('chat_done', 'analysis_done') and not value.get('stopped'):
            self._record_chat_reply(session, kind, value, notice=task['notice'])
            self.completed_chats.add(session_id)
        else:
            if task['text'] and not task['analysis']:
                sessions.append_message(session, 'assistant', task['text'] + '\n（输出中断）')
            session['chat_issue'] = self._chat_issue(kind, value)
        try:
            sessions.save_session(task['path'], session)
        except OSError:
            self.status.set('后台 AI 结果保存失败，请检查目录权限。')
        self.refresh_sessions()

    def _record_chat_reply(self, session, kind, value, *, notice=''):
        session.pop('chat_issue', None)
        if kind == 'analysis_done':
            session['analysis'] = dict(text=value['text'], model=value['model'],
                fingerprint=value['fingerprint'], created_at=datetime.now(timezone.utc).isoformat())
        sessions.append_message(session, 'assistant', value['text'])
        if notice:
            session['messages'][-1]['context_notice'] = notice

    @staticmethod
    def _chat_issue(kind, value):
        if kind == 'analysis_stopped' or value.get('stopped'):
            return '已停止生成。点击「重试」或「重新分析」再试。'
        return ' · '.join(filter(None, (value.get('message'), value.get('hint')))) or 'AI 请求未完成，请重试。'

    def _set_chat_busy(self, busy, *, completed=False):
        self.chat_busy = busy
        if self.current_key is None:
            return
        if busy:
            self.completed_chats.discard(self.current_key)
        elif completed:
            self.completed_chats.add(self.current_key)
        self._update_session_indicator(self.current_key)

    def send_chat(self, text=None, *, replace_from=None):
        if self.view_is_refreshing():
            self.chat_status.set('正在提取文字稿，请提取结束后再提问或分析。')
            return
        if self.chat_busy: return
        if self.background_chat:
            self.chat_status.set('另一个会话正在生成。可以点左侧转圈的会话查看进度。')
            return
        if not self.session or not self.session.get('transcript', {}).get('segments'):
            self.chat_status.set('先提取或打开一个会话')
            return
        question = (text if text is not None else self.chat_input.get('1.0', 'end')).strip()
        if not question: return
        cfg = self.ai_config()
        if not chat_client.resolve_key(cfg):
            messagebox.showinfo('先配置 API Key', '先去 AI 设置填写 API Key 后再发送。', parent=self.root)
            self.open_settings()
            return
        previous_messages = self.session['messages'][:replace_from]
        cached = self.session.get('analysis', {})
        analysis = cached.get('text', '') if cached.get('fingerprint') == self.session['video']['fingerprint'] else ''
        history = [message for message in previous_messages
                   if message['content'] != cached.get('text')]
        transcript = self.session['transcript']
        raw = {key: transcript[key] for key in ('title', 'status', 'segments', 'failed_ranges')}
        report = {'suspected_hallucination_ranges': transcript.get('suspected_ranges', [])}
        budget = cfg['max_context_chars']
        def make_messages(limit):
            context = chat_context.build_context(raw, report, question, budget=limit, analysis=analysis)
            notice = ('文字稿较长，已按预算检索相关片段作答' if context.get('retrieved') else
                '已按预算取用部分文字稿') if context.get('truncated') or context.get('retrieved') else ''
            messages = chat_context.build_messages(context['text'], history, question, analysis='',
                history_budget=min(8000, max(0, limit - len(context['text']))))
            return messages, notice
        try:
            messages, self._context_notice = make_messages(budget)
        except Exception:
            self.chat_status.set('准备文字稿上下文失败，请稍后重试。')
            return
        self.chat_input.delete('1.0', 'end')
        self.chat_input.insert('1.0', question)
        self._submitted_question = question
        if replace_from is not None:
            self.session['messages'] = previous_messages
            self._restore_chat()
        self.session.pop('chat_issue', None)
        sessions.append_message(self.session, 'user', question)
        self.persist_session()
        self.append_chat('user', question)
        self._show_pending_reply()
        self._partial_text = ''
        self._chat_request = (cfg, make_messages, budget)
        self._chat_generation += 1
        self.chat_cancel = threading.Event()
        self._set_chat_busy(True)
        self.chat_send_button.configure(state='disabled')
        self.chat_stop_button.configure(state='normal')
        self.chat_started = time.monotonic()
        self._show_chat_progress('已发送 · 等待模型返回')
        self._launch_chat(messages,
                          lambda result: self.events.put(('chat_done', result)),
                          lambda error: self.events.put(('chat_error', error)))

    def run_analysis(self, force=False):
        if self.view_is_refreshing():
            self.chat_status.set('正在提取文字稿，请提取结束后再提问或分析。')
            return
        if self.chat_busy: return
        if self.background_chat:
            self.chat_status.set('另一个会话正在生成。可以点左侧转圈的会话查看进度。')
            return
        if not self.session or not self.session.get('transcript', {}).get('segments'):
            self.chat_status.set('请先提取或打开文字稿，再点击「AI 分析全文」。')
            return
        cached = self.session.get('analysis')
        fingerprint = self.session['video']['fingerprint']
        if not force and cached and cached.get('fingerprint') == fingerprint:
            self.session.pop('chat_issue', None)
            sessions.append_message(self.session, 'assistant', cached['text'])
            self.append_chat('assistant', cached['text'])
            self._set_chat_busy(False, completed=True)
            self.persist_session()
            self.chat_status.set('已使用上次的分析报告')
            return
        cfg = self.ai_config()
        if not chat_client.resolve_key(cfg):
            messagebox.showinfo('先配置 API Key', '先去「AI 设置」填写 API Key 后再分析。', parent=self.root)
            self.open_settings()
            return
        self.session.pop('analysis', None)
        self.session.pop('chat_issue', None)
        self.persist_session()
        transcript = self.session['transcript']
        raw = {key: transcript[key] for key in ('title', 'status', 'segments', 'failed_ranges')}
        report = {'suspected_hallucination_ranges': transcript.get('suspected_ranges', [])}
        try:
            batches = chat_context.build_analysis_batches(raw, report, cfg['max_context_chars'])
        except Exception:
            self.chat_status.set('准备全文分析失败，请稍后重试。')
            return
        self._partial_text = ''
        self.analysis_busy = True
        self._set_chat_busy(True)
        self._chat_generation += 1
        self.chat_cancel = threading.Event()
        cancel, generation = self.chat_cancel, self._chat_generation
        factory = self.chat_client_factory
        self.chat_send_button.configure(state='disabled')
        self.chat_stop_button.configure(state='normal')
        self.chat_started = time.monotonic()
        self._show_pending_reply()
        self._show_chat_progress(f'正在分析 1/{len(batches)} · 等待模型返回')
        def emit(kind, **value):
            self.events.put((kind, dict(value, generation=generation)))
        def worker():
            try:
                client, notes = factory(cfg), []
                for index, batch in enumerate(batches):
                    if cancel.is_set():
                        emit('analysis_stopped')
                        return
                    emit('analysis_progress', text=f'正在分析 {index + 1}/{len(batches)}')
                    if len(batches) > 1 and index == len(batches) - 1:
                        merge_notes = '\n\n'.join(notes)
                        if len(chat_context.escape_transcript(merge_notes)) > cfg['max_context_chars']:
                            emit('analysis_error', message='片段要点合并内容过长，请换一个更短的视频后重新分析，或稍后重试。')
                            return
                        batch = chat_context.build_analysis_merge_messages(merge_notes, batch[-1]['content'])
                    final_batch = index == len(batches) - 1
                    if final_batch: emit('analysis_preview')
                    started, status, count = time.monotonic(), 'error', 0
                    try:
                        result = client.stream(batch, on_delta=lambda text: emit('analysis_delta', text=text) if final_batch else None, cancel=cancel)
                        count = len(result['text'])
                        status = 'stopped' if result.get('stopped') or cancel.is_set() else 'ok'
                    finally:
                        self._log_chat_request(cfg, started, status, count)
                    if status == 'stopped':
                        emit('analysis_stopped')
                        return
                    notes.append(result['text'])
                emit('analysis_done', text=notes[-1], model=cfg['model'], fingerprint=fingerprint)
            except Exception as exc:
                emit('analysis_error', message=(str(exc) + '；' + exc.hint) if isinstance(exc, chat_client.ChatError) else '分析失败，请检查 AI 设置和网络后点击「重新分析」。')
        threading.Thread(target=worker, daemon=True).start()

    def _analysis_event(self, kind, value):
        if value['generation'] != self._chat_generation:
            self._receive_background_chat(kind, value)
            return
        if kind == 'analysis_preview':
            return
        if kind == 'analysis_delta':
            self._chat_event('chat_delta', value)
            return
        if kind == 'analysis_progress':
            self._show_chat_progress(value['text'])
            return
        self.analysis_busy = False
        self._set_chat_busy(False, completed=kind == 'analysis_done')
        self.chat_cancel = None
        self.chat_send_button.configure(state='normal')
        self.chat_stop_button.configure(state='disabled')
        if kind == 'analysis_done':
            self._record_chat_reply(self.session, kind, value)
            self._restore_chat()
            self.persist_session()
            self.chat_status.set('分析完成')
        else:
            self._restore_chat()
            self._save_chat_issue(self._chat_issue(kind, value))

    def _log_chat_request(self, cfg, started, status, count):
        # Metadata only: never log prompts, exception text, headers or the key.
        key = chat_client.resolve_key(cfg)
        model = str(cfg['model'])
        if key: model = model.replace(key, '[hidden]')
        try:
            with (self.data / 'application.log').open('a', encoding='utf-8') as log:
                log.write(f'{datetime.now().isoformat()} model={model!r} status={status} elapsed={time.monotonic()-started:.3f} chars={count}\n')
        except OSError: pass

    def _launch_chat(self, messages, on_done, on_error):
        cfg, make_messages, budget = self._chat_request
        cancel, generation = self.chat_cancel, self._chat_generation
        factory = self.chat_client_factory
        def worker():
            def delta(text):
                self.events.put(('chat_delta', dict(text=text, generation=generation)))
            def request(client, request_messages):
                started, status, count = time.monotonic(), 'error', 0
                try:
                    result = client.stream(request_messages, on_delta=delta, cancel=cancel)
                    count = len(result['text'])
                    status = 'stopped' if result.get('stopped') else 'ok'
                    return result
                except chat_client.ChatError as exc:
                    if exc.status is not None: status = f'http_{exc.status}'
                    raise
                finally:
                    self._log_chat_request(cfg, started, status, count)
            try:
                client = factory(cfg)
                try:
                    result = request(client, messages)
                except chat_client.ChatError as exc:
                    if exc.status != 400 or cancel.is_set(): raise
                    self.events.put(('chat_retry', dict(generation=generation)))
                    shorter, notice = make_messages(budget // 2)
                    self.events.put(('chat_context', dict(generation=generation, notice=notice)))
                    result = request(client, shorter)
                on_done(dict(result, generation=generation))
            except Exception as exc:
                message = str(exc) if isinstance(exc, chat_client.ChatError) else 'AI 请求处理失败。'
                on_error(dict(message=message, hint=getattr(exc, 'hint', '') or '请检查 AI 设置和网络后重试。', generation=generation))
        threading.Thread(target=worker, daemon=True).start()

    def stop_chat(self):
        if self.chat_cancel and self.chat_busy:
            self.chat_cancel.set()
            pending = []
            while not self.events.empty():
                kind, value = self.events.get_nowait()
                if kind in ('chat_delta', 'analysis_delta') and value.get('generation') == self._chat_generation:
                    self._partial_text += value['text']
                else:
                    pending.append((kind, value))
            for event in pending: self.events.put(event)
            self._chat_generation += 1
            if self.session and self._partial_text:
                sessions.append_message(self.session, 'assistant', self._partial_text + '（已停止）')
            self._partial_text = ''
            self.analysis_busy = False
            self._set_chat_busy(False)
            self.chat_cancel = None
            self.chat_send_button.configure(state='normal')
            self.chat_stop_button.configure(state='disabled')
            self._restore_chat()
            self._save_chat_issue('已停止生成。点击「重试」或「重新分析」再试。')

    def clear_chat(self):
        if not messagebox.askyesno('清空对话', '确定清空对话？会同时清掉分析报告。', parent=self.root):
            return
        if self.chat_busy: self._reset_chat()
        if self.session:
            self.completed_chats.discard(self.current_key)
            self.session['messages'] = []
            self.session.pop('analysis', None)
            self.session.pop('chat_issue', None)
            self.persist_session()
        self._restore_chat()

    def retry_chat(self):
        if self.chat_busy or not self.session: return
        messages = self.session['messages']
        if not messages:
            return
        index = len(messages) - 1
        if messages[index]['role'] == 'assistant':
            index -= 1
        if index >= 0 and messages[index]['role'] == 'user':
            self.send_chat(messages[index]['content'], replace_from=index)

    def _chat_event(self, kind, value):
        if value.get('generation', self._chat_generation) != self._chat_generation:
            self._receive_background_chat(kind, value)
            return
        if kind == 'chat_delta':
            self._partial_text += value['text']
            self.chat_messages.configure(state='normal')
            pending = self.chat_messages.tag_ranges('pending')
            if pending:
                self.chat_messages.delete(*pending)
            ins_start = self.chat_messages.index('stream')
            self.chat_messages.insert('stream', value['text'], 'assistant')
            ins_end = self.chat_messages.index('stream')
            if '\n' in value['text'] or ']' in value['text']:
                ui_theme.apply_markdown_tags(self.chat_messages, ins_start, ins_end)
            self.chat_messages.configure(state='disabled')
            self.chat_messages.see('end')
            self._sync_chat_empty()
            if self.chat_busy and self.chat_phase != '正在输出正文':
                self._show_chat_progress('正在输出正文')
        elif kind == 'chat_context':
            self._context_notice = value['notice']
        elif kind == 'chat_retry':
            self._partial_text = ''
            self._restore_chat()
            self._show_pending_reply()
            self._show_chat_progress('上下文过长，已缩短后重试')
        else:
            self._set_chat_busy(False, completed=kind == 'chat_done' and not value.get('stopped'))
            self.chat_cancel = None
            self.chat_send_button.configure(state='normal')
            self.chat_stop_button.configure(state='disabled')
            if kind == 'chat_done' and not value.get('stopped'):
                self._record_chat_reply(self.session, kind, value, notice=self._context_notice)
                self.persist_session()
                self._restore_chat()
                usage = value.get('usage', {})
                self.chat_status.set('已停止，可点击重试。' if value.get('stopped') else
                    (f"本次用量 {usage.get('total_tokens', sum(v for v in usage.values() if isinstance(v, int)))} tokens" if usage else '回答完成'))
                if not value.get('stopped') and self.chat_input.get('1.0', 'end').strip() == getattr(self, '_submitted_question', None):
                    self.chat_input.delete('1.0', 'end')
                if self._context_notice:
                    self.chat_status.set(self.chat_status.get() + ' · ' + self._context_notice)
            else:
                if self._partial_text:
                    sessions.append_message(self.session, 'assistant', self._partial_text + '\n（输出中断）')
                self._restore_chat()
                self._save_chat_issue(self._chat_issue(kind, value))

    def open_settings(self):
        if getattr(self, 'settings_dialog', None) and self.settings_dialog.winfo_exists():
            self.settings_dialog.lift()
            return
        t = self.theme
        cfg = self.ai_config()
        dialog = self.settings_dialog = tk.Toplevel(self.root)
        dialog.title('AI 设置')
        dialog.configure(bg=t['surface'], padx=20, pady=16)
        dialog.resizable(False, False)
        dialog.columnconfigure(0, weight=1)
        try:
            dialog.iconphoto(False, self._app_icon)
        except tk.TclError:
            pass
        ui_theme.apply_window_chrome(dialog, t)
        self.settings_key = tk.StringVar(value=cfg['api_key'])
        self.settings_base_url = tk.StringVar(value=cfg['base_url'])
        self.settings_model = tk.StringVar(value=cfg['model'])
        ttk.Label(dialog, text='AI 引擎配置 · DeepSeek', style='DialogTitle.TLabel').grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 12))
        row_idx = 1
        for label, variable in [('Base URL', self.settings_base_url), ('模型', self.settings_model), ('Key', self.settings_key)]:
            ttk.Label(dialog, text=label, style='Dialog.TLabel').grid(
                row=row_idx, column=0, columnspan=2, sticky='w', pady=(4, 2))
            row_idx += 1
            entry = ttk.Entry(dialog, textvariable=variable, width=50)
            if label == 'Key':
                self.settings_key_entry = entry
                entry.configure(show='•')
                entry.grid(row=row_idx, column=0, sticky='ew', pady=(0, 6), padx=(0, 8))
                def toggle():
                    self.settings_key_entry.configure(show='' if self.settings_key_entry.cget('show') else '•')
                ttk.Button(dialog, text='显示/隐藏', style='CardAction.TButton', command=toggle).grid(
                    row=row_idx, column=1, sticky='e', pady=(0, 6))
            else:
                entry.grid(row=row_idx, column=0, columnspan=2, sticky='ew', pady=(0, 6))
            row_idx += 1
        self.settings_key_source = tk.StringVar()
        self.settings_key.trace_add('write', lambda *_: self._update_key_source(cfg))
        self._update_key_source(cfg)
        ttk.Label(dialog, textvariable=self.settings_key_source, style='DialogMeta.TLabel',
                  wraplength=440).grid(row=row_idx, column=0, columnspan=2, sticky='w', pady=(6, 4))
        row_idx += 1
        self.settings_status = tk.StringVar()
        self.settings_status_label = ttk.Label(dialog, textvariable=self.settings_status,
                                               style='CardAccent.TLabel', wraplength=440)
        self.settings_status_label.grid(row=row_idx, column=0, columnspan=2, sticky='w', pady=(2, 12))
        row_idx += 1
        ttk.Button(dialog, text='测试连接', style='Secondary.TButton',
                   command=self.test_connection).grid(row=row_idx, column=0, sticky='w', pady=(4, 0))
        ttk.Button(dialog, text='保存', style='Primary.TButton',
                   command=self.save_settings).grid(row=row_idx, column=1, sticky='e', pady=(4, 0))

    def _settings_config(self):
        cfg = self.ai_config()
        key = self.settings_key.get()
        cfg.update(base_url=self.settings_base_url.get().strip(), model=self.settings_model.get().strip(), api_key=key)
        return cfg

    def _update_key_source(self, cfg):
        key_field = self.settings_key.get()
        if key_field:
            status = 'Key 来源 · AI 设置中手动填写'
        elif chat_client.resolve_key(dict(cfg, api_key='')):
            name = chat_client.PROVIDERS[cfg['provider']]['key_env']
            status = f'Key 来源 · 环境变量 {name}'
        else:
            status = '请在此填写 API Key，或通过环境变量提供。'
        self.settings_key_source.set(status)

    def save_settings(self):
        try: chat_client.save_config(chat_client.config_path(self.data), self._settings_config())
        except OSError:
            self.settings_status.set('保存失败，请检查目录权限后重试。')
            return
        self.settings_dialog.destroy()

    def test_connection(self):
        cfg, dialog = self._settings_config(), self.settings_dialog
        self.settings_status.set('正在测试连接…')
        def worker():
            try:
                if chat_client.requests is None: raise chat_client.ChatError('缺少 requests，请安装后重试。')
                if not chat_client.resolve_key(cfg): raise chat_client.ChatError('请先填写 Key 再测试。')
                started, status, count = time.monotonic(), 'error', 0
                try:
                    response = chat_client.requests.post(cfg['base_url'].rstrip('/') + '/chat/completions',
                        headers={'Authorization': 'Bearer ' + chat_client.resolve_key(cfg)},
                        json=dict(model=cfg['model'], messages=[dict(role='user', content='你好')], max_tokens=1), timeout=(10, 20))
                    try:
                        if response.status_code != 200:
                            status = f'http_{response.status_code}'
                            raise chat_client.map_http_error(response.status_code, '')
                        status = 'ok'
                        if isinstance(response.text, str): count = len(response.text)
                    finally: response.close()
                finally:
                    self._log_chat_request(cfg, started, status, count)
                message = '连接成功，可以保存设置。'
            except Exception:
                message = '连接失败，请检查 Key、模型、地址和网络后重试。'
            self.events.put(('settings_test', (dialog, message)))
        threading.Thread(target=worker, daemon=True).start()

    def refresh_sessions(self):
        try:
            listed = sessions.list_sessions(sessions.dir_for(self.data))
        except OSError:
            self.status.set('读取会话列表失败，请检查目录权限后重试。')
            return
        self._listed_sessions = {}
        self._hover_session_id = None
        query = self.session_search.get().strip().casefold()
        current_year = datetime.now().year
        for iid in self.session_list.get_children():
            self.session_list.delete(iid)
        for session in listed:
            video = session['video']
            title, link = video.get('title', ''), video.get('link', '')
            if query and query not in title.casefold() and query not in link.casefold():
                continue
            iid = session['id']
            self._listed_sessions[iid] = session
            extracted_at = video['extracted_at']
            try:
                local_time = datetime.fromisoformat(extracted_at).astimezone()
                date_format = '%m-%d %H:%M' if local_time.year == current_year else '%Y-%m-%d'
                extracted_at = local_time.strftime(date_format)
            except (ValueError, OverflowError, OSError):
                extracted_at = extracted_at[:16]
            meta = f"{stamp(video['duration'])} · {extracted_at}"
            self.session_list.insert('', 'end', iid=iid, image=self._session_indicator(iid),
                values=((title or link) + '\n' + meta,))
        self.session_count_var.set(str(len(self._listed_sessions)))
        if self._listed_sessions:
            self.session_empty.place_forget()
        else:
            self.session_empty.configure(text='没有匹配的会话' if query else '暂无历史会话')
            self.session_empty.place(relx=0.5, y=28, anchor='center')
        if self.current_key in self._listed_sessions:
            self.session_list.selection_set(self.current_key)
            self.session_list.see(self.current_key)

    def _select_session(self, event=None):
        selection = self.session_list.selection()
        if selection and selection[0] != self.current_key:
            session = self._listed_sessions.get(selection[0])
            if session:
                self.open_session(session)

    def _session_indicator(self, session_id):
        if ((session_id == self.current_key and self.chat_busy)
                or (self.background_chat and session_id == self.background_chat['session']['id'])):
            frames = self.chat_spinner_frames
            return frames[int(time.monotonic() * 10) % len(frames)]
        if session_id in self.completed_chats:
            return self.chat_done_icon
        return ''

    def _update_session_indicator(self, session_id):
        if self.session_list.exists(session_id):
            self.session_list.item(session_id, image=self._session_indicator(session_id))

    def _acknowledge_chat(self, session_id):
        if session_id in self.completed_chats:
            self.completed_chats.remove(session_id)
            self._update_session_indicator(session_id)

    def _acknowledge_chat_click(self, event):
        self._acknowledge_chat(self.session_list.identify_row(event.y))

    def _hover_session(self, event=None):
        try:
            iid = self.session_list.identify_row(event.y)
        except Exception:
            return
        if iid == getattr(self, '_hover_session_id', None):
            return
        previous = getattr(self, '_hover_session_id', None)
        self._hover_session_id = iid
        if previous:
            try: self.session_list.item(previous, tags=())
            except Exception: pass
        if iid and iid not in self.session_list.selection():
            try: self.session_list.item(iid, tags=('hover',))
            except Exception: pass

    def _leave_session(self, event=None):
        previous = getattr(self, '_hover_session_id', None)
        self._hover_session_id = None
        if previous:
            try: self.session_list.item(previous, tags=())
            except Exception: pass

    def _session_context_menu(self, event):
        iid = self.session_list.identify_row(event.y)
        if iid:
            self._context_session_id = iid
            try:
                self.session_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.session_menu.grab_release()

    def _delete_selected_session(self):
        self.delete_session_by_id(self._context_session_id)

    def open_session(self, session):
        if self.current_key == session['id'] and self.chat_busy:
            return
        self._leave_chat()
        self.session = session
        self.current_key = session['id']
        self._acknowledge_chat(self.current_key)
        self.session_file = sessions.dir_for(self.data) / f"{session['id']}.json"
        self.current_link = session['video']['link']
        self.current_model = session['video']['model']
        self._show_session_chat()
        self.text_value = sessions.render_text(session)
        self.show(self.text_value)
        self._update_reader_meta(session)
        self.count.set(f'{len(self.text_value):,} 字符')
        self.copy_button.configure(state='normal')
        self.save_button.configure(state='normal')
        self.status.set('已打开会话。')
        latest = self.data / 'results' / f"{self.current_key}.raw.json"
        if latest.exists():
            try:
                raw = json.loads(latest.read_text(encoding='utf-8'))
                report_path = latest.with_name(f'{self.current_key}.status.json')
                report = json.loads(report_path.read_text(encoding='utf-8')) if report_path.exists() else {}
                if transcript_fingerprint(raw, report) != session['video']['fingerprint']:
                    self.status.set('会话里的文字稿与最新提取不同，可重新提取或继续用会话内的版本。')
            except (OSError, ValueError, KeyError, TypeError):
                self.status.set('无法核对最新文字稿，已保留会话版本，请稍后重试。')
        selected = self.session_list.selection()
        if not self.session_list.exists(self.current_key):
            self.session_list.selection_remove(selected)
        elif selected != (self.current_key,):
            self.session_list.selection_set(self.current_key)
            self.session_list.see(self.current_key)

    def _update_reader_meta(self, session=None):
        if not session:
            self.reader_meta.set('')
            self.reader_meta_badge.pack_forget()
            self._reader_full_title = ''
            self.reader_title_var.set('')
            self.reader_source_var.set('')
            self.reader_banner.pack_forget()
            self.reader_banner_sep.pack_forget()
            return
        video = session.get('video', {})
        segs = len(session.get('transcript', {}).get('segments', []))
        parts = []
        if video.get('duration'):
            parts.append(stamp(video['duration']))
        if segs:
            parts.append(f'{segs}段')
        label = ' · '.join(parts)
        self.reader_meta.set(label)
        self._sync_reader_meta_visibility()
        title = (video.get('title') or video.get('link') or '').strip()
        source = video.get('source', '')
        model = video.get('model', '')
        if source == 'local_asr':
            src_label = f'本地转写 · {model}' if model else '本地转写'
        elif source:
            src_label = '平台字幕'
        else:
            src_label = model or ''
        self._reader_full_title = title
        self.reader_source_var.set(src_label)
        if src_label:
            if not self.reader_source_badge.winfo_ismapped():
                self.reader_source_badge.pack(side='right', padx=(8, 0))
        else:
            self.reader_source_badge.pack_forget()
        if title:
            if not self.reader_banner.winfo_ismapped():
                self.reader_banner.pack(fill='x', after=self.reader_head_sep)
                self.reader_banner_sep.pack(fill='x', after=self.reader_banner)
            self._truncate_reader_title()
        else:
            self.reader_banner.pack_forget()
            self.reader_banner_sep.pack_forget()

    def _sync_reader_meta_visibility(self, _event=None):
        label = self.reader_meta.get()
        width = self.reader_head.winfo_width()
        if label and (width <= 1 or width >= 380):
            if not self.reader_meta_badge.winfo_ismapped():
                self.reader_meta_badge.pack(side='left', padx=(7, 0))
        else:
            self.reader_meta_badge.pack_forget()

    def new_session(self):
        self._leave_chat()
        self.session = self.session_file = self.current_key = None
        self.link.set('')
        self.text_value = ''
        self.show(EMPTY_TRANSCRIPT)
        self._update_reader_meta(None)
        self.status.set(IDLE_STATUS)
        self.count.set('')
        self.copy_button.configure(state='disabled')
        self.save_button.configure(state='disabled')
        self.session_list.selection_remove(self.session_list.selection())
        self.entry.focus_set()

    def persist_session(self):
        if self.session is not None and self.session_file is not None:
            try:
                sessions.save_session(self.session_file, self.session)
            except OSError:
                self.status.set('会话保存失败，请检查磁盘空间和目录权限后重试。')
                return False
            self.refresh_sessions()
        return True

    def delete_session_by_id(self, session_id):
        if self.background_chat and self.background_chat['session']['id'] == session_id:
            messagebox.showinfo('AI 正在生成', '请打开会话并停止生成后再删除。', parent=self.root)
            return
        if self.job_metadata and self.job_metadata[0] == session_id:
            messagebox.showinfo('正在提取', '请先停止提取，再删除当前会话。', parent=self.root)
            return
        if not messagebox.askyesno('删除会话', '确定删除此会话及其历史对话？', parent=self.root):
            return
        try:
            sessions.delete_session(sessions.dir_for(self.data) / f'{session_id}.json')
        except OSError:
            self.status.set('会话删除失败，请检查目录权限后重试。')
            return
        self.completed_chats.discard(session_id)
        if self.current_key == session_id:
            self._reset_chat()
            self.new_session()
        self.refresh_sessions()

    def show(self,text):
        widget=self.output
        widget.configure(state='normal')
        widget.delete('1.0','end')
        is_empty = text == EMPTY_TRANSCRIPT
        widget.insert('1.0', text, 'empty' if is_empty else ())
        if not is_empty:
            lines = text.split('\n')
            for number, line in enumerate(lines, start=1):
                match = TIMESTAMP_PATTERN.match(line)
                if match:
                    widget.tag_add('stamp', f'{number}.0', f'{number}.{len(match.group(0))}')
                elif number == 1 and line.strip() and not line.startswith('【部分文字稿】'):
                    widget.tag_add('doc-title', f'{number}.0', f'{number}.end')
                if (line.startswith('【部分文字稿】') or line.startswith('缺失 [')
                        or '〔此区间识别结果需核对〕' in line):
                    widget.tag_add('warn-gap', f'{number}.0', f'{number}.end')
        widget.configure(state='disabled')
        if self.find_bar.winfo_ismapped():
            self._run_find()

    def busy(self,value):
        if value:
            self.bar.configure(mode='indeterminate', maximum=100, value=0)
            self.bar.pack(fill='x', pady=(6, 0), after=self.status_row)
            self.bar.start(12)
        else:
            self.bar.stop()
            self.bar.pack_forget()
        self._sync_activity_visuals()

    def _remember_credentials(self, imported):
        self.cookies.update(imported)
        save_cookie_files(self.credentials_file, self.cookies)
        self.cookie_state.set(cookie_state_label(self.cookies))
        names = '、'.join(COOKIE_PLATFORM_NAMES[name] for name in imported)
        self.status.set(f'{names} 已登录，可在失败任务上点“重试”。')
        if (getattr(self, 'credentials_dialog', None) and self.credentials_dialog.winfo_exists()
                and getattr(self, 'credentials_status', None)):
            self.credentials_status.set(f'已登录：{names}')

    def _credential_error(self, message):
        if (getattr(self, 'credentials_dialog', None) and self.credentials_dialog.winfo_exists()
                and getattr(self, 'credentials_status', None)):
            self.credentials_status.set(message)
        else:
            messagebox.showerror('平台登录', message, parent=self.root)

    def _set_login_busy(self, active):
        self.browser_login_active = active
        for button in list(getattr(self, 'login_buttons', {}).values()):
            try:
                if button.winfo_exists():
                    button.configure(state='disabled' if active else 'normal')
            except tk.TclError:
                pass
        for button in list(getattr(self, 'credential_import_buttons', [])):
            try:
                if button.winfo_exists():
                    button.configure(state='disabled' if active else 'normal')
            except tk.TclError:
                pass
        cancel = getattr(self, 'browser_login_cancel_button', None)
        if cancel is not None:
            try:
                if cancel.winfo_exists():
                    cancel.configure(state='normal' if active else 'disabled')
            except tk.TclError:
                pass

    def open_credentials_dialog(self):
        if getattr(self, 'credentials_dialog', None) and self.credentials_dialog.winfo_exists():
            self.credentials_dialog.lift()
            return
        t = self.theme
        dialog = self.credentials_dialog = tk.Toplevel(self.root)
        dialog.title('登录平台')
        dialog.configure(bg=t['surface'], padx=20, pady=16)
        dialog.resizable(False, False)
        dialog.columnconfigure(0, weight=1)
        dialog.protocol('WM_DELETE_WINDOW', self.close_credentials_dialog)
        try:
            dialog.iconphoto(False, self._app_icon)
        except tk.TclError:
            pass
        ui_theme.apply_window_chrome(dialog, t)
        ttk.Label(dialog, text='登录平台', style='DialogTitle.TLabel').grid(
            row=0, column=0, sticky='w', pady=(0, 8))
        ttk.Label(
            dialog,
            text=('点下方按钮会打开程序专用的 Edge 登录窗口。扫码或输入账号完成登录后，'
                  '程序会自动保存凭据并关闭登录窗口。\n'
                  '不需要安装浏览器扩展，也不需要查找 cookies 文件。\n\n'
                  'YouTube 登录需要当前网络能正常访问 Google。'),
            style='DialogMeta.TLabel', wraplength=470, justify='left').grid(
                row=1, column=0, sticky='w', pady=(0, 10))
        self.credentials_status = tk.StringVar(value=self.cookie_state.get() or '尚未登录。')
        ttk.Label(dialog, textvariable=self.credentials_status, style='CardAccent.TLabel',
                  wraplength=470, justify='left').grid(row=2, column=0, sticky='w', pady=(0, 12))
        logins = ttk.Frame(dialog, style='Card.TFrame')
        logins.grid(row=3, column=0, sticky='ew')
        self.login_buttons = {}
        login_specs = (
            ('douyin', '登录抖音', 'Primary.TButton'),
            ('youtube', '登录 YouTube', 'Secondary.TButton'),
        )
        for platform, label, style in login_specs:
            button = ttk.Button(logins, text=label, style=style,
                                command=lambda name=platform: self.start_browser_login(name))
            button.pack(side='left', padx=(0, 8))
            self.login_buttons[platform] = button
        self.browser_login_cancel_button = ttk.Button(
            logins, text='取消登录', style='CardAction.TButton',
            command=self.cancel_browser_login, state='disabled')
        self.browser_login_cancel_button.pack(side='right')
        ttk.Separator(dialog).grid(row=4, column=0, sticky='ew', pady=(14, 10))
        ttk.Label(dialog, text='高级 · 已有 cookies.txt', style='Dialog.TLabel').grid(
            row=5, column=0, sticky='w', pady=(0, 6))
        advanced = ttk.Frame(dialog, style='Card.TFrame')
        advanced.grid(row=6, column=0, sticky='ew')
        paste = ttk.Button(advanced, text='从剪贴板导入', style='CardAction.TButton',
                           command=self.paste_cookies)
        paste.pack(side='left')
        choose = ttk.Button(advanced, text='选择文件…', style='CardAction.TButton',
                            command=self.choose_cookies)
        choose.pack(side='left', padx=(8, 0))
        self.credential_import_buttons = [paste, choose]
        ttk.Button(advanced, text='关闭', style='CardAction.TButton',
                   command=self.close_credentials_dialog).pack(side='right')
        self._set_login_busy(self.browser_login_active)

    def close_credentials_dialog(self):
        if self.browser_login_active:
            self.cancel_browser_login()
        dialog = getattr(self, 'credentials_dialog', None)
        if dialog is not None and dialog.winfo_exists():
            dialog.destroy()

    def start_browser_login(self, platform):
        if self.browser_login_active:
            self.credentials_status.set('登录窗口已经打开，请在浏览器中完成登录。')
            return
        name = COOKIE_PLATFORM_NAMES.get(platform, platform)
        cancel = self.browser_login_cancel = threading.Event()
        self._set_login_busy(True)
        self.credentials_status.set(f'正在打开{name}登录窗口…')
        self.status.set(f'正在打开{name}登录窗口…')

        def worker():
            try:
                text = capture_browser_login(platform, self.data, cancel=cancel)
            except BrowserLoginCancelled as exc:
                self.events.put(('browser_login', (platform, None, str(exc))))
            except Exception as exc:
                self.events.put(('browser_login', (platform, None, str(exc))))
            else:
                self.events.put(('browser_login', (platform, text, None)))

        self.browser_login_thread = threading.Thread(target=worker, daemon=True)
        self.browser_login_thread.start()

    def cancel_browser_login(self):
        if not self.browser_login_active or self.browser_login_cancel is None:
            return
        self.browser_login_cancel.set()
        if getattr(self, 'credentials_status', None):
            self.credentials_status.set('正在关闭登录窗口…')
        if getattr(self, 'browser_login_cancel_button', None):
            try:
                self.browser_login_cancel_button.configure(state='disabled')
            except tk.TclError:
                pass
        self.status.set('正在取消平台登录…')

    def _browser_login_result(self, value):
        platform, text, error = value
        name = COOKIE_PLATFORM_NAMES.get(platform, platform)
        self._set_login_busy(False)
        self.browser_login_cancel = None
        if error:
            if error == '已取消登录。':
                if (getattr(self, 'credentials_dialog', None) and self.credentials_dialog.winfo_exists()
                        and getattr(self, 'credentials_status', None)):
                    self.credentials_status.set(error)
            else:
                self._credential_error(error)
            self.status.set(f'{name} 登录未完成：{error}')
            return
        try:
            imported = import_credential_text(self.data, text)
        except (OSError, ValueError) as exc:
            self._credential_error(str(exc))
            self.status.set(f'{name} 登录成功，但凭据保存失败：{exc}')
            return
        self._remember_credentials(imported)
        message = f'{name} 登录成功，凭据已自动保存。'
        if (getattr(self, 'credentials_dialog', None) and self.credentials_dialog.winfo_exists()
                and getattr(self, 'credentials_status', None)):
            self.credentials_status.set(message)
        self.status.set(message)

    def paste_cookies(self):
        if self.browser_login_active:
            self._credential_error('请先完成或取消当前登录。')
            return False
        try:
            value = self.root.clipboard_get()
        except tk.TclError:
            self._credential_error('剪贴板里没有可导入的 cookies 内容。')
            return False
        if not str(value).strip():
            self._credential_error('剪贴板为空。')
            return False
        try:
            imported = import_credential_file(self.data, str(value))
        except (OSError, ValueError) as exc:
            self._credential_error(str(exc))
            return False
        self._remember_credentials(imported)
        return True

    def choose_cookies(self):
        if self.browser_login_active:
            self._credential_error('请先完成或取消当前登录。')
            return False
        path = filedialog.askopenfilename(parent=self.root, title='选择平台 cookies.txt',
                                          filetypes=[('文本文件', '*.txt'), ('所有文件', '*.*')])
        if not path:
            return False
        try:
            imported = import_credential_file(self.data, path)
        except (OSError, ValueError) as exc:
            self._credential_error(str(exc))
            return False
        self._remember_credentials(imported)
        return True

    def view_is_refreshing(self):
        return self.extraction_active and (self.job_metadata is None or self.current_key == self.job_metadata[0])

    def start(self):
        try:
            link = parse_link(self.link.get())
        except ValueError as exc:
            self.status.set(str(exc))
            self.entry.focus_set()
            return
        model = MODEL_LABELS[self.model_label.get()]
        try:
            task_id = self.tasks.add(link, model)
        except sqlite3.Error as exc:
            self.status.set(f'无法保存排队任务：{exc}')
            return
        self.link.set('')
        self.entry.focus_set()
        self._queue_user_override = None
        self.set_queue_expanded(True, user=False)
        self.refresh_queue()
        self.queue_view.selection_set(str(task_id))
        self.queue_view.see(str(task_id))
        self.run_next()

    def refresh_queue(self):
        rows = self.tasks.visible()
        self.queue_rows = {str(row['id']): row for row in rows}
        for iid in self.queue_view.get_children():
            if iid not in self.queue_rows:
                self.queue_view.delete(iid)
        for index, (iid, row) in enumerate(self.queue_rows.items()):
            label = self.active_stage if row['id'] == self.active_task else TASK_STATES[row['state']]
            title = self.plan.get('title') if row['id'] == self.active_task else None
            values = (label, title or row['title'] or row['link'])
            if self.queue_view.exists(iid):
                self.queue_view.item(iid, values=values, tags=(row['state'],))
                self.queue_view.move(iid, '', index)
            else:
                self.queue_view.insert('', index, iid=iid, values=values, tags=(row['state'],))
        waiting = sum(row['state'] == 'waiting' for row in rows)
        active = any(row['state'] in ('running', 'waiting') for row in rows)
        self.queue_caption.set(f'提取队列 · {waiting} 条等待' if waiting else '提取队列')
        if active and self._queue_user_override is None and not self.queue_expanded:
            self.set_queue_expanded(True, user=False)
        else:
            self._update_queue_toggle_button(rows)
        self.queue_selection()

    def selected_task(self):
        selection = self.queue_view.selection()
        return self.queue_rows.get(selection[0]) if selection else None

    def queue_selection(self, event=None):
        row = self.selected_task()
        state = row['state'] if row else ''
        label = {'waiting':'取消排队', 'running':'停止此项', 'failed':'重试',
                 'interrupted':'重试', 'cancelled':'重试'}.get(state, '打开文字稿')
        enabled = row is not None and (state != 'running' or row['id'] == self.active_task)
        self.queue_action.configure(text=label, state='normal' if enabled else 'disabled')
        detail = ' '.join(row['detail'].split()) if row else ''
        self.queue_detail.set(detail[:160] + ('…' if len(detail) > 160 else ''))
        self._sync_queue_detail_visibility()

    def selected_task_action(self):
        row = self.selected_task()
        if not row:
            return
        if row['state'] == 'running':
            if row['id'] == self.active_task:
                self.cancel()
        elif row['state'] == 'waiting':
            self.tasks.cancel_waiting(row['id'])
            self.refresh_queue()
        elif row['state'] in ('done', 'partial'):
            self.open_queue_result()
        else:
            task_id = self.tasks.add(row['link'], row['model'])
            self._queue_user_override = None
            self.set_queue_expanded(True, user=False)
            self.refresh_queue()
            self.queue_view.selection_set(str(task_id))
            self.run_next()

    def open_queue_result(self, event=None):
        row = self.selected_task()
        if row and row['state'] in ('done', 'partial'):
            key = sessions.session_key(row['link'], row['model'])
            result = sessions.load_session(sessions.dir_for(self.data) / f'{key}.json')
            if result:
                self.open_session(result)
            else:
                self.queue_detail.set('这份文字稿已删除或无法读取。')
                self._sync_queue_detail_visibility()

    def run_next(self):
        if self.closing or self.extraction_active or self.active_task is not None:
            return
        job = self.tasks.take()
        if not job:
            return
        self.active_task = job['id']
        self.active_stage = '检查字幕'
        link, model = job['link'], job['model']
        key = sessions.session_key(link, model)
        self.dest = self.data / 'results' / f'{key}.md'
        self.job_metadata = (key, self.dest, link, model)
        self.last_error = ''
        self.plan = {}
        self.login_platform = None
        self.cleaned_bytes = 0
        self.started = time.monotonic()
        self.extraction_active = True
        self.busy(True)
        self.status.set('正在检查字幕 · ' + link)
        self.runner = JobRunner(self.events, self.data / 'application.log')
        try:
            self.dest.parent.mkdir(parents=True, exist_ok=True)
            credential = self.cookies.get(credential_platform(link))
            pid = self.runner.start(build_command(link, self.dest, self.cache, True, model, credential))
        except OSError as exc:
            self.finish_task('failed', f'启动失败：{exc}')
        else:
            self.tasks.record_worker(self.active_task, pid)
        self.refresh_queue()

    def finish_task(self, state, detail, title=''):
        if self.active_task is not None:
            self.pending_finish = (state, detail, title)
            try:
                self.tasks.finish(self.active_task, state, detail, title or self.plan.get('title') or '')
            except sqlite3.Error as exc:
                self.status.set(f'正在重试保存任务状态：{exc}')
                return
        self.pending_finish = None
        self.active_task = self.job_metadata = self.runner = None
        self.extraction_active = False
        self.busy(False)
        self.status.set(detail)
        self.refresh_queue()

    def cancel(self):
        runner = self.runner
        if runner and runner.process and runner.process.poll() is None:
            self.status.set('正在停止当前任务…')
            def stop():
                try:
                    runner.cancel()
                except Exception as exc:
                    self.events.put(('cancel_error', (runner, str(exc))))
            threading.Thread(target=stop, daemon=True).start()

    def progress(self,data):
        stage=data['stage']
        captions={'checking_subtitles':'正在检查平台字幕…','fetching_subtitle':'找到字幕，正在获取…',
            'audio_plan':'未找到可用字幕','downloading_audio':'正在下载音频…',
            'model_ready':'正在使用本地模型转写…','cache_hit':'已找到缓存，正在读取文字稿…'}
        if stage in captions:self.status.set(captions[stage])
        if stage=='audio_plan':self.plan=data
        if stage=='cache_cleaned':self.cleaned_bytes=data.get('removed_bytes',0)
        if stage=='stopped':
            self.last_error=data.get('error','提取失败')
            self.login_platform=('youtube' if data.get('youtube_login_required')
                                 else 'douyin' if data.get('douyin_login_required') else None)
        if stage=='transcribing':
            self.bar.stop();self.bar.configure(mode='determinate',maximum=data.get('audio_duration',1),value=data.get('audio_position',0))
            self.status.set(f"正在转写 {stamp(data.get('audio_position',0))} / {stamp(data.get('audio_duration',0))}")
        if stage=='chunk_failed':self.status.set('有片段未能识别，正在继续处理；完成后将标注缺失区间。')
        stage_names = dict(checking_subtitles='检查字幕', fetching_subtitle='获取字幕', audio_plan='准备下载',
                           downloading_audio='下载中', model_ready='转写中', transcribing='转写中', cache_hit='读取缓存')
        if stage in stage_names and self.active_task is not None:
            self.active_stage = stage_names[stage]
            iid = str(self.active_task)
            if self.queue_view.exists(iid):
                self.queue_view.set(iid, 'status', self.active_stage)
                if self.plan.get('title'):
                    self.queue_view.set(iid, 'video', self.plan['title'])

    def finished(self, code):
        key, dest, job_link, job_model = self.job_metadata
        if self.runner.cancelled:
            cleanup_own_lock(self.cache, job_link, self.runner.process.pid, job_model)
            self.finish_task('cancelled', '已停止，可重试并复用已完成的片段。')
            return
        if code not in (0, 2):
            message = self.last_error or f'提取进程退出（代码 {code}）。可选择此项重试。'
            if self.login_platform:
                name = COOKIE_PLATFORM_NAMES.get(self.login_platform, self.login_platform)
                message = f'{name}需要登录。请点「登录平台…」完成登录后重试。'
            self.finish_task('failed', message)
            return
        try:
            raw = json.loads(dest.with_suffix('.raw.json').read_text(encoding='utf-8'))
            report = json.loads(dest.with_suffix('.status.json').read_text(encoding='utf-8'))
            if not report.get('analysis_ready', True):
                self.finish_task('failed', '没有识别到有效正文。')
                return
            path = sessions.dir_for(self.data) / f'{key}.json'
            now = datetime.now(timezone.utc).isoformat()
            title = raw.get('title') or job_link
            video = dict(title=title, link=job_link, model=job_model,
                         duration=raw.get('duration') or 0, source=raw.get('source', ''),
                         extracted_at=now, fingerprint=transcript_fingerprint(raw, report))
            transcript = dict(status=raw['status'], title=title, segments=raw['segments'],
                              failed_ranges=raw.get('failed_ranges', []),
                              suspected_ranges=report.get('suspected_hallucination_ranges', []))
            session = sessions.load_session(path) or sessions.new_session(key, video, transcript)
            changed = session['video'].get('fingerprint') != video['fingerprint']
            if changed:
                session.pop('analysis', None)
                if self.current_key == key and self.chat_busy:
                    session['chat_issue'] = '文字稿已更新，旧稿上的请求已停止。请重试。'
                if self.background_chat and self.background_chat['session']['id'] == key:
                    self.background_chat['cancel'].set()
                    self.background_chat = None
                    session['chat_issue'] = '文字稿已更新，旧稿上的请求已停止。请重试。'
            session.update(video=video, transcript=transcript)
            sessions.save_session(path, session)
            if self.background_chat and self.background_chat['session']['id'] == key:
                self.background_chat['session'] = session
            detail = ('部分完成' if code == 2 else '已完成') + ' · ' + title
            if changed:
                detail += ' · 文字稿已更新，历史对话基于旧稿'
            detail += f' · {int(time.monotonic() - self.started)} 秒'
            if self.cleaned_bytes:
                detail += f' · 已清理 {self.cleaned_bytes/1048576:.1f} MB 缓存'
            if self.current_key is None or self.current_key == key:
                if self.current_key != key or changed:
                    self._reset_chat()
                self.current_key, self.session_file, self.session = key, path, session
                if not self.chat_busy:
                    self._show_session_chat()
                self.text_value = display_text(raw, report)
                self.show(self.text_value)
                self._update_reader_meta(session)
                self.count.set(f'{len(self.text_value):,} 字符')
                self.copy_button.configure(state='normal')
                self.save_button.configure(state='normal')
            self.refresh_sessions()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.finish_task('failed', f'保存文字稿失败：{exc}')
            return
        self.finish_task('partial' if code == 2 else 'done', detail, title)

    def poll(self):
        if self.closing:
            return
        deadline = time.monotonic() + 0.012
        try:
            while time.monotonic() < deadline:
                try:
                    kind, value = self.events.get_nowait()
                except queue.Empty:
                    break
                if kind == 'browser_login':
                    self._browser_login_result(value)
                elif kind.startswith('analysis_'):
                    self._analysis_event(kind, value)
                elif kind.startswith('chat_'):
                    self._chat_event(kind, value)
                elif kind == 'settings_test':
                    if value[0].winfo_exists():
                        self.settings_status.set(value[1])
                elif kind == 'progress' and self.extraction_active:
                    self.progress(value)
                elif kind == 'finished' and self.extraction_active:
                    self.finished(value)
                    self.run_next()
                elif kind == 'cancel_error' and value[0] is self.runner:
                    self.status.set('停止失败：' + value[1])
            if self.chat_busy and self.current_key is not None:
                self._update_session_indicator(self.current_key)
                self._update_chat_progress()
            if self.background_chat:
                self._update_session_indicator(self.background_chat['session']['id'])
            self._sync_activity_visuals()
            self._anim_tick += 1
            if self._is_studio_busy():
                self.waveform.tick()
                if self._anim_tick % 2 == 0:
                    self.header_aurora.advance(0.03)
            elif self._anim_tick % 3 == 0:
                self.waveform.tick()
            if time.monotonic() >= self.next_queue_check:
                self.next_queue_check = time.monotonic() + 2
                if self.pending_finish:
                    self.finish_task(*self.pending_finish)
                if not self.extraction_active:
                    self.run_next()
                self.refresh_queue()
        except sqlite3.Error as exc:
            self.status.set(f'队列读写失败：{exc}')
        finally:
            self.root.after(15 if not self.events.empty() else 100, self.poll)

    def copy(self):
        self.root.clipboard_clear();self.root.clipboard_append(self.text_value);self.status.set('全文已复制。')

    def save(self):
        path=filedialog.asksaveasfilename(parent=self.root,title='保存文字稿',defaultextension='.txt',
            initialfile='视频文字稿.txt',filetypes=[('文本文件','*.txt')])
        if path:
            try:Path(path).write_text(self.text_value,encoding='utf-8-sig');self.status.set('已保存：'+path)
            except OSError as exc:messagebox.showerror('保存失败',str(exc),parent=self.root)

    def close(self):
        if self.closing:
            return
        self.closing = True
        if self.browser_login_cancel is not None:
            self.browser_login_cancel.set()
        self.stop_chat()
        if self.background_chat:
            self.background_chat['cancel'].set()
            self._receive_background_chat('analysis_stopped', self.background_chat)
        runner = self.runner
        if runner and runner.process and runner.process.poll() is None:
            self.status.set('正在停止提取并保存队列…')
            self.root.withdraw()
            def stop_worker():
                try:
                    runner.cancel()
                except Exception as exc:
                    self.events.put(('shutdown_error', str(exc)))
                else:
                    self.events.put(('shutdown_ready', None))
            threading.Thread(target=stop_worker, daemon=True).start()
            self.root.after(50, self._await_shutdown)
        else:
            self._finish_close()

    def _await_shutdown(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            if kind == 'shutdown_error':
                self.closing = False
                self.root.deiconify()
                self.status.set('停止任务失败：' + value)
                if self.runner.process.poll() is not None:
                    self.finished(self.runner.process.returncode)
                self.root.after(100, self.poll)
                return
            if kind == 'shutdown_ready':
                self._finish_close()
                return
        self.root.after(50, self._await_shutdown)

    def _finish_close(self):
        if self.job_metadata and self.runner and self.runner.process:
            _, _, link, model = self.job_metadata
            cleanup_own_lock(self.cache, link, self.runner.process.pid, model)
        if self.active_task is not None:
            self.tasks.finish(self.active_task, 'interrupted', '窗口已关闭，可选择重试。')
        self.root.destroy()


if __name__=='__main__':
    try:
        root=tk.Tk();app=TranscriptApp(root);root.mainloop()
    except Exception:
        import traceback
        error=traceback.format_exc()
        target=Path(__file__).resolve().parent/'data'
        try:
            target.mkdir(parents=True,exist_ok=True);(target/'startup-error.log').write_text(error,encoding='utf-8')
        except OSError:pass
        messagebox.showerror('视频文字稿启动失败',error)
