"""Visual design system, 9-slice Pillow ttk assets, DWM chrome, and rich text helpers."""
import ctypes
import math
import re
import sys
import tkinter as tk
from tkinter import ttk

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageTk
except ImportError:  # pragma: no cover - Pillow is bundled in this environment
    Image = ImageDraw = ImageFilter = ImageTk = None


# --- Typography --------------------------------------------------------------
FONT_FAMILY = 'Microsoft YaHei UI'
MONO_FAMILY = 'Cascadia Mono'


def pick_mono_font(root):
    """Select the crispest installed monospace font for timestamps and code."""
    try:
        from tkinter import font as tkfont
        families = set(tkfont.families(root))
        for candidate in ('Cascadia Mono', 'Cascadia Code', 'JetBrains Mono', 'Consolas'):
            if candidate in families:
                return candidate
    except Exception:
        pass
    return 'Consolas'


# --- Curated Palettes --------------------------------------------------------
THEMES = {
    'dark': {
        'name': 'dark',
        'label': '暗夜',
        'toggle_text': '☀ 浅色',
        'is_dark': True,
        'bg': '#080C16',
        'header_bg': '#0B1120',
        'surface': '#0F1729',
        'surface_alt': '#131D33',
        'surface_deep': '#0A101E',
        'surface_raised': '#1A2742',
        'border': '#1E2D4A',
        'border_soft': '#16223A',
        'border_focus': '#38BDF8',
        'text': '#F1F5FF',
        'text_sub': '#B8C7E0',
        'text_muted': '#6B7FA3',
        'primary': '#4F46E5',
        'primary_grad_start': '#4F46E5',
        'primary_grad_end': '#0EA5E9',
        'primary_hover_start': '#6366F1',
        'primary_hover_end': '#38BDF8',
        'primary_press_start': '#4338CA',
        'primary_press_end': '#0284C7',
        'primary_text': '#FFFFFF',
        'primary_disabled_bg': '#172036',
        'primary_disabled_fg': '#4C5E80',
        'secondary_bg': '#15203A',
        'secondary_hover': '#1E2E52',
        'secondary_press': '#243763',
        'secondary_border': '#2A3F6E',
        'secondary_fg': '#CBE4FF',
        'ghost_hover': '#141E36',
        'ghost_press': '#1C2A4A',
        'ghost_fg': '#B0C4E4',
        'ghost_active_fg': '#7DD3FC',
        'chip_bg': '#121E38',
        'chip_hover': '#1A2D54',
        'chip_press': '#233B6E',
        'chip_border': '#253D6E',
        'chip_fg': '#7DD3FC',
        'chip_active_fg': '#E0F2FE',
        'action_bg': '#0F1729',
        'action_hover': '#1A2744',
        'action_press': '#23355C',
        'action_fg': '#9CB4DA',
        'action_active_fg': '#38BDF8',
        'accent_cyan': '#38BDF8',
        'accent_indigo': '#818CF8',
        'accent_violet': '#A78BFA',
        'accent_emerald': '#10B981',
        'accent_amber': '#F59E0B',
        'danger': '#FB7185',
        'danger_bg': '#2B1320',
        'danger_hover': '#3D192C',
        'danger_border': '#682640',
        'stamp_fg': '#38BDF8',
        'stamp_bg': '#0E243E',
        'stamp_hover_bg': '#163A63',
        'stamp_flash_bg': '#1B4B7A',
        'user_role': '#38BDF8',
        'user_bubble_bg': '#152447',
        'user_bubble_fg': '#EFF6FF',
        'assistant_role': '#A78BFA',
        'assistant_bg': '#121C32',
        'assistant_fg': '#E2EBFC',
        'heading_fg': '#FFFFFF',
        'bold_fg': '#7DD3FC',
        'code_bg': '#18243E',
        'code_fg': '#67E8F9',
        'warn_bg': '#2A1F12',
        'warn_fg': '#FBBF24',
        'find_match_bg': '#1F3A5F',
        'find_current_bg': '#0284C7',
        'find_current_fg': '#FFFFFF',
        'tree_select': '#1B2D52',
        'tree_select_fg': '#F8FAFF',
        'tree_hover': '#15223D',
        'tree_head_bg': '#0C1324',
        'tree_head_fg': '#7D93BA',
        'trough': '#121C33',
        'scroll_thumb': '#26395E',
        'scroll_hover': '#3B568C',
        'scroll_press': '#38BDF8',
        'select_bg': '#2563EB',
        'select_fg': '#FFFFFF',
        'caption_bg': '#0B1120',
        'caption_fg': '#F1F5FF',
        'window_border': '#253A63',
        'card_accent_sidebar': ('#6366F1', '#3B82F6'),
        'card_accent_form': ('#0EA5E9', '#6366F1'),
        'card_accent_reader': ('#06B6D4', '#38BDF8'),
        'card_accent_chat': ('#8B5CF6', '#38BDF8'),
    },
    'light': {
        'name': 'light',
        'label': '浅色',
        'toggle_text': '☾ 暗夜',
        'is_dark': False,
        'bg': '#ECF1FA',
        'header_bg': '#F4F7FD',
        'surface': '#FFFFFF',
        'surface_alt': '#F6F9FF',
        'surface_deep': '#F5F8FE',
        'surface_raised': '#EBF1FD',
        'border': '#D4E0F2',
        'border_soft': '#E4ECF8',
        'border_focus': '#2563EB',
        'text': '#132038',
        'text_sub': '#3D5270',
        'text_muted': '#647996',
        'primary': '#3B5BFF',
        'primary_grad_start': '#4F46E5',
        'primary_grad_end': '#0284C7',
        'primary_hover_start': '#4338CA',
        'primary_hover_end': '#0369A1',
        'primary_press_start': '#3730A3',
        'primary_press_end': '#075985',
        'primary_text': '#FFFFFF',
        'primary_disabled_bg': '#DCE5F3',
        'primary_disabled_fg': '#8EA0BC',
        'secondary_bg': '#EBF2FF',
        'secondary_hover': '#DCE9FF',
        'secondary_press': '#C9DDFE',
        'secondary_border': '#BBD2FB',
        'secondary_fg': '#2349B8',
        'ghost_hover': '#E2EBF8',
        'ghost_press': '#D4E1F5',
        'ghost_fg': '#364D6B',
        'ghost_active_fg': '#1D4ED8',
        'chip_bg': '#EDF4FF',
        'chip_hover': '#DCEBFF',
        'chip_press': '#C8DFFE',
        'chip_border': '#BFD7FE',
        'chip_fg': '#1E4CC2',
        'chip_active_fg': '#1E3A8A',
        'action_bg': '#FFFFFF',
        'action_hover': '#EEF4FF',
        'action_press': '#DCE9FF',
        'action_fg': '#415778',
        'action_active_fg': '#1D4ED8',
        'accent_cyan': '#0284C7',
        'accent_indigo': '#4F46E5',
        'accent_violet': '#7C3AED',
        'accent_emerald': '#059669',
        'accent_amber': '#D97706',
        'danger': '#DC2626',
        'danger_bg': '#FEF2F2',
        'danger_hover': '#FEE2E2',
        'danger_border': '#FECACA',
        'stamp_fg': '#0369A1',
        'stamp_bg': '#E0F2FE',
        'stamp_hover_bg': '#BAE6FD',
        'stamp_flash_bg': '#7DD3FC',
        'user_role': '#2563EB',
        'user_bubble_bg': '#E7F0FF',
        'user_bubble_fg': '#17367A',
        'assistant_role': '#6D28D9',
        'assistant_bg': '#F7FAFF',
        'assistant_fg': '#17263D',
        'heading_fg': '#0F1B33',
        'bold_fg': '#1D4ED8',
        'code_bg': '#EEF3FC',
        'code_fg': '#0369A1',
        'warn_bg': '#FFFBEB',
        'warn_fg': '#B45309',
        'find_match_bg': '#FEF08A',
        'find_current_bg': '#2563EB',
        'find_current_fg': '#FFFFFF',
        'tree_select': '#E2EDFF',
        'tree_select_fg': '#132038',
        'tree_hover': '#F2F6FF',
        'tree_head_bg': '#F2F6FD',
        'tree_head_fg': '#556B8A',
        'trough': '#DFE8F5',
        'scroll_thumb': '#BCCCE3',
        'scroll_hover': '#93ACCE',
        'scroll_press': '#3B82F6',
        'select_bg': '#2563EB',
        'select_fg': '#FFFFFF',
        'caption_bg': '#F4F7FD',
        'caption_fg': '#132038',
        'window_border': '#C4D4EB',
        'card_accent_sidebar': ('#6366F1', '#3B82F6'),
        'card_accent_form': ('#0284C7', '#4F46E5'),
        'card_accent_reader': ('#0891B2', '#0284C7'),
        'card_accent_chat': ('#7C3AED', '#2563EB'),
    },
}


# --- Color Helpers -----------------------------------------------------------
def hex_to_rgb(value):
    value = value.lstrip('#')
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb):
    return '#{:02x}{:02x}{:02x}'.format(*(max(0, min(255, int(round(c)))) for c in rgb))


def lerp_color(c1, c2, t):
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    return rgb_to_hex((r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t))


def _colorref(hex_color):
    r, g, b = hex_to_rgb(hex_color)
    return r | (g << 8) | (b << 16)


# --- Windows 11/10 Native DWM Titlebar Chrome --------------------------------
def apply_window_chrome(window, theme):
    """Style the native Windows title bar, border, and rounded corners via DWM."""
    if sys.platform != 'win32':
        return
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(1 if theme['is_dark'] else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (Win11 / Win10)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), ctypes.sizeof(dark))
        caption = ctypes.c_int(_colorref(theme['caption_bg']))
        text_col = ctypes.c_int(_colorref(theme['caption_fg']))
        border = ctypes.c_int(_colorref(theme['window_border']))
        corner = ctypes.c_int(2)  # DWMWCP_ROUND
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
        dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_col), ctypes.sizeof(text_col))
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), ctypes.sizeof(border))
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
    except Exception:
        pass


# --- Pillow 4x Supersampled Asset Generators ---------------------------------
def _rounded_rect_img(w, h, radius, fill=None, grad=None, vgrad=None, outline=None, outline_w=1,
                      top_highlight=None, bg=None):
    """Render a crisp 4x supersampled rounded rectangle RGBA PIL Image.

    Pass ``bg`` matching the parent surface so rounded corners blend cleanly
    with zero clam-theme corner artifacts even when disabled.
    Use ``vgrad`` (vertical gradient) for 9-slice ttk widgets that stretch
    horizontally so tiling across the center is completely seamless.
    """
    scale = 4
    W, H, R = w * scale, h * scale, radius * scale
    base = Image.new('RGBA', (W, H), hex_to_rgb(bg) + (255,) if bg else (0, 0, 0, 0))
    mask = Image.new('L', (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius=R, fill=255)

    if vgrad is not None:
        c1, c2 = hex_to_rgb(vgrad[0]), hex_to_rgb(vgrad[1])
        grad_img = Image.new('RGBA', (W, H))
        draw_g = ImageDraw.Draw(grad_img)
        for y in range(H):
            t = y / max(1, H - 1)
            col = (
                int(c1[0] + (c2[0] - c1[0]) * t),
                int(c1[1] + (c2[1] - c1[1]) * t),
                int(c1[2] + (c2[2] - c1[2]) * t),
                255,
            )
            draw_g.line((0, y, W, y), fill=col)
        if top_highlight:
            hi = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(hi).line((R, scale, W - 1 - R, scale),
                                    fill=(255, 255, 255, top_highlight), width=scale)
            grad_img = Image.alpha_composite(grad_img, hi)
        base.paste(grad_img, (0, 0), mask)
    elif grad is not None:
        c1, c2 = hex_to_rgb(grad[0]), hex_to_rgb(grad[1])
        grad_img = Image.new('RGBA', (W, H))
        draw_g = ImageDraw.Draw(grad_img)
        for x in range(W):
            t = x / max(1, W - 1)
            col = (
                int(c1[0] + (c2[0] - c1[0]) * t),
                int(c1[1] + (c2[1] - c1[1]) * t),
                int(c1[2] + (c2[2] - c1[2]) * t),
                255,
            )
            draw_g.line((x, 0, x, H), fill=col)
        if top_highlight:
            hi = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(hi).rounded_rectangle(
                (scale, scale, W - 1 - scale, H // 2),
                radius=max(1, R - scale),
                fill=(255, 255, 255, top_highlight),
            )
            grad_img = Image.alpha_composite(grad_img, hi)
        base.paste(grad_img, (0, 0), mask)
    elif fill is not None:
        fill_rgba = hex_to_rgb(fill) + (255,)
        solid = Image.new('RGBA', (W, H), fill_rgba)
        base.paste(solid, (0, 0), mask)

    if outline is not None and outline_w > 0:
        ow = max(1, int(round(outline_w * scale)))
        overlay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(overlay).rounded_rectangle(
            (ow // 2, ow // 2, W - 1 - ow // 2, H - 1 - ow // 2),
            radius=R,
            outline=hex_to_rgb(outline) + (255,),
            width=ow,
        )
        base = Image.alpha_composite(base, overlay)

    return base.resize((w, h), Image.Resampling.LANCZOS)


def make_app_icon(root, size=48):
    """Generate a glowing rounded squircle audio-waveform brand icon."""
    if Image is None:
        icon = tk.PhotoImage(master=root, width=16, height=16)
        icon.put('#38BDF8', to=(2, 2, 14, 14))
        return icon
    scale = 4
    S = size * scale
    img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    # Gradient squircle background
    bg = _rounded_rect_img(size, size, radius=max(6, size // 4),
                           grad=('#1D2B64', '#0B1733'), outline='#38BDF8', outline_w=1.2)
    bg_hi = bg.resize((S, S), Image.Resampling.LANCZOS)
    img = Image.alpha_composite(img, bg_hi)

    # Soft cyan-indigo aura glow behind waveform
    glow = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((S * 0.16, S * 0.22, S * 0.84, S * 0.78), fill=(56, 189, 248, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=S * 0.10))
    img = Image.alpha_composite(img, glow)

    # 5 glowing neon equalizer bars
    draw = ImageDraw.Draw(img)
    heights = (0.28, 0.56, 0.72, 0.48, 0.30)
    bar_colors = ('#818CF8', '#60A5FA', '#38BDF8', '#22D3EE', '#A78BFA')
    bar_w = S * 0.095
    gap = S * 0.055
    total_w = len(heights) * bar_w + (len(heights) - 1) * gap
    start_x = (S - total_w) / 2
    mid_y = S / 2
    for idx, (h_ratio, color) in enumerate(zip(heights, bar_colors)):
        bx0 = start_x + idx * (bar_w + gap)
        bh = S * h_ratio * 0.72
        by0 = mid_y - bh / 2
        draw.rounded_rectangle(
            (bx0, by0, bx0 + bar_w, by0 + bh),
            radius=bar_w / 2,
            fill=hex_to_rgb(color) + (255,),
        )

    final = img.resize((size, size), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(final, master=root)


def make_done_icon(root, theme):
    """Crisp, subtle unread/completed indicator dot for finished AI chats."""
    size = 14
    if Image is None:
        icon = tk.PhotoImage(master=root, width=size, height=size)
        icon.put(theme['accent_cyan'], to=(4, 4, 10, 10))
        return icon
    scale = 4
    S = size * scale
    img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    c_rgb = hex_to_rgb(theme['accent_cyan'] if theme['is_dark'] else theme['primary'])
    if theme['is_dark']:
        glow = Image.new('RGBA', (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse((S * 0.22, S * 0.22, S * 0.78, S * 0.78), fill=c_rgb + (90,))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=scale * 1.1))
        img = Image.alpha_composite(img, glow)
    else:
        halo = Image.new('RGBA', (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(halo).ellipse((S * 0.18, S * 0.18, S * 0.82, S * 0.82), fill=c_rgb + (38,))
        img = Image.alpha_composite(img, halo)
    d = ImageDraw.Draw(img)
    d.ellipse((S * 0.28, S * 0.28, S * 0.72, S * 0.72), fill=c_rgb + (255,))
    return ImageTk.PhotoImage(img.resize((size, size), Image.Resampling.LANCZOS), master=root)


def make_spinner_frames(root, theme, count=10):
    """Smooth anti-aliased orbital spinner frames for active AI sessions."""
    size = 14
    if Image is None:
        frames = []
        positions = ((6, 1), (10, 3), (11, 6), (10, 10), (6, 11), (2, 10), (1, 6), (2, 3))
        for frame in range(len(positions)):
            icon = tk.PhotoImage(master=root, width=size, height=size)
            x, y = positions[frame]
            icon.put(theme['accent_cyan'], to=(x, y, x + 2, y + 2))
            frames.append(icon)
        return frames

    scale = 4
    S = size * scale
    cx = cy = S / 2
    radius = S * 0.34
    dot_r = S * 0.085
    c_head = hex_to_rgb(theme['accent_cyan'])
    c_tail = hex_to_rgb(theme['accent_indigo'])
    frames = []
    for frame in range(count):
        img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for step in range(count):
            angle = ((frame - step) / count) * 2 * math.pi - math.pi / 2
            t = step / max(1, count - 1)
            alpha = int(255 * ((1.0 - t) ** 1.7))
            if alpha < 18:
                continue
            r = int(c_head[0] + (c_tail[0] - c_head[0]) * t)
            g = int(c_head[1] + (c_tail[1] - c_head[1]) * t)
            b = int(c_head[2] + (c_tail[2] - c_head[2]) * t)
            x = cx + math.cos(angle) * radius
            y = cy + math.sin(angle) * radius
            sr = dot_r * (1.05 - 0.35 * t)
            d.ellipse((x - sr, y - sr, x + sr, y + sr), fill=(r, g, b, alpha))
        frames.append(ImageTk.PhotoImage(img.resize((size, size), Image.Resampling.LANCZOS), master=root))
    return frames


# --- 9-Slice Theme Engine ----------------------------------------------------
def _cache_for(root):
    top = root.winfo_toplevel()
    # Store cache on the Tk interpreter root ('.') so Toplevels share element images cleanly
    owner = top.nametowidget('.')
    if not hasattr(owner, '_ui_asset_cache'):
        owner._ui_asset_cache = {}
    return owner._ui_asset_cache


def apply_ttk_theme(root, style, theme, mono_font):
    """Apply full 9-slice rounded neon/glass ttk styles safely across Tk & Toplevels."""
    t = theme
    tname = t['name']
    prefix = f'Studio_{tname}_'
    cache = _cache_for(root)
    bucket = cache.setdefault(tname, {})

    style.theme_use('clam')

    font_body = (FONT_FAMILY, 10)
    font_title = (FONT_FAMILY, 16, 'bold')
    font_section = (FONT_FAMILY, 11, 'bold')
    font_meta = (FONT_FAMILY, 9)
    font_btn = (FONT_FAMILY, 10)
    font_btn_bold = (FONT_FAMILY, 10, 'bold')
    font_chip = (FONT_FAMILY, 9)

    style.configure(
        '.',
        background=t['bg'],
        foreground=t['text'],
        font=font_body,
        bordercolor=t['border'],
        darkcolor=t['border'],
        lightcolor=t['border'],
        troughcolor=t['trough'],
        focuscolor=t['bg'],
    )

    style.configure('TFrame', background=t['bg'])
    style.configure('Header.TFrame', background=t['header_bg'])
    style.configure('Card.TFrame', background=t['surface'])
    style.configure('CardAlt.TFrame', background=t['surface_alt'])
    style.configure('Dialog.TFrame', background=t['surface'])

    style.configure('TLabel', background=t['bg'], foreground=t['text_sub'], font=font_body)
    style.configure('Header.TLabel', background=t['header_bg'], foreground=t['text'], font=font_title)
    style.configure('HeaderSub.TLabel', background=t['header_bg'], foreground=t['accent_cyan'],
                    font=(FONT_FAMILY, 8, 'bold'))
    style.configure('Title.TLabel', background=t['header_bg'], foreground=t['text'], font=font_title)
    style.configure('CardSection.TLabel', background=t['surface'], foreground=t['text'], font=font_section)
    style.configure('CardMeta.TLabel', background=t['surface'], foreground=t['text_muted'], font=font_meta)
    style.configure('CardAccent.TLabel', background=t['surface'], foreground=t['accent_cyan'],
                    font=(mono_font, 9, 'bold'))
    style.configure('Dialog.TLabel', background=t['surface'], foreground=t['text_sub'], font=font_body)
    style.configure('DialogTitle.TLabel', background=t['surface'], foreground=t['text'],
                    font=(FONT_FAMILY, 12, 'bold'))
    style.configure('DialogMeta.TLabel', background=t['surface'], foreground=t['text_muted'], font=font_meta)

    # Register Pillow 9-slice elements once per theme per Tcl interpreter
    use_9slice = Image is not None
    if use_9slice:
        def ensure_img(key, pil_img):
            if key not in bucket:
                bucket[key] = ImageTk.PhotoImage(pil_img, master=root.nametowidget('.'))
            return bucket[key]

        def ensure_elem(name, default_img, states, border=7, sticky='nsew', padding=0):
            full = prefix + name
            if full not in style.element_names():
                kwargs = dict(border=border, sticky=sticky, padding=padding)
                style.element_create(full, 'image', default_img, *states, **kwargs)
            return full

        surf = t['surface']
        surf_deep = t['surface_deep']
        hdr = t['header_bg']

        # 1. Primary neon vertical-sheen CTA button (seamless at any width!)
        p_norm = ensure_img('prim_n', _rounded_rect_img(
            36, 30, 8, vgrad=(t['primary_grad_start'], t['primary_grad_end']),
            outline=t['accent_indigo'], outline_w=1, top_highlight=90, bg=surf))
        p_hov = ensure_img('prim_h', _rounded_rect_img(
            36, 30, 8, vgrad=(t['primary_hover_start'], t['primary_hover_end']),
            outline=t['accent_cyan'], outline_w=1.2, top_highlight=135, bg=surf))
        p_prs = ensure_img('prim_p', _rounded_rect_img(
            36, 30, 8, vgrad=(t['primary_press_start'], t['primary_press_end']),
            outline=t['accent_cyan'], outline_w=1, bg=surf))
        p_dis = ensure_img('prim_d', _rounded_rect_img(
            36, 30, 8, fill=t['primary_disabled_bg'], outline=t['border_soft'], outline_w=1, bg=surf))
        e_primary = ensure_elem(
            'Primary.bg', p_norm,
            [('disabled', p_dis), ('pressed', p_prs), ('active', p_hov)],
            border=8, padding=0,
        )

        # 2. Secondary glass button (Header AI 设置 / Card AI 分析全文)
        s_norm = ensure_img('sec_n', _rounded_rect_img(
            32, 28, 7, fill=t['secondary_bg'], outline=t['secondary_border'], outline_w=1, bg=surf))
        s_hov = ensure_img('sec_h', _rounded_rect_img(
            32, 28, 7, fill=t['secondary_hover'], outline=t['accent_cyan'], outline_w=1, bg=surf))
        s_prs = ensure_img('sec_p', _rounded_rect_img(
            32, 28, 7, fill=t['secondary_press'], outline=t['accent_cyan'], outline_w=1, bg=surf))
        s_dis = ensure_img('sec_d', _rounded_rect_img(
            32, 28, 7, fill=t['surface_alt'], outline=t['border_soft'], outline_w=1, bg=surf))
        e_secondary = ensure_elem(
            'Secondary.bg', s_norm,
            [('disabled', s_dis), ('pressed', s_prs), ('active', s_hov)],
            border=7, padding=0,
        )

        # 2b. Header Accent button (AI 设置 on header_bg)
        hs_norm = ensure_img('hsec_n', _rounded_rect_img(
            32, 28, 7, fill=t['secondary_bg'], outline=t['secondary_border'], outline_w=1, bg=hdr))
        hs_hov = ensure_img('hsec_h', _rounded_rect_img(
            32, 28, 7, fill=t['secondary_hover'], outline=t['accent_cyan'], outline_w=1, bg=hdr))
        hs_prs = ensure_img('hsec_p', _rounded_rect_img(
            32, 28, 7, fill=t['secondary_press'], outline=t['accent_cyan'], outline_w=1, bg=hdr))
        e_header_sec = ensure_elem(
            'HeaderSecondary.bg', hs_norm,
            [('pressed', hs_prs), ('active', hs_hov)],
            border=7, padding=0,
        )

        # 3. Ghost header button (隐藏会话 / 隐藏对话 / 主题切换)
        g_norm = ensure_img('gh_n', _rounded_rect_img(
            30, 26, 7, fill=hdr, outline=t['border_soft'], outline_w=1, bg=hdr))
        g_hov = ensure_img('gh_h', _rounded_rect_img(
            30, 26, 7, fill=t['ghost_hover'], outline=t['border'], outline_w=1, bg=hdr))
        g_prs = ensure_img('gh_p', _rounded_rect_img(
            30, 26, 7, fill=t['ghost_press'], outline=t['accent_cyan'], outline_w=1, bg=hdr))
        e_ghost = ensure_elem(
            'Ghost.bg', g_norm,
            [('pressed', g_prs), ('active', g_hov)],
            border=7, padding=0,
        )

        # 4. CardAction subtle pill button (opaque surface corners -> zero disabled corner glitch!)
        a_norm = ensure_img('act_n', _rounded_rect_img(
            28, 24, 6, fill=t['action_bg'], bg=surf))
        a_hov = ensure_img('act_h', _rounded_rect_img(
            28, 24, 6, fill=t['action_hover'], outline=t['border'], outline_w=1, bg=surf))
        a_prs = ensure_img('act_p', _rounded_rect_img(
            28, 24, 6, fill=t['action_press'], outline=t['accent_cyan'], outline_w=1, bg=surf))
        a_dis = ensure_img('act_d', _rounded_rect_img(
            28, 24, 6, fill=t['action_bg'], bg=surf))
        e_action = ensure_elem(
            'Action.bg', a_norm,
            [('disabled', a_dis), ('pressed', a_prs), ('active', a_hov)],
            border=6, padding=0,
        )

        # 5. Quick prompt Chip pill
        c_norm = ensure_img('ch_n', _rounded_rect_img(
            28, 24, 10, fill=t['chip_bg'], outline=t['chip_border'], outline_w=1, bg=surf))
        c_hov = ensure_img('ch_h', _rounded_rect_img(
            28, 24, 10, fill=t['chip_hover'], outline=t['accent_cyan'], outline_w=1, bg=surf))
        c_prs = ensure_img('ch_p', _rounded_rect_img(
            28, 24, 10, fill=t['chip_press'], outline=t['accent_cyan'], outline_w=1, bg=surf))
        c_dis = ensure_img('ch_d', _rounded_rect_img(
            28, 24, 10, fill=t['surface_alt'], outline=t['border_soft'], outline_w=1, bg=surf))
        e_chip = ensure_elem(
            'Chip.bg', c_norm,
            [('disabled', c_dis), ('pressed', c_prs), ('active', c_hov)],
            border=10, padding=0,
        )

        # 6. Danger / Stop button
        d_norm = ensure_img('dg_n', _rounded_rect_img(
            28, 24, 6, fill=t['danger_bg'], outline=t['danger_border'], outline_w=1, bg=surf))
        d_hov = ensure_img('dg_h', _rounded_rect_img(
            28, 24, 6, fill=t['danger_hover'], outline=t['danger'], outline_w=1, bg=surf))
        d_dis = ensure_img('dg_d', _rounded_rect_img(
            28, 24, 6, fill=t['surface_alt'], outline=t['border_soft'], outline_w=1, bg=surf))
        e_danger = ensure_elem(
            'Danger.bg', d_norm,
            [('disabled', d_dis), ('pressed', d_hov), ('active', d_hov)],
            border=6, padding=0,
        )

        # 6b. Composer inline Primary & Danger buttons (blend seamlessly on surface_deep)
        cp_norm = ensure_img('cprim_n', _rounded_rect_img(
            36, 28, 7, vgrad=(t['primary_grad_start'], t['primary_grad_end']),
            outline=t['accent_indigo'], outline_w=1, top_highlight=90, bg=surf_deep))
        cp_hov = ensure_img('cprim_h', _rounded_rect_img(
            36, 28, 7, vgrad=(t['primary_hover_start'], t['primary_hover_end']),
            outline=t['accent_cyan'], outline_w=1.2, top_highlight=135, bg=surf_deep))
        cp_prs = ensure_img('cprim_p', _rounded_rect_img(
            36, 28, 7, vgrad=(t['primary_press_start'], t['primary_press_end']),
            outline=t['accent_cyan'], outline_w=1, bg=surf_deep))
        cp_dis = ensure_img('cprim_d', _rounded_rect_img(
            36, 28, 7, fill=t['primary_disabled_bg'], outline=t['border_soft'], outline_w=1, bg=surf_deep))
        e_composer_primary = ensure_elem(
            'ComposerPrimary.bg', cp_norm,
            [('disabled', cp_dis), ('pressed', cp_prs), ('active', cp_hov)],
            border=7, padding=0,
        )

        cd_norm = ensure_img('cdg_n', _rounded_rect_img(
            28, 24, 6, fill=t['danger_bg'], outline=t['danger_border'], outline_w=1, bg=surf_deep))
        cd_hov = ensure_img('cdg_h', _rounded_rect_img(
            28, 24, 6, fill=t['danger_hover'], outline=t['danger'], outline_w=1, bg=surf_deep))
        cd_dis = ensure_img('cdg_d', _rounded_rect_img(
            28, 24, 6, fill=t['surface_alt'], outline=t['border_soft'], outline_w=1, bg=surf_deep))
        e_composer_danger = ensure_elem(
            'ComposerDanger.bg', cd_norm,
            [('disabled', cd_dis), ('pressed', cd_hov), ('active', cd_hov)],
            border=6, padding=0,
        )

        # 6c. Queue Drawer Toggle Pill (idle subtle pill + active cyan highlight)
        qp_norm = ensure_img('qp_n', _rounded_rect_img(
            28, 24, 9, fill=t['surface_alt'], outline=t['border'], outline_w=1, bg=surf))
        qp_hov = ensure_img('qp_h', _rounded_rect_img(
            28, 24, 9, fill=t['chip_hover'], outline=t['accent_cyan'], outline_w=1, bg=surf))
        qp_prs = ensure_img('qp_p', _rounded_rect_img(
            28, 24, 9, fill=t['chip_press'], outline=t['accent_cyan'], outline_w=1, bg=surf))
        e_queue_pill = ensure_elem(
            'QueuePill.bg', qp_norm,
            [('pressed', qp_prs), ('active', qp_hov)],
            border=9, padding=0,
        )

        qa_norm = ensure_img('qa_n', _rounded_rect_img(
            28, 24, 9, fill=t['chip_bg'], outline=t['accent_cyan'], outline_w=1, bg=surf))
        qa_hov = ensure_img('qa_h', _rounded_rect_img(
            28, 24, 9, fill=t['chip_hover'], outline=t['accent_cyan'], outline_w=1.2, bg=surf))
        e_queue_active = ensure_elem(
            'QueueActive.bg', qa_norm,
            [('pressed', qp_prs), ('active', qa_hov)],
            border=9, padding=0,
        )

        # 7. Rounded Entry field with neon focus ring
        en_norm = ensure_img('en_n', _rounded_rect_img(
            32, 28, 7, fill=t['surface_deep'], outline=t['border'], outline_w=1.2, bg=surf))
        en_foc = ensure_img('en_f', _rounded_rect_img(
            32, 28, 7, fill=t['surface_deep'], outline=t['border_focus'], outline_w=1.5, bg=surf))
        en_dis = ensure_img('en_d', _rounded_rect_img(
            32, 28, 7, fill=t['surface_alt'], outline=t['border_soft'], outline_w=1, bg=surf))
        e_entry = ensure_elem(
            'Entry.field', en_norm,
            [('disabled', en_dis), ('focus', en_foc)],
            border=7, padding=0,
        )

        # 8. Rounded Gradient Progressbar
        pb_trough = ensure_img('pb_tr', _rounded_rect_img(24, 6, 3, fill=t['trough'], bg=surf))
        pb_fill = ensure_img('pb_fl', _rounded_rect_img(
            24, 6, 3, vgrad=(t['accent_cyan'], t['primary_grad_start']), bg=t['trough']))
        e_pb_trough = ensure_elem('Pbar.trough', pb_trough, [], border=3, padding=0)
        e_pb_bar = ensure_elem('Pbar.pbar', pb_fill, [], border=3, padding=0)

        # 9. Minimalist Pill Scrollbar (no 1995 triangles!)
        sb_trough = ensure_img('sb_tr', _rounded_rect_img(10, 24, 0, fill=surf, bg=surf))
        sb_norm = ensure_img('sb_n', _rounded_rect_img(8, 32, 4, fill=t['scroll_thumb'], bg=surf))
        sb_hov = ensure_img('sb_h', _rounded_rect_img(8, 32, 4, fill=t['scroll_hover'], bg=surf))
        sb_prs = ensure_img('sb_p', _rounded_rect_img(8, 32, 4, fill=t['scroll_press'], bg=surf))
        e_sb_trough = ensure_elem('VScroll.trough', sb_trough, [], border=2, padding=0)
        e_sb_thumb = ensure_elem(
            'VScroll.thumb', sb_norm,
            [('pressed', sb_prs), ('active', sb_hov)],
            border=4, padding=0,
        )

        def btn_layout(style_name, elem_name):
            style.layout(style_name, [(
                elem_name, {
                    'sticky': 'nswe',
                    'children': [(
                        'Button.padding', {
                            'sticky': 'nswe',
                            'children': [('Button.label', {'sticky': 'nswe'})],
                        }
                    )],
                }
            )])

        btn_layout('TButton', e_secondary)
        btn_layout('Primary.TButton', e_primary)
        btn_layout('Secondary.TButton', e_secondary)
        btn_layout('HeaderSecondary.TButton', e_header_sec)
        btn_layout('Ghost.TButton', e_ghost)
        btn_layout('CardAction.TButton', e_action)
        btn_layout('Chip.TButton', e_chip)
        btn_layout('Danger.TButton', e_danger)
        btn_layout('ComposerPrimary.TButton', e_composer_primary)
        btn_layout('ComposerDanger.TButton', e_composer_danger)
        btn_layout('QueuePill.TButton', e_queue_pill)
        btn_layout('QueueActive.TButton', e_queue_active)

        style.layout('TEntry', [(
            e_entry, {
                'sticky': 'nswe',
                'children': [(
                    'Entry.padding', {
                        'sticky': 'nswe',
                        'children': [('Entry.textarea', {'sticky': 'nswe'})],
                    }
                )],
            }
        )])

        style.layout('Thin.Horizontal.TProgressbar', [(
            e_pb_trough, {
                'sticky': 'nswe',
                'children': [(e_pb_bar, {'side': 'left', 'sticky': 'ns'})],
            }
        )])

        style.layout('Vertical.TScrollbar', [(
            e_sb_trough, {
                'sticky': 'ns',
                'children': [(e_sb_thumb, {'expand': '1', 'sticky': 'ns'})],
            }
        )])

    # Configure button text/padding/foreground mappings (crisp compact desktop sizing)
    style.configure('TButton', font=font_btn, foreground=t['secondary_fg'], background=t['secondary_bg'],
                    borderwidth=0, relief='flat', padding=(10, 5), anchor='center', width=0)
    style.map('TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['accent_cyan']), ('pressed', t['text'])])

    style.configure('Primary.TButton', font=font_btn_bold, foreground=t['primary_text'], background=t['primary'],
                    borderwidth=0, relief='flat', padding=(12, 6), anchor='center', width=0)
    style.map('Primary.TButton',
              foreground=[('disabled', t['primary_disabled_fg']), ('active', '#FFFFFF'), ('pressed', '#FFFFFF')])

    style.configure('Secondary.TButton', font=font_meta, foreground=t['secondary_fg'], background=t['secondary_bg'],
                    borderwidth=0, relief='flat', padding=(10, 5), anchor='center', width=0)
    style.map('Secondary.TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['text']), ('pressed', t['text'])])

    style.configure('HeaderSecondary.TButton', font=font_meta, foreground=t['secondary_fg'],
                    background=t['secondary_bg'], borderwidth=0, relief='flat', padding=(10, 5),
                    anchor='center', width=0)
    style.map('HeaderSecondary.TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['text']), ('pressed', t['text'])])

    style.configure('Ghost.TButton', font=font_meta, foreground=t['ghost_fg'], background=t['header_bg'],
                    borderwidth=0, relief='flat', padding=(9, 5), anchor='center', width=0)
    style.map('Ghost.TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['ghost_active_fg']),
                          ('pressed', t['ghost_active_fg'])])

    style.configure('CardAction.TButton', font=font_meta, foreground=t['action_fg'], background=t['action_bg'],
                    borderwidth=0, relief='flat', padding=(7, 3), anchor='center', width=0)
    style.map('CardAction.TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['action_active_fg']),
                          ('pressed', t['action_active_fg'])])

    style.configure('Chip.TButton', font=font_chip, foreground=t['chip_fg'], background=t['chip_bg'],
                    borderwidth=0, relief='flat', padding=(9, 3), anchor='center', width=0)
    style.map('Chip.TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['chip_active_fg']),
                          ('pressed', t['chip_active_fg'])])

    style.configure('Danger.TButton', font=font_meta, foreground=t['danger'], background=t['danger_bg'],
                    borderwidth=0, relief='flat', padding=(8, 4), anchor='center', width=0)
    style.map('Danger.TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['danger']), ('pressed', t['danger'])])

    style.configure('ComposerPrimary.TButton', font=font_btn_bold, foreground=t['primary_text'],
                    background=t['primary'], borderwidth=0, relief='flat', padding=(14, 4),
                    anchor='center', width=0)
    style.map('ComposerPrimary.TButton',
              foreground=[('disabled', t['primary_disabled_fg']), ('active', '#FFFFFF'), ('pressed', '#FFFFFF')])

    style.configure('ComposerDanger.TButton', font=font_meta, foreground=t['danger'], background=t['danger_bg'],
                    borderwidth=0, relief='flat', padding=(9, 4), anchor='center', width=0)
    style.map('ComposerDanger.TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['danger']), ('pressed', t['danger'])])

    style.configure('QueuePill.TButton', font=font_chip, foreground=t['text_sub'], background=t['surface_alt'],
                    borderwidth=0, relief='flat', padding=(9, 3), anchor='center', width=0)
    style.map('QueuePill.TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['accent_cyan']), ('pressed', t['text'])])

    style.configure('QueueActive.TButton', font=(FONT_FAMILY, 9, 'bold'), foreground=t['accent_cyan'],
                    background=t['chip_bg'], borderwidth=0, relief='flat', padding=(9, 3),
                    anchor='center', width=0)
    style.map('QueueActive.TButton',
              foreground=[('disabled', t['text_muted']), ('active', t['chip_active_fg']),
                          ('pressed', t['chip_active_fg'])])

    # Entries & Comboboxes
    style.configure('TEntry', font=font_body, fieldbackground=t['surface_deep'], background=t['surface_deep'],
                    foreground=t['text'], insertcolor=t['accent_cyan'], selectbackground=t['select_bg'],
                    selectforeground=t['select_fg'], bordercolor=t['border'], relief='flat', padding=(8, 5))
    style.map('TEntry',
              bordercolor=[('focus', t['border_focus'])],
              foreground=[('disabled', t['text_muted'])])

    style.configure('TCombobox', font=font_meta, fieldbackground=t['surface_deep'], background=t['surface_alt'],
                    foreground=t['text'], arrowcolor=t['accent_cyan'], bordercolor=t['border'],
                    darkcolor=t['border'], lightcolor=t['border'], selectbackground=t['surface_deep'],
                    selectforeground=t['text'], padding=(8, 4))
    style.map('TCombobox',
              fieldbackground=[('readonly', t['surface_deep']), ('disabled', t['surface_alt'])],
              background=[('active', t['surface_raised']), ('readonly', t['surface_alt'])],
              foreground=[('readonly', t['text']), ('disabled', t['text_muted'])],
              bordercolor=[('focus', t['border_focus']), ('active', t['accent_cyan'])])

    # Combobox dropdown listbox palette
    root.option_add('*TCombobox*Listbox.background', t['surface_alt'])
    root.option_add('*TCombobox*Listbox.foreground', t['text'])
    root.option_add('*TCombobox*Listbox.selectBackground', t['primary'])
    root.option_add('*TCombobox*Listbox.selectForeground', '#FFFFFF')
    root.option_add('*TCombobox*Listbox.font', (FONT_FAMILY, 9))

    style.configure('TSeparator', background=t['border_soft'], lightcolor=t['border_soft'], darkcolor=t['border_soft'])

    # Session Treeview (flat list: omit Treeitem.indicator so #0 icon never overlaps title text)
    style.layout('Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
    style.layout('Treeview.Item', [(
        'Treeitem.padding', {
            'sticky': 'nswe',
            'children': [
                ('Treeitem.image', {'side': 'left', 'sticky': ''}),
                ('Treeitem.text', {'sticky': 'nswe'}),
            ],
        }
    )])
    style.configure('Treeview', rowheight=46, indent=0, padding=(4, 0, 0, 0),
                    background=t['surface'], fieldbackground=t['surface'],
                    foreground=t['text'], borderwidth=0, relief='flat', font=(FONT_FAMILY, 10))
    style.map('Treeview',
              background=[('selected', t['tree_select'])],
              foreground=[('selected', t['tree_select_fg'])])

    # Queue Treeview
    style.layout('Queue.Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
    style.configure('Queue.Treeview', rowheight=25, background=t['surface_deep'], fieldbackground=t['surface_deep'],
                    foreground=t['text_sub'], borderwidth=0, relief='flat', font=font_meta)
    style.map('Queue.Treeview',
              background=[('selected', t['tree_select'])],
              foreground=[('selected', t['tree_select_fg'])])
    style.configure('Queue.Treeview.Heading', background=t['tree_head_bg'], foreground=t['tree_head_fg'],
                    bordercolor=t['border_soft'], lightcolor=t['tree_head_bg'], darkcolor=t['tree_head_bg'],
                    relief='flat', borderwidth=0, font=(FONT_FAMILY, 8, 'bold'), padding=(6, 4))
    style.map('Queue.Treeview.Heading',
              background=[('active', t['surface_alt'])],
              foreground=[('active', t['text'])])

    style.configure('Thin.Horizontal.TProgressbar', troughcolor=t['trough'], background=t['accent_cyan'],
                    bordercolor=t['trough'], lightcolor=t['accent_cyan'], darkcolor=t['primary'],
                    borderwidth=0, thickness=6)

    style.configure('TPanedwindow', background=t['bg'], lightcolor=t['bg'], darkcolor=t['bg'],
                    bordercolor=t['bg'], sashthickness=8, sashrelief='flat', sashpad=0)
    style.configure('Sash', background=t['bg'], lightcolor=t['bg'], darkcolor=t['bg'],
                    bordercolor=t['bg'], sashthickness=8, relief='flat')

    style.configure('Vertical.TScrollbar', background=t['scroll_thumb'], troughcolor=t['surface'],
                    bordercolor=t['surface'], arrowcolor=t['surface'], lightcolor=t['surface'],
                    darkcolor=t['surface'], borderwidth=0, relief='flat', width=10)


# --- Custom Animated & Accent Canvas Widgets ---------------------------------
class GradientLine(tk.Canvas):
    """Crisp luminous gradient hairline (with optional smooth aurora shimmer)."""

    def __init__(self, master, colors, height=2, **kwargs):
        kwargs.setdefault('width', 1)
        super().__init__(master, height=height, highlightthickness=0, bd=0, **kwargs)
        self._colors = list(colors)
        self._phase = 0.0
        self.bind('<Configure>', self._draw)

    def set_colors(self, colors):
        self._colors = list(colors)
        self._draw()

    def advance(self, delta=0.04):
        self._phase = (self._phase + delta) % 1.0
        self._draw()

    def _draw(self, _event=None):
        w = max(2, self.winfo_width())
        h = max(1, self.winfo_height())
        self.delete('all')
        steps = min(48, max(12, w // 14))
        seg_w = w / steps
        cols = self._colors
        n = len(cols)
        for i in range(steps):
            t = ((i / max(1, steps - 1)) + self._phase) % 1.0
            if n == 2:
                # Mirror wave for seamless shimmer
                u = 1.0 - abs(2.0 * t - 1.0) if self._phase else i / max(1, steps - 1)
                color = lerp_color(cols[0], cols[1], u)
            else:
                scaled = t * n
                idx = int(scaled) % n
                color = lerp_color(cols[idx], cols[(idx + 1) % n], scaled - int(scaled))
            x0 = int(i * seg_w)
            x1 = int((i + 1) * seg_w) + 1
            self.create_rectangle(x0, 0, x1, h, fill=color, outline='')


class WaveformPulse(tk.Canvas):
    """Compact neon equalizer that breathes calmly at idle and dances when busy."""

    def __init__(self, master, theme, bars=7, width=42, height=20, **kwargs):
        super().__init__(master, width=width, height=height, bg=theme['header_bg'],
                         highlightthickness=0, bd=0, **kwargs)
        self._theme = theme
        self._bars = bars
        self._phase = 0.0
        self._active = False
        self._draw()

    def set_theme(self, theme):
        self._theme = theme
        self.configure(bg=theme['header_bg'])
        self._draw()

    def set_active(self, active):
        if self._active != active:
            self._active = active
            self._draw()

    def tick(self):
        self._phase += 0.28 if self._active else 0.07
        self._draw()

    def _draw(self):
        self.delete('all')
        w = int(self.cget('width'))
        h = int(self.cget('height'))
        n = self._bars
        bar_w = 3
        gap = max(2, (w - n * bar_w) // max(1, n + 1))
        total = n * bar_w + (n - 1) * gap
        x0 = (w - total) // 2
        mid = h / 2
        c1 = self._theme['accent_indigo']
        c2 = self._theme['accent_cyan']
        c3 = self._theme['accent_violet']
        for i in range(n):
            t = i / max(1, n - 1)
            if self._active:
                amp = 0.28 + 0.68 * abs(math.sin(self._phase + i * 0.72))
                color = lerp_color(c1, c2, t) if i % 2 == 0 else lerp_color(c2, c3, t)
            else:
                amp = 0.18 + 0.14 * (0.5 + 0.5 * math.sin(self._phase + i * 0.65))
                color = lerp_color(self._theme['border'], c2, 0.35 + 0.3 * t)
            bh = max(3, int(h * amp))
            bx = x0 + i * (bar_w + gap)
            self.create_rectangle(bx, mid - bh / 2, bx + bar_w, mid + bh / 2, fill=color, outline='')


class PlaceholderOverlay:
    """Non-mutating placeholder label layered over a ttk.Entry without touching its StringVar."""

    def __init__(self, entry, var, text, theme, font=(FONT_FAMILY, 9)):
        self.entry = entry
        self.var = var
        self.label = tk.Label(entry, text=text, font=font, bg=theme['surface_deep'],
                              fg=theme['text_muted'], bd=0, cursor='xterm', anchor='w')
        self.label.bind('<Button-1>', lambda _e: self.entry.focus_set())
        entry.bind('<FocusIn>', self._sync, add='+')
        entry.bind('<FocusOut>', self._sync, add='+')
        var.trace_add('write', self._sync)
        self._sync()

    def apply_theme(self, theme):
        self.label.configure(bg=theme['surface_deep'], fg=theme['text_muted'])

    def _sync(self, *_):
        try:
            focused = self.entry.focus_get() is self.entry
        except Exception:
            focused = False
        if self.var.get() or focused:
            self.label.place_forget()
        else:
            self.label.place(x=10, rely=0.5, anchor='w')


# --- Rich Lossless Markdown + Clickable Timestamp Renderer -------------------
MD_HEADING_RE = re.compile(r'^(\s*#{1,4}\s+)(.+)$')
MD_NUM_BOLD_RE = re.compile(r'^(\s*\d+\.\s+)(\*\*)(.+?)(\*\*)(\s*)$')
MD_BULLET_RE = re.compile(r'^(\s*[-*•]\s+)(.+)$')
MD_BOLD_RE = re.compile(r'(\*\*)(.+?)(\*\*)')
MD_CODE_RE = re.compile(r'(`)([^`\n]+?)(`)')
CHAT_STAMP_RE = re.compile(r'\[\d{1,2}:\d{2}(?:\s*[-–—]\s*\d{1,2}:\d{2})?\]')


def parse_timestamp_seconds(token):
    """Extract the starting timestamp in seconds from a token like '[13:30-13:40]' or '[01:05]'."""
    m = re.search(r'(\d{1,2}):(\d{2})', token)
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def apply_markdown_tags(widget, start_index, end_index):
    """Apply lossless Markdown & clickable timestamp tags to a tk.Text slice.

    Uses ``md-hide`` (elide=True) for delimiters so ``widget.get('1.0', 'end')``
    always returns the exact unmodified underlying text.
    """
    start_line = int(widget.index(start_index).split('.')[0])
    end_line = int(widget.index(end_index).split('.')[0])

    for line_no in range(start_line, end_line + 1):
        line_start = f'{line_no}.0'
        line_end = f'{line_no}.end'
        text = widget.get(line_start, line_end)
        if not text:
            continue

        # 1. Markdown headings: ### Title
        hm = MD_HEADING_RE.match(text)
        if hm:
            widget.tag_add('md-hide', f'{line_no}.{hm.start(1)}', f'{line_no}.{hm.end(1)}')
            widget.tag_add('md-h', f'{line_no}.{hm.start(2)}', f'{line_no}.{hm.end(2)}')
        else:
            # 2. Numbered bold section headers: 1. **一句话概括**
            nm = MD_NUM_BOLD_RE.match(text)
            if nm:
                widget.tag_add('md-num', f'{line_no}.{nm.start(1)}', f'{line_no}.{nm.end(1)}')
                widget.tag_add('md-hide', f'{line_no}.{nm.start(2)}', f'{line_no}.{nm.end(2)}')
                widget.tag_add('md-h', f'{line_no}.{nm.start(3)}', f'{line_no}.{nm.end(3)}')
                widget.tag_add('md-hide', f'{line_no}.{nm.start(4)}', f'{line_no}.{nm.end(4)}')
            else:
                # 3. Bullet list items: - item
                bm = MD_BULLET_RE.match(text)
                if bm:
                    widget.tag_add('md-bullet-line', line_start, line_end)
                    widget.tag_add('md-bullet', f'{line_no}.{bm.start(1)}', f'{line_no}.{bm.end(1)}')

                # 4. Inline **bold**
                for m in MD_BOLD_RE.finditer(text):
                    widget.tag_add('md-hide', f'{line_no}.{m.start(1)}', f'{line_no}.{m.end(1)}')
                    widget.tag_add('md-bold', f'{line_no}.{m.start(2)}', f'{line_no}.{m.end(2)}')
                    widget.tag_add('md-hide', f'{line_no}.{m.start(3)}', f'{line_no}.{m.end(3)}')

        # 5. Inline `code`
        for m in MD_CODE_RE.finditer(text):
            widget.tag_add('md-hide', f'{line_no}.{m.start(1)}', f'{line_no}.{m.end(1)}')
            widget.tag_add('md-code', f'{line_no}.{m.start(2)}', f'{line_no}.{m.end(2)}')
            widget.tag_add('md-hide', f'{line_no}.{m.start(3)}', f'{line_no}.{m.end(3)}')

        # 6. Clickable [mm:ss] / [mm:ss-mm:ss] timestamp pills
        for m in CHAT_STAMP_RE.finditer(text):
            widget.tag_add('chat-stamp', f'{line_no}.{m.start()}', f'{line_no}.{m.end()}')

        # 7. Missing marker [缺失]
        idx = text.find('[缺失]')
        while idx != -1:
            widget.tag_add('md-warn', f'{line_no}.{idx}', f'{line_no}.{idx + 4}')
            idx = text.find('[缺失]', idx + 4)
