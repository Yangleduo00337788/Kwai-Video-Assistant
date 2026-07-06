import atexit
import asyncio
import os
import threading
from http.server import HTTPServer
from urllib.parse import quote

import flet as ft
import flet_video as ftv

from kuaishou_api import (
    COOKIES_FILE,
    PORT,
    ProxyHandler,
    _cleanup_browser,
    check_login_status,
    init_browser,
    load_cookies,
    search_feed,
)


BG = "#0b0e14"
SURFACE = "#10131b"
SURFACE_ALT = "#0f1219"
CARD = "#141824"
BORDER = "#33222838"
TEXT = "#f3f5f9"
MUTED = "#8a91a4"
ACCENT = "#ff6b4a"
ACCENT_SOFT = "#ff355d"
SIDEBAR = "#660c1018"


def format_count(value):
    value = int(value or 0)
    if value >= 100000000:
        return f"{value / 100000000:.1f}亿"
    if value >= 10000:
        return f"{value / 10000:.1f}w"
    return str(value)


def safe_text(value, default=""):
    text = (value or "").strip()
    return text or default


def to_colorref(value):
    color = (value or "").lstrip("#")
    if len(color) != 6:
        return None
    red = int(color[0:2], 16)
    green = int(color[2:4], 16)
    blue = int(color[4:6], 16)
    return (blue << 16) | (green << 8) | red


def extract_search_data(data):
    feeds = []
    pcursor = ""
    if not data:
        return feeds, pcursor
        
    if "feeds" in data:
        feeds = data["feeds"]
        pcursor = data.get("pcursor", "")
    elif "data" in data and "feeds" in data["data"]:
        feeds = data["data"]["feeds"]
        pcursor = data["data"].get("pcursor", "")
    elif "data" in data and "visionSearchPhoto" in data["data"]:
        vsp = data["data"]["visionSearchPhoto"]
        feeds = vsp.get("feeds", [])
        pcursor = vsp.get("pcursor", "")
    elif "visionSearchPhoto" in data:
        vsp = data["visionSearchPhoto"]
        feeds = vsp.get("feeds", [])
        pcursor = vsp.get("pcursor", "")
        
    return feeds, str(pcursor) if pcursor is not None else ""

class KuaishouFletApp:
    def __init__(self, page: ft.Page):
        self.page = page
        self.cookies = {}
        self.user_info = {}
        self.kww = ""
        self.browser_ready = False
        self.server = None
        self.results = []
        self.current_feed = None
        self.current_video_url = ""
        self.video_playing = False
        self.current_keyword = ""
        self.current_pcursor = ""
        self.is_loading_more = False
        self.sidebar_compact = False
        self.is_closing = False
        self.background_stars = []
        self.background_moon = None
        self.window_min_button = self._window_action_button(
            ft.Icons.REMOVE_ROUNDED, self.minimize_window, "最小化"
        )
        self.window_max_button = self._window_action_button(
            ft.Icons.CROP_SQUARE_ROUNDED, self.toggle_maximize_window, "最大化"
        )
        self.window_close_button = self._window_action_button(
            ft.Icons.CLOSE_ROUNDED, self.close_window_clicked, "关闭", danger=True
        )
        self.search_input = ft.TextField(
            hint_text="搜索你感兴趣的内容",
            border=ft.InputBorder.NONE,
            text_style=ft.TextStyle(color=TEXT, size=15),
            hint_style=ft.TextStyle(color=MUTED, size=15),
            cursor_color=ACCENT,
            content_padding=ft.Padding(0, 10, 0, 10),
            expand=True,
            on_submit=self.handle_search_submit,
        )
        self.search_button = self._pill_button("搜索", self.search_clicked, filled=False)
        self.status_chip = self._status_chip("未登录", False)
        
        self.user_profile_container = ft.Container(
            visible=False,
            padding=ft.Padding(12, 12, 12, 12),
            border_radius=12,
            bgcolor="#441a1f2e",
            content=ft.Row(
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.CircleAvatar(radius=18, content=ft.Icon(ft.Icons.PERSON)),
                    ft.Text("快手用户", color=TEXT, size=14, weight=ft.FontWeight.W_600, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                ]
            )
        )
        
        self.login_button = self._accent_button("立即登录", self.login_clicked)
        self.logout_button = self._ghost_button("退出登录", self.logout_clicked)
        self.logout_button.visible = False

        self.author_avatar = ft.CircleAvatar(radius=14, visible=False)
        self.author_name_text = ft.Text("@未选择视频", color="#ffffff", size=14, weight=ft.FontWeight.W_600, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
        self.living_badge = ft.Container(
            padding=ft.Padding.symmetric(horizontal=6, vertical=2),
            border_radius=4,
            bgcolor="#ff355d",
            content=ft.Text("🔴 直播中", color="#ffffff", size=10, weight=ft.FontWeight.BOLD),
            visible=False,
        )

        self.author_badge = ft.Container(
            bgcolor="#44000000",
            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
            border_radius=999,
            content=ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    self.author_avatar,
                    self.author_name_text,
                    self.living_badge,
                ],
            ),
        )
        self.caption_text = ft.Text(
            "当前还没有选中视频。",
            color="#ffffff",
            size=18,
            max_lines=2,
            overflow=ft.TextOverflow.ELLIPSIS,
            weight=ft.FontWeight.W_700,
        )
        self.tags_row = ft.Row(spacing=6, wrap=True, visible=False)
        self.risk_warning = ft.Container(
            padding=ft.Padding.symmetric(horizontal=8, vertical=4),
            border_radius=4,
            bgcolor="#44ff355d",
            content=ft.Text("", color="#ff355d", size=12, weight=ft.FontWeight.BOLD),
            visible=False,
        )
        self.video_meta = ft.Text("搜索关键词后自动播放", color="#ffffff", size=14)
        self.video_base_info = ft.Text("", color=MUTED, size=12, visible=False)

        self.up_button = self._overlay_button(ft.Icons.KEYBOARD_ARROW_UP_ROUNDED, "上滑", self.play_prev_clicked)
        self.down_button = self._overlay_button(ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED, "下滑", self.play_next_clicked)

        self.video = ftv.Video(
            expand=True,
            playlist=[],
            autoplay=True,
            filter_quality=ft.FilterQuality.HIGH,
            fill_color=ft.Colors.TRANSPARENT,
        )
        self.video_layer = ft.Container(
            left=0,
            right=0,
            top=0,
            bottom=0,
            alignment=ft.Alignment.CENTER,
            bgcolor="#000000",
            content=self.video,
        )
        
        self.video_cover = ft.Image(
            src="",
            fit=ft.BoxFit.COVER,
            visible=False,
        )
        self.cover_layer = ft.Container(left=0, right=0, top=0, bottom=0, content=self.video_cover)
        
        self.video_placeholder = self._video_placeholder()
        self.video_stack = ft.Stack(
            expand=True,
            controls=[self.video_placeholder]
        )
        self.video_host = ft.Container(
            expand=True,
            margin=0,
            bgcolor=ft.Colors.TRANSPARENT,
            border_radius=24,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            content=self.video_stack,
        )

        self.left_bg_image = self._side_image("")
        atexit.register(self.cleanup_resources)
        self.build_page()

    def handle_window_event(self, e):
        if getattr(e, "data", None) == "close":
            self.handle_close()

    def handle_close(self, e=None):
        if self.is_closing:
            return
        self.is_closing = True
        try:
            self.page.window.prevent_close = False
            self.page.update()
            close_window = getattr(self.page.window, "close", None)
            if callable(close_window):
                close_window()
            else:
                self.page.window.destroy()
        except Exception:
            self.cleanup_resources()

    def cleanup_resources(self):
        if self.server is not None:
            try:
                self.server.shutdown()
            except Exception:
                pass
            try:
                self.server.server_close()
            except Exception:
                pass
            self.server = None
        try:
            _cleanup_browser()
        except Exception:
            pass

    async def apply_native_titlebar_theme_task(self):
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            dwmapi = ctypes.windll.dwmapi
            user32.FindWindowW.restype = wintypes.HWND

            hwnd = None
            window_title = safe_text(self.page.title, "快手视频助手")
            for _ in range(40):
                hwnd = user32.FindWindowW(None, window_title)
                if hwnd:
                    break
                await asyncio.sleep(0.2)

            if not hwnd:
                return

            immersive_dark_mode = ctypes.c_int(1)
            caption_color = ctypes.c_uint32(to_colorref(BG) or 0)
            text_color = ctypes.c_uint32(to_colorref(TEXT) or 0x00FFFFFF)

            DWMWA_USE_IMMERSIVE_DARK_MODE = 20
            DWMWA_CAPTION_COLOR = 35
            DWMWA_TEXT_COLOR = 36
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_FRAMECHANGED = 0x0020

            dwmapi.DwmSetWindowAttribute(
                hwnd,
                DWMWA_USE_IMMERSIVE_DARK_MODE,
                ctypes.byref(immersive_dark_mode),
                ctypes.sizeof(immersive_dark_mode),
            )
            dwmapi.DwmSetWindowAttribute(
                hwnd,
                DWMWA_CAPTION_COLOR,
                ctypes.byref(caption_color),
                ctypes.sizeof(caption_color),
            )
            dwmapi.DwmSetWindowAttribute(
                hwnd,
                DWMWA_TEXT_COLOR,
                ctypes.byref(text_color),
                ctypes.sizeof(text_color),
            )
            user32.SetWindowPos(
                hwnd,
                0,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
            )
        except Exception:
            pass

    def build_page(self):
        page = self.page
        page.title = "快手视频助手"
        page.bgcolor = BG
        page.padding = 0
        page.spacing = 0
        page.theme_mode = ft.ThemeMode.DARK
        page.window.width = 1440
        page.window.height = 990
        page.window.min_width = 1280
        page.window.min_height = 860
        page.window.title_bar_hidden = False
        page.window.frameless = False
        page.window.shadow = False
        page.window.prevent_close = False
        page.window.bgcolor = BG
        page.bgcolor = BG

        title_bar = ft.Container(
            height=48,
            margin=ft.Margin.only(left=20, right=20, top=14),
            padding=ft.Padding.only(left=8, right=8),
            border_radius=16,
            bgcolor="#7a0f141d",
            border=ft.Border.all(1, "#33455670"),
            content=ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.WindowDragArea(
                        expand=True,
                        maximizable=True,
                        content=ft.Container(
                            expand=True,
                            padding=ft.Padding.only(left=10, right=8),
                            content=ft.Row(
                                spacing=12,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Image(
                                        src="icons/logo.svg",
                                        width=22,
                                        height=22,
                                        fit=ft.BoxFit.CONTAIN,
                                    ),
                                    ft.Column(
                                        spacing=0,
                                        alignment=ft.MainAxisAlignment.CENTER,
                                        controls=[
                                            ft.Text(
                                                "快手视频助手",
                                                color=TEXT,
                                                size=13,
                                                weight=ft.FontWeight.W_600,
                                            ),
                                            ft.Text(
                                                "拖动此处移动窗口",
                                                color=MUTED,
                                                size=11,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        ),
                    ),
                    ft.Row(
                        spacing=2,
                        controls=[
                            self.window_min_button,
                            self.window_max_button,
                            self.window_close_button,
                        ],
                    ),
                ],
            ),
        )

        top_bar = ft.Container(
            padding=ft.Padding.only(left=20, right=20, top=8, bottom=12),
            content=ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        expand=True,
                        height=52,
                        bgcolor="#33121723",
                        border=ft.Border.all(1, BORDER),
                        border_radius=999,
                        padding=ft.Padding.only(left=18, right=6),
                        content=ft.Row(
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                self.search_input,
                                self.search_button,
                            ],
                        ),
                    ),
                ],
            ),
        )

        hero = ft.Container(
            expand=True,
            border_radius=24,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            border=ft.Border.all(1, BORDER),
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_LEFT,
                end=ft.Alignment.BOTTOM_RIGHT,
                colors=["#33151826", "#330d1118"],
            ),
            content=ft.Stack(
                expand=True,
                controls=[
                    ft.GestureDetector(
                        on_scroll=self.handle_scroll,
                        on_vertical_drag_end=self.handle_swipe,
                        expand=True,
                        content=ft.Container(
                            expand=True,
                            alignment=ft.Alignment.CENTER,
                            content=self.video_host,
                        ),
                    ),
                    ft.Container(
                        left=0,
                        right=0,
                        bottom=0,
                        height=280,
                        gradient=ft.LinearGradient(
                            begin=ft.Alignment.TOP_CENTER,
                            end=ft.Alignment.BOTTOM_CENTER,
                            colors=["#00000000", "#99000000", "#e6000000"],
                        ),
                        ignore_interactions=True,
                    ),
                    ft.Container(
                        left=24,
                        bottom=24,
                        right=100,
                        content=ft.Column(
                            spacing=10,
                            controls=[
                                self.author_badge,
                                self.caption_text,
                                self.tags_row,
                                self.risk_warning,
                                self.video_meta,
                                self.video_base_info,
                            ],
                        ),
                    ),
                    ft.Container(
                        right=20,
                        top=0,
                        bottom=0,
                        alignment=ft.Alignment.CENTER,
                        content=ft.Column(
                            spacing=16,
                            alignment=ft.MainAxisAlignment.CENTER,
                            controls=[
                                self.up_button,
                                self.down_button,
                            ],
                        ),
                    ),
                ],
            ),
        )

        sidebar = ft.Container(
            width=188 if self.sidebar_compact else 196,
            bgcolor=SIDEBAR,
            border=ft.Border(right=ft.BorderSide(1, BORDER)),
            padding=ft.Padding(12, 20, 12, 20),
            content=ft.Column(
                expand=True,
                controls=[
                    ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Image(src="icons/logo.svg", width=28, height=28, fit=ft.BoxFit.CONTAIN),
                            ft.Text("快手", color=TEXT, size=16, weight=ft.FontWeight.BOLD),
                        ]
                    ),
                    ft.Container(height=18),
                    self._nav_item(ft.Icons.SEARCH_ROUNDED, "搜索视频", True),
                    self._nav_item(ft.Icons.LIVE_TV_ROUNDED, "直播", False),
                    ft.Container(expand=True),
                    ft.Container(
                        padding=ft.Padding(0, 20, 0, 0),
                        border=ft.Border(top=ft.BorderSide(1, BORDER)),
                        content=ft.Column(
                            spacing=12,
                            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                            controls=[
                                ft.Container(
                                    alignment=ft.Alignment.CENTER,
                                    content=self.status_chip,
                                ),
                                self.user_profile_container,
                                self.login_button,
                                self.logout_button,
                            ]
                        )
                    )
                ]
            )
        )

        main_content = ft.Container(
            expand=True,
            padding=ft.Padding(18, 0, 18, 18),
            content=ft.Column(
                expand=True,
                spacing=10,
                controls=[
                    top_bar,
                    hero,
                ],
            ),
        )

        bg_stack = ft.Stack(
            expand=True,
            controls=[
                self.left_bg_image,
                ft.Container(
                    left=0, right=0, top=0, bottom=0,
                    bgcolor="#180b0e14",
                    blur=4
                ),
                ft.Container(
                    left=0, right=0, top=0, bottom=0,
                    content=ft.Row(expand=True, spacing=0, controls=[sidebar, main_content])
                )
            ]
        )
        page.add(bg_stack)
        self.render_current_feed(None)
        page.on_keyboard_event = self.handle_keyboard
        page.run_task(self.apply_native_titlebar_theme_task)
        page.run_task(self.auto_login_task)
        page.run_task(self.animate_background_task)

    def _nav_item(self, icon, text, selected=False):
        compact = self.sidebar_compact
        return ft.Container(
            padding=ft.Padding(12, 10, 12, 10),
            border_radius=12,
            bgcolor="#441a1f2e" if selected else ft.Colors.TRANSPARENT,
            content=ft.Row(
                spacing=10,
                alignment=ft.MainAxisAlignment.CENTER if compact else ft.MainAxisAlignment.START,
                controls=[
                    ft.Icon(icon, color=ACCENT if selected else MUTED, size=20),
                    ft.Text(text, color=TEXT if selected else MUTED, size=13, weight=ft.FontWeight.W_600),
                ]
            ),
            ink=True,
            tooltip=text,
            on_click=lambda e: self._show_message("功能开发中...") if not selected else None,
        )

    def _status_chip(self, text, connected):
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=12, vertical=7),
            border_radius=999,
            bgcolor="#44193320" if connected else "#44311d1b",
            border=ft.Border.all(1, "#66285234" if connected else "#665a2e29"),
            content=ft.Text(text, color="#ffffff", size=14, weight=ft.FontWeight.W_600),
        )

    def _window_action_button(self, icon, handler, tooltip, danger=False):
        return ft.Container(
            width=34,
            height=30,
            border_radius=10,
            bgcolor="#00000000",
            alignment=ft.Alignment.CENTER,
            ink=True,
            tooltip=tooltip,
            on_click=handler,
            content=ft.Icon(
                icon,
                size=16,
                color="#f4f6fb" if not danger else "#ffced3",
            ),
        )

    async def minimize_window(self, e):
        try:
            self.page.window.minimized = True
            self.page.update()
        except Exception:
            self._show_message("当前环境暂不支持最小化", error=True)

    async def toggle_maximize_window(self, e):
        try:
            current = bool(getattr(self.page.window, "maximized", False))
            self.page.window.maximized = not current
            self.page.update()
        except Exception:
            self._show_message("当前环境暂不支持最大化", error=True)

    def close_window_clicked(self, e):
        self.handle_close()

    def _pill_button(self, text, handler, filled=True):
        return ft.TextButton(
            content=ft.Text(text, color="#ffffff", size=14),
            on_click=handler,
            style=ft.ButtonStyle(
                bgcolor=ACCENT if filled else "#232838",
                padding=ft.Padding.symmetric(horizontal=18, vertical=12),
                shape=ft.RoundedRectangleBorder(radius=16),
            ),
        )

    def _accent_button(self, text, handler, icon=None):
        return ft.FilledButton(
            content=ft.Text(text, color="#ffffff", size=14),
            icon=icon,
            on_click=handler,
            style=ft.ButtonStyle(
                bgcolor=ACCENT,
                padding=ft.Padding.symmetric(horizontal=18, vertical=14),
                shape=ft.RoundedRectangleBorder(radius=16),
            ),
        )

    def _ghost_button(self, text, handler, icon=None):
        return ft.OutlinedButton(
            content=ft.Text(text, color="#d8dce5", size=14),
            icon=icon,
            on_click=handler,
            style=ft.ButtonStyle(
                side=ft.BorderSide(1, "#2d3445"),
                padding=ft.Padding.symmetric(horizontal=18, vertical=14),
                shape=ft.RoundedRectangleBorder(radius=16),
            ),
        )

    def _side_image(self, src):
        star_specs = [
            (64, 64, 14, "#fff7d1", 0.86),
            (134, 142, 10, "#ffffff", 0.62),
            (228, 84, 16, "#fff7d1", 0.92),
            (324, 206, 10, "#dce8ff", 0.70),
            (414, 122, 12, "#ffffff", 0.68),
            (504, 60, 10, "#fff4c7", 0.76),
            (590, 182, 12, "#dce8ff", 0.64),
            (716, 98, 10, "#ffffff", 0.74),
            (834, 66, 16, "#dce8ff", 0.90),
            (950, 164, 10, "#fff4c7", 0.68),
            (1088, 82, 12, "#ffffff", 0.78),
            (1208, 202, 10, "#dce8ff", 0.62),
            (1320, 116, 12, "#fff4c7", 0.74),
            (102, 286, 10, "#ffffff", 0.66),
            (264, 366, 12, "#dce8ff", 0.82),
            (446, 324, 10, "#fff4c7", 0.58),
            (612, 404, 12, "#ffffff", 0.70),
            (802, 350, 10, "#dce8ff", 0.78),
            (992, 308, 16, "#fff4c7", 0.92),
            (1228, 384, 10, "#ffffff", 0.66),
            (1354, 330, 12, "#dce8ff", 0.60),
            (1168, 56, 18, "#fff7d1", 0.94),
            (900, 248, 14, "#ffffff", 0.78),
            (708, 284, 12, "#dce8ff", 0.72),
        ]
        self.background_stars = []
        for left, top, size, color, opacity in star_specs:
            self.background_stars.append(
                ft.Container(
                    left=left,
                    top=top,
                    width=size + 6,
                    height=size + 6,
                    opacity=opacity,
                    animate_opacity=ft.Animation(1600, ft.AnimationCurve.EASE_IN_OUT),
                    ignore_interactions=True,
                    content=ft.Icon(
                        ft.Icons.STAR_ROUNDED,
                        size=size,
                        color=color,
                    ),
                )
            )

        self.background_moon = ft.Container(
            right=42,
            top=30,
            width=196,
            height=196,
            offset=ft.Offset(0, 0),
            animate_offset=ft.Animation(3600, ft.AnimationCurve.EASE_IN_OUT),
            ignore_interactions=True,
            content=ft.Stack(
                expand=True,
                controls=[
                    ft.Container(
                        left=10,
                        top=10,
                        right=10,
                        bottom=10,
                        border_radius=98,
                        bgcolor="#2ef4dfa5",
                        blur=72,
                        ignore_interactions=True,
                    ),
                    ft.Container(
                        left=30,
                        top=30,
                        width=136,
                        height=136,
                        border_radius=68,
                        bgcolor="#fff2c4",
                        ignore_interactions=True,
                    ),
                    ft.Container(
                        left=76,
                        top=20,
                        width=112,
                        height=112,
                        border_radius=56,
                        bgcolor="#121723",
                        opacity=0.82,
                        ignore_interactions=True,
                    ),
                ],
            ),
        )

        return ft.Container(
            left=0, right=0, top=0, bottom=0,
            ignore_interactions=True,
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_LEFT,
                end=ft.Alignment.BOTTOM_RIGHT,
                colors=["#0b0e14", "#121723", "#0d1119"],
            ),
            content=ft.Stack(
                expand=True,
                controls=[
                    ft.Container(
                        left=0,
                        right=0,
                        top=0,
                        height=300,
                        gradient=ft.LinearGradient(
                            begin=ft.Alignment.TOP_CENTER,
                            end=ft.Alignment.BOTTOM_CENTER,
                            colors=["#18243a", "#09101900"],
                        ),
                        ignore_interactions=True,
                    ),
                    ft.Container(
                        left=-140,
                        top=-120,
                        width=420,
                        height=420,
                        border_radius=210,
                        bgcolor="#18ff6b4a",
                        blur=180,
                    ),
                    ft.Container(
                        right=-120,
                        top=120,
                        width=360,
                        height=360,
                        border_radius=180,
                        bgcolor="#183c82f6",
                        blur=200,
                    ),
                    ft.Container(
                        left=320,
                        bottom=-180,
                        width=520,
                        height=520,
                        border_radius=260,
                        bgcolor="#1413c2c2",
                        blur=240,
                        ignore_interactions=True,
                    ),
                    self.background_moon,
                    *self.background_stars,
                ],
            ),
        )

    async def animate_background_task(self):
        phase = 0
        while True:
            try:
                if self.background_moon is not None:
                    self.background_moon.offset = ft.Offset(0, -0.018 if phase % 2 == 0 else 0.02)
                for idx, star in enumerate(self.background_stars):
                    cycle = (phase + idx) % 4
                    if cycle == 0:
                        star.opacity = 0.24
                    elif cycle == 1:
                        star.opacity = 0.44
                    elif cycle == 2:
                        star.opacity = 0.72
                    else:
                        star.opacity = 0.36
                self.page.update()
                phase += 1
                await asyncio.sleep(1.6)
            except Exception:
                return

    def _overlay_button(self, icon, text, handler):
        return ft.Container(
            content=ft.Column(
                controls=[
                    ft.Icon(icon, color="#ffffff", size=24),
                    ft.Text(text, color="#ffffff", size=12, weight=ft.FontWeight.W_600)
                ],
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=2,
            ),
            width=56,
            height=56,
            bgcolor="#44000000",
            border_radius=28,
            on_click=handler,
            alignment=ft.Alignment.CENTER,
            ink=True,
            tooltip=text,
        )

    def _video_placeholder(self):
        return ft.Container(
            left=0, right=0, top=0, bottom=0,
            bgcolor="#88000000",
            alignment=ft.Alignment.CENTER,
            content=ft.Column(
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.PLAY_CIRCLE_FILL_ROUNDED, color="#4d5667", size=68),
                    ft.Text("搜索关键词后自动播放", color="#ffffff", size=16, weight=ft.FontWeight.W_600),
                    ft.Text("支持滚轮或上下方向键切换视频", color=MUTED, size=12),
                ],
            ),
        )

    def _feed_cover(self, feed):
        return feed.get("photo", {}).get("coverUrl", "")

    def _feed_video_proxy(self, feed):
        urls = feed.get("photo", {}).get("photoUrls", [])
        if not urls:
            return ""
        raw_url = urls[0].get("url", "")
        if not raw_url:
            return ""
        return f"http://127.0.0.1:{PORT}/proxy/{quote(raw_url, safe='')}"

    def _show_message(self, text, error=False):
        self.page.snack_bar = ft.SnackBar(
            content=ft.Text(text, color="#ffffff"),
            bgcolor="#7a1f1f" if error else "#1a202d",
        )
        self.page.snack_bar.open = True
        self.page.update()

    def start_server(self):
        if self.server is not None:
            ProxyHandler.cookies = self.cookies
            return
        ProxyHandler.cookies = self.cookies
        self.server = HTTPServer(("127.0.0.1", PORT), ProxyHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    async def auto_login_task(self):
        self.start_server()
        cookies, user_info = await asyncio.to_thread(load_cookies)
        if not cookies:
            return
        self._show_message("正在验证本地登录状态...")
        self.page.update()
        is_valid = await asyncio.to_thread(check_login_status, cookies)
        if is_valid:
            self.cookies = cookies
            self.user_info = user_info or {}
            self.kww = cookies.get("kwfv1", "")
            self.browser_ready = True
            ProxyHandler.cookies = self.cookies
            self.sync_status_ui()
            self._show_message("已自动恢复登录状态，可以直接搜索。")
            self.page.update()
            return
        self._show_message("本地登录状态已失效，请重新登录。", error=True)
        self.page.update()

    def sync_status_ui(self):
        if self.browser_ready:
            self.status_chip.visible = False
            self.user_profile_container.visible = True
            avatar = self.user_profile_container.content.controls[0]
            name_text = self.user_profile_container.content.controls[1]
            
            user_name = self.user_info.get("name", "快手用户")
            avatar_url = self.user_info.get("avatar", "")
            
            name_text.value = user_name
            if avatar_url:
                avatar.foreground_image_src = avatar_url
                avatar.content = None
            else:
                avatar.foreground_image_src = None
                avatar.content = ft.Icon(ft.Icons.PERSON)
                
        else:
            self.status_chip.visible = True
            self.user_profile_container.visible = False
            self.status_chip.content.value = "未登录"
            self.status_chip.bgcolor = "#44311d1b"
            self.status_chip.border = ft.Border.all(1, "#665a2e29")

        self.login_button.visible = not self.browser_ready
        self.logout_button.visible = self.browser_ready

    async def login_clicked(self, e):
        self.login_button.content.value = "登录中..."
        self.login_button.disabled = True
        self._show_message("浏览器即将打开，请扫码登录快手。")
        self.page.update()
        try:
            cookies, user_info = await asyncio.to_thread(init_browser, False, 120)
            if cookies and cookies.get("kwfv1"):
                self.cookies = cookies
                self.user_info = user_info or {}
                self.kww = cookies.get("kwfv1", "")
                self.browser_ready = True
                ProxyHandler.cookies = self.cookies
                self.sync_status_ui()
                self._show_message("登录成功，现在可以搜索视频。")
            else:
                self.browser_ready = False
                self.login_button.content.value = "立即登录"
                self.login_button.disabled = False
                self.sync_status_ui()
                self._show_message("登录失败或超时", error=True)
        except Exception as exc:
            self.browser_ready = False
            self.login_button.content.value = "立即登录"
            self.login_button.disabled = False
            self.sync_status_ui()
            self._show_message(f"登录失败: {exc}", error=True)
        self.page.update()

    async def logout_clicked(self, e):
        try:
            if os.path.exists(COOKIES_FILE):
                os.remove(COOKIES_FILE)
        except Exception:
            pass
        self.cookies = {}
        self.user_info = {}
        self.kww = ""
        self.browser_ready = False
        ProxyHandler.cookies = {}
        self.sync_status_ui()
        self.results = []
        self.current_keyword = ""
        self.current_pcursor = ""
        await self.stop_video()
        self.render_current_feed(None)
        self._show_message("已退出登录。")
        self.page.update()

    async def handle_search_submit(self, e):
        await self.search_clicked(e)

    async def search_clicked(self, e):
        keyword = safe_text(self.search_input.value)
        if not keyword:
            self._show_message("请输入搜索关键词", error=True)
            return
        if not self.browser_ready:
            self._show_message("请先登录快手", error=True)
            return
        self.search_button.content.value = "搜索中..."
        self.search_button.disabled = True
        self.current_keyword = keyword
        self.current_pcursor = ""
        self._show_message(f"正在搜索 “{keyword}” ...")
        self.page.update()

        try:
            data = await asyncio.to_thread(search_feed, keyword, "", self.cookies, self.kww)
            feeds, new_pcursor = extract_search_data(data)
            result = data.get("result") or data.get("data", {}).get("result", "?")
            self.current_pcursor = new_pcursor
            if result == 400002:
                self.browser_ready = False
                self.sync_status_ui()
                self._show_message("登录状态已失效，请重新登录", error=True)
            else:
                self.results = feeds
                if feeds:
                    self._show_message(f"已找到 {len(feeds)} 个视频，默认播放第一个。")
                    await self.play_feed(feeds[0])
                else:
                    self._show_message("未找到相关视频。", error=True)
                    await self.stop_video()
                    self.render_current_feed(None)
        except Exception as exc:
            self._show_message(f"搜索失败: {exc}", error=True)

        self.search_button.content.value = "搜索"
        self.search_button.disabled = False
        self.page.update()

    def render_current_feed(self, feed):
        self.current_feed = feed
        if not feed:
            self.video_cover.src = None
            self.video_cover.visible = False
            self.author_name_text.value = "@未选择视频"
            self.author_avatar.visible = False
            self.living_badge.visible = False
            self.caption_text.value = "当前还没有选中视频。"
            self.tags_row.visible = False
            self.risk_warning.visible = False
            self.video_meta.value = "搜索关键词后自动播放"
            self.video_base_info.visible = False
            self.video_stack.controls = [self.video_placeholder]
            self.page.update()
            return

        photo = feed.get("photo", {})
        author = feed.get("author", {})
        tags = feed.get("tags", [])

        cover_url = self._feed_cover(feed) or "https://picsum.photos/720/1200"
        self.video_cover.src = cover_url
        self.video_cover.visible = True

        self.author_name_text.value = f"@{author.get('name', '未知作者')}"
        
        # Try to get the avatar URL from various possible fields
        header_url = author.get("headerUrl", "")
        if not header_url:
            header_urls = author.get("headerUrls", [])
            if header_urls and len(header_urls) > 0:
                header_url = header_urls[0].get("url", "")
                
        if header_url:
            # CircleAvatar uses 'foreground_image_src' for displaying images
            self.author_avatar.foreground_image_src = header_url
            self.author_avatar.visible = True
        else:
            self.author_avatar.visible = False
            
        self.living_badge.visible = bool(author.get("livingInfo", {}).get("living", False))

        self.caption_text.value = safe_text(photo.get("caption"), "未命名视频")

        self.tags_row.controls.clear()
        if tags:
            for tag in tags:
                tag_name = tag.get("name", "")
                if tag_name:
                    self.tags_row.controls.append(
                        ft.Container(
                            padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                            border_radius=4,
                            bgcolor="#33ffffff",
                            content=ft.Text(f"#{tag_name}", color="#ffffff", size=12)
                        )
                    )
            self.tags_row.visible = len(self.tags_row.controls) > 0
        else:
            self.tags_row.visible = False

        risk_content = photo.get("riskTagContent", "")
        if risk_content:
            self.risk_warning.content.value = f"⚠ {risk_content}"
            self.risk_warning.visible = True
        else:
            self.risk_warning.visible = False

        view_cnt = format_count(photo.get('viewCount', 0))
        like_cnt = format_count(photo.get('likeCount', 0))
        
        meta_parts = [f"▶ {view_cnt}", f"❤ {like_cnt}"]
        
        collect = photo.get('collectCount', 0)
        meta_parts.append(f"⭐ {format_count(collect)}")
            
        comment = photo.get('commentCount', 0)
        meta_parts.append(f"💬 {format_count(comment)}")
            
        self.video_meta.value = "  ".join(meta_parts)

        duration_s = (photo.get("duration", 0) or 0) // 1000
        duration_mm, duration_ss = duration_s // 60, duration_s % 60
        w = photo.get("width", "?")
        h = photo.get("height", "?")
        photo_id = photo.get("id", "")
        self.video_base_info.value = f"ID: {photo_id}  |  时长: {duration_mm:02d}:{duration_ss:02d}  |  分辨率: {w}x{h}"
        self.video_base_info.visible = True

        self.page.update()

    async def play_feed(self, feed):
        proxy_url = self._feed_video_proxy(feed)
        if not proxy_url:
            self._show_message("当前视频没有可用播放地址", error=True)
            return
        self.render_current_feed(feed)
        self.current_video_url = proxy_url
        self.video.playlist = [ftv.VideoMedia(proxy_url)]
        self.video.autoplay = True
        self.video_stack.controls = [self.cover_layer, self.video_layer]
        self.video_playing = True
        self.page.update()
        await self.video.play()

    async def stop_video(self):
        try:
            await self.video.stop()
        except Exception:
            pass
        self.video.playlist = []
        self.current_video_url = ""
        self.video_playing = False
        self.video_stack.controls = [self.video_placeholder]
        self.page.update()

    async def handle_keyboard(self, e: ft.KeyboardEvent):
        if e.key == "Arrow Down":
            await self.play_next()
        elif e.key == "Arrow Up":
            await self.play_prev()

    async def handle_scroll(self, e):
        try:
            if hasattr(e, "scroll_delta_y") and e.scroll_delta_y > 0:
                await self.play_next()
            elif hasattr(e, "scroll_delta_y") and e.scroll_delta_y < 0:
                await self.play_prev()
        except:
            pass

    async def handle_swipe(self, e):
        try:
            if e.primary_velocity < -500: # Swiped up (move down list)
                await self.play_next()
            elif e.primary_velocity > 500: # Swiped down (move up list)
                await self.play_prev()
        except:
            pass

    async def play_next_clicked(self, e):
        await self.play_next()

    async def play_prev_clicked(self, e):
        await self.play_prev()

    async def play_next(self):
        if not self.results or not self.current_feed: return
        try:
            current_id = self.current_feed.get("photo", {}).get("id")
            idx = next(i for i, f in enumerate(self.results) if f.get("photo", {}).get("id") == current_id)
            if idx + 1 < len(self.results):
                await self.play_feed(self.results[idx + 1])
            else:
                if self.current_pcursor and self.current_pcursor != "no_more":
                    await self.load_more_videos()
                else:
                    self._show_message("已经是最后一个视频了")
        except:
            pass

    async def load_more_videos(self):
        if self.is_loading_more: return
        self.is_loading_more = True
        self._show_message("正在加载更多视频...")
        self.page.update()
        try:
            data = await asyncio.to_thread(search_feed, self.current_keyword, self.current_pcursor, self.cookies, self.kww)
            feeds, new_pcursor = extract_search_data(data)
            
            if not feeds:
                self.current_pcursor = "no_more"
                self._show_message("没有更多视频了")
            else:
                # 过滤掉已经存在的视频，避免重复
                existing_ids = {f.get("photo", {}).get("id") for f in self.results}
                new_feeds = [f for f in feeds if f.get("photo", {}).get("id") not in existing_ids]
                
                self.results.extend(new_feeds)
                self.current_pcursor = new_pcursor
                
                if new_feeds:
                    self._show_message(f"成功加载 {len(new_feeds)} 个新视频")
                    # 播放刚加载的第一个新视频
                    current_id = self.current_feed.get("photo", {}).get("id")
                    idx = next((i for i, f in enumerate(self.results) if f.get("photo", {}).get("id") == current_id), -1)
                    if idx != -1 and idx + 1 < len(self.results):
                        await self.play_feed(self.results[idx + 1])
                else:
                    # 如果返回的都是重复视频，继续请求下一页
                    if new_pcursor and new_pcursor != "no_more":
                        self.is_loading_more = False
                        await self.load_more_videos()
                    else:
                        self.current_pcursor = "no_more"
                        self._show_message("没有更多视频了")
        except Exception as exc:
            self._show_message(f"加载更多失败: {exc}", error=True)
        
        self.is_loading_more = False
        self.page.update()

    async def play_prev(self):
        if not self.results or not self.current_feed: return
        try:
            current_id = self.current_feed.get("photo", {}).get("id")
            idx = next(i for i, f in enumerate(self.results) if f.get("photo", {}).get("id") == current_id)
            if idx > 0:
                await self.play_feed(self.results[idx - 1])
            else:
                self._show_message("已经是第一个视频了")
        except:
            pass

def main(page: ft.Page):
    KuaishouFletApp(page)


if __name__ == "__main__":
    ft.run(main, assets_dir=".")
