"""ZCZ 正式收件专用凭据。只操作当前 Mac 用户的默认本地钥匙串。

请以同一登录用户、同一 Python 可执行文件运行接入和自动收件。
重启后需先登录并解锁钥匙串。没有文件、命令行或环境变量后备。
"""
import ctypes as ct
import json
import re
import sys
import threading
from contextlib import contextmanager
from typing import Optional


class VaultError(RuntimeError):
    """只提供固定错误提示，不带凭据或系统响应。"""


_SERVICE = b"invalid.example.handoff.crm.ycloud.receive.v1"
_CONFIG = b"webhook"
_ROUTE = b"relay"
_NOT_FOUND = -25300
_LIMIT = 4096
_LOCK = threading.RLock()
_ORIGIN = re.compile(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+chatgpt\.site")
_HEX = re.compile("[0-9a-f]{64}")
_INVALID = "接收配置格式不正确，请重新核验。"
_UNAVAILABLE = "本机钥匙串不可用，请检查登录用户、解锁状态和访问权限。"


def _validate(slot, value):
    keys = ({"endpoint_id", "secret", "waba_id", "phone_number_id"}
            if slot == _CONFIG else {"origin", "route_key", "hook"})
    if (slot not in (_CONFIG, _ROUTE) or type(value) is not dict or set(value) != keys
            or not all(type(v) is str and 0 < len(v) <= _LIMIT
                       and v.isprintable() and v == v.strip() for v in value.values())):
        raise VaultError(_INVALID)
    if slot == _ROUTE and not (
            _ORIGIN.fullmatch(value["origin"]) and len(value["origin"]) <= 8 + 253
            and _HEX.fullmatch(value["route_key"]) and _HEX.fullmatch(value["hook"])):
        raise VaultError(_INVALID)
    return value


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise VaultError(_INVALID)
    return obj


def _check(status):
    if status:
        raise VaultError(_UNAVAILABLE)


class _Keychain:
    """macOS 文件钥匙串，精确匹配 service + account，不枚举凭据。"""

    def __init__(self):
        if sys.platform != "darwin":
            raise VaultError(_UNAVAILABLE)
        sec = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
        cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        ref, size, flag = ct.c_void_p, ct.c_uint32, ct.c_ubyte
        ptr = ct.POINTER
        address = (ref, size, ct.c_char_p, size, ct.c_char_p)

        def bind(name, *args):
            fn = getattr(sec, name)
            fn.argtypes, fn.restype = args, ct.c_int32
            return fn

        self.get_ui = bind("SecKeychainGetUserInteractionAllowed", ptr(flag))
        self.set_ui = bind("SecKeychainSetUserInteractionAllowed", flag)
        self.default = bind("SecKeychainCopyDefault", ptr(ref))
        self.find = bind("SecKeychainFindGenericPassword", *address, ptr(size), ptr(ref), ptr(ref))
        self.add = bind("SecKeychainAddGenericPassword", *address, size, ct.c_char_p, ptr(ref))
        self.update = bind("SecKeychainItemModifyAttributesAndData", ref, ref, size, ct.c_char_p)
        self.free = bind("SecKeychainItemFreeContent", ref, ref)
        self.release = cf.CFRelease
        self.release.argtypes, self.release.restype = (ref,), None

    @contextmanager
    def session(self):
        # 禁止后台弹出授权窗口。交互标志是进程级的，需要串行并恢复原值。
        allowed, chain = ct.c_ubyte(), ct.c_void_p()
        _check(self.get_ui(ct.byref(allowed)))
        _check(self.set_ui(0))
        try:
            _check(self.default(ct.byref(chain)))
            if not chain.value:
                raise VaultError(_UNAVAILABLE)
            yield chain
        finally:
            try:
                if chain.value:
                    self.release(chain)
            finally:
                _check(self.set_ui(allowed.value))

    def access(self, slot, data):
        with self.session() as chain:
            address = (chain, len(_SERVICE), _SERVICE, len(slot), slot)
            if data is None:
                size, raw = ct.c_uint32(), ct.c_void_p()
                status = self.find(*address, ct.byref(size), ct.byref(raw), None)
                if status == _NOT_FOUND:
                    return None
                _check(status)
                try:
                    if not raw.value or not 0 < size.value <= _LIMIT:
                        raise VaultError(_INVALID)
                    return ct.string_at(raw, size.value)
                finally:
                    if raw.value:
                        _check(self.free(None, raw))
            # 更新只取精确匹配的条目引用，不取旧内容。失败时不删除、不重建。
            item = ct.c_void_p()
            status = self.find(*address, None, None, ct.byref(item))
            if status == _NOT_FOUND:
                _check(self.add(*address, len(data), data, None))
                return
            _check(status)
            if not item.value:
                raise VaultError(_UNAVAILABLE)
            try:
                _check(self.update(item, None, len(data), data))
            finally:
                self.release(item)


def _access(slot, data=None):
    try:
        with _LOCK:
            return _Keychain().access(slot, data)
    except VaultError:
        raise
    except Exception:
        pass
    raise VaultError(_UNAVAILABLE)


def _save(slot, value):
    if type(value) is not dict:
        raise VaultError(_INVALID)
    obj = _validate(slot, value.copy())
    data = json.dumps(obj, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    if len(data) > _LIMIT:
        raise VaultError(_INVALID)
    _access(slot, data)


def _load(slot):
    data = _access(slot)
    if data is None:
        return None
    try:
        return _validate(slot, json.loads(data.decode("utf-8"), object_pairs_hook=_unique))
    except Exception:
        pass
    raise VaultError(_INVALID)


def save_config(config: dict) -> None:
    """仅保存已核验 webhook 的 secret、endpoint_id、waba_id、phone_number_id。"""
    _save(_CONFIG, config)


def load_config() -> Optional[dict]:
    return _load(_CONFIG)


def save_route(route: dict) -> None:
    """中转 origin、route_key、hook 与 YCloud 接收配置独立轮换。"""
    _save(_ROUTE, route)


def load_route() -> Optional[dict]:
    return _load(_ROUTE)
