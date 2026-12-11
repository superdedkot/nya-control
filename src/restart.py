"""One-shot UAC relaunch of the plugin's Windows host, never a startup change."""
import base64
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path

from .native import bind


class ShellExecuteInfo(C.Structure):
    _fields_ = [('cbSize', W.DWORD), ('fMask', W.ULONG), ('hwnd', W.HWND),
                ('lpVerb', W.LPCWSTR), ('lpFile', W.LPCWSTR), ('lpParameters', W.LPCWSTR),
                ('lpDirectory', W.LPCWSTR), ('nShow', C.c_int), ('hInstApp', W.HINSTANCE),
                ('lpIDList', C.c_void_p), ('lpClass', W.LPCWSTR), ('hkeyClass', W.HKEY),
                ('dwHotKey', W.DWORD), ('hIconOrMonitor', W.HANDLE), ('hProcess', W.HANDLE)]


def host_identity():
    kernel = C.WinDLL('kernel32', use_last_error=True)
    parent = os.getppid()
    # Windows venv redirectors can add one Python process between us and Astra.
    open_process = bind(kernel, 'OpenProcess', W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
    close = bind(kernel, 'CloseHandle', W.BOOL, W.HANDLE)
    query = bind(kernel, 'QueryFullProcessImageNameW', W.BOOL, W.HANDLE, W.DWORD,
                 W.LPWSTR, C.POINTER(W.DWORD))
    times = bind(kernel, 'GetProcessTimes', W.BOOL, W.HANDLE, *([C.POINTER(W.FILETIME)] * 4))
    # NtQueryInformationProcess gives the parent PID of a held process handle.
    ntdll = C.WinDLL('ntdll')
    info = bind(ntdll, 'NtQueryInformationProcess', C.c_long, W.HANDLE, W.DWORD,
                C.c_void_p, W.ULONG, C.c_void_p)
    latest = None
    for depth in range(2):
        handle = open_process(0x1000, False, parent)
        if not handle:
            break
        try:
            size = W.DWORD(32768)
            path = C.create_unicode_buffer(size.value)
            created, exited, kernel_time, user_time = (W.FILETIME() for _ in range(4))
            if not query(handle, 0, path, C.byref(size)) or not times(
                    handle, C.byref(created), C.byref(exited), C.byref(kernel_time), C.byref(user_time)):
                break
            stamp = (created.dwHighDateTime << 32) | created.dwLowDateTime
            if latest is not None and stamp >= latest:
                break  # reused PID, not a real ancestor
            latest = stamp
            name = Path(path.value).name.casefold()
            if name == 'astra.exe':
                return parent, stamp
            if depth == 0 and name in {'python.exe', 'pythonw.exe'}:
                basic = (C.c_size_t * 6)()
                if info(handle, 0, basic, C.sizeof(basic), None) != 0:
                    break
                parent = basic[5]
            else:
                break
        finally:
            close(handle)
    raise RuntimeError('Не удалось определить запустивший плагин процесс Astra.')


def launcher_script(pid, stamp):
    # Only integer identity fields are interpolated; no UI arguments or paths enter the script.
    return f'$targetId = {int(pid)}\n$targetTime = {int(stamp)}L\n' + r'''
$ErrorActionPreference = 'Stop'
try {
    $target = [Diagnostics.Process]::GetProcessById($targetId)
    $null = $target.Handle
    if ($target.ProcessName -ine 'Astra' -or $target.StartTime.ToFileTimeUtc() -ne $targetTime) {
        throw 'Astra is no longer running in the expected process.'
    }
    $owner = Invoke-CimMethod -InputObject (Get-CimInstance Win32_Process -Filter "ProcessId=$targetId") -MethodName GetOwnerSid
    if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne [Security.Principal.WindowsIdentity]::GetCurrent().User.Value) {
        throw 'Use the same Windows account to approve the restart.'
    }
    $exe = $target.MainModule.FileName
    if ([IO.Path]::GetFileName($exe) -ine 'Astra.exe' -or -not [IO.File]::Exists($exe)) {
        throw 'The original Astra executable was not found.'
    }
    if (-not $target.HasExited) {
        if (-not ($target.CloseMainWindow() -and $target.WaitForExit(5000))) {
            if (-not $target.HasExited) { $target.Kill() }
        }
        if (-not $target.WaitForExit(10000)) { throw 'The old Astra did not exit.' }
    }
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = $exe
    $start.WorkingDirectory = [IO.Path]::GetDirectoryName($exe)
    $start.UseShellExecute = $false
    $null = [Diagnostics.Process]::Start($start)
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    [void][Windows.Forms.MessageBox]::Show($_.Exception.Message, 'Nya Control — Astra restart')
}
'''


def restart_as_admin():
    if os.name != 'nt':
        raise RuntimeError('Перезапуск с повышением доступен только в Windows.')
    pid, stamp = host_identity()
    kernel = C.WinDLL('kernel32', use_last_error=True)
    system_directory = bind(kernel, 'GetSystemDirectoryW', W.UINT, W.LPWSTR, W.UINT)
    buffer = C.create_unicode_buffer(32768)
    if not 0 < system_directory(buffer, len(buffer)) < len(buffer):
        raise RuntimeError('Не удалось определить системную папку Windows.')
    system = Path(buffer.value)
    powershell = system / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    command = base64.b64encode(launcher_script(pid, stamp).encode('utf-16le')).decode('ascii')
    shell = C.WinDLL('shell32', use_last_error=True)
    execute = bind(shell, 'ShellExecuteExW', W.BOOL, C.POINTER(ShellExecuteInfo))
    request = ShellExecuteInfo(cbSize=C.sizeof(ShellExecuteInfo), fMask=0x500,
                               lpVerb='runas', lpFile=str(powershell),
                               lpParameters='-NoProfile -NonInteractive -WindowStyle Hidden -EncodedCommand ' + command,
                               lpDirectory=str(system), nShow=0)
    if not execute(C.byref(request)):
        error = C.get_last_error()
        if error == 1223:
            return {'accepted': False}
        raise RuntimeError(f'Windows не смогла запустить перезапуск Astra (код {error}).')
    return {'accepted': True}