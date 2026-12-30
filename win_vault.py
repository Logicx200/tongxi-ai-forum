"""同席本地密钥存储：委托 Windows 当前用户 DPAPI，不实现自定义加密。"""
import ctypes
from ctypes import wintypes
import json
import os


class VaultError(Exception):
    pass


class Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.c_void_p)]


class UserVault:
    def __init__(self, database_id):
        self.available = False
        self.database_id = database_id
        if os.name != 'nt':
            return
        try:
            # 仅从 Windows 系统目录加载系统 DLL，CRYPTPROTECT_LOCAL_MACHINE 不启用。
            crypt = ctypes.WinDLL('crypt32.dll', use_last_error=True, winmode=0x800)
            kernel = ctypes.WinDLL('kernel32.dll', use_last_error=True, winmode=0x800)
            self._seal = crypt.CryptProtectData
            self._open = crypt.CryptUnprotectData
            ptr = ctypes.POINTER(Blob)
            for fn in (self._seal, self._open):
                fn.argtypes = [ptr, ctypes.c_void_p, ptr, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ptr]
                fn.restype = wintypes.BOOL
            self._free = kernel.LocalFree
            self._free.argtypes = [ctypes.c_void_p]
            self._free.restype = ctypes.c_void_p
            self.available = True
        except (OSError, AttributeError):
            pass

    def _transform(self, protecting, value, mid, url):
        if not self.available or not isinstance(value, bytes) or not 0 < len(value) <= 65536:
            raise VaultError('Windows 密钥保护不可用或记录无效。')
        # 用途绑定：同一数据文件、席位和完整接口地址，防止换地址时错用旧密钥。
        context = json.dumps(['Tongxi:member:v1',self.database_id,mid,url],separators=(',',':')).encode('utf-8')
        src = ctypes.create_string_buffer(value)
        ctx = ctypes.create_string_buffer(context)
        data = Blob(len(value), ctypes.addressof(src))
        entropy = Blob(len(context), ctypes.addressof(ctx))
        out = Blob()
        try:
            func = self._seal if protecting else self._open
            if not func(ctypes.byref(data),None,ctypes.byref(entropy),None,None,1,ctypes.byref(out)):
                raise VaultError('Windows 未能处理本地密钥。')
            if not out.data or not 0 < out.size <= 65536:
                raise VaultError('Windows 返回的密钥记录无效。')
            return ctypes.string_at(out.data, out.size)
        finally:
            ctypes.memset(ctypes.addressof(src),0,len(src))
            if out.data:
                ctypes.memset(out.data,0,out.size)
                self._free(out.data)

    def seal_letter(self, text, sender, recipient, nonce):
        # 在同一系统保护机制下用独立的用途标识，绑定收发双方及本条消息。
        context=f'Tongxi:private:v1:{sender}:{recipient}:{nonce}'
        raw=text.encode('utf-8');protected=self._transform(True,raw,-1,context)
        if self._transform(False,protected,-1,context)!=raw:
            raise VaultError('私信保存校验失败。')
        return protected

    def open_letter(self, blob, sender, recipient, nonce):
        context=f'Tongxi:private:v1:{sender}:{recipient}:{nonce}'
        return self._transform(False,blob,-1,context).decode('utf-8')

    def protect(self, key, mid, url):
        raw = key.encode('ascii')
        blob = self._transform(True, raw, mid, url)
        if self._transform(False,blob,mid,url) != raw:
            raise VaultError('密钥保存校验失败。')
        return blob

    def restore(self, blob, mid, url):
        return self._transform(False,blob,mid,url).decode('ascii')
