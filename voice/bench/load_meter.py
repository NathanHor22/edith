"""Optional machine-wide readings for the Windows/NVIDIA loopback rehearsal."""
import ctypes
import math
import subprocess
import sys
import time
from contextlib import contextmanager
from threading import Thread


def cpu_ticks():
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise ctypes.WinError()
    # GetSystemTimes includes idle time in kernel time.
    return kernel.value + user.value, idle.value


def summarize(samples):
    if len(samples) < 2:
        raise ValueError("need two readings at least a second apart")
    busy = total = energy = gpu_seconds = 0
    peaks = [0.0, 0.0, 0.0]
    for prev, row in zip(samples, samples[1:]):
        elapsed, ticks, idle = (row[i] - prev[i] for i in range(3))
        if not 0 < elapsed <= 3 or ticks <= 0 or not 0 <= idle <= ticks:
            raise ValueError("inconsistent system samples")
        total += ticks
        busy += ticks - idle
        gpu_seconds += row[3] * elapsed
        energy += (prev[4] + row[4]) * 0.5 * elapsed
        peaks = [max(peaks[0], 100 * (ticks - idle) / ticks),
                 max(peaks[1], row[3]), max(peaks[2], prev[4], row[4])]
    seconds = samples[-1][0] - samples[0][0]
    return seconds, (100 * busy / total, gpu_seconds / seconds, energy / seconds), peaks, energy / 3600


@contextmanager
def measure(index, *, completed=None):
    if sys.platform != "win32" or index < 0:
        raise ValueError("select a physical NVIDIA GPU index on Windows")
    args = ["nvidia-smi.exe", "-i", str(index), "--query-gpu=utilization.gpu,power.draw,temperature.gpu",
            "--format=csv,noheader,nounits", "--loop=1"]
    samples = []
    errors = []

    def collect(pipe):
        try:
            for line in pipe:
                gpu, watts, temperature = map(float, line.split(","))
                if not 0 <= gpu <= 100 or not math.isfinite(watts) or watts < 0:
                    raise ValueError("invalid GPU reading")
                if not math.isfinite(temperature):
                    raise ValueError("invalid GPU temperature")
                samples.append((time.monotonic(), *cpu_ticks(), gpu, watts, temperature))
        except (OSError, ValueError) as error:
            errors.append(error)

    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True) as proc:
        thread = Thread(target=collect, args=(proc.stdout,))
        thread.start()
        try:
            yield
        finally:
            stopped = proc.poll() is not None
            if not stopped:
                proc.terminate()
            proc.wait()
            thread.join()
    if errors or stopped:
        raise RuntimeError("incomplete NVIDIA or Windows load readings") from (errors[0] if errors else None)
    seconds, means, peaks, wh = summarize(samples)
    print(f"System load over {seconds:.2f}s ({len(samples)} readings, mean / sampled peak)")
    for label, mean, peak in zip(("CPU %", "GPU %", "GPU W"), means, peaks):
        print(f"{label} {mean:.2f} / {peak:.2f}")
    print(f"Peak sampled GPU temperature {max(row[5] for row in samples):g} C")
    print(f"Estimated graphics card energy over sampled interval {wh:.3f} Wh")
    if completed:
        print(f"Sampled graphics card energy per completed question {wh * 1000 / completed:.2f} mWh")
