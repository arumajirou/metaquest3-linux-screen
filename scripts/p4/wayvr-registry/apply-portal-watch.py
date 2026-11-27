"""Experimental Closed watcher; internal API remains dormant."""
from pathlib import Path
def edit(path,old,new):
    p=Path(path); s=p.read_text()
    if s.count(old)!=1: raise RuntimeError(f"unexpected anchor: {path}: {old[:100]}")
    p.write_text(s.replace(old,new,1))
pw="wlx-capture/src/pipewire.rs"
edit(pw,"    pub fn node_id(&self) -> u32 { self.node_id }", """    pub fn session(&self) -> &ashpd::desktop::Session<'a, Screencast<'a>> { &self.session }
    pub fn node_id(&self) -> u32 { self.node_id }""")
edit(pw,"#[derive(Default)]\nstruct StreamData", """impl PortalRemote<'static> {
    pub async fn select_owned_virtual() -> Result<Self, AshpdError> {
        let proxy = Screencast::new().await?;
        Self::select_virtual(&proxy).await
    }
}

#[derive(Default)]
struct StreamData""")
l="wayvr/src/overlays/screen/dynamic_lifecycle.rs"
edit(l,"    remote: Option<PortalRemote<'static>>,","""    remote: Option<Arc<PortalRemote<'static>>>,
    watcher: ClosedWatch,""")
edit(l,"                remote: Some(remote),","""                remote: Some(remote.clone()),
                watcher: ClosedWatch::start(remote),""")
edit(l,"        self.entries.insert(","        let remote = Arc::new(remote);\n        self.entries.insert(")
edit(l,"self.rejected.push(CloseJob::start(remote));","self.rejected.push(CloseJob::start(Arc::new(remote)));")
edit(l,"fn start(remote: PortalRemote<'static>) -> Self {","fn start(remote: Arc<PortalRemote<'static>>) -> Self {")
edit(l,"futures::executor::block_on(remote.close()).is_ok()","futures::executor::block_on(remote.revoke()).is_ok()")
edit(l,"            if matches!(e.phase, Phase::Ready(_)) && e.capture.worker_exited() {","""            if matches!(e.phase, Phase::Pending | Phase::Ready(_)) && e.watcher.invalid() {
                e.phase = Phase::CleanupPending;
                events.push((e.screen.handle, "portal_closed_or_watch_failed".into()));
            }
            if matches!(e.phase, Phase::Ready(_)) && e.capture.worker_exited() {""")
edit(l,"                        e.closing = Some(CloseJob::start(e.remote.take().expect(\"owned grant\")));","""                        e.watcher.cancel();
                        e.closing = Some(CloseJob::start(e.remote.take().expect("owned grant")));""")
p=Path(l)
p.write_text(p.read_text()+"""
// 0: subscribing, 1: subscribed, 2: Closed, 3: stream/error.
// Abort stops the watcher future, not a remote DBus operation.
struct ClosedWatch {
    state: Arc<std::sync::atomic::AtomicU8>,
    abort: futures::future::AbortHandle,
}
impl ClosedWatch {
    fn start(remote: Arc<PortalRemote<'static>>) -> Self {
        use std::sync::atomic::{AtomicU8, Ordering};
        use futures::{StreamExt, future::{AbortHandle, Abortable}};
        let state = Arc::new(AtomicU8::new(0));
        let status = state.clone();
        let (abort, registration) = AbortHandle::new_pair();
        let spawned = std::thread::Builder::new().name("portal-closed".into()).spawn(move || {
            let task = async {
                match remote.session().receive_closed().await {
                    Ok(stream) => {
                        futures::pin_mut!(stream);
                        status.store(1, Ordering::Release);
                        let value = if stream.next().await.is_some() { 2 } else { 3 };
                        status.store(value, Ordering::Release);
                    }
                    Err(_) => status.store(3, Ordering::Release),
                }
            };
            let _ = futures::executor::block_on(Abortable::new(task, registration));
        });
        if spawned.is_err() { state.store(3, Ordering::Release); }
        Self { state, abort }
    }
    fn status(&self) -> u8 { self.state.load(std::sync::atomic::Ordering::Acquire) }
    fn invalid(&self) -> bool { self.status() >= 2 }
    fn cancel(&self) { self.abort.abort(); }
}
impl Drop for ClosedWatch { fn drop(&mut self) { self.cancel(); } }

#[cfg(test)]
mod portal_live_tests {
    use super::*;
    #[test]
    #[ignore = "interactive portal selection and external revocation"]
    fn external_closed_signal() {
        let remote=Arc::new(futures::executor::block_on(PortalRemote::select_owned_virtual()).expect("portal selection"));
        let watch=ClosedWatch::start(remote.clone());
        let start=Instant::now();
        while watch.status()==0 && start.elapsed()<Duration::from_secs(5) {
            std::thread::sleep(Duration::from_millis(20));
        }
        assert_eq!(watch.status(),1,"Closed subscription not ready");
        eprintln!("PORTAL_CLOSED_SUBSCRIBED=PASS; stop ONLY this test share via KDE sharing indicator");
        let start=Instant::now();
        while watch.status()==1 && start.elapsed()<Duration::from_secs(30) {
            std::thread::sleep(Duration::from_millis(20));
        }
        if watch.status()!=2 {
            let _=futures::executor::block_on(remote.revoke());
            panic!("external Closed signal not observed");
        }
        assert!(watch.invalid());
        eprintln!("PORTAL_EXTERNAL_CLOSED=PASS");
    }
    #[test]
    #[ignore = "interactive portal selection"]
    fn async_close_live() {
        let remote=Arc::new(futures::executor::block_on(PortalRemote::select_owned_virtual()).expect("portal selection"));
        let mut job=CloseJob::start(remote);
        loop {
            match job.poll() {
                CloseState::Pending=>std::thread::sleep(Duration::from_millis(20)),
                CloseState::Done=>{eprintln!("PORTAL_ASYNC_CLOSE_LIVE=PASS");break;}
                CloseState::Failed=>panic!("async close failed"),
            }
        }
    }
}
""")
