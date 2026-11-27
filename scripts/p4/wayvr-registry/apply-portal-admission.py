"""Bound dormant lifecycle admission and close workers; build isolated binary."""
from pathlib import Path
p=Path("wayvr/src/overlays/screen/dynamic_lifecycle.rs")
s=p.read_text()
def edit(old,new):
    global s
    if s.count(old)!=1: raise RuntimeError(f"unexpected anchor: {old[:100]}")
    s=s.replace(old,new,1)
edit("    cleanup_fault: bool,","    cleanup_fault: bool,\n    shutdown_requested: bool,")
edit("mut remote: PortalRemote<'static>,","remote: &mut Option<PortalRemote<'static>>,")
# Restrict to the begin method, not cleanup's staged registry.
a=s.index("    pub(crate) fn begin")
b=s.index("    pub(crate) fn phase",a)
begin=s[a:b]
anchor="        let mut staged = self.registry.clone();"
assert begin.count(anchor)==1
begin=begin.replace(anchor,"""        anyhow::ensure!(self.can_admit(), "portal admission blocked; caller retains grant");
        let mut remote = remote.take().ok_or_else(|| anyhow::anyhow!("missing portal grant"))?;
        let mut staged = self.registry.clone();""",1)
s=s[:a]+begin+s[b:]
edit("    /// Returns a provisional handle, NOT a successful capture ACK.","""    fn can_admit(&self) -> bool {
        !self.shutdown_requested && !self.cleanup_fault &&
            self.entries.len() + self.rejected.len() < MAX_PORTAL_CLOSE_WORKERS
    }

    /// Reject new work and request cleanup; caller must continue ticking.
    /// Not a proof of shutdown completion.
    pub(crate) fn request_shutdown(&mut self) {
        self.shutdown_requested = true;
        for e in self.entries.values_mut() {
            if matches!(e.phase, Phase::Pending | Phase::Ready(_)) {
                e.phase = Phase::CleanupPending;
            }
        }
    }

    /// Returns a provisional handle, NOT a successful capture ACK.
    /// On admission refusal the caller retains and must dispose of its grant.""")
edit('''                        e.watcher.cancel();
                        e.closing = Some(CloseJob::start(e.remote.take().expect("owned grant")));''','''                        let already_closed = e.watcher.status() == 2;
                        e.watcher.cancel();
                        let remote = e.remote.take().expect("owned grant");
                        e.closing = Some(if already_closed {
                            CloseJob::confirmed_closed()
                        } else {
                            CloseJob::start(remote)
                        });''')
edit('''                        e.phase = Phase::CleanupBlocked;
                        events.push((e.screen.handle, "portal_close_blocked".into()));''','''                        self.cleanup_fault = true;
                        e.phase = Phase::CleanupBlocked;
                        events.push((e.screen.handle, "portal_close_blocked".into()));''')
edit("struct CloseJob {","""const MAX_PORTAL_CLOSE_WORKERS: usize = 6;
static ACTIVE_CLOSE_WORKERS: std::sync::atomic::AtomicUsize =
    std::sync::atomic::AtomicUsize::new(0);

struct ClosePermit<'a>(&'a std::sync::atomic::AtomicUsize);
impl<'a> ClosePermit<'a> {
    fn acquire(counter: &'a std::sync::atomic::AtomicUsize, limit: usize) -> Option<Self> {
        use std::sync::atomic::Ordering;
        counter.fetch_update(Ordering::AcqRel, Ordering::Acquire,
            |n| if n < limit { Some(n + 1) } else { None }).ok()?;
        Some(Self(counter))
    }
}
impl Drop for ClosePermit<'_> {
    fn drop(&mut self) {
        self.0.fetch_sub(1, std::sync::atomic::Ordering::AcqRel);
    }
}

struct CloseJob {""")
edit("    terminal: Option<bool>,","    terminal: Option<bool>,\n    retained: Option<Arc<PortalRemote<'static>>>,")
edit('''        let (tx, rx) = std::sync::mpsc::sync_channel(1);
        let _ = std::thread::Builder::new().name("portal-close".into()).spawn(move || {
            let ok = futures::executor::block_on(remote.revoke()).is_ok();
            let _ = tx.send(ok);
        });
        Self { rx, deadline: Instant::now() + Duration::from_secs(5), terminal: None }''','''        let (tx, rx) = std::sync::mpsc::sync_channel(1);
        let deadline = Instant::now() + Duration::from_secs(5);
        let Some(permit) = ClosePermit::acquire(&ACTIVE_CLOSE_WORKERS, MAX_PORTAL_CLOSE_WORKERS) else {
            return Self { rx, deadline, terminal: Some(false), retained: Some(remote) };
        };
        let worker_remote = remote.clone();
        let spawned = std::thread::Builder::new().name("portal-close".into()).spawn(move || {
            let _permit = permit;
            let ok = futures::executor::block_on(worker_remote.revoke()).is_ok();
            let _ = tx.send(ok);
        });
        Self { rx, deadline, terminal: if spawned.is_err() { Some(false) } else { None }, retained: Some(remote) }''')
edit("    fn poll(&mut self) -> CloseState {","""    fn confirmed_closed() -> Self {
        let (_tx, rx) = std::sync::mpsc::sync_channel(1);
        Self { rx, deadline: Instant::now(), terminal: Some(true), retained: None }
    }
    fn poll(&mut self) -> CloseState {""")
edit("Ok(ok) => { self.terminal = Some(ok); if ok { CloseState::Done } else { CloseState::Failed } }","Ok(ok) => { self.terminal = Some(ok); if ok { self.retained.take(); CloseState::Done } else { CloseState::Failed } }")
# Three existing test literal initializers (before final rustfmt).
assert s.count("terminal:None};")==3
s=s.replace("terminal:None};","terminal:None,retained:None};")
s += """
#[cfg(test)]
mod admission_tests {
    use super::*;
    #[test]
    fn close_permit_limits_and_releases() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        let counter = AtomicUsize::new(0);
        let permits: Vec<_> = (0..6).map(|_| ClosePermit::acquire(&counter,6).unwrap()).collect();
        assert_eq!(counter.load(Ordering::Acquire),6);
        assert!(ClosePermit::acquire(&counter,6).is_none());
        drop(permits);
        assert_eq!(counter.load(Ordering::Acquire),0);
        assert!(ClosePermit::acquire(&counter,6).is_some());
    }
    #[test]
    fn confirmed_closed_no_worker() {
        let mut job = CloseJob::confirmed_closed();
        assert_eq!(job.poll(),CloseState::Done);
        assert_eq!(job.poll(),CloseState::Done);
    }
    #[test]
    fn close_negative_result_latches() {
        let (tx,rx)=std::sync::mpsc::sync_channel(1);
        let mut job=CloseJob{rx,deadline:Instant::now()+Duration::from_secs(5),terminal:None,retained:None};
        tx.send(false).unwrap();
        assert_eq!(job.poll(),CloseState::Failed);
        assert_eq!(job.poll(),CloseState::Failed);
    }
    #[test]
    fn shutdown_blocks_admission() {
        let mut life=Lifecycle::default();
        assert!(life.can_admit());
        life.request_shutdown();
        assert!(!life.can_admit());
    }
    #[test]
    fn cleanup_fault_blocks_admission() {
        let mut life=Lifecycle::default();
        life.cleanup_fault=true;
        assert!(!life.can_admit());
    }
}
"""
p.write_text(s)
