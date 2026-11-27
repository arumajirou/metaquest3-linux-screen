"""Internal authorized factory and lifecycle wiring; no external activation."""
from pathlib import Path
def edit(path, old, new):
    p=Path(path)
    s=p.read_text()
    if s.count(old)!=1: raise RuntimeError(f"unexpected anchor: {path}: {old[:80]}")
    p.write_text(s.replace(old,new,1))
pw="wlx-capture/src/pipewire.rs"
edit(pw,"    portal_only: bool,","""    portal_only: bool,
    expected_serial: Option<u64>,
    worker_exited: Arc<std::sync::atomic::AtomicBool>,""")
edit(pw,"            portal_only: false,","""            portal_only: false,
            expected_serial: None,
            worker_exited: Arc::new(std::sync::atomic::AtomicBool::new(false)),""")
edit(pw,"    pub fn worker_finished(&self) -> bool {","""    pub fn checked_portal_remote(name: Arc<str>, remote: &mut PortalRemote<'_>,
        node_id: u32, serial: u64) -> Option<(Self, Arc<std::sync::atomic::AtomicBool>)> {
        if node_id != remote.node_id() || serial == 0 { return None; }
        let mut capture = Self::from_portal_remote(name, remote)?;
        capture.expected_serial = Some(serial);
        let exited = capture.worker_exited.clone();
        Some((capture, exited))
    }
    pub fn worker_finished(&self) -> bool {""")
edit(pw,"        let portal_remote = self.portal_remote.take();","""        let portal_remote = self.portal_remote.take();
        let expected_serial = self.expected_serial;
        let exited = self.worker_exited.clone();""")
edit(pw,"            move || {\n                main_loop::<U, R>(","""            move || {
                struct ExitFlag(Arc<std::sync::atomic::AtomicBool>);
                impl Drop for ExitFlag {
                    fn drop(&mut self) { self.0.store(true, Ordering::Release); }
                }
                let _exit = ExitFlag(exited);
                main_loop::<U, R>(""")
edit(pw,"                    portal_remote,\n                    formats,","""                    portal_remote,
                    expected_serial,
                    formats,""")
edit(pw,"    portal_remote: Option<OwnedFd>,\n    dmabuf_formats:","""    portal_remote: Option<OwnedFd>,
    expected_serial: Option<u64>,
    dmabuf_formats:""")
edit(pw,'        eprintln!("PORTAL_SOURCE_SERIAL=OBSERVED node={} serial={}", node_id, value);','''        if expected_serial.is_some_and(|expected| expected != value) {
            eprintln!("PORTAL_EXPECTED_SERIAL=REJECTED");
            return Err(Error::CreationFailed);
        }
        eprintln!("PORTAL_SOURCE_SERIAL=OBSERVED node={} serial={}", node_id, value);''')
# Replace unsafe default-remote factory and retain the caller-owned session contract.
d="wayvr/src/overlays/screen/dynamic.rs"
s=Path(d).read_text()
start=s.index("/// Trusted, server-local resolver contract.")
end=s.index("#[derive(Debug, PartialEq, Eq)]",start)
s=s[:start]+s[end:]
s=s.replace("pipewire::PipewireCapture","pipewire::{PipewireCapture, PortalRemote}")
s=s.replace("MainThreadWlxCapture, new_wlx_capture","MainThreadWlxCapture").replace("MainThreadWlxCapture,\n        new_wlx_capture,","MainThreadWlxCapture,")
s=s.replace("started: Instant,","started: Instant,\n    exited: Arc<std::sync::atomic::AtomicBool>,")
s=s.replace("        Ok(readiness(","        if self.exited.load(std::sync::atomic::Ordering::Acquire) { anyhow::bail!(\"capture worker exited\"); }\n        Ok(readiness(")
start=s.index("/// Internal construction only.")
end=s.index("#[allow(dead_code)]",start)
s=s[:start]+"/// Internal only; caller retains the Portal session. Not reachable from IPC.\n"+s[end:]
s=s.replace("resolver: &mut dyn SourceResolver,","remote: &mut PortalRemote<'_>,")
start=s.index("    let resolved = resolver.resolve_authorized")
end=s.index("    let backend",start)
s=s[:start]+"""    let (capture, exited): (Box<dyn WlxCapture<super::capture::WlxCaptureIn, super::capture::WlxCaptureOut>>, _) =
        if app.gfx_extras.queue_capture.is_none() {
            let (authorized, exited) = PipewireCapture::<wlx_capture::frame::WlxFrame>::checked_portal_remote(
                name.clone(), remote, requested.node_id, requested.object_serial
            ).ok_or_else(|| anyhow::anyhow!("portal grant mismatch or consumed FD"))?;
            (Box::new(MainThreadWlxCapture::new(authorized)), exited)
        } else {
            let (authorized, exited) = PipewireCapture::<super::capture::WlxCaptureOut>::checked_portal_remote(
                name.clone(), remote, requested.node_id, requested.object_serial
            ).ok_or_else(|| anyhow::anyhow!("portal grant mismatch or consumed FD"))?;
            (Box::new(authorized), exited)
        };
"""+s[end:]
s=s.replace("started: Instant::now(),","started: Instant::now(),\n        exited,")
Path(d).write_text(s)
l="wayvr/src/overlays/screen/dynamic_lifecycle.rs"
s=Path(l).read_text()
import re
# Match only the imported identifier, including rustfmt's multiline form.
s,n=re.subn(r"(?m)(^use super::dynamic::\{[^}]*?)\bSourceResolver,\s*",r"\1",s)
if n!=1: raise RuntimeError("unexpected lifecycle import")
if s.count("resolver: &mut dyn SourceResolver,")!=1: raise RuntimeError("unexpected lifecycle parameter")
s=s.replace("use std::","use wlx_capture::pipewire::PortalRemote;\nuse std::",1)
s=s.replace("resolver: &mut dyn SourceResolver,","remote: &mut PortalRemote<'_>,")
s=s.replace("register(app, manager, resolver, source, extent, name)","register(app, manager, remote, source, extent, name)")
# Ready entries must also observe worker termination, without reusing initial timeout.
s=s.replace("            if e.phase == Phase::Pending {","""            if matches!(e.phase, Phase::Ready(_)) && e.capture.worker_exited() {
                e.phase = Phase::CleanupPending;
                events.push((e.screen.handle, "capture_worker_exited".into()));
            }
            if e.phase == Phase::Pending {""")
Path(l).write_text(s)
edit(d,"    pub(crate) fn id(&self) -> OverlayID {","""    pub(crate) fn worker_exited(&self) -> bool {
        self.exited.load(std::sync::atomic::Ordering::Acquire)
    }
    pub(crate) fn id(&self) -> OverlayID {""")
