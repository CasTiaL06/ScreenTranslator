"""Secure secret storage. Windows Credential Manager via ctypes; keyring elsewhere if installed."""
from __future__ import annotations

import sys
from typing import Protocol

SERVICE = "ScreenTranslator"


class SecretStore(Protocol):
    name: str
    available: bool

    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str) -> bool: ...
    def delete(self, key: str) -> bool: ...


class MemoryStore:
    """Non-persistent store, used by tests."""
    name = "memory"
    available = True

    def __init__(self) -> None:
        self._d: dict[str, str] = {}

    def get(self, key): return self._d.get(key)
    def set(self, key, value): self._d[key] = value; return True
    def delete(self, key): self._d.pop(key, None); return True


class NullStore:
    name = "none"
    available = False

    def get(self, key): return None
    def set(self, key, value): return False
    def delete(self, key): return False


class WindowsCredentialStore:
    """Generic credentials in Windows Credential Manager (per-user, DPAPI-protected by the OS).

    NOTE: written against the documented advapi32 API; it can only run on Windows.
    """
    name = "windows-credential-manager"
    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2

    def __init__(self) -> None:
        self.available = sys.platform == "win32"
        if self.available:
            try:
                self._setup()
            except Exception:
                self.available = False

    def _setup(self) -> None:
        import ctypes
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        class CREDENTIALW(ctypes.Structure):
            _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                        ("LastWritten", FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                        ("UserName", wintypes.LPWSTR)]

        self._ct, self._CRED = ctypes, CREDENTIALW
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        adv.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
        adv.CredWriteW.restype = wintypes.BOOL
        adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
        adv.CredReadW.restype = wintypes.BOOL
        adv.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        adv.CredDeleteW.restype = wintypes.BOOL
        adv.CredFree.argtypes = [ctypes.c_void_p]
        self._adv = adv

    @staticmethod
    def _target(key: str) -> str:
        return f"{SERVICE}/{key}"

    def get(self, key: str) -> str | None:
        if not self.available:
            return None
        ct = self._ct
        ptr = ct.POINTER(self._CRED)()
        if not self._adv.CredReadW(self._target(key), self.CRED_TYPE_GENERIC, 0, ct.byref(ptr)):
            return None
        try:
            cred = ptr.contents
            raw = ct.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            return raw.decode("utf-16-le")
        except Exception:
            return None
        finally:
            self._adv.CredFree(ptr)

    def set(self, key: str, value: str) -> bool:
        if not self.available:
            return False
        ct = self._ct
        blob = value.encode("utf-16-le")
        buf = (ct.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = self._CRED()
        cred.Type = self.CRED_TYPE_GENERIC
        cred.TargetName = self._target(key)
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ct.cast(buf, ct.POINTER(ct.c_ubyte))
        cred.Persist = self.CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = SERVICE
        return bool(self._adv.CredWriteW(ct.byref(cred), 0))

    def delete(self, key: str) -> bool:
        if not self.available:
            return False
        return bool(self._adv.CredDeleteW(self._target(key), self.CRED_TYPE_GENERIC, 0))


class KeyringStore:
    """Fallback for non-Windows development machines when `keyring` is installed."""
    name = "keyring"

    def __init__(self) -> None:
        try:
            import keyring
            from keyring.backends import fail
            self._kr = keyring
            self.available = not isinstance(keyring.get_keyring(), fail.Keyring)
        except Exception:
            self._kr = None
            self.available = False

    def get(self, key):
        try: return self._kr.get_password(SERVICE, key) if self.available else None
        except Exception: return None

    def set(self, key, value):
        try:
            if not self.available: return False
            self._kr.set_password(SERVICE, key, value); return True
        except Exception: return False

    def delete(self, key):
        try:
            if not self.available: return False
            self._kr.delete_password(SERVICE, key); return True
        except Exception: return False


def default_store() -> SecretStore:
    if sys.platform == "win32":
        store = WindowsCredentialStore()
        if store.available:
            return store
    kr = KeyringStore()
    return kr if kr.available else NullStore()
