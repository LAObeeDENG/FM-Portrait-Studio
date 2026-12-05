"""Follow the launching game's process without killing unrelated local services."""

import os
import threading


def watch_owner(server, owner_pid):
    if owner_pid <= 0 or owner_pid == os.getpid():
        raise ValueError('辅助组件需要有效的游戏进程编号。')
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x00100000, False, owner_pid)  # SYNCHRONIZE, not terminate permission.
        if not handle:
            raise OSError('无法观察游戏进程，请从游戏重新打开面板。')

        def wait():
            try:
                if kernel.WaitForSingleObject(handle, 0xFFFFFFFF) == 0:
                    server.owner_exited()
            finally:
                kernel.CloseHandle(handle)
    else:
        def wait():
            import time
            while True:
                try:
                    os.kill(owner_pid, 0)
                except ProcessLookupError:
                    server.owner_exited()
                    return
                time.sleep(2)
    threading.Thread(target=wait, daemon=True, name='portrait-owner').start()
