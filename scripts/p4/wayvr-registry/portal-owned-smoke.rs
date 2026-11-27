//! Explicit interactive smoke test; no pixel data retained or printed.
use std::{sync::Arc, time::{Duration, Instant}};
use ashpd::desktop::screencast::Screencast;
use wlx_capture::{WlxCapture, frame::WlxFrame, pipewire::{PortalRemote, PipewireCapture}};

fn metadata(_: &(), frame: WlxFrame) -> Option<[u32; 2]> {
    let f = match frame {
        WlxFrame::Dmabuf(f) => f.format,
        WlxFrame::MemFd(f) => f.format,
        WlxFrame::MemPtr(f) => f.format,
        WlxFrame::Implicit => return None,
    };
    (f.width > 0 && f.height > 0).then_some([f.width, f.height])
}

async fn probe() -> Result<(), Box<dyn std::error::Error>> {
    let proxy = Screencast::new().await?;
    let mut remote = PortalRemote::select_virtual(&proxy).await?;
    println!("PORTAL_SELECTION=PASS node={}", remote.node_id());
    let result = async {
        let mut capture = PipewireCapture::<[u32; 2]>::from_portal_remote(
            Arc::from("vr-platform-portal-smoke"), &mut remote
        ).ok_or("missing portal FD")?;
        assert!(remote.take_remote().is_none());
        println!("FD_SINGLE_USE=PASS");
        capture.init(&[], (), metadata);
        let start = Instant::now();
        let mut observed = 0;
        while start.elapsed() < Duration::from_secs(15) {
            if let Some([w,h]) = <PipewireCapture<[u32; 2]> as WlxCapture<(), [u32; 2]>>::receive(&mut capture) {
                observed += 1;
                if observed == 1 {
                    println!("FIRST_FRAME_METADATA={}x{} elapsed_ms={}", w,h,start.elapsed().as_millis());
                }
                if observed >= 3 { break; }
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        println!("FRAME_SAMPLES={observed}");
        if observed == 0 {
            remote.revoke().await?;
            return Err::<(), Box<dyn std::error::Error>>("no frame metadata observed".into());
        }
        remote.revoke().await?;
        println!("PORTAL_REVOKE_REQUEST=PASS");
        let stop = Instant::now();
        while !capture.worker_finished() && stop.elapsed() < Duration::from_secs(5) {
            std::thread::sleep(Duration::from_millis(20));
        }
        if !capture.worker_finished() {
            return Err("worker did not exit after portal close".into());
        }
        println!("WORKER_EXIT_AFTER_REVOKE=PASS elapsed_ms={}", stop.elapsed().as_millis());
        drop(capture);
        println!("CAPTURE_DROP_RETURNED=PASS");
        Ok(())
    }.await;
    result?;
    println!("STATUS=PORTAL_REVOKE_SMOKE_PASS (explicit close only; identity and XR unverified)");
    Ok(())
}

#[test]
#[ignore = "interactive virtual monitor selection; explicit opt-in only"]
fn portal_virtual_smoke() {
    // ashpd uses async-std; avoid adding a direct executor dependency.
    // Poll on a dedicated thread using the standard library Wake interface.
    use std::{future::Future, task::{Context, Poll, Wake, Waker}};
    struct ThreadWake(std::thread::Thread);
    impl Wake for ThreadWake { fn wake(self: Arc<Self>) { self.0.unpark(); } }
    let waker = Waker::from(Arc::new(ThreadWake(std::thread::current())));
    let mut cx = Context::from_waker(&waker);
    let mut future = Box::pin(probe());
    loop {
        match future.as_mut().poll(&mut cx) {
            Poll::Ready(result) => { result.expect("portal smoke failed"); break; }
            Poll::Pending => std::thread::park(),
        }
    }
}

#[test]
#[ignore = "interactive virtual monitor selection; explicit opt-in only"]
fn portal_wrong_serial_smoke() {
    use std::{future::Future, task::{Context, Poll, Wake, Waker}};
    struct ThreadWake(std::thread::Thread);
    impl Wake for ThreadWake { fn wake(self: Arc<Self>) { self.0.unpark(); } }
    async fn negative() -> Result<(), Box<dyn std::error::Error>> {
        let proxy = Screencast::new().await?;
        let mut remote = PortalRemote::select_virtual(&proxy).await?;
        let node = remote.node_id();
        let result = async {
            assert!(PipewireCapture::<[u32; 2]>::checked_portal_remote(
                Arc::from("vr-platform-negative"), &mut remote, node ^ 1, 1
            ).is_none());
            assert!(PipewireCapture::<[u32; 2]>::checked_portal_remote(
                Arc::from("vr-platform-negative"), &mut remote, node, 0
            ).is_none());
            println!("INVALID_NODE_AND_ZERO_SERIAL_REJECTED=PASS");
            // u64::MAX has low 32 bits equal to SPA_ID_INVALID and is not a valid object serial.
            let (mut capture, exited) = PipewireCapture::<[u32; 2]>::checked_portal_remote(
                Arc::from("vr-platform-negative"), &mut remote, node, u64::MAX
            ).ok_or("valid node grant was not retained")?;
            capture.init(&[], (), metadata);
            let start = Instant::now();
            while !exited.load(std::sync::atomic::Ordering::Acquire) && start.elapsed() < Duration::from_secs(5) {
                std::thread::sleep(Duration::from_millis(20));
            }
            if !capture.worker_finished() {
                return Err::<(), Box<dyn std::error::Error>>("wrong serial worker did not exit".into());
            }
            if <PipewireCapture<[u32;2]> as WlxCapture<(),[u32;2]>>::receive(&mut capture).is_some() {
                return Err("unexpected frame for wrong serial".into());
            }
            drop(capture);
            println!("WRONG_SERIAL_NO_FRAME=PASS");
            Ok(())
        }.await;
        remote.close().await?;
        result?;
        println!("STATUS=PORTAL_NEGATIVE_SMOKE_PASS");
        Ok(())
    }
    let waker=Waker::from(Arc::new(ThreadWake(std::thread::current())));
    let mut cx=Context::from_waker(&waker);
    let mut future=Box::pin(negative());
    loop {
        match future.as_mut().poll(&mut cx) {
            Poll::Ready(r)=>{r.expect("negative portal smoke failed");break;}
            Poll::Pending=>std::thread::park(),
        }
    }
}
