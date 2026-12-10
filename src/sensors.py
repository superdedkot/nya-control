"""Read temperatures via installed NVIDIA NVML and optional existing WMI provider."""
import ctypes as C
import json
import os
from pathlib import Path
import subprocess
import time

from .native import bind


class Sensors:
    def __init__(self):
        self.nvml = None
        self.gpu_error = ''
        self.provider = None
        self.cpu = []
        self.next_cpu = 0
        self.cpu_status = 'Нет доступного датчика CPU. Нужен запущенный LibreHardwareMonitor/OpenHardwareMonitor с WMI.'
        try:
            self.nvml = C.WinDLL('nvml.dll')
            init = bind(self.nvml, 'nvmlInit_v2', C.c_int)
            if init():
                raise RuntimeError('NVML: не удалось подключиться к драйверу')
            self.count = bind(self.nvml, 'nvmlDeviceGetCount_v2', C.c_int, C.POINTER(C.c_uint))
            self.handle = bind(self.nvml, 'nvmlDeviceGetHandleByIndex_v2', C.c_int, C.c_uint, C.POINTER(C.c_void_p))
            self.name = bind(self.nvml, 'nvmlDeviceGetName', C.c_int, C.c_void_p, C.c_void_p, C.c_uint)
            self.temperature = bind(self.nvml, 'nvmlDeviceGetTemperature', C.c_int, C.c_void_p, C.c_uint, C.POINTER(C.c_uint))
            self.clock = bind(self.nvml, 'nvmlDeviceGetClockInfo', C.c_int, C.c_void_p, C.c_uint, C.POINTER(C.c_uint))
            self.power = bind(self.nvml, 'nvmlDeviceGetPowerUsage', C.c_int, C.c_void_p, C.POINTER(C.c_uint))
        except (OSError, AttributeError, RuntimeError) as exc:
            self.gpu_error = str(exc)
            self.nvml = None

    def cpu_read(self):
        # Discover once; retry missing providers only once per minute.
        now = time.monotonic()
        if now < self.next_cpu:
            return
        self.next_cpu = now + (5 if self.provider else 60)
        shell = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe')
        script = """[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);
$ErrorActionPreference='Stop'; $out=@();
foreach($ns in @('root/LibreHardwareMonitor','root/OpenHardwareMonitor')) {
 try { $s=@(Get-CimInstance -Namespace $ns -ClassName Sensor -OperationTimeoutSec 2 |
 Where-Object { $_.SensorType -eq 'Temperature' -and $_.Identifier -match '(intelcpu|amdcpu)' } |
 ForEach-Object { @{name=$_.Name; value=$_.Value; source=$ns} });
 if($s.Count -gt 0) { $out=$s; break } } catch {}
}; ConvertTo-Json -InputObject @($out) -Compress
"""
        try:
            result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', script],
                                    capture_output=True, timeout=7, creationflags=subprocess.CREATE_NO_WINDOW)
            rows = json.loads(result.stdout.decode('utf-8-sig')) if result.returncode == 0 else []
            self.cpu = [row for row in rows if isinstance(row.get('value'), (int, float)) and -20 < row['value'] < 130]
            self.provider = self.cpu[0]['source'] if self.cpu else None
            self.cpu_status = '' if self.cpu else 'Температура CPU недоступна: запустите LibreHardwareMonitor/OpenHardwareMonitor с WMI.'
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            self.cpu = []
            self.cpu_status = f'Датчики CPU недоступны: {exc}'

    def read(self):
        self.cpu_read()
        gpu = {}
        gpu_metrics = {}
        if self.nvml:
            count = C.c_uint()
            if self.count(C.byref(count)) == 0:
                for index in range(min(count.value, 32)):
                    handle, value = C.c_void_p(), C.c_uint()
                    name = C.create_string_buffer(128)
                    if self.handle(index, C.byref(handle)) == 0 and self.name(handle, name, len(name)) == 0:
                        key = name.value.decode('utf-8', errors='replace')
                        metrics = {}
                        for field, function, arguments, divisor in [
                            ('graphicsMHz', self.clock, [0], 1), ('memoryMHz', self.clock, [2], 1),
                            ('powerWatts', self.power, [], 1000)]:
                            value = C.c_uint()
                            code = function(handle, *arguments, C.byref(value))
                            metrics[field] = value.value/divisor if code == 0 else None
                        gpu_metrics[key] = metrics if key not in gpu_metrics else {}
                        if self.temperature(handle, 0, C.byref(value)) == 0:
                            key = name.value.decode('utf-8', errors='replace')
                            # Never assign a temperature by name if identical models are ambiguous.
                            gpu[key] = value.value if key not in gpu else None
        return dict(cpu=self.cpu, cpuStatus=self.cpu_status, gpu=gpu, gpuMetrics=gpu_metrics,
                    at=time.time(), gpuStatus=self.gpu_error)

    def close(self):
        if self.nvml:
            bind(self.nvml, 'nvmlShutdown', C.c_int)()