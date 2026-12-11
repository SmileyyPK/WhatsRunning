"""Fake samples and processes for tests (no real system calls)."""

from whatsrunning.collect.gpu import GpuAdapter, GpuReading
from whatsrunning.collect.procs import ProcInfo
from whatsrunning.collect.system import Disk, Interface, SystemSample

GB = 1024 ** 3


def proc(pid=100, name="app", app=None, cpu=0.0, memory=100 * 1024 ** 2, gpu=0.0, started=1000.0, read=0.0,
         write=0.0):
    return ProcInfo(pid=pid, name=name, app=app or name, user="me", cpu=cpu, memory=memory, threads=4,
                    read_rate=read, write_rate=write, gpu=gpu, vram=None, started=started, exe=f"/bin/{name}")


def sample(ts=1000.0, cpu=10.0, ram_used=8 * GB, ram_total=16 * GB, gpu=20.0, vram=1 * GB, vram_total=None,
           disk_percent=50.0, disk_read=0.0, disk_write=0.0, net_up=0.0, net_down=0.0):
    adapters = [] if gpu is None else [GpuAdapter("Test GPU", util=gpu, mem_used=vram, mem_total=vram_total,
                                                  shared=vram_total is None)]
    return SystemSample(ts=ts, cpu=cpu, per_core=[cpu] * 4, ram_used=ram_used, ram_total=ram_total, swap_used=0,
                        swap_total=0, disk_read=disk_read, disk_write=disk_write, net_up=net_up, net_down=net_down,
                        disks=[Disk("/", int(disk_percent * GB), 100 * GB)],
                        interfaces=[Interface("en0", net_up, net_down)], gpu=GpuReading(adapters=adapters),
                        process_count=1, uptime=3600)
