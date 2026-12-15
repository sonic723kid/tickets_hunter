# 結帳接手（路線③）初版說明 — 無頭常駐 ＋ 手機面板 ＋ 結帳瞬間叫出視窗

> 版本：初版（2026-12-14）。基於 bouob/tickets_hunter @ 4dd9e2f。
> 預設**關閉**，不開就跟原本程式完全一樣。TicketPlus 日期排序修正**沒有**套用（依你的決定先不改）。

## 一句話怎麼用
把 zip 裡的檔案覆蓋到家裡那台的 tickets_hunter 資料夾 → 照常啟動設定頁（settings.py）→ 手機經 Tailscale 開 `http://<電腦名稱或 Tailscale IP>:16888/panel.html` → 在「結帳接手設定」勾「啟用結帳接手」＋「隱藏常駐」、**關掉 headless** → 按「啟動」。

---

## 1. 改了哪些檔

| 檔案 | 類型 | 內容 |
|---|---|---|
| `src/payment_handoff.py` | 新增 | 結帳接手核心模組：隱藏視窗、結帳時還原＋手機比例＋置前、捲到付款鈕、狀態檔、處理面板指令 |
| `src/handoff_panel_api.py` | 新增 | 面板用 API：`/handoff/status`、`/handoff/command`、`/handoff/config` |
| `src/www/panel.html` | 新增 | 手機控制面板（純 HTML＋少量 JS，無框架） |
| `src/nodriver_tixcraft.py` | 修改（4 處小 hook） | 啟動後呼叫 `on_browser_started`；主迴圈每圈 `poll_commands`＋`report_engine_state`；停止時 `report_stopped`；熱更新清單加入 `payment_handoff` |
| `src/platforms/tixcraft.py` | 修改 | 偵測到 `/ticket/checkout` 時（在原本音效＋Discord/Telegram 之後）呼叫 `payment_handoff.trigger` |
| `src/platforms/ticketplus.py` | 修改 | 進入 `/confirm/`、`/confirmseat/` 確認頁、原本處理完後呼叫 `payment_handoff.trigger` |
| `src/settings.py` | 修改 | 註冊面板 API、預設設定加 `advanced.payment_handoff`、啟動時印出面板網址 |
| `src/www/settings.html` | 修改 | 加一行「開啟手機控制面板」連結 |
| `README_payment_handoff.md` | 新增 | 本文件 |

各平台既有邏輯（搶票流程、音效、推播、原本 headless 開新視窗）**都保留沒動**，只是在旁邊加呼叫。

## 2. 新功能

### 2.1 隱藏常駐
引擎以「有頭」Chrome 啟動，首頁開好後立刻把視窗**最小化**（或移到螢幕外），平常看不到、不擋你用電腦。

### 2.2 結帳瞬間接手（TixCraft / TicketPlus 已接上）
偵測到結帳/付款頁時，依序：
1. 原本的音效＋Discord/Telegram 推播照舊（這就是你手機收到的通知）；
2. 把**同一個**瀏覽器視窗還原、調成**直立手機比例**（預設寬 500、高＝螢幕可用高度）或最大化；
3. 帶到前景（Target.activateTarget ＋ Page.bringToFront）；
4. 把付款/確認按鈕 `scrollIntoView` 捲到畫面中央，並加**紅框**標示；
5. 寫狀態檔，手機面板顯示「已搶到・待付款」、經過時間與結帳網址。

**不會**自動按付款、**不會**填卡。付款仍在原本那個 session 上完成，座位不會因換環境而掉。

### 2.3 手機控制面板 `/panel.html`
- 狀態：執行中／等待（暫停）／等待開賣／已搶到・待付款／已離開結帳頁／已停止
- 引擎控制：啟動、停止、暫停、繼續（沿用既有 /run /stop /pause /resume）
- 視窗：顯示、隱藏、**重新擺放視窗**（RDP 連上後解析度變了，按這個會依「當下」解析度重新排）、捲到付款鈕、付款完成・清除
- 設定：啟用、隱藏常駐、headless、隱藏方式、視窗模式、寬高、額外 selector、遠端桌面連結
- 待付款時：Android 會震動、分頁標題閃爍（iOS Safari 不支援震動，請靠 Discord/Telegram 推播）

### 2.4 設定欄位（settings.json → advanced.payment_handoff）
```json
"payment_handoff": {
  "enable": false,          // 啟用結帳接手
  "start_hidden": true,     // 啟動後藏起視窗（隱藏常駐）
  "hide_method": "minimize",// minimize（已實測）| offscreen（移到 -32000,-32000）
  "window_mode": "phone",   // phone（窄高）| maximize
  "phone_width": 500,       // Chrome 視窗最小寬約 500，再小會被撐回
  "phone_height": 0,        // 0 = 螢幕可用高度
  "scroll_to_pay": true,
  "extra_selectors": "",    // 逗號分隔 CSS selector，優先用來找付款按鈕
  "remote_link": ""         // 面板上「開啟遠端桌面」按鈕連結（選填）
}
```
沒有這段也沒關係，程式會用預設值。視窗比例、selector 這類欄位**熱更新**；「隱藏常駐 / headless」要**下次啟動引擎**才生效。

## 3. 如何啟用「常駐」
1. **headless 保持關閉**（設定頁「無圖形界面模式」不要勾；或面板設定裡「真正 headless」不要勾）。
2. 面板「結帳接手設定」勾「啟用結帳接手」＋「隱藏常駐」→ 儲存。
3. 按「啟動」。家裡的 Chrome 會開起來然後縮到工作列。

> 為什麼不是用真正的 headless？見第 6 節實測結論：真正 headless 無法在執行中叫出視窗。若你同時開了 headless 和接手，程式會在 log 與面板顯示警告，結帳時只會推播、不會出視窗。

## 4. 從手機開控制面板
- 設定頁 server 本來就監聽所有網卡的 16888 埠（`advanced.server_port` 可改）。
- 手機（裝好 Tailscale、同一帳號登入）開：`http://<電腦的 MagicDNS 名稱或 100.x.y.z>:16888/panel.html`
- 可以在 Safari「加入主畫面」當成 App 用。
- 多開實例：右上角下拉選設定檔／實例。

⚠️ **安全**：這個 server（包含原本的 /load /save，會讀到帳密）**沒有登入驗證**。務必只透過 Tailscale 存取，並用防火牆限制只有 Tailscale 網段能連（系統管理員 PowerShell）：
```powershell
New-NetFirewallRule -DisplayName "tickets_hunter panel (Tailscale only)" -Direction Inbound -Protocol TCP -LocalPort 16888 -RemoteAddress 100.64.0.0/10 -Action Allow
```
第一次啟動時 Windows 跳出「允許 Python 存取網路」時，**不要**勾「公用網路」。

## 5. Tailscale ＋ 遠端桌面怎麼搭
1. 家裡電腦與 iPhone 都安裝 Tailscale，登入同一個帳號；記下電腦的 Tailscale IP（100.x.y.z）或 MagicDNS 名稱。
2. **遠端桌面主機**：
   - Windows **專業版（Pro）**：設定 › 系統 › 遠端桌面 › 開啟。
   - Windows **家用版（Home）沒有 RDP 主機功能**，改用 Chrome 遠端桌面、RustDesk 等（概念相同，只是畫面比例處理方式不同，見下）。
3. iPhone 裝微軟的遠端桌面 App（目前叫 Windows App），新增電腦填 Tailscale IP／名稱與 Windows 帳密。解析度設定選「符合此裝置／動態解析度」之類的選項（各版本名稱略有不同）。
4. 可選：把連結填進面板的「遠端桌面連結」，例如 `rdp://full%20address=s:100.x.y.z`，面板待付款時會出現「開啟遠端桌面」按鈕。此網址格式**我沒有在你的 iPhone 上實測**，若點了沒反應就直接開 App。
5. **畫面比例銜接**：
   - RDP 會依手機協商解析度 → 連上後按面板「**重新擺放視窗**」，程式會讀「當下」螢幕尺寸重新排（手機比例或最大化）。若 RDP 已經是直立手機解析度，選「最大化」通常最好看。
   - 不會改解析度的工具（例如 Chrome 遠端桌面預設）→ 用「手機比例」模式，視窗會是窄高的一條，在手機上放大那塊即可。
6. 付完款請用「**中斷連線**」離開 RDP，**不要登出**（登出會關掉 Chrome 與引擎）。RDP 連入時本機螢幕會鎖定，這是正常的，程式繼續跑。

## 6. 實測結論：zendriver 能不能「執行期」切換 headless？
**不能。** 實測環境：本 bot 的 Linux 測試機，zendriver 0.16.0 ＋ Google Chrome 157，Xvfb ＋ xfwm4 視窗管理員，只連本機測試頁（沒有連任何售票網站）。

| 項目 | 結果 |
|---|---|
| CDP 有沒有切換 headless 的指令 | 沒有。headless 只是啟動參數 `--headless=new`（zendriver `Config.headless` 在啟動時加上），Browser domain 沒有對應指令 |
| headless 下呼叫 setWindowBounds | 回傳成功，但沒有實體視窗，畫面上什麼都不會出現 |
| 唯一「切換」法：關掉重開成有頭 | 用**固定 profile** 時 cookie／localStorage 在測試中有保留；但本專案預設是 zendriver **暫存 profile**，重開就沒了。而且重開會中斷頁面即時狀態（記憶體中的 JS、websocket、排隊、倒數），要數秒，座位風險太高 → **不採用** |
| 有頭＋最小化（隱藏常駐） | ✅ 最小化成功（state=minimized）；還原成 normal、設定尺寸、置前都成功 |
| 手機比例視窗 | ✅ 要求 430 寬會被撐到約 500～508（Chrome 最小寬度），高度＝螢幕可用高度 |
| scrollIntoView 付款鈕 | ✅ 3000px 下方的「確認付款」按鈕被捲進畫面中央 |
| 面板指令 hide → refit(最大化) → offscreen → show | ✅ 全部成功 |
| 坑：最小化中直接最大化 | 會報「restore it to normal state first」；已修正為先切 normal 並**等到真的變 normal**再操作 |

### 限制與注意
- **Windows 實機尚未實測**（測試在 Linux）。最可能的差異：
  - Windows 的「防止搶焦點」可能讓視窗只在工作列閃爍而不跳到最前面；用 RDP 連進去時通常已經在前面。若遇到，在面板按「顯示視窗」或「重新擺放視窗」再試。
  - `offscreen` 在 Linux 會被視窗管理員拉回螢幕邊緣，Windows 上 -32000 座標通常有效，但未實測。預設用已驗證的 `minimize`。
- **最小化時頁面 `document.visibilityState` 會是 hidden**（實測）。程式本來就帶 `--disable-renderer-backgrounding`、`--disable-backgrounding-occluded-windows` 降低節流，搶票流程主要靠 CDP 操作不受影響；但若某站在「頁面隱藏」時表現怪異，可改 `hide_method: offscreen`（實測 offscreen 時仍是 visible）。
- 只有 TixCraft（含 indievox / ticketmaster 同家族）與 TicketPlus 接上；其他平台見第 7 節。
- TicketPlus：原本程式在確認頁會自動勾同意並按 `button.v-btn.primary`（這是既有行為，我沒改）；接手在那之後才執行。
- 「離開結帳頁」偵測：網址（去掉 ?query、#hash）跟接手時不同就視為離開，面板顯示「已離開結帳頁，請確認付款結果」。
- 原本 headless 模式在 TixCraft/iBon/KHAM 結帳時會用 `webbrowser.open_new` 在**系統預設瀏覽器**開結帳網址；那個瀏覽器沒有搶票 session，通常看不到你的座位。用隱藏常駐（headless 關）就不會走那段。
- 從完整設定頁按「儲存」時，會把頁面載入當下的 payment_handoff 一起存回；如果你在面板改過、設定頁又是更早開的，請先重新整理設定頁再存。
- 面板每 2 秒輪詢；推播仍以 Discord/Telegram 為主（iOS 背景時網頁不會跑）。
- server 無驗證（同既有設計），請務必照第 4 節限制在 Tailscale。

## 7. 其餘平台怎麼接上結帳接手
在各平台「偵測到結帳/付款頁、且只做一次」的區塊（通常就在 `send_discord_notification(..., "order", ...)` 旁邊）加：
```python
import payment_handoff   # 檔案開頭

# 偵測到結帳頁的區塊內（原本音效/推播之後）
try:
    await payment_handoff.trigger(tab, config_dict, "平台名稱", url,
        platform_selectors=["付款按鈕的 CSS selector"])   # 可省略，會用文字比對
except Exception as exc:
    print(f"[HANDOFF] trigger error: {exc}")
```
離開結帳頁的 else 分支可加 `payment_handoff.on_leave_checkout()`（不加也行，主迴圈會用網址變化自動判斷）。
`trigger` 同一個 URL 只會執行一次、未啟用時直接回傳，不影響原本流程。

| 平台 | 檔案 | 結帳偵測位置（搜尋關鍵字） |
|---|---|---|
| KKTIX | `platforms/kktix.py` | `send_discord_notification(config_dict, "order", "KKTIX")` |
| iBon | `platforms/ibon.py` | `/utk02/utk0206_.aspx` |
| KHAM / 年代 / UDN / 中職 | `platforms/kham.py` | `send_discord_notification`（結帳頁區塊） |
| 其他（cityline、hkticketing、funone、fansigo、famiticket） | 各自檔案 | 搜尋 `send_discord_notification` |

## 8. 下一步（邊用邊調）
- Windows 實機確認：最小化→還原→置前是否會跳到最前；RDP 連上後「重新擺放視窗」的效果。
- 依各站實際結帳頁補 `extra_selectors`，讓紅框準確框到「前往付款」。
- 視需要接上 KKTIX / iBon / KHAM。

---

## v2 更新（2026-12-14）
本版已套用 TicketPlus 日期排序修正：`src/platforms/ticketplus.py` Vue-data 路徑（約 604-612 行）的迴圈巢狀順序，由「場次在外、關鍵字在內」改為「關鍵字在外、場次在內」（與 kktix.py 一致），讓程式依使用者填寫的關鍵字／日期優先順序挑選場次。比對語意（空格 AND、逗號分隔優先候選）與 JS DOM 路徑皆未更動。

---

## v3 更新（2026-12-14）
本版把所有「關鍵字優先順序被忽略」的比對迴圈，統一修成比照 kktix.py 的寫法：**關鍵字在外層，依使用者填寫順序逐一嘗試；某組關鍵字有命中就採用並停止，不再往下找較低優先序的關鍵字**。空格 AND、逗號／分號分隔等既有比對語意都沒改；KKTIX、TixCraft、iBon、KHAM 一般場次頁、HKTicketing 本來就正確，沒有動。

日期／場次：
- TicketPlus JS DOM 路徑（`ticketplus.py`）：命中某組關鍵字後只保留該組命中的場次，再依「選擇順序」模式挑
- FamiTicket（`famiticket.py`）：同上
- FunOne（`funone.py`）
- KHAM／UDN 快速購票：日期、場次兩段（`kham.py`）；「都沒命中且關閉自動退讓時選第一個」的既有行為保留
- Cityline（`cityline.py`）：在呼叫端加關鍵字外層迴圈，每組單獨交給 `util.is_row_match_keyword`，共用函式未改
- FANSI GO（`fansigo.py` 的 `fansigo_match_by_keyword`）：依 `util.is_text_match_keyword` 規則拆組後逐組比對，共用函式未改

票區／票種：
- FunOne 票區（`funone.py`）
- Cityline 票區（`cityline.py`）
- FANSI GO 票區（`fansigo.py`，與場次共用同一個函式）

驗證：所有檔案 py_compile 通過；以修前／修後對照的模擬資料測試 20 項全數通過（填兩個關鍵字時選到排第一的那個）。
