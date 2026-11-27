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
    verify_live(label + "-before")
    barrier = out / f"{label}-barrier.txt"
    patterns, probes, files = {}, {}, []
    results = []
    paths = {}
    gpu = []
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
                                  "VRP_DAMAGE_MODE":"small","VRP_INTERVAL_MS":str(interval)})
            patterns[index] = (proc,path)
        deadline = time.monotonic()+15
        while time.monotonic()<deadline:
            assert all(p.poll() is None for p,_ in patterns.values())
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
                ["/usr/bin/python3",str(out/"gst_endurance_probe.py"),client["serial"],
                 str(client["size"]["width"]),str(client["size"]["height"]),
                 mode,str(path),str(barrier),str(duration)],stdout=fp,stderr=subprocess.STDOUT)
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
            while time.monotonic()<start+duration:
                now=time.monotonic()
                if now>=start:
                    try:
                        gpu.append(int(Path("/sys/class/drm/renderD129/device/gpu_busy_percent").read_text()))
                    except (OSError,ValueError):
                        pass
                time.sleep(.2)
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
    (out/f"{label}-multi.json").write_text(json.dumps(report,indent=2))
    print("MULTI_RESULT",label,report["status"],report["gpu_busy_mean"],flush=True)
    return report


'''
text = text.replace(marker, helper + marker)
start = text.index("    configurations = [")
end = text.index("\nfinally:", start)
text = text[:start] + '''    from endurance_policy import BASE, assess_long, classify, choose_confirmed
    import random
    candidate=(16,100,8000,2000)
    decisions=[]
    groups={BASE:[],candidate:[]}
    def trial(label,config,duration):
        fg,bg,fr,br=config
        result=concurrent_encode(label,list(range(1,7)),[bg,fg,bg,bg,bg,bg],[br,fr,br,br,br,br],duration)
        capture_results.append(result)
        decision=assess_long(result,config,duration)
        decision["label"]=label
        decisions.append(decision)
        (out/"endurance-decisions.json").write_text(json.dumps(decisions,indent=2))
        print("ENDURANCE_DECISION",json.dumps(decision),flush=True)
        return decision
    # Two 60-second repeats per configuration, paired randomized order.
    rng=random.Random(1)
    for rep in range(2):
        order=[BASE,candidate]
        rng.shuffle(order)
        for config in order:
            decision=trial(f"repeat-{rep}-"+("base" if config==BASE else "s06"),config,60)
            groups[config].append(decision)
            if capture_results[-1]["status"]!="VERIFIED":
                raise RuntimeError("functional failure; stop campaign")
    # The third candidate trial is 300s, not an additional 60s repeat.
    soak=trial("soak-s06",candidate,300)
    groups[candidate].append(soak)
    winner=choose_confirmed([(candidate,groups[candidate])])
    base_ok=all(x["accepted"] for x in groups[BASE])
    classification=("FEASIBLE_REPLACEMENT" if winner and not base_ok else
                    "CANDIDATE_VALIDATED" if winner else
                    "REFERENCE_ONLY_PARTIAL" if base_ok else "NO_SAFE_CONFIG")
    (out/"endurance-selection.json").write_text(json.dumps(dict(
        classification=classification,winner=winner,base_60s_pass=base_ok,
        candidate_60s_pass=all(x["accepted"] for x in groups[candidate][:2]),
        candidate_300s_pass=soak["accepted"],production_changed=False,
        trials=len(decisions),seed=1),indent=2))
    capture_pass=len(capture_results)==5 and all(r["status"]=="VERIFIED" for r in capture_results)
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
ast.parse(text)
pattern.write_text(text)
worker = out / "worker.sh"
text = worker.read_text()
for old, new in (
    ("NATIVE_ADAPTIVE_STAGES_VERIFIED", "NATIVE_ENDURANCE_STAGES_VERIFIED"),
    ("NATIVE_ADAPTIVE_REVIEW_REQUIRED", "NATIVE_ENDURANCE_REVIEW_REQUIRED"),
):
    assert text.count(old) == 1
    text = text.replace(old, new)
worker.write_text(text)
