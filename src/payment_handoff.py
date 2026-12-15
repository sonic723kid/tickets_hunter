#!/usr/bin/env python3
#encoding=utf-8
"""payment_handoff.py -- 結帳瞬間「切有頭接手」模組（路線③ 初版）

目標架構：
    無頭常駐引擎（平常看不到視窗） ＋ 手機網頁控制面板 ＋ 結帳瞬間把瀏覽器叫到前景，
    讓使用者用遠端桌面（Tailscale + RDP 等）連進家裡那台電腦，只處理最後付款那 30 秒。

為什麼不是「執行期把 headless 關掉」？
    Chrome 的 headless 是「啟動參數」(--headless=new)，CDP 沒有任何指令能在執行中把它切成有頭。
    唯一的「切換」方式是關掉瀏覽器、用同一個 profile 重開成有頭，但那會中斷頁面上的即時狀態
    （記憶體中的 JS 狀態、websocket、排隊位置、倒數計時），而且本專案預設用暫存 profile，
    重開後 cookie 也不在了。座位綁在「這一個 session」上，賭不起。
    所以本模組採用最可靠的近似做法：
        引擎以「有頭」啟動，但一開始就把視窗最小化（或移到螢幕外）＝「隱藏常駐」；
        偵測到結帳/付款頁時，再把同一個視窗還原、調成接近直立手機的比例、帶到前景，
        並把付款/確認按鈕捲進畫面中央。付款仍發生在原本那個 session 上。
    實測結論與限制詳見 README_payment_handoff.md。

設定（settings.json → advanced.payment_handoff，全部可省略，有預設值）：
    enable          : 是否啟用結帳接手（預設 False，不影響原本行為）
    start_hidden    : 啟動後就把視窗藏起來＝「隱藏常駐」（預設 True，只在 enable=True 時生效）
    hide_method     : "minimize"（最小化，預設，已實測可用）或 "offscreen"（移到螢幕外座標）
    window_mode     : "phone"（窄高、接近直立手機比例，預設）或 "maximize"（最大化填滿目前螢幕）
    phone_width     : phone 模式寬度（px，Chrome 視窗最小寬度約 500，低於會被撐到約 500）
    phone_height    : phone 模式高度（px，0 = 自動用螢幕可用高度）
    scroll_to_pay   : 是否自動把付款/確認按鈕捲進畫面並加上醒目外框（預設 True）
    extra_selectors : 額外的 CSS selector（逗號分隔），會優先於內建規則用來找付款按鈕
    remote_link     : （選填）手機面板上「開啟遠端桌面」按鈕的連結，例如 rdp://full%20address=s:100.x.y.z

與手機面板溝通（檔案式，沿用本專案 pause/stop 旗標檔的做法，跨行程不需要額外連線）：
    payment_handoff_state.json : 引擎寫、面板讀（狀態、平台、結帳網址、時間）
    payment_handoff_cmd.json   : 面板寫、引擎讀後刪除（show / refit / hide / scroll / dismiss）
    兩個檔都放在 util.get_instance_state_path()，多開實例各自獨立。
"""

import asyncio
import json
import os
import time

from zendriver import cdp

import util


CONST_HANDOFF_STATE_FILE = "payment_handoff_state.json"
CONST_HANDOFF_CMD_FILE = "payment_handoff_cmd.json"

# 引擎狀態（面板顯示用）
STATE_STARTING = "starting"        # 啟動中
STATE_RUNNING = "running"          # 執行中（正在刷/搶）
STATE_PAUSED = "paused"            # 等待（使用者暫停）
STATE_WAITING_SALE = "waiting_sale"  # 等待（refresh_datetime 開賣時間還沒到）
STATE_CHECKOUT = "checkout"        # 已搶到・待付款（請遠端桌面接手）
STATE_LEFT_CHECKOUT = "left_checkout"  # 已離開結帳頁（請確認付款結果）
STATE_STOPPED = "stopped"          # 已停止

DEFAULT_CONFIG = {
    "enable": False,
    "start_hidden": True,
    "hide_method": "minimize",
    "window_mode": "phone",
    "phone_width": 500,
    "phone_height": 0,
    "scroll_to_pay": True,
    "extra_selectors": "",
    "remote_link": "",
}

# Chrome 一般視窗的最小寬度大約 500px（實測要求 430 會被撐成 500~508）
CONST_MIN_WINDOW_WIDTH = 500

# 狀態檔最短寫入間隔（秒）；狀態「改變」時會立即寫
CONST_STATE_WRITE_INTERVAL = 2.0


# 模組層級狀態（引擎行程內，單一實例單一 tab）
_rt = {
    "state": STATE_STARTING,
    "platform": "",
    "checkout_url": "",
    "last_url": "",
    "checkout_since": 0,
    "handoff_done_url": "",   # 已對哪個 URL 做過接手（避免每圈重複）
    "window_shown": False,
    "last_write": 0.0,
    "last_written_sig": "",
    "message": "",
}


def get_handoff_config(config_dict):
    """取出 advanced.payment_handoff，缺的欄位補預設值。"""
    cfg = dict(DEFAULT_CONFIG)
    try:
        user_cfg = config_dict.get("advanced", {}).get("payment_handoff", {})
        if isinstance(user_cfg, dict):
            cfg.update(user_cfg)
    except Exception:
        pass
    return cfg


def is_enabled(config_dict):
    return bool(get_handoff_config(config_dict).get("enable", False))


def is_hidden_resident_mode(config_dict):
    """是否為「隱藏常駐」：啟用接手 + start_hidden + 且「沒有」開真正的 headless。"""
    cfg = get_handoff_config(config_dict)
    if not cfg.get("enable"):
        return False
    if config_dict.get("advanced", {}).get("headless", False):
        return False
    return bool(cfg.get("start_hidden", True))


def _debug(config_dict):
    return util.create_debug_logger(config_dict)


# ---------------------------------------------------------------------------
# 狀態檔（給手機面板讀）
# ---------------------------------------------------------------------------

def _write_state(force=False):
    sig = "|".join([_rt["state"], _rt["platform"], _rt["checkout_url"], _rt["message"],
                    str(_rt["window_shown"])])
    now = time.time()
    if not force and sig == _rt["last_written_sig"] and (now - _rt["last_write"]) < CONST_STATE_WRITE_INTERVAL:
        return
    data = {
        "state": _rt["state"],
        "platform": _rt["platform"],
        "checkout_url": _rt["checkout_url"],
        "last_url": _rt["last_url"],
        "checkout_since": _rt["checkout_since"],
        "window_shown": _rt["window_shown"],
        "message": _rt["message"],
        "updated": int(now),
    }
    try:
        filepath = util.get_instance_state_path(CONST_HANDOFF_STATE_FILE)
        tmp = filepath + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, filepath)
        _rt["last_write"] = now
        _rt["last_written_sig"] = sig
    except Exception:
        pass


def _strip_url(u):
    return str(u).split("#")[0].split("?")[0].rstrip("/").lower()


def report_engine_state(url, paused=False, waiting_sale=False):
    """主迴圈每圈呼叫：更新『執行中/等待』狀態。結帳狀態期間不覆寫（黏著）。"""
    if url:
        _rt["last_url"] = url
        # 通用的「離開結帳頁」判斷：網址（去掉 ?query 與 #hash）和接手時不同就視為離開。
        # 有些平台（例如 TicketPlus）搶到後主迴圈就不再呼叫平台函式，靠這裡補上。
        if _rt["state"] == STATE_CHECKOUT and _rt["checkout_url"]:
            if _strip_url(url) != _strip_url(_rt["checkout_url"]):
                on_leave_checkout()
    if _rt["state"] != STATE_CHECKOUT:
        if paused:
            new_state = STATE_PAUSED
        elif waiting_sale:
            new_state = STATE_WAITING_SALE
        elif _rt["state"] == STATE_LEFT_CHECKOUT:
            new_state = STATE_LEFT_CHECKOUT   # 保留到使用者在面板按「清除」或重新開始
        else:
            new_state = STATE_RUNNING
        _rt["state"] = new_state
    _write_state()


def report_stopped():
    _rt["state"] = STATE_STOPPED
    _write_state(force=True)


def on_leave_checkout():
    """平台離開結帳頁時呼叫（便宜，未接手時什麼都不做）。"""
    if _rt["state"] == STATE_CHECKOUT:
        _rt["state"] = STATE_LEFT_CHECKOUT
        _rt["message"] = "已離開結帳頁，請確認付款結果"
        _rt["handoff_done_url"] = ""
        _write_state(force=True)


# ---------------------------------------------------------------------------
# 視窗操作（CDP Browser.setWindowBounds；對「有頭」Chrome 才有實際效果）
# ---------------------------------------------------------------------------

async def _get_window(tab):
    window_id, bounds = await tab.get_window()
    return window_id, bounds


async def _set_bounds(tab, window_id, **kwargs):
    await tab.send(cdp.browser.set_window_bounds(window_id, cdp.browser.Bounds(**kwargs)))


async def _ensure_normal(tab, window_id, timeout=1.5):
    """切回 normal，並等到視窗真的變成 normal（視窗狀態變化是非同步的，
    實測若立刻接著設尺寸/最大化，會收到 'restore it to normal state first' 錯誤）。"""
    await _set_bounds(tab, window_id, window_state=cdp.browser.WindowState.NORMAL)
    waited = 0.0
    while waited < timeout:
        try:
            _, bounds = await _get_window(tab)
            if bounds.window_state == cdp.browser.WindowState.NORMAL:
                return True
        except Exception:
            pass
        await asyncio.sleep(0.1)
        waited += 0.1
    return False


async def hide_window(tab, config_dict):
    """把視窗藏起來（隱藏常駐）。"""
    cfg = get_handoff_config(config_dict)
    debug = _debug(config_dict)
    try:
        window_id, _ = await _get_window(tab)
        if cfg.get("hide_method") == "offscreen":
            # 先確保是 normal 才能設定座標
            await _ensure_normal(tab, window_id)
            await _set_bounds(tab, window_id, left=-32000, top=-32000)
        else:
            await _set_bounds(tab, window_id, window_state=cdp.browser.WindowState.MINIMIZED)
        _rt["window_shown"] = False
        debug.log(f"[HANDOFF] 視窗已隱藏（{cfg.get('hide_method')}）")
    except Exception as exc:
        debug.log(f"[HANDOFF] 隱藏視窗失敗: {exc}")
    _write_state(force=True)


async def _get_screen_avail(tab):
    """從頁面讀目前螢幕可用範圍（RDP 連上後解析度會變，所以每次現讀）。"""
    try:
        raw = await tab.evaluate(
            "JSON.stringify({w: screen.availWidth, h: screen.availHeight,"
            " l: (screen.availLeft||0), t: (screen.availTop||0)})")
        if isinstance(raw, str):
            data = json.loads(raw)
            if data.get("w") and data.get("h"):
                return data
    except Exception:
        pass
    return {"w": 1280, "h": 800, "l": 0, "t": 0}


async def show_window(tab, config_dict):
    """還原視窗 → 調成手機比例（或最大化）→ 帶到前景。"""
    cfg = get_handoff_config(config_dict)
    debug = _debug(config_dict)
    if config_dict.get("advanced", {}).get("headless", False):
        msg = "目前是真正的 headless 模式，沒有實體視窗可顯示；請改用「隱藏常駐」（headless 關、payment_handoff.enable 開）"
        debug.log("[HANDOFF] " + msg)
        _rt["message"] = msg
        _write_state(force=True)
        return False
    try:
        window_id, _ = await _get_window(tab)
        # 最小化/最大化中的視窗必須先切回 normal，才能改尺寸/座標或再最大化
        await _ensure_normal(tab, window_id)
        if cfg.get("window_mode") == "maximize":
            await _set_bounds(tab, window_id, window_state=cdp.browser.WindowState.MAXIMIZED)
        else:
            scr = await _get_screen_avail(tab)
            width = max(CONST_MIN_WINDOW_WIDTH, int(cfg.get("phone_width") or CONST_MIN_WINDOW_WIDTH))
            width = min(width, int(scr["w"]))
            height = int(cfg.get("phone_height") or 0)
            if height <= 0 or height > int(scr["h"]):
                height = int(scr["h"])
            await _set_bounds(tab, window_id, left=int(scr["l"]), top=int(scr["t"]),
                              width=width, height=height)
        # 帶到前景：先切到這個 tab，再請 Chrome 把頁面置前
        try:
            await tab.activate()
        except Exception:
            pass
        try:
            await tab.send(cdp.page.bring_to_front())
        except Exception:
            pass
        _rt["window_shown"] = True
        debug.log("[HANDOFF] 視窗已顯示並置前（%s）" % cfg.get("window_mode"))
        _write_state(force=True)
        return True
    except Exception as exc:
        debug.log(f"[HANDOFF] 顯示視窗失敗: {exc}")
        return False


# 找付款/確認按鈕：先用 extra_selectors / 平台提示，再用文字比對。
# 只捲動＋加外框，「不會」幫你按下付款。
_SCROLL_TO_PAY_JS = r"""
(function(selectors){
  function visible(el){
    if(!el) return false;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none';
  }
  let target = null;
  for (const sel of selectors) {
    try {
      const list = document.querySelectorAll(sel);
      for (const el of list) { if (visible(el)) { target = el; break; } }
    } catch(e) {}
    if (target) break;
  }
  if (!target) {
    const words = ['前往付款','確認付款','立即付款','付款','結帳','確認訂單','送出訂單','確認購買','下一步','確認',
                   'Pay','Checkout','Confirm','Submit','Place order'];
    const nodes = Array.from(document.querySelectorAll(
      'button, input[type=submit], input[type=button], a.btn, a.button, [role=button], .v-btn'));
    outer:
    for (const w of words) {
      for (const el of nodes) {
        const t = ((el.innerText || el.value || '') + '').trim();
        if (t && t.length <= 20 && t.indexOf(w) !== -1 && visible(el)) { target = el; break outer; }
      }
    }
  }
  if (!target) return 'not_found';
  target.scrollIntoView({block: 'center', inline: 'center'});
  try {
    target.style.outline = '4px solid #ff2d55';
    target.style.outlineOffset = '2px';
  } catch(e) {}
  const label = ((target.innerText || target.value || target.tagName) + '').trim().slice(0, 30);
  return 'found:' + label;
})(%s)
"""


async def scroll_to_pay_button(tab, config_dict, platform_selectors=None, attempts=3):
    """把付款/確認按鈕捲到畫面中央。頁面可能還在渲染，所以短暫重試幾次。"""
    cfg = get_handoff_config(config_dict)
    debug = _debug(config_dict)
    selectors = []
    extra = str(cfg.get("extra_selectors") or "").strip()
    if extra:
        selectors.extend([s.strip() for s in extra.split(",") if s.strip()])
    if platform_selectors:
        selectors.extend(platform_selectors)
    js = _SCROLL_TO_PAY_JS % json.dumps(selectors, ensure_ascii=False)
    result = "not_found"
    for i in range(max(1, attempts)):
        try:
            result = await tab.evaluate(js)
        except Exception as exc:
            result = f"error:{exc}"
        if isinstance(result, str) and result.startswith("found:"):
            break
        await asyncio.sleep(0.5)
    debug.log(f"[HANDOFF] 捲到付款按鈕: {result}")
    return result


# ---------------------------------------------------------------------------
# 對外主要入口
# ---------------------------------------------------------------------------

async def on_browser_started(tab, config_dict):
    """瀏覽器啟動、首頁開好之後呼叫一次。隱藏常駐模式下把視窗藏起來。"""
    _rt["state"] = STATE_RUNNING
    _rt["message"] = ""
    if not is_enabled(config_dict):
        _write_state(force=True)
        return
    debug = _debug(config_dict)
    if config_dict.get("advanced", {}).get("headless", False):
        debug.log("[HANDOFF] 注意：你同時開了 headless 與結帳接手。真正的 headless 無法在執行期切成有頭，"
                  "結帳時只能推播通知、無法把視窗叫出來。建議把 headless 關掉，改用 payment_handoff.start_hidden。")
        _rt["message"] = "headless 模式下無法顯示視窗（建議改用隱藏常駐）"
        _write_state(force=True)
        return
    if is_hidden_resident_mode(config_dict):
        await hide_window(tab, config_dict)
    else:
        _rt["window_shown"] = True
        _write_state(force=True)


async def trigger(tab, config_dict, platform_name, url, platform_selectors=None):
    """平台偵測到結帳/付款頁時呼叫（建議放在原本『只做一次』的區塊裡）。

    行為：記錄狀態給面板 → 顯示視窗＋手機比例＋置前 → 捲到付款按鈕。
    同一個結帳 URL 只做一次；未啟用時完全不動作（回傳 False）。
    不會自動按下付款、也不會填卡。
    """
    if not is_enabled(config_dict):
        return False
    if _rt["handoff_done_url"] == url:
        # 同一個結帳 URL 已經接手過（含使用者在面板按了「清除」），不重複
        return True
    debug = _debug(config_dict)
    _rt["state"] = STATE_CHECKOUT
    _rt["platform"] = platform_name
    _rt["checkout_url"] = url
    _rt["checkout_since"] = int(time.time())
    _rt["handoff_done_url"] = url
    _rt["message"] = "已搶到，請用遠端桌面連進家裡電腦完成付款"
    _write_state(force=True)
    print(f"[HANDOFF] {platform_name} 進入結帳/付款頁，切換為可接手狀態：{url}")

    shown = await show_window(tab, config_dict)
    if shown and get_handoff_config(config_dict).get("scroll_to_pay", True):
        await scroll_to_pay_button(tab, config_dict, platform_selectors)
    _rt["platform_selectors"] = platform_selectors or []
    return True


async def poll_commands(tab, config_dict):
    """主迴圈每圈呼叫：處理手機面板送來的指令（沒有指令檔時幾乎零成本）。"""
    try:
        filepath = util.get_instance_state_path(CONST_HANDOFF_CMD_FILE)
    except Exception:
        return
    if not os.path.exists(filepath):
        return
    cmd = ""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            cmd = str(json.load(f).get("cmd", ""))
    except Exception:
        pass
    util.force_remove_file(filepath)
    debug = _debug(config_dict)
    debug.log(f"[HANDOFF] 收到面板指令: {cmd}")
    if cmd in ("show", "refit"):
        # refit：RDP 連上後解析度改變，重新讀螢幕尺寸再擺一次
        if await show_window(tab, config_dict) and get_handoff_config(config_dict).get("scroll_to_pay", True):
            await scroll_to_pay_button(tab, config_dict, _rt.get("platform_selectors"))
    elif cmd == "scroll":
        await scroll_to_pay_button(tab, config_dict, _rt.get("platform_selectors"))
    elif cmd == "hide":
        await hide_window(tab, config_dict)
    elif cmd == "dismiss":
        # 使用者確認付款完成/放棄：清掉結帳狀態
        _rt["state"] = STATE_RUNNING
        _rt["checkout_url"] = ""
        _rt["platform"] = ""
        _rt["message"] = ""
        # 注意：保留 handoff_done_url，避免仍停在同一結帳頁時又被重新觸發
        _write_state(force=True)
