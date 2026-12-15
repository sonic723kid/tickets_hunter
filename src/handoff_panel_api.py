#!/usr/bin/env python3
#encoding=utf-8
"""handoff_panel_api.py -- 手機控制面板（/panel.html）用的 tornado API（路線③ 初版）

沿用 settings.py 既有的 tornado server，只多掛三個端點；啟動/停止/暫停/繼續直接沿用既有的
/run /stop /pause /resume，不重複實作。

    GET  /handoff/status?profile=xxx   引擎存活/暫停/最後網址 ＋ 結帳接手狀態（payment_handoff_state.json）
    POST /handoff/command?profile=xxx  body: {"cmd": "show"|"refit"|"scroll"|"hide"|"dismiss"}
    GET  /handoff/config?profile=xxx   讀 advanced.payment_handoff（缺的欄位補預設值）
    POST /handoff/config?profile=xxx   只更新 advanced.payment_handoff 這一塊（其他設定不動）

settings.py 在建立 Application 後把需要的函式塞進 app.handoff_helpers，避免循環 import。

⚠️ 安全：與既有 /run /load /save 一樣「沒有登入驗證」。請只透過 Tailscale 存取，
並用 Windows 防火牆把 server_port 限定給 Tailscale 網段（100.64.0.0/10），不要對外開放。
"""

import json
import os
import time

import tornado.web

import payment_handoff
import util


ALLOWED_COMMANDS = ("show", "refit", "scroll", "hide", "dismiss")

# 允許從面板修改的欄位與型別
CONFIG_FIELD_TYPES = {
    "enable": bool,
    "start_hidden": bool,
    "hide_method": str,
    "window_mode": str,
    "phone_width": int,
    "phone_height": int,
    "scroll_to_pay": bool,
    "extra_selectors": str,
    "remote_link": str,
}
CONFIG_ENUMS = {
    "hide_method": ("minimize", "offscreen"),
    "window_mode": ("phone", "maximize"),
}


class _BaseHandoffHandler(tornado.web.RequestHandler):
    def set_default_headers(self):
        self.set_header("Cache-Control", "no-cache, no-store, must-revalidate")

    def _helpers(self):
        return self.application.handoff_helpers

    def _profile(self):
        profile_name = self.get_query_argument("profile", "")
        if profile_name and not self._helpers()["is_valid_profile_name"](profile_name):
            self.set_status(400)
            self.write({"error": "invalid profile name"})
            return None
        return profile_name


class HandoffStatusHandler(_BaseHandoffHandler):
    def get(self):
        profile_name = self._profile()
        if profile_name is None:
            return
        h = self._helpers()
        instance = h["get_instance_status"](profile_name)
        handoff = {}
        state_path = h["get_instance_state_filepath"](profile_name, payment_handoff.CONST_HANDOFF_STATE_FILE)
        if os.path.exists(state_path):
            try:
                with open(state_path, "r", encoding="utf-8") as f:
                    handoff = json.load(f)
            except Exception:
                handoff = {}
        _, config_dict = h["load_json"](profile_name)
        cfg = payment_handoff.get_handoff_config(config_dict)

        # 綜合狀態：沒有 heartbeat = 已停止；否則以引擎回報為準
        if not instance.get("alive"):
            overall = payment_handoff.STATE_STOPPED
        elif instance.get("paused"):
            overall = payment_handoff.STATE_PAUSED
        else:
            overall = handoff.get("state") or payment_handoff.STATE_RUNNING
        if instance.get("alive") and handoff.get("state") == payment_handoff.STATE_CHECKOUT:
            overall = payment_handoff.STATE_CHECKOUT   # 待付款最優先顯示

        self.write({
            "profile": profile_name or "default",
            "overall": overall,
            "instance": instance,
            "handoff": handoff,
            "handoff_enabled": bool(cfg.get("enable")),
            "headless": bool(config_dict.get("advanced", {}).get("headless", False)),
            "remote_link": cfg.get("remote_link", ""),
            "server_time": int(time.time()),
        })


class HandoffCommandHandler(_BaseHandoffHandler):
    def post(self):
        profile_name = self._profile()
        if profile_name is None:
            return
        try:
            body = json.loads(self.request.body or b"{}")
            cmd = str(body.get("cmd", ""))
        except Exception:
            cmd = ""
        if cmd not in ALLOWED_COMMANDS:
            self.set_status(400)
            self.write({"ok": False, "error": "unknown command"})
            return
        h = self._helpers()
        cmd_path = h["get_instance_state_filepath"](profile_name, payment_handoff.CONST_HANDOFF_CMD_FILE)
        try:
            os.makedirs(os.path.dirname(cmd_path), exist_ok=True)
            with open(cmd_path, "w", encoding="utf-8") as f:
                json.dump({"cmd": cmd, "ts": int(time.time())}, f)
        except Exception as exc:
            self.set_status(500)
            self.write({"ok": False, "error": str(exc)})
            return
        self.write({"ok": True, "cmd": cmd})


class HandoffConfigHandler(_BaseHandoffHandler):
    def get(self):
        profile_name = self._profile()
        if profile_name is None:
            return
        _, config_dict = self._helpers()["load_json"](profile_name)
        self.write({
            "payment_handoff": payment_handoff.get_handoff_config(config_dict),
            "headless": bool(config_dict.get("advanced", {}).get("headless", False)),
        })

    def post(self):
        profile_name = self._profile()
        if profile_name is None:
            return
        try:
            body = json.loads(self.request.body or b"{}")
        except Exception:
            self.set_status(400)
            self.write({"ok": False, "error": "wrong json format"})
            return
        h = self._helpers()
        config_filepath, config_dict = h["load_json"](profile_name)
        current = payment_handoff.get_handoff_config(config_dict)
        for key, typ in CONFIG_FIELD_TYPES.items():
            if key not in body:
                continue
            try:
                value = typ(body[key])
            except Exception:
                continue
            if key in CONFIG_ENUMS and value not in CONFIG_ENUMS[key]:
                continue
            if typ is int and value < 0:
                continue
            current[key] = value
        config_dict.setdefault("advanced", {})["payment_handoff"] = current
        # 面板可順便切換 headless（隱藏常駐需要 headless=false）
        if "headless" in body:
            config_dict["advanced"]["headless"] = bool(body["headless"])
        os.makedirs(os.path.dirname(config_filepath), exist_ok=True)
        util.save_json(config_dict, config_filepath)
        self.write({"ok": True, "payment_handoff": current,
                    "headless": bool(config_dict["advanced"].get("headless", False))})


def get_routes():
    return [
        ("/handoff/status", HandoffStatusHandler),
        ("/handoff/command", HandoffCommandHandler),
        ("/handoff/config", HandoffConfigHandler),
    ]
