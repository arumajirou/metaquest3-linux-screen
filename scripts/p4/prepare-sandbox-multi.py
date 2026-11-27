"""Create a run-local derivative; never modify the imported baseline."""
import ast
import sys
from pathlib import Path

out = Path(sys.argv[1])
source = out / "controller.py"
text = source.read_text()
marker = "def interrupted(sig, frame):"
assert text.count(marker) == 1
helper = '''
def concurrent_encode(label, indices, intervals, rates, duration):
    from sandbox_audit import command as sandbox_command, ancestry, inspect
    verify_live(label + "-before")
    barrier = out / f"{label}-barrier.txt"
    patterns, probes, files = {}, {}, []
    results = []
    paths = {}
    gpu = []
    transitions = []
    phase_metrics = []
    try:
        for index, interval in zip(indices, intervals, strict=True):
            client = clients[index]
            assert pipewire_serial(client["node"], pipewire_objects()) == client["serial"]
            path = out / f"{label}-{index}-pattern.log"
            fp = path.open("w")
            files.append(fp)
            proc = subprocess.Popen(
                ["/usr/bin/python3", str(out/"pattern.py"), client["name"]],
                stdout=fp, stderr=subprocess.STDOUT,
                env=os.environ | {"QT_QPA_PLATFORM":"wayland", "QT_QUICK_BACKEND":"software",
                                  "VRP_DAMAGE_MODE":"small","VRP_INTERVAL_MS":str(interval),
                                  "VRP_CONTROL":str(out/f"{label}-{index}-result.json.control.json")})
            patterns[index] = (proc,path)
        deadline = time.monotonic()+15
        while time.monotonic()<deadline:
            failed=[(idx,proc.returncode,str(path)) for idx,(proc,path) in patterns.items() if proc.poll() is not None]
            if failed:
                for idx,rc,path in failed:
                    print("PATTERN_STARTUP_FAILED",idx,rc,Path(path).read_text()[-4000:],flush=True)
                raise RuntimeError("pattern startup failed")
            if all('"status": "PATTERN_READY"' in path.read_text() for _,path in patterns.values()):
                break
            time.sleep(.2)
        else:
            raise TimeoutError("pattern readiness")
        for index,interval in zip(indices,intervals,strict=True):
            client = clients[index]
            mode = f"h265-va-{rates[index-1]}-encode-drm-{interval}"
            path = out/f"{label}-{index}-result.json"
            paths[index] = path
            fp = (out/f"{label}-{index}-probe.log").open("w")
            files.append(fp)
            probes[index] = subprocess.Popen(
                sandbox_command(out,index,["/usr/bin/python3",str(out/"gst_sandbox_probe.py"),client["serial"],
                 str(client["size"]["width"]),str(client["size"]["height"]),
                 mode,str(path),str(barrier),str(duration)]),stdout=fp,stderr=subprocess.STDOUT)
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            if any(p.poll() is not None for p in probes.values()):
                break
            if all(Path(str(path)+".ready").exists() for path in paths.values()):
                break
            time.sleep(.1)
        ready=all(Path(str(path)+".ready").exists() for path in paths.values()) and all(p.poll() is None for p in probes.values())
        if ready:
            start=time.monotonic()+1
            temp=barrier.with_suffix(".tmp")
            temp.write_text(str(start))
            temp.replace(barrier)
            from live_policy import Policy, settings
            policy = Policy()
            seq = 0
            pending = None
            last_profile = None
            while time.monotonic()<start+duration:
                now=time.monotonic()
                if now>=start:
                    try:
                        gpu.append(int(Path("/sys/class/drm/renderD129/device/gpu_busy_percent").read_text()))
                    except (OSError,ValueError):
                        raise RuntimeError("GPU telemetry unavailable")
                if now>=start:
                    if any(p.poll() is not None for p in probes.values()) or any(p.poll() is not None for p,_ in patterns.values()):
                        raise RuntimeError("owned process exited during live control")
                    elapsed=now-start
                    foreground=(2,4,1,6,2)[min(4,int(elapsed//60))]
                    # Real GPU observations only; no injected load in this trial.
                    profile=policy.update(now,gpu[-1] if gpu else None)
                    desired=(foreground,profile)
                    if pending is not None:
                        complete_ack=True
                        for index,path in paths.items():
                            for suffix in (".encoder-ack.json",".pattern-ack.json"):
                                ackpath=Path(str(path)+suffix)
                                if not ackpath.exists():
                                    complete_ack=False
                                    continue
                                ack=json.loads(ackpath.read_text())
                                command=pending["commands"][index]
                                key="kbps" if suffix.startswith(".encoder") else "interval"
                                expected_pid=patterns[index][0].pid
                                pid_ok=ancestry(ack.get("pid",0),probes[index].pid) if key=="kbps" else ack.get("pid")==expected_pid
                                if ack.get("seq")!=pending["seq"] or ack.get(key)!=command[key] or not pid_ok:
                                    complete_ack=False
                        if complete_ack:
                            pending["acknowledged"]=now
                            transitions.append(pending)
                            pending=None
                        elif now-pending["sent"]>5:
                            raise TimeoutError("live control acknowledgement")
                    if pending is None and desired!=last_profile:
                        seq+=1
                        if seq>20:
                            raise RuntimeError("transition budget")
                        commands={}
                        for index,path in paths.items():
                            interval,kbps=settings(profile,index==foreground)
                            command=dict(seq=seq,interval=interval,kbps=kbps)
                            commands[index]=command
                            target=Path(str(path)+".control.json")
                            temp=target.with_suffix(".tmp")
                            temp.write_text(json.dumps(command))
                            temp.replace(target)
                        pending=dict(seq=seq,foreground=foreground,profile=profile,sent=now,commands=commands)
                        last_profile=desired
                    if pending is None:
                        (out/"live-transitions.json").write_text(json.dumps(transitions,indent=2))
                time.sleep(.2)
            if pending is not None:
                raise RuntimeError("last transition not acknowledged")
        deadline=time.monotonic()+10
        for index,p in probes.items():
            try:
                p.wait(timeout=max(.1,deadline-time.monotonic()))
            except subprocess.TimeoutExpired:
                stop_process(p)
            path=paths[index]
            row=json.loads(path.read_text()) if path.exists() else {"status":"FAILED","errors":["missing probe result"]}
            row.update(index=index,returncode=p.returncode,pattern_alive=patterns[index][0].poll() is None)
            if p.returncode!=0 or not row["pattern_alive"] or not ready:
                row["status"]="PARTIALLY_VERIFIED"
            results.append(row)
    finally:
        for proc in probes.values():
            stop_process(proc)
        for proc,_ in patterns.values():
            stop_process(proc)
        for fp in files:
            fp.close()
    verify_live(label+"-after")
    passed= len(results)==len(indices) and all(r["status"]=="VERIFIED" and r.get("dmabuf_verified") for r in results)
    windows={(r.get("window_start"),r.get("window_end")) for r in results}
    passed=passed and len(windows)==1 and None not in next(iter(windows), (None,))
    report=dict(label=label,indices=indices,intervals=intervals,streams=results,duration=duration,
                status="VERIFIED" if passed else "PARTIALLY_VERIFIED",
                gpu_samples=gpu,gpu_busy_mean=sum(gpu)/len(gpu) if gpu else None,
                aggregate_unique_fps=sum(r.get("unique_output_fps",0) for r in results),
                aggregate_mbps=sum(r.get("actual_mbps",0) for r in results))
    # Compute metrics separately for stable intervals following acknowledged changes.
    for i,t in enumerate(transitions):
        begin=t["acknowledged"]+3
        end=transitions[i+1]["sent"] if i+1<len(transitions) else start+duration
        if end-begin<2:
            continue
        rows=[]
        for index,path in paths.items():
            data=json.loads(path.with_suffix(".timestamps.json").read_text())["events"]["output"]
            selected=[v for v in data if begin<=v[0]<end]
            rows.append(dict(index=index, fps=len({v[1] for v in selected if v[1]!=2**64-1})/(end-begin),
                             mbps=sum(v[2] for v in selected)*8/(end-begin)/1e6))
        phase_metrics.append(dict(seq=t["seq"],foreground=t["foreground"],profile=t["profile"],seconds=end-begin,streams=rows))
    report["transitions"]=transitions
    report["phase_metrics"]=phase_metrics
    report["foreground_switches_verified"]=set(t["foreground"] for t in transitions)=={1,2,4,6}
    report["live_gpu_transitions_observed"]=any(t["profile"]!="NORMAL" for t in transitions)
    report["live_recovery_observed"]=any(a["profile"]!="NORMAL" and b["profile"]=="NORMAL" for a,b in zip(transitions,transitions[1:]))
    audits=[dict(index=index,**inspect((out/f"encoder-{index}.strace").read_text(errors="replace"))) for index in indices]
    report["sandbox_audits"]=audits
    report["status"]="VERIFIED" if passed and all(a["passed"] for a in audits) else "PARTIALLY_VERIFIED"
    print("SANDBOX_AUDITS",json.dumps(audits),flush=True)
    report["production_changed"]=False
    (out/f"{label}-multi.json").write_text(json.dumps(report,indent=2))
    print("MULTI_RESULT",label,report["status"],report["gpu_busy_mean"],flush=True)
    return report


'''
text = text.replace(marker, helper + marker)
start = text.index("    configurations = [")
end = text.index("\nfinally:", start)
text = text[:start] + '''    result=concurrent_encode("live",list(range(1,7)),[100,16,100,100,100,100],[2000,8000,2000,2000,2000,2000],300)
    capture_results.append(result)
    capture_pass=result["status"]=="VERIFIED" and result["foreground_switches_verified"] and len(result["phase_metrics"])>=4
    (out/"live-selection.json").write_text(json.dumps(dict(functional_pass=capture_pass,
        foreground_switches_verified=result["foreground_switches_verified"],
        live_gpu_transitions_observed=result["live_gpu_transitions_observed"],
        live_recovery_observed=result["live_recovery_observed"],sandbox_audits=result["sandbox_audits"],production_changed=False),indent=2))
    print("PIPEWIRE_ENCODE=" + ("PASS" if capture_pass else "PARTIAL"), flush=True)
''' + text[end:]
ast.parse(text)
source.write_text(text)
pattern = out / "pattern.py"
text = pattern.read_text()
old = "assert interval_ms in {16, 33, 100, 200}"
assert text.count(old) == 1
text = text.replace(old, "assert interval_ms in {16, 20, 25, 33, 66, 100, 200}")
# Instrument timer and actual paint callbacks, not compositor presentation.
text = text.replace("import os\n", "import os\nimport time\n")
text = text.replace("self.frame = 0", "self.frame = 0\n        self.paints = 0\n        self.last_report = time.monotonic()")
text = text.replace("self.frame += 1", """self.frame += 1
        now = time.monotonic()
        if now - self.last_report >= 1:
            print(json.dumps({"status":"PATTERN_SAMPLE", "monotonic":now,
                              "timer_ticks":self.frame, "paint_callbacks":self.paints}), flush=True)
            self.last_report = now""")
text = text.replace("painter = QPainter(self)", "self.paints += 1\n        painter = QPainter(self)")
assert text.count("QTimer.singleShot(90000, app.quit)")==1
text=text.replace("QTimer.singleShot(90000, app.quit)", "QTimer.singleShot(360000, app.quit)")
assert text.count("import os\n")==1
text=text.replace("import os\n","import os\nfrom pathlib import Path\n",1)
old="QTimer.singleShot(1000, ready)"
assert text.count(old)==1
text=text.replace(old, """control = Path(os.environ["VRP_CONTROL"])
last_seq = -1
def poll_control():
    global last_seq
    if not control.exists():
        return
    try:
        command = json.loads(control.read_text())
        if command["seq"] <= last_seq:
            return
        interval = command["interval"]
        assert interval in (16,25,100,200)
        window.timer.setInterval(interval)
        assert window.timer.isActive() and window.timer.interval()==interval
        last_seq=command["seq"]
        ack=control.with_name(control.name.replace(".control.json",".pattern-ack.json"))
        temp=ack.with_suffix(".tmp")
        temp.write_text(json.dumps(dict(seq=last_seq,interval=interval,pid=os.getpid(),monotonic=time.monotonic())))
        temp.replace(ack)
    except Exception as exc:
        print("PATTERN_CONTROL_ERROR",repr(exc),flush=True)
        app.exit(6)
control_timer=QTimer()
control_timer.timeout.connect(poll_control)
control_timer.start(100)
QTimer.singleShot(1000, ready)""")
ast.parse(text)
pattern.write_text(text)
worker = out / "worker.sh"
text = worker.read_text()
for old, new in (
    ("NATIVE_ADAPTIVE_STAGES_VERIFIED", "NATIVE_SANDBOX_MULTI_STAGES_VERIFIED"),
    ("NATIVE_ADAPTIVE_REVIEW_REQUIRED", "NATIVE_SANDBOX_MULTI_REVIEW_REQUIRED"),
):
    assert text.count(old) == 1
    text = text.replace(old, new)
worker.write_text(text)
