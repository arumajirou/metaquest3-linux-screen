"""Audit owned encoder processes only; no attachment to existing VR or AI."""
import os
import re
import stat
from pathlib import Path

def ancestry(pid, root):
    seen=set()
    while pid>1 and pid not in seen:
        if pid==root:
            return True
        seen.add(pid)
        try:
            pid=int(Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()[1])
        except (OSError,ValueError,IndexError):
            return False
    return False

def command(out,index,args):
    return ["/usr/bin/bwrap","--die-with-parent","--bind","/","/","--dev","/dev",
            "--proc","/proc","--bind","/dev/shm","/dev/shm","--dir","/dev/dri",
            "--dev-bind","/dev/dri/renderD129","/dev/dri/renderD129",
            "--setenv","LIBVA_DRIVER_NAME","radeonsi","--setenv","GST_REGISTRY",
            str(out/f"registry-{index}.bin"),"--unsetenv","CUDA_VISIBLE_DEVICES",
            "/usr/bin/strace","-f","-qq","-yy","-s","0","-e",
            "trace=open,openat,openat2,recvmsg,recvmmsg,dup,dup2,dup3,fcntl,ioctl,close",
            "-o",str(out/f"encoder-{index}.strace"),*args]

def inspect(trace):
    # Includes annotated FD arguments and SCM_RIGHTS, not just open returns.
    chars=re.findall(r"(/dev/[^<>]+)<char\\s+(\\d+):(\\d+)>>",trace)
    devices=sorted({(p,int(a),int(b)) for p,a,b in chars if int(a)==226 or p.startswith("/dev/nvidia")})
    unexpected=[d for d in devices if d!=("/dev/dri/renderD129",226,129)]
    # Refuse unclassified NVIDIA FD annotations, including received FDs.
    unknown=[line for line in trace.splitlines() if re.search(r"\\d+<(/dev/nvidia|/dev/dri/renderD128|/dev/dri/card1)",line)]
    return dict(devices=devices,unexpected=unexpected,nvidia_fd_records=len(unknown),
                scm_rights_records=trace.count("SCM_RIGHTS"),
                dmabuf_records=trace.lower().count("dmabuf")+trace.lower().count("dma_buf"),
                passed=("/dev/dri/renderD129",226,129) in devices and not unexpected and not unknown)

def inspect_own_fds():
    gpu=[]
    for entry in Path("/proc/self/fd").iterdir():
        try:
            st=entry.stat()
        except FileNotFoundError:
            continue
        if not stat.S_ISCHR(st.st_mode):
            continue
        major,minor=os.major(st.st_rdev),os.minor(st.st_rdev)
        path=os.readlink(entry)
        if major==226 or path.startswith("/dev/nvidia"):
            gpu.append((path,major,minor))
    if any((a,b)!=(226,129) for _,a,b in gpu):
        raise RuntimeError("unexpected GPU fd")
    return gpu
