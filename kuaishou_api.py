import os
import json
import time
import random
import string
import requests
import atexit
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from typing import Optional
from urllib.parse import urlparse, parse_qs, quote, unquote, urlencode
from http.server import HTTPServer, BaseHTTPRequestHandler

# 登录状态保存路径
COOKIES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cookies.json")

AES_KEY = b"K8wm5PvY9nX7qJc2"

FEEDS = []
HOST = "127.0.0.1"
PORT = 8912

_pw_browser = None
_pw_page = None
_pw_context = None
_pw_playwright = None


def random_str(length: int) -> str:
    chars = string.ascii_letters + string.digits
    return "".join(random.choice(chars) for _ in range(length))


def aes_cbc_encrypt(plain_text: str, key: bytes) -> str:
    data = plain_text.encode("utf-8")
    cipher = AES.new(key, AES.MODE_CBC, iv=key)
    encrypted = cipher.encrypt(pad(data, AES.block_size))
    return encrypted.hex()


def generate_hxfalcon() -> str:
    timestamp = int(time.time() * 1000)
    plain = f"{timestamp}|{random_str(8)}"
    encrypted = aes_cbc_encrypt(plain, AES_KEY)
    return f"{encrypted}###ssrd"


def _ensure_browser(cookies: dict | None = None):
    """确保浏览器已启动，如果没有则自动启动headless浏览器"""
    global _pw_browser, _pw_page, _pw_context, _pw_playwright
    
    if _pw_page is not None:
        return True
    
    try:
        from playwright.sync_api import sync_playwright
        
        print("正在启动浏览器...", flush=True)
        _pw_playwright = sync_playwright().start()
        
        UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/149.0.0.0 Safari/537.36")
        
        _pw_browser = _pw_playwright.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        _pw_context = _pw_browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=UA,
        )
        
        # 注入cookies
        if cookies:
            for name, value in cookies.items():
                _pw_context.add_cookies([{
                    "name": name,
                    "value": value,
                    "domain": ".kuaishou.com",
                    "path": "/"
                }])
        
        _pw_page = _pw_context.new_page()
        _pw_page.route("**/weblogger*", lambda route: route.abort())
        
        # 访问快手首页激活cookies
        _pw_page.goto("https://www.kuaishou.com/", wait_until="domcontentloaded", timeout=30000)
        
        print("浏览器已启动（后台运行）", flush=True)
        return True
    except Exception as e:
        print(f"启动浏览器失败: {e}", flush=True)
        return False


def _browser_post(url: str, params: dict | None = None,
                  headers: dict | None = None,
                  json_body: dict | None = None,
                  cookies: dict | None = None) -> dict:
    """发送POST请求，使用浏览器"""
    global _pw_page, _pw_context
    
    # 确保浏览器已启动
    if not _ensure_browser(cookies):
        raise RuntimeError("浏览器启动失败")
    
    fetch_url = url
    if params:
        fetch_url += "?" + urlencode(params)
    
    hdrs = {k: str(v) for k, v in (headers or {}).items()}
    
    result = _pw_page.evaluate("""
        async (opts) => {
            const resp = await fetch(opts.url, {
                method: "POST",
                headers: opts.headers || {},
                body: opts.body ? JSON.stringify(opts.body) : undefined,
            });
            return { status: resp.status, body: await resp.text() };
        }
    """, {"url": fetch_url, "headers": hdrs, "body": json_body})
    
    if result["status"] == 200 and result["body"]:
        return json.loads(result["body"])
    return {"result": 2, "http_status": result["status"]}


def _cleanup_browser():
    global _pw_browser, _pw_page, _pw_context, _pw_playwright
    for b in ([_pw_browser] if _pw_browser else []):
        try:
            b.close()
        except Exception:
            pass
    if _pw_playwright:
        try:
            _pw_playwright.stop()
        except Exception:
            pass
    _pw_browser = None
    _pw_page = None
    _pw_context = None
    _pw_playwright = None


def init_browser(headless: bool = True, timeout: int = 60) -> dict:
    global _pw_browser, _pw_page, _pw_context, _pw_playwright

    from playwright.sync_api import sync_playwright

    _pw_playwright = sync_playwright().start()

    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
          "AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/149.0.0.0 Safari/537.36")

    print("启动浏览器...", flush=True)
    _pw_browser = _pw_playwright.chromium.launch(
        headless=False,
        args=["--disable-blink-features=AutomationControlled"],
    )
    _pw_context = _pw_browser.new_context(
        viewport={"width": 1280, "height": 800},
        user_agent=UA,
    )
    _pw_page = _pw_context.new_page()

    _pw_page.route("**/weblogger*", lambda route: route.abort())

    print("正在打开快手首页...", flush=True)
    _pw_page.goto("https://www.kuaishou.com/", wait_until="domcontentloaded", timeout=30000)

    import datetime
    deadline = datetime.datetime.now() + datetime.timedelta(seconds=timeout)

    cookies = {c["name"]: c["value"] for c in _pw_context.cookies()}
    while "kwfv1" not in cookies:
        if datetime.datetime.now() > deadline:
            print("登录超时", flush=True)
            break

        try:
            btn = _pw_page.query_selector(".btn-words")
            if btn:
                btn.click()
                _pw_page.wait_for_timeout(2000)
                print("已弹出登录二维码", flush=True)
        except Exception:
            pass

        for _ in range(15):
            if datetime.datetime.now() > deadline:
                break
            _pw_page.wait_for_timeout(2000)
            cookies = {c["name"]: c["value"] for c in _pw_context.cookies()}
            if "kwfv1" in cookies:
                break

    atexit.register(_cleanup_browser)

    # 登录完成，隐藏浏览器窗口到屏幕外并最小化
    try:
        # 获取窗口句柄并最小化
        _pw_page.evaluate("""
            () => {
                // 最小化窗口
                window.blur();
                // 移动到屏幕外
                window.moveTo(-32000, -32000);
                window.resizeTo(0, 0);
            }
        """)
        # 使用Windows API隐藏窗口（如果可用）
        try:
            import ctypes
            # 获取所有窗口句柄
            hwnd = _pw_page.evaluate("() => window.outerHeight ? window : null")
            # 尝试使用ctypes隐藏窗口
            user32 = ctypes.windll.user32
            # 获取当前窗口句柄（通过JavaScript获取）
            hwnd_val = _pw_page.evaluate("""
                () => {
                    // 返回一个标识符供后续使用
                    return document.title;
                }
            """)
        except Exception:
            pass
    except Exception:
        pass

    final_cookies = {c["name"]: c["value"] for c in _pw_context.cookies()}
    print(f"Cookies: {', '.join(final_cookies.keys())}", flush=True)
    
    user_info = None
    if "kwfv1" in final_cookies:
        print("登录成功！正在获取用户信息...", flush=True)
        try:
            user_info = _pw_page.evaluate("""
                () => {
                    const nameEl = document.querySelector('.user-info .name');
                    const avatarEl = document.querySelector('.user-info .avatar-img');
                    return {
                        name: nameEl ? nameEl.innerText : '快手用户',
                        avatar: avatarEl ? avatarEl.src : ''
                    };
                }
            """)
        except Exception as e:
            print(f"获取用户信息失败: {e}")

        # 保存登录状态
        save_cookies(final_cookies, user_info)
    return final_cookies, user_info


def _live_kww(kww: str | None = None) -> str:
    if _pw_context:
        ctx_cookies = {c["name"]: c["value"] for c in _pw_context.cookies()}
        return ctx_cookies.get("kwfv1", kww or "")
    return kww or ""


def save_cookies(cookies: dict, user_info: dict | None = None) -> bool:
    """保存登录状态到文件"""
    try:
        # 保存完整cookies
        save_data = {
            "cookies": cookies,
            "user_info": user_info or {},
            "timestamp": int(time.time()),
            "expire_time": int(time.time()) + 7 * 24 * 3600  # 7天过期
        }
        with open(COOKIES_FILE, "w", encoding="utf-8") as f:
            json.dump(save_data, f, ensure_ascii=False, indent=2)
        print(f"登录状态已保存到: {COOKIES_FILE}", flush=True)
        return True
    except Exception as e:
        print(f"保存登录状态失败: {e}", flush=True)
        return False


def load_cookies() -> tuple[dict | None, dict | None]:
    """从文件加载登录状态"""
    try:
        if not os.path.exists(COOKIES_FILE):
            return None, None
        
        with open(COOKIES_FILE, "r", encoding="utf-8") as f:
            save_data = json.load(f)
        
        cookies = save_data.get("cookies", {})
        user_info = save_data.get("user_info", {})
        expire_time = save_data.get("expire_time", 0)
        
        # 检查是否过期
        if time.time() > expire_time:
            print("登录状态已过期", flush=True)
            return None, None
        
        # 检查必要字段
        if not cookies.get("kwfv1"):
            print("登录状态无效（缺少kwfv1）", flush=True)
            return None, None
        
        print(f"已加载登录状态，有效期至: {time.strftime('%Y-%m-%d %H:%M', time.localtime(expire_time))}", flush=True)
        return cookies, user_info
    except Exception as e:
        print(f"加载登录状态失败: {e}", flush=True)
        return None, None


def check_login_status(cookies: dict) -> bool:
    """检查登录状态是否有效（使用浏览器）"""
    try:
        # 确保浏览器已启动
        if not _ensure_browser(cookies):
            print("无法启动浏览器检查登录状态", flush=True)
            return False
        
        # 使用浏览器请求检查登录状态
        data = get_feed(cookies=cookies, kww=cookies.get("kwfv1", ""))
        result = data.get("result")
        
        if result == 1:
            print("登录状态有效", flush=True)
            return True
        elif result == 400002:
            print("登录状态已失效（需要重新登录）", flush=True)
            return False
        
        print(f"检查登录状态返回: {result}", flush=True)
        return False
    except Exception as e:
        print(f"检查登录状态失败: {e}", flush=True)
        return False


def get_feed(cookies: dict | None = None, kww: str | None = None,
             pcursor: str = "1") -> dict:
    url = "https://www.kuaishou.com/rest/v/feed/hot"
    params = {"__NS_hxfalcon": generate_hxfalcon(), "caver": "2"}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
        "Referer": "https://www.kuaishou.com/new-reco",
        "Content-Type": "application/json;charset=UTF-8",
        "Origin": "https://www.kuaishou.com",
    }
    live = _live_kww(kww)
    if live:
        headers["kww"] = live
    body = {"pcursor": pcursor}
    return _browser_post(url, params, headers, body, cookies=cookies)


def get_comments(photo_id: str, cookies: dict | None = None, pcursor: str = "1") -> dict:
    url = "https://www.kuaishou.com/rest/v/photo/comment/list"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.kuaishou.com/new-reco",
        "Content-Type": "application/json;charset=UTF-8",
        "Origin": "https://www.kuaishou.com",
    }
    body = {"photoId": photo_id, "pcursor": pcursor}
    return _browser_post(url, None, headers, body)


class ProxyHandler(BaseHTTPRequestHandler):
    cookies = {}

    def do_GET(self):
        if self.path.startswith("/proxy/"):
            video_url = unquote(self.path[len("/proxy/"):])
            hdrs = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
                "Referer": "https://www.kuaishou.com/",
            }
            range_hdr = self.headers.get("Range", "")
            if range_hdr:
                hdrs["Range"] = range_hdr
            if self.cookies.get("did"):
                hdrs["Cookie"] = f"did={self.cookies['did']}"
            try:
                resp = requests.get(video_url, headers=hdrs, stream=True, timeout=60)
                resp.raise_for_status()
                status = 206 if resp.status_code == 206 else 200
                self.send_response(status)
                # CORS headers
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Range")
                for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                    v = resp.headers.get(h)
                    if v:
                        self.send_header(h, v)
                self.end_headers()
                for chunk in resp.iter_content(65536):
                    if chunk:
                        try:
                            self.wfile.write(chunk)
                        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                            break
            except Exception as e:
                try:
                    self.send_response(502)
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(f"Proxy error: {e}".encode())
                except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                    pass
            return
        
        if self.path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok"}).encode())
            return
            
        self.send_response(404)
        self.end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Range")
        self.end_headers()

    def log_message(self, format, *args):
        pass


def search_feed(keyword: str, pcursor: str = "",
                cookies: dict | None = None, kww: str | None = None) -> dict:
    url = "https://www.kuaishou.com/rest/v/search/feed"
    params = {"__NS_hxfalcon": generate_hxfalcon(), "caver": "2"}
    live_kww = _live_kww(kww)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
        "Referer": f"https://www.kuaishou.com/search/{quote(keyword)}",
        "Content-Type": "application/json;charset=UTF-8",
        "Origin": "https://www.kuaishou.com",
        "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
        "sec-ch-ua-platform": '"Windows"',
        "sec-ch-ua-mobile": "?0",
    }
    if live_kww:
        headers["kww"] = live_kww
    body = {"keyword": keyword, "page": "search", "webPageArea": "", "pcursor": pcursor}
    return _browser_post(url, params, headers, body, cookies=cookies)


def print_feed(idx: int, feed: dict, proxy_base: str = ""):
    photo = feed.get("photo", {})
    author = feed.get("author", {})
    tags = feed.get("tags", [])
    tag_names = ", ".join(t.get("name", "") for t in tags)
    caption = (photo.get("caption") or "").strip()
    cover = photo.get("coverUrl", "")
    urls = photo.get("photoUrls", [])
    video_url = urls[0].get("url", "") if urls else ""
    video_url2 = urls[1].get("url", "") if len(urls) > 1 else ""
    proxy_url = f"{proxy_base}/proxy/{quote(video_url, safe='')}" if video_url else ""

    view = photo.get("viewCount", 0)
    like = photo.get("likeCount", 0)
    collect = photo.get("collectCount", 0)
    duration_s = (photo.get("duration", 0) or 0) // 1000
    duration_mm, duration_ss = duration_s // 60, duration_s % 60
    w = photo.get("width", "?")
    h = photo.get("height", "?")
    photo_id = photo.get("id", "")
    risk = photo.get("riskTagContent", "")
    living = author.get("livingInfo", {}).get("living", False)

    print(f"\n{'='*60}", flush=True)
    print(f"  #{idx}", flush=True)
    print(f"  作者: {author.get('name', '?')}  {'🔴 直播中' if living else ''}", flush=True)
    print(f"  ID: {photo_id}", flush=True)
    print(f"  标题: {caption}", flush=True)
    if tag_names:
        print(f"  标签: {tag_names}", flush=True)
    print(f"  播放: {view}  点赞: {like}  收藏: {collect}", flush=True)
    print(f"  时长: {duration_mm:02d}:{duration_ss:02d}  分辨率: {w}x{h}", flush=True)
    if risk:
        print(f"  ⚠ 风险: {risk}", flush=True)
    if cover:
        print(f"  封面: {cover}", flush=True)
    if proxy_url:
        print(f"  📺 播放链接: {proxy_url}", flush=True)


DEFAULT_COOKIES = {
    "did": "web_345803d11839e9ac09c1256a3e5c7078",
    "kwssectoken": "LDnp2v/5ZFqoRxNywMqASAdnS/WAPkPRgaTKAR68bQFZTu8Eu4KugHI7WcQEGRaq0mIjjNlnzBpobubHQhRB8Q==",
    "kwscode": "c3836572dafa871fbc56056a2cce84cc02ad9e5b5724657af0330341a71eb139",
    "kwfv1": "PnGU+9+Y8008S+nH0U+0mjPf8fP08f+98f+nLlwnrIP9+Sw/ZFGfzY+eGlGf+f+e4SGfbYP0QfGnLFwBLU80mYGASDPec98/r7PeGUPBGl+AZIP/Z7GAqAG9cE+BGEGfchw/H9P98f+fcIP/Pl8BPlG/Y0+eDU+0zfPBrlGA+f80c=",
}


if __name__ == "__main__":
    import sys, threading
    sys.stdout.reconfigure(encoding="utf-8")

    try:
        cookies, _ = init_browser(headless=True, timeout=120)
    except Exception as e:
        print(f"浏览器初始化失败: {e}", flush=True)
        sys.exit(1)

    kww = cookies.get("kwfv1", "")
    if not kww:
        print("警告: 未获取到 kwfv1 (kww)，API 可能返回验证码", flush=True)

    search_keyword = sys.argv[1] if len(sys.argv) > 1 else None

    if search_keyword:
        data = search_feed(search_keyword, cookies=cookies, kww=kww)
        feeds = data.get("feeds", data.get("data", {}).get("feeds", []))
        result_code = data.get("result") or data.get("data", {}).get("result", "?")
        print(f"搜索 \"{search_keyword}\": result={result_code}, 共 {len(feeds)} 条", flush=True)
        if result_code == 400002:
            print("提示: 触发了验证码，确保浏览器已登录后重试", flush=True)
    else:
        data = get_feed(cookies=cookies, kww=kww)
        feeds = data.get("feeds", [])
        print(f"热门视频: 共 {len(feeds)} 条", flush=True)

    if not feeds:
        print("没有获取到视频数据", flush=True)
        _cleanup_browser()
        sys.exit(1)

    ProxyHandler.cookies = cookies
    server = HTTPServer(("127.0.0.1", 8912), ProxyHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    for i, feed in enumerate(feeds, 1):
        print_feed(i, feed, proxy_base="http://127.0.0.1:8912")

    print(f"\n{'='*60}", flush=True)
    print(f"视频代理运行中: http://127.0.0.1:8912/proxy/<url>", flush=True)
    print(f"点击上面的 📺 播放链接即可在浏览器中播放", flush=True)
    print(f"按 Ctrl+C 退出", flush=True)

    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\n关闭...", flush=True)
        server.shutdown()
        _cleanup_browser()
