"""
明日方舟寻访记录获取脚本
========================
使用 Playwright 无头浏览器自动登录 ak.hypergryph.com，
拦截 API 响应获取全部寻访数据，追加合并到本地 JSON。

流程：
  1. 读取 daily_tasks/config.json 获取凭证
  2. Playwright 自动登录 → 导航到寻访记录页面
  3. 拦截 API 请求获取 auth headers → 逐分类翻页拉取
  4. 与本地已有记录合并去重 → 保存 raw_data/gacha_records.json

依赖：pip install playwright
首次：python -m playwright install chromium
"""

import sys, os, json, time
import record_store

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("❌ pip install playwright && python -m playwright install chromium")
    sys.exit(1)

# ─── 路径配置 ──────────────────────────────────────────────────
GACHA_DIR   = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ROOT_DIR    = os.path.abspath(os.path.join(GACHA_DIR, ".."))
CONFIG_FILE = os.path.join(ROOT_DIR, "daily_tasks", "config.json")
RAW_DIR     = os.path.join(os.environ.get("GACHA_OUTPUT", GACHA_DIR), "raw_data")
RAW_FILE    = os.path.join(RAW_DIR, "gacha_records.json")

AK_BASE    = "https://ak.hypergryph.com"
LOGIN_PAGE = f"{AK_BASE}/user"
HH_PAGE    = f"{AK_BASE}/user/headhunting"
HEADLESS   = False  # 改为 False 可看浏览器窗口调试
# ──────────────────────────────────────────────────────────────


def load_config() -> dict:
    if not os.path.exists(CONFIG_FILE):
        print(f"❌ 配置文件不存在: {CONFIG_FILE}")
        print(f"   请在 daily_tasks/config.json 中填写 phone 和 password")
        sys.exit(1)
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def load_existing_records() -> list:
    """加载已有的记录"""
    return record_store.load(RAW_FILE)


def merge_records(existing: list, new: list) -> list:
    """合并记录，用 (gachaTs, pos) 去重，保持按时间降序"""
    seen = set()
    merged = []
    for r in existing + new:
        key = (r.get("gachaTs", ""), r.get("pos", ""))
        if key not in seen:
            seen.add(key)
            merged.append(r)
    # 按 gachaTs 降序排列（最新的在前）
    merged.sort(key=lambda r: int(r.get("gachaTs", "0")), reverse=True)
    return merged


def do_login(page, phone: str, password: str) -> bool:
    """Playwright 自动登录，返回是否成功。"""

    print("\n[1/2] 自动登录 ...")
    page.goto(LOGIN_PAGE, wait_until="networkidle", timeout=30000)
    time.sleep(2)

    # 点击"登录"
    for sel in ["text=登录", "text=前往登录"]:
        try:
            el = page.locator(sel).first
            if el.is_visible(timeout=2000):
                el.click()
                break
        except Exception:
            continue
    time.sleep(2)

    # 选择鹰角通行证。不要依赖弹窗中的固定坐标，页面布局会变化。
    try:
        channel = page.locator("li[data-channel='account']").first
        channel.wait_for(state="visible", timeout=5000)
        channel.click()
    except Exception:
        print("login stage: debug_channel.png")
        return False
    time.sleep(3)

    # 切换到密码登录
    for sel in ["text=密码登录", "text=账号密码"]:
        try:
            el = page.locator(sel).first
            if el.is_visible(timeout=2000):
                el.click()
                time.sleep(1)
                break
        except Exception:
            continue

    # 填写表单
    frame = page.main_frame
    for f in page.frames:
        if "user.hypergryph.com" in f.url or "as.hypergryph.com" in f.url:
            frame = f
            break

    phone_input = pwd_input = None
    # 通行证页面使用没有 placeholder/name 的自定义 text input。
    # 密码登录状态下，第一个非 password 输入框即手机号输入框。
    for sel in [
        "input[placeholder*='手机']", "input[type=tel]", "input[name=phone]",
        "input:not([type=password])",
    ]:
        try:
            el = frame.locator(sel).first
            if el.is_visible(timeout=2000):
                phone_input = el
                break
        except Exception:
            continue
    if not phone_input:
        print("login stage: debug.png")
        return False

    phone_input.fill(phone)
    time.sleep(0.3)

    for sel in ["input[type=password]", "input[placeholder*='密码']"]:
        try:
            el = frame.locator(sel).first
            if el.is_visible(timeout=2000):
                pwd_input = el
                break
        except Exception:
            continue
    if not pwd_input:
        return False

    pwd_input.fill(password)
    time.sleep(0.3)

    # 勾选协议
    for f in page.frames:
        try:
            el = f.locator("text=已同意").first
            if el.is_visible(timeout=2000):
                box = el.bounding_box()
                if box:
                    page.mouse.click(box["x"] - 15, box["y"] + box["height"] / 2)
                    break
        except Exception:
            pass
    time.sleep(0.5)

    # 提交
    pwd_input.press("Enter")
    time.sleep(2)

    # 等待登录完成。未登录页面本身也包含“前往登录”入口，不能据此判断。
    # 登录后的个人中心会展示“绑定手机”；通过 DOM 文本等待可避开页面动画
    # 导致的 locator 可见性瞬态误判，并为慢网络预留足够时间。
    try:
        page.wait_for_function(
            "document.body && document.body.innerText.includes('绑定手机')",
            timeout=45000,
        )
        print("  ✅ 登录成功")
        return True
    except Exception:
        pass

    print("login stage: debug_timeout.png")
    return False


def fetch_gacha_records(page) -> list:
    """拦截 auth headers → 分类 + 翻页获取全部寻访记录"""
    auth_headers = {}

    def on_request(req):
        nonlocal auth_headers
        if "/user/api/inquiry/gacha" in req.url:
            h = dict(req.headers)
            for key in h:
                if key.lower() not in ("accept", "user-agent", "referer",
                                        "origin", "content-type", "sec-",
                                        "accept-language", "accept-encoding",
                                        "connection", "host", "upgrade-insecure"):
                    if key.lower() not in auth_headers:
                        auth_headers[key.lower()] = h[key]

    cate_data = []

    def on_response(resp):
        if "/user/api/inquiry/gacha" in resp.url and resp.status == 200:
            ct = resp.headers.get("content-type", "")
            if "json" in ct:
                try:
                    body = resp.json()
                    data = body.get("data")
                    if isinstance(data, list) and data and "name" in data[0]:
                        cate_data.extend(data)
                except Exception:
                    pass

    page.on("request", on_request)
    page.on("response", on_response)

    print("\n[2/2] 拉取寻访记录 ...")
    page.goto(HH_PAGE, wait_until="networkidle", timeout=30000)
    time.sleep(5)

    try:
        el = page.locator("text=寻访记录").first
        if el.is_visible(timeout=2000):
            el.click()
            time.sleep(5)
    except Exception:
        pass

    page.remove_listener("request", on_request)
    page.remove_listener("response", on_response)

    if not cate_data:
        print("  ❌ 未获取到分类数据")
        return []

    cats = cate_data
    print(f"  {len(cats)} 个分类: {[c['name'].replace(chr(10),' ') for c in cats]}")

    # 用拦截的 auth headers 逐分类翻页
    auth_js = json.dumps(auth_headers)
    page.evaluate(f"""
        window.__authHeaders = {auth_js};
        window.__apiFetch = async (url) => {{
            const headers = {{ 'Accept': 'application/json', ...window.__authHeaders }};
            const resp = await fetch(url, {{ credentials: 'include', headers }});
            const text = await resp.text();
            try {{ return {{ status: resp.status, body: JSON.parse(text) }}; }}
            catch(e) {{ return {{ status: resp.status, raw: text.substring(0, 300) }}; }}
        }};
        0
    """)

    all_records = []
    completed = 0
    pages_seen = 0
    for cat in cats:
        cat_id = cat["id"]
        cat_name = cat["name"].replace("\n", " ")
        page_num = 1
        extra = ""

        print(f"\n  [{cat_name}]")
        while True:
            url = f"/user/api/inquiry/gacha/history?category={cat_id}&size=50{extra}"
            result = page.evaluate(f"window.__apiFetch('{url}')")

            if result.get("status") != 200 or "raw" in result:
                raise RuntimeError("Incomplete HTTP page")
            body = result["body"]
            if body.get("code") != 0:
                raise RuntimeError("Page API returned an error")
            data = body.get("data") or {}
            items = data.get("list")
            has_more = data.get("hasMore")
            if not isinstance(items, list) or has_more not in (False, True) or (has_more and not items):
                raise RuntimeError("Unusable pagination response")
            pages_seen += 1

            for item in items:
                item["_category"] = cat_name
            all_records.extend(items)
            print(f"    第{page_num}页: {len(items)}条  累计{len(all_records)}  hasMore={has_more}")

            if not has_more:
                completed += 1
                break
            if page_num > 10000:
                raise RuntimeError("Non-terminating pagination")

            last = items[-1]
            extra = f"&gachaTs={last.get('gachaTs', '')}&pos={last.get('pos', '')}"
            page_num += 1
            time.sleep(0.3)

    if completed != len(cats):
        raise RuntimeError("Category mismatch")
    print(f"PAGINATION {completed} {len(cats)} {pages_seen} {len(all_records)}")
    return all_records


def main():
    os.makedirs(RAW_DIR, exist_ok=True)

    print("=" * 50)
    print("  明日方舟寻访记录获取")
    print("=" * 50)

    config = load_config()
    # Fail before browser/network activity if local history is damaged.
    load_existing_records()
    phone = config.get("phone", "")
    password = config.get("password", "")
    if not phone or not password:
        print(f"❌ config.json 中缺少 phone 或 password")
        sys.exit(1)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"), headless=HEADLESS)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 Chrome/122.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 720},
            locale="zh-CN",
        )
        page = context.new_page()

        if not do_login(page, phone, password):
            print("❌ 登录失败")
            browser.close()
            return 1

        new_records = fetch_gacha_records(page)
        browser.close()

    if not new_records:
        print("\n❌ 未获取到任何寻访记录")
        return 1

    # 合并 & 保存
    existing, merged = record_store.save(RAW_FILE, new_records, merge_records)

    new_count = len(merged) - len(existing)
    print(f"\n{'='*50}")
    print(f"✅ 本次拉取 {len(new_records)} 条")
    print(f"   已有 {len(existing)} 条 → 合并后 {len(merged)} 条 (新增 {new_count})")
    print(f"💾 {RAW_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
