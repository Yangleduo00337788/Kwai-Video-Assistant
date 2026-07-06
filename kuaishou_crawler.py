import time
import random
import string
import requests
import json
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from typing import Optional
from urllib.parse import quote

AES_KEY = b"K8wm5PvY9nX7qJc2"

BASE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
    "Origin": "https://www.kuaishou.com",
    "Content-Type": "application/json;charset=UTF-8",
    "Accept": "application/json",
    "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    "sec-ch-ua-platform": '"Windows"',
    "sec-ch-ua-mobile": "?0",
}

DEFAULT_COOKIES = {
    "did": "web_345803d11839e9ac09c1256a3e5c7078",
    "kwssectoken": "LDnp2v/5ZFqoRxNywMqASAdnS/WAPkPRgaTKAR68bQFZTu8Eu4KugHI7WcQEGRaq0mIjjNlnzBpobubHQhRB8Q==",
    "kwscode": "c3836572dafa871fbc56056a2cce84cc02ad9e5b5724657af0330341a71eb139",
    "kwfv1": "PnGU+9+Y8008S+nH0U+0mjPf8fP08f+98f+nLlwnrIP9+Sw/ZFGfzY+eGlGf+f+e4SGfbYP0QfGnLFwBLU80mYGASDPec98/r7PeGUPBGl+AZIP/Z7GAqAG9cE+BGEGfchw/H9P98f+fcIP/Pl8BPlG/Y0+eDU+0zfPBrlGA+f80c=",
}


def random_str(length: int) -> str:
    return "".join(random.choice(string.ascii_letters + string.digits) for _ in range(length))


def aes_cbc_encrypt(plain_text: str, key: bytes) -> str:
    cipher = AES.new(key, AES.MODE_CBC, iv=key)
    encrypted = cipher.encrypt(pad(plain_text.encode("utf-8"), AES.block_size))
    return encrypted.hex()


def generate_hxfalcon() -> str:
    timestamp = int(time.time() * 1000)
    plain = f"{timestamp}|{random_str(8)}"
    return f"{aes_cbc_encrypt(plain, AES_KEY)}###ssrd"


def _build_params() -> dict:
    return {"__NS_hxfalcon": generate_hxfalcon(), "caver": "2"}


def _build_headers(kww: str | None = None, referer: str = "https://www.kuaishou.com/") -> dict:
    headers = BASE_HEADERS.copy()
    headers["Referer"] = referer
    if kww:
        headers["kww"] = kww
    return headers


def search_feed(
    keyword: str,
    pcursor: str = "",
    page: str = "search",
    web_page_area: str = "",
    cookies: dict | None = None,
    kww: str | None = None,
) -> dict:
    url = "https://www.kuaishou.com/rest/v/search/feed"
    referer = f"https://www.kuaishou.com/search/{quote(keyword)}"
    headers = _build_headers(kww, referer)
    body = {"keyword": keyword, "page": page, "webPageArea": web_page_area, "pcursor": pcursor}
    resp = requests.post(
        url, params=_build_params(), headers=headers, json=body,
        cookies=cookies or DEFAULT_COOKIES, timeout=15,
    )
    return resp.json()


def search_user(
    keyword: str,
    pcursor: str = "",
    search_session_id: str = "",
    cookies: dict | None = None,
    kww: str | None = None,
) -> dict:
    url = "https://www.kuaishou.com/rest/v/search/user"
    referer = f"https://www.kuaishou.com/search/{quote(keyword)}"
    headers = _build_headers(kww, referer)
    body = {"keyword": keyword, "pcursor": pcursor, "searchSessionId": search_session_id}
    resp = requests.post(
        url, params=_build_params(), headers=headers, json=body,
        cookies=cookies or DEFAULT_COOKIES, timeout=15,
    )
    return resp.json()


def get_hot_feed(
    pcursor: str = "1",
    cookies: dict | None = None,
    kww: str | None = None,
) -> dict:
    url = "https://www.kuaishou.com/rest/v/feed/hot"
    headers = _build_headers(kww, "https://www.kuaishou.com/new-reco")
    body = {"pcursor": pcursor}
    resp = requests.post(
        url, params=_build_params(), headers=headers, json=body,
        cookies=cookies or DEFAULT_COOKIES, timeout=15,
    )
    return resp.json()


def get_comments(
    photo_id: str,
    pcursor: str = "",
    cookies: dict | None = None,
    kww: str | None = None,
) -> dict:
    url = "https://www.kuaishou.com/rest/v/photo/comment/list"
    headers = _build_headers(kww, "https://www.kuaishou.com/new-reco")
    body = {"photoId": photo_id, "pcursor": pcursor}
    resp = requests.post(
        url, headers=headers, json=body,
        cookies=cookies or DEFAULT_COOKIES, timeout=15,
    )
    return resp.json()


def graphql_query(
    query: str,
    variables: dict,
    operation_name: str,
    kww: str | None = None,
    cookies: dict | None = None,
) -> dict:
    url = "https://www.kuaishou.com/graphql"
    headers = _build_headers(kww, "https://www.kuaishou.com/")
    body = {"operationName": operation_name, "variables": variables, "query": query}
    resp = requests.post(
        url, headers=headers, json=body,
        cookies=cookies or DEFAULT_COOKIES, timeout=15,
    )
    return resp.json()


def search_all(
    keyword: str,
    max_pages: int = 3,
    cookies: dict | None = None,
    kww: str | None = None,
) -> list[dict]:
    if not kww and cookies:
        kww = cookies.get("kwfv1")

    all_feeds = []
    pcursor = ""

    for page_num in range(max_pages):
        print(f"搜索第 {page_num + 1} 页 (keyword={keyword}, pcursor={pcursor})...")
        data = search_feed(keyword, pcursor=pcursor, cookies=cookies, kww=kww)
        result = data.get("result") if "result" in data else data.get("data", {}).get("result")

        if result != 1:
            print(f"搜索失败: {json.dumps(data, ensure_ascii=False)[:300]}")
            break

        feeds = data.get("feeds", data.get("data", {}).get("feeds", []))
        if not feeds:
            print("没有更多结果")
            break

        all_feeds.extend(feeds)
        pcursor = data.get("pcursor", data.get("data", {}).get("pcursor", ""))
        if not pcursor or pcursor == data.get("feeds", [{}])[0].get("currentPcursor"):
            print("翻页结束")
            break

        time.sleep(1)

    return all_feeds


def extract_feed_info(feed: dict) -> dict:
    photo = feed.get("photo", {})
    author = feed.get("author", {})
    tags = feed.get("tags", [])

    photo_urls = photo.get("photoUrls", [])
    h265_urls = photo.get("photoH265Urls", [])

    return {
        "photo_id": photo.get("id"),
        "caption": photo.get("caption", ""),
        "cover_url": photo.get("coverUrl", ""),
        "view_count": photo.get("viewCount", 0),
        "like_count": photo.get("likeCount", 0),
        "collect_count": photo.get("collectCount", 0),
        "duration": photo.get("duration", 0),
        "timestamp": photo.get("timestamp", 0),
        "width": photo.get("width"),
        "height": photo.get("height"),
        "video_url": photo_urls[0].get("url") if photo_urls else None,
        "video_url_backup": photo_urls[1].get("url") if len(photo_urls) > 1 else None,
        "video_h265_url": h265_urls[0].get("url") if h265_urls else None,
        "author_id": author.get("id"),
        "author_name": author.get("name"),
        "author_avatar": author.get("headerUrl"),
        "author_living": author.get("livingInfo", {}).get("living", False),
        "tags": [t.get("name", "") for t in tags],
        "risk_tag": photo.get("riskTagContent"),
    }


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")

    from kuaishou_api import init_browser, search_feed as ks_search_feed, get_feed as ks_get_feed

    try:
        cookies, _ = init_browser(headless=True, timeout=60)
    except Exception as e:
        print(f"浏览器初始化失败: {e}", flush=True)
        cookies = {}

    if not cookies:
        print("使用默认 Cookies（可能已过期）", flush=True)
        cookies = DEFAULT_COOKIES.copy()

    kww = cookies.get("kwfv1", "")

    kw = sys.argv[1] if len(sys.argv) > 1 else "猫"
    pages = int(sys.argv[2]) if len(sys.argv) > 2 else 2

    print(f"=== 搜索关键词: {kw} (共{pages}页) ===")

    all_feeds = []
    import time as _time
    for page_num in range(pages):
        print(f"搜索第 {page_num + 1} 页...", flush=True)
        data = ks_search_feed(kw, pcursor="", cookies=cookies, kww=kww)
        result = data.get("result") if "result" in data else data.get("data", {}).get("result")
        if result != 1:
            print(f"搜索失败: {json.dumps(data, ensure_ascii=False)[:200]}", flush=True)
            break
        feeds = data.get("feeds", data.get("data", {}).get("feeds", []))
        if not feeds:
            print("没有更多结果", flush=True)
            break
        all_feeds.extend(feeds)
        _time.sleep(1)

    print(f"\n=== 共获取 {len(all_feeds)} 条视频 ===")
    for i, feed in enumerate(all_feeds, 1):
        info = extract_feed_info(feed)
        print(f"\n--- #{i} ---")
        print(f"  作者: {info['author_name']} ({info['author_id']})")
        print(f"  标题: {info['caption'][:60]}")
        print(f"  标签: {', '.join(info['tags'][:5])}")
        print(f"  播放: {info['view_count']}  点赞: {info['like_count']}  收藏: {info['collect_count']}")
        print(f"  时长: {info['duration']}ms  分辨率: {info['width']}x{info['height']}")
        if info.get("risk_tag"):
            print(f"  ⚠ 风险标签: {info['risk_tag']}")

    print(f"\n共 {len(all_feeds)} 条结果")
