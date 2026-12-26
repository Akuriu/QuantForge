"""Measure Linux process costs for bounded release workloads, after building."""
import json
import os
from pathlib import Path
import statistics
import subprocess
import time

binary = Path("target/release/quantforge")
print(subprocess.check_output(["rustc", "--version"], text=True).strip())
print(next(s for s in Path("/proc/cpuinfo").read_text().splitlines() if s.startswith("model name")))
print(os.uname().release, "release", binary.stat().st_size, "bytes")
print("One warm-up and seven process starts per case. Output goes to /dev/null.")
for args in (["demo", "--json"], ["research", "--json"],
             ["replay", "fixtures/fx03.jsonl", "--format", "market"]):
    samples = []
    for repeat in range(8):
        start = time.perf_counter_ns()
        with subprocess.Popen([binary, "--offline", *args], stdout=subprocess.DEVNULL) as child:
            _, status, usage = os.wait4(child.pid, 0)
            wall = (time.perf_counter_ns() - start) / 1e6
            child.returncode = os.waitstatus_to_exitcode(status)
            if child.returncode:
                raise RuntimeError(args)
        if repeat:
            samples.append((wall, 1000 * (usage.ru_utime + usage.ru_stime), usage.ru_maxrss))
    elapsed, cpu, memory = zip(*samples)
    print(json.dumps(dict(command=args, median_ms=statistics.median(elapsed),
                          median_cpu_ms=statistics.median(cpu), max_ms=max(elapsed),
                          peak_rss_kib=max(memory))))
