"""Move Portal close off render thread. Dormant internal API only."""
from pathlib import Path
p=Path("wayvr/src/overlays/screen/dynamic_lifecycle.rs")
s=p.read_text()
def edit(old,new):
    global s
    if s.count(old)!=1: raise RuntimeError(f"unexpected anchor: {old}")
    s=s.replace(old,new,1)
edit("struct Entry<'a> {\n    remote: PortalRemote<'a>,","""struct Entry {
    remote: Option<PortalRemote<'static>>,
    closing: Option<CloseJob>,""")
edit("pub(crate) struct Lifecycle<'a> {","pub(crate) struct Lifecycle {")
edit("entries: BTreeMap<u64, Entry<'a>>,","entries: BTreeMap<u64, Entry>,")
edit("impl<'a> Lifecycle<'a> {","impl Lifecycle {")
edit("mut remote: PortalRemote<'a>,","mut remote: PortalRemote<'static>,")
# Existing phase enum has not been formatted since owned patch; add variant by token.
edit("CleanupBlocked }","CleanupBlocked, Closing }") if "CleanupBlocked }" in s else edit("    CleanupBlocked,","    CleanupBlocked,\n    Closing,")
edit("                remote,","                remote: Some(remote),\n                closing: None,")
edit('''            if let Err(err) = futures::executor::block_on(remote.close()) {
                log::error!("portal close after registry rejection: {err}");
            }''','''            self.schedule_rejected(remote);''')
edit('''                if let Err(close_err) = futures::executor::block_on(remote.close()) {
                    log::error!("portal close after registration failure: {close_err}");
                }''','''                self.schedule_rejected(remote);''')
edit("    entries: BTreeMap<u64, Entry>,","""    entries: BTreeMap<u64, Entry>,
    rejected: Vec<CloseJob>,
    cleanup_fault: bool,""")
edit("        let phase = self.phase(owner, handle)?;","""        let phase = self.phase(owner, handle)?;
        if phase == Phase::Closing { return Ok(()); }""")
edit("        let mut events = Vec::new();","""        self.rejected.retain_mut(|job| match job.poll() {
            CloseState::Pending => true,
            CloseState::Done => false,
            CloseState::Failed => { self.cleanup_fault = true; true }
        });
        let mut events = Vec::new();""")
edit("            if e.phase == Phase::CleanupPending && Instant::now() >= e.retry_at {","""            if e.phase == Phase::Closing {
                match e.closing.as_mut().expect("closing job").poll() {
                    CloseState::Pending => continue,
                    CloseState::Failed => {
                        e.phase = Phase::CleanupBlocked;
                        events.push((e.screen.handle, "portal_close_blocked".into()));
                        continue;
                    }
                    CloseState::Done => {
                        let mut staged = self.registry.clone();
                        if staged.apply(e.owner, Request::Remove { handle: e.screen.handle })
                            != Response::Removed(e.screen.handle) {
                            e.phase = Phase::CleanupBlocked;
                            continue;
                        }
                        self.registry = staged;
                        removed.push(id);
                        events.push((e.screen.handle, "portal_close_completed".into()));
                        continue;
                    }
                }
            }
            if e.phase == Phase::CleanupPending && Instant::now() >= e.retry_at {""")
edit('''                        // Retain the reservation if closing the session fails.
                        if let Err(err) = futures::executor::block_on(e.remote.revoke()) {
                            e.phase = Phase::CleanupBlocked;
                            events.push((e.screen.handle, format!("portal_close_blocked: {err}")));
                            continue;
                        }
                        self.registry = staged;
                        removed.push(id);
                        events.push((e.screen.handle, "manager_removed".into()));''','''                        e.closing = Some(CloseJob::start(e.remote.take().expect("owned grant")));
                        e.phase = Phase::Closing;
                        events.push((e.screen.handle, "manager_removed_close_pending".into()));''')
edit("    /// Returns a provisional handle, NOT a successful capture ACK.","""    fn schedule_rejected(&mut self, remote: PortalRemote<'static>) {
        self.rejected.push(CloseJob::start(remote));
    }

    /// Returns a provisional handle, NOT a successful capture ACK.""")
# Keep admission disabled after an unresolved close. The caller is still dormant.
s += """
#[derive(Debug, PartialEq, Eq)]
enum CloseState { Pending, Done, Failed }
struct CloseJob {
    rx: std::sync::mpsc::Receiver<bool>,
    deadline: Instant,
    terminal: Option<bool>,
}
impl CloseJob {
    fn start(remote: PortalRemote<'static>) -> Self {
        let (tx, rx) = std::sync::mpsc::sync_channel(1);
        let _ = std::thread::Builder::new().name("portal-close".into()).spawn(move || {
            let ok = futures::executor::block_on(remote.close()).is_ok();
            let _ = tx.send(ok);
        });
        Self { rx, deadline: Instant::now() + Duration::from_secs(5), terminal: None }
    }
    fn poll(&mut self) -> CloseState {
        if let Some(ok) = self.terminal { return if ok { CloseState::Done } else { CloseState::Failed }; }
        if Instant::now() >= self.deadline {
            self.terminal = Some(false);
            return CloseState::Failed;
        }
        match self.rx.try_recv() {
            Ok(ok) => { self.terminal = Some(ok); if ok { CloseState::Done } else { CloseState::Failed } }
            Err(std::sync::mpsc::TryRecvError::Disconnected) => { self.terminal = Some(false); CloseState::Failed }
            Err(std::sync::mpsc::TryRecvError::Empty) => CloseState::Pending,
        }
    }
}
#[cfg(test)]
mod close_tests {
    use super::*;
    #[test]
    fn close_pending_success() {
        let (tx,rx)=std::sync::mpsc::sync_channel(1);
        let mut job=CloseJob{rx,deadline:Instant::now()+Duration::from_secs(5),terminal:None};
        assert_eq!(job.poll(),CloseState::Pending);
        tx.send(true).unwrap();
        assert_eq!(job.poll(),CloseState::Done);
        assert_eq!(job.poll(),CloseState::Done);
    }
    #[test]
    fn close_timeout_latches() {
        let (tx,rx)=std::sync::mpsc::sync_channel(1);
        let mut job=CloseJob{rx,deadline:Instant::now(),terminal:None};
        assert_eq!(job.poll(),CloseState::Failed);
        tx.send(true).unwrap();
        assert_eq!(job.poll(),CloseState::Failed);
    }
    #[test]
    fn close_disconnect_fails() {
        let (tx,rx)=std::sync::mpsc::sync_channel::<bool>(1);
        drop(tx);
        let mut job=CloseJob{rx,deadline:Instant::now()+Duration::from_secs(5),terminal:None};
        assert_eq!(job.poll(),CloseState::Failed);
    }
}
"""
p.write_text(s)
