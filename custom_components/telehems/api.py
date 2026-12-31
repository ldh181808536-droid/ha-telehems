"""Lightweight client for the TeleHEMS cloud API.

Protocol (reverse engineered from TeleHEMS Android 4.4.5 and verified live):
- Endpoint: https://cn.telehems.com:10011/ (self-signed cert, TLS1.2)
- AES-128-ECB + PKCS7, key b'c4c081c26b4974b0', hex output
- usersLogin: encryptionType=1, jsonParameter=AES_HEX(payload), hmac=""
- Business APIs: encryptionType=3, hmac = HmacMD5(key=pk+uuid, msg=uuid+json+pk)
  and uuid = base_uuid + monotonically increasing counter.
- Responses: {"AESData": hex} (AES_KEY), bare hex (privateKey), or JSON error.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import http.client
import json
import re
import ssl
import threading
import time
import urllib.parse
import uuid as uuid_lib

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

API_HOST = "CN.TELEHEMS.COM"
API_PORT = 10011
AES_KEY = b"c4c081c26b4974b0"
USER_AGENT = "赫马 4.4.6 rv:4.4.6.1 (iPhone; iOS 27.2.1; zh_CN)"
APP_VERSION = "4.4.6"


class TeleHEMSError(Exception):
    """Base TeleHEMS error."""


class TeleHEMSAuthError(TeleHEMSError):
    """Authentication or session error."""


class TeleHEMSApiError(TeleHEMSError):
    """Business / network API error."""


class TeleHEMSOfflineError(TeleHEMSApiError):
    """Remote appliance is offline (device not powered / unreachable)."""


def _pkcs7_pad(data: bytes) -> bytes:
    padder = padding.PKCS7(128).padder()
    return padder.update(data) + padder.finalize()


def _pkcs7_unpad(data: bytes) -> bytes:
    unpadder = padding.PKCS7(128).unpadder()
    return unpadder.update(data) + unpadder.finalize()


def aes_enc_hex(text: str, key: bytes) -> str:
    cipher = Cipher(algorithms.AES(key), modes.ECB())
    enc = cipher.encryptor()
    raw = _pkcs7_pad(text.encode("utf-8"))
    return (enc.update(raw) + enc.finalize()).hex()


def aes_dec_hex(hex_str: str, key: bytes) -> str:
    raw = bytes.fromhex(hex_str.strip())
    cipher = Cipher(algorithms.AES(key), modes.ECB())
    dec = cipher.decryptor()
    plain = _pkcs7_unpad(dec.update(raw) + dec.finalize())
    return plain.decode("utf-8")


def md5_hex(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def normalize_username(username: str) -> str:
    """Match app username format (+86# for bare phone numbers)."""
    u = username.strip()
    if u.isdigit() and len(u) == 11:
        return "+86#" + u
    return u


def normalize_password(password: str) -> str:
    """Allow plain password or pre-hashed 32-char hex MD5."""
    p = password.strip()
    if re.fullmatch(r"[0-9a-fA-F]{32}", p):
        return p.lower()
    return md5_hex(p)


class TeleHEMSClient:
    """Blocking TeleHEMS API client (run via executor jobs in HA)."""

    def __init__(self, username: str, password: str, timeout: int = 15) -> None:
        self.username_raw = username
        self.username = normalize_username(username)
        self.password_md5 = normalize_password(password)
        self.timeout = timeout
        self.base_uuid = uuid_lib.uuid4().hex.upper()
        self._counter = int(time.time()) % 100000
        self._lock = threading.Lock()

        self.user_id: str | None = None
        self.private_key: str | None = None
        self.nick_name: str = ""

    def _next_uuid(self) -> str:
        with self._lock:
            self._counter += 1
            return f"{self.base_uuid}{self._counter}"

    def _http_call(
        self, query: str, http_method: str = "GET", url_params: dict | None = None
    ) -> str:
        ctx = ssl._create_unverified_context()
        conn = http.client.HTTPSConnection(
            API_HOST, API_PORT, context=ctx, timeout=self.timeout
        )
        headers = {
            "Host": f"{API_HOST}:{API_PORT}",
            "User-Agent": USER_AGENT.encode("utf-8"),
            "Accept": "*/*",
            "Accept-Encoding": "gzip",
            "Connection": "close",
        }
        if http_method == "POST":
            body = query
            path = "/"
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Content-Length"] = str(len(body.encode("utf-8")))
        else:
            body = None
            path = "/?" + query
        try:
            conn.request(http_method, path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            return raw.decode("utf-8", errors="replace").strip()
        finally:
            conn.close()

    def _request(
        self,
        method_name: str,
        parameter: dict | None = None,
        enc_type: int = 3,
        http_method: str = "GET",
    ) -> dict:
        payload: dict = {"msgType": "500001", "methodName": method_name}
        if parameter is not None:
            payload["parameter"] = parameter
        jp = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        uuid_c = self._next_uuid()

        if enc_type == 1:
            jp_param = aes_enc_hex(jp, AES_KEY)
            hmac_val = ""
            user_id_param = ""
        else:
            if not self.private_key or not self.user_id:
                raise TeleHEMSAuthError("Session is not authenticated")
            pk = self.private_key
            jp_param = jp
            hmac_val = hmac.new(
                (pk + uuid_c).encode("utf-8"),
                (uuid_c + jp + pk).encode("utf-8"),
                hashlib.md5,
            ).hexdigest()
            user_id_param = self.user_id

        query = (
            f"userId={urllib.parse.quote(user_id_param, safe='')}"
            f"&uuid={uuid_c}"
            f"&encryptionType={enc_type}"
            f"&timeZone=Asia/Shanghai"
            f"&appVersion={APP_VERSION}"
            f"&languageCategory=zh-Hans"
            f"&jsonParameter={urllib.parse.quote(jp_param, safe='')}"
            f"&hmac={hmac_val}"
        )

        last_err: Exception | None = None
        text = ""
        for attempt in range(2):
            try:
                text = self._http_call(query, http_method=http_method)
                break
            except (OSError, http.client.HTTPException) as err:
                last_err = err
                time.sleep(1)
        else:
            raise TeleHEMSApiError(f"Network error calling {method_name}: {last_err}")

        # Decrypt / parse response
        try:
            if text.startswith("{") or text.startswith("["):
                data = json.loads(text)
                if isinstance(data, dict) and "AESData" in data:
                    dec = aes_dec_hex(data["AESData"], AES_KEY)
                    return json.loads(dec)
                if isinstance(data, dict) and data.get("error"):
                    code = str(data.get("error", ""))
                    desc = str(data.get("error_description", ""))
                    if "AUTHENTICATION_FAILED" in code:
                        raise TeleHEMSAuthError(f"{code}: {desc}")
                    raise TeleHEMSApiError(f"{method_name} failed: {code} {desc}")
                return data

            # Bare hex string encrypted with privateKey
            hex_body = text.strip('"').strip()
            pk_bytes = (self.private_key or "").encode("utf-8")
            dec = aes_dec_hex(hex_body, pk_bytes)
            result = json.loads(dec)
            if isinstance(result, dict) and result.get("error"):
                msg = result.get("error_description") or result.get("error")
                if result.get("error") == "ERROR_DEVICE_OFFLINE" or "离线" in str(msg):
                    raise TeleHEMSOfflineError(f"{msg}")
                raise TeleHEMSApiError(f"{method_name} failed: {msg}")
            return result
        except TeleHEMSError:
            raise
        except Exception as err:
            preview = text[:200]
            raise TeleHEMSApiError(
                f"Unexpected response from {method_name}: {preview} ({err})"
            ) from err

    def _business_call(self, method_name: str, parameter: dict | None = None) -> dict:
        try:
            return self._request(method_name, parameter, enc_type=3)
        except TeleHEMSAuthError:
            # Session expired / invalid -> re-login once and retry
            self.login()
            return self._request(method_name, parameter, enc_type=3)

    def login(self) -> dict:
        param = {
            "password": self.password_md5,
            "mobileVersion": "add-14",
            "username": self.username,
            "verifyCodeValue": "",
            "verifyCodeUuid": "",
            "ip": "127.0.0.1",
        }
        res = self._request("usersLogin", param, enc_type=1)
        if not isinstance(res, dict) or res.get("result") != "success" or not res.get("privateKey"):
            msg = (
                res.get("error_description")
                or res.get("message")
                or res.get("result")
                or str(res)[:150]
            ) if isinstance(res, dict) else str(res)[:150]
            raise TeleHEMSAuthError(f"Login failed: {msg}")
        self.user_id = str(res["userId"])
        self.private_key = str(res["privateKey"])
        self.nick_name = str(res.get("nickName") or self.username)
        return res

    def ensure_login(self) -> None:
        if not self.user_id or not self.private_key:
            self.login()

    def get_appliances(self) -> list[dict]:
        self.ensure_login()
        res = self._business_call(
            "usersDataApplianceSyn", {"userId": str(self.user_id)}
        )
        return list(res.get("applianceList") or [])

    def get_appliance_states(self, appliance_ids: list[str]) -> dict[str, dict]:
        if not appliance_ids:
            return {}
        self.ensure_login()
        ids_str = ",".join(appliance_ids) + ","
        res = self._business_call(
            "cacheRunStateQueryDetailInfData", {"applianceId": ids_str}
        )
        out: dict[str, dict] = {}
        for item in res.get("root") or []:
            aid = str(item.get("applianceId") or "")
            if aid:
                out[aid] = item
        return out

    def switch_appliance(self, appliance_id: str, turn_on: bool) -> dict | None:
        self.ensure_login()
        res = self._business_call(
            "ControlElectricalAndRemoteSwitch",
            {"applianceId": appliance_id, "switchState": "1" if turn_on else "0"},
        )
        if isinstance(res, dict):
            if res.get("result") not in (None, "success"):
                raise TeleHEMSApiError(
                    f"Switch command rejected: {res.get('message') or res.get('result')}"
                )
            root = res.get("root")
            if isinstance(root, list) and root and isinstance(root[0], dict):
                return root[0]
        return None

    def get_scenes(self) -> list[dict]:
        self.ensure_login()
        res = self._business_call("usersGetHomeData", None)
        root = res.get("root") or []
        return [
            item for item in root
            if isinstance(item, dict)
            and item.get("homeId") == "sceneMode"
            and item.get("sceneId")
        ]

    def execute_scene(self, scene_id: str) -> dict:
        self.ensure_login()
        try:
            res = self._request(
                "sceneControlNowScence",
                {"sceneId": str(scene_id)},
                enc_type=3,
                http_method="POST",
            )
        except TeleHEMSError:
            res = self._business_call(
                "sceneControlNowScence", {"sceneId": str(scene_id)}
            )
        if isinstance(res, dict) and res.get("result") == "success":
            return res
        if isinstance(res, dict) and (res.get("sceneId") or res.get("lastedExcuteTime")):
            return res
        raise TeleHEMSApiError(f"Scene execution failed: {str(res)[:200]}")
