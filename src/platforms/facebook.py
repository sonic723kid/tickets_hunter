#!/usr/bin/env python3
#encoding=utf-8
"""platforms/facebook.py -- Facebook login helper (2 functions; attempt count lives in util)."""

import asyncio
from zendriver import cdp

import util

__all__ = [
    "nodriver_facebook_login",
    "nodriver_facebook_main",
]


async def nodriver_facebook_login(tab, facebook_account, facebook_password):
    if tab:
        # The main loop calls this on every pass while the URL is login.php. A
        # refused login (wrong password, checkpoint) lands on login.php again, so
        # without a limit the form is typed into and submitted over and over.
        if util.login_attempt_blocked("FACEBOOK", facebook_account, min_interval=5.0):
            return
        try:
            account = await tab.query_selector("#email")
            if account:
                # The account may be an e-mail address or a mobile number. Clear the
                # field first so a second pass cannot append to an earlier entry.
                await account.clear_input()
                await account.send_keys(facebook_account)
            else:
                print("[FACEBOOK] account input not found")

            password = await tab.query_selector("#pass")
            if password:
                await password.clear_input()
                await password.send_keys(facebook_password)
                await tab.send(cdp.input_.dispatch_key_event("keyDown", code="Enter", key="Enter", text="\r", windows_virtual_key_code=13))
                await tab.send(cdp.input_.dispatch_key_event("keyUp", code="Enter", key="Enter", text="\r", windows_virtual_key_code=13))
                util.login_attempt_record("FACEBOOK", facebook_account, max_attempts=3)
                await asyncio.sleep(2)
            else:
                print("[FACEBOOK] password input not found")
        except Exception as e:
            print(f"[FACEBOOK] send_keys fail: {e}")
            pass


async def nodriver_facebook_main(tab, config_dict):
    facebook_account = config_dict["accounts"]["facebook_account"].strip()
    facebook_password = config_dict["accounts"]["facebook_password"].strip()
    if len(facebook_account) > 4:
        await nodriver_facebook_login(tab, facebook_account, facebook_password)
