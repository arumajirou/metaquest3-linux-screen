"""Active capture Closed probe, distinct from external revocation certification."""
from pathlib import Path
p=Path("wayvr/src/overlays/screen/dynamic_lifecycle.rs")
s=p.read_text()
start=s.index('    #[test]\n    #[ignore = "interactive portal selection and external revocation"]')
end=s.index('    #[test]\n    #[ignore = "interactive portal selection"]',start)
s=s[:start]+"""    #[test]
    #[ignore = "interactive virtual monitor selection"]
    fn active_capture_close() {
        use wlx_capture::{WlxCapture, frame::WlxFrame, pipewire::PipewireCapture};
        fn metadata(_: &(), frame: WlxFrame) -> Option<[u32; 2]> {
            let f = match frame {
                WlxFrame::Dmabuf(f) => f.format,
                WlxFrame::MemFd(f) => f.format,
                WlxFrame::MemPtr(f) => f.format,
                WlxFrame::Implicit => return None,
            };
            (f.width > 0 && f.height > 0).then_some([f.width, f.height])
        }
        let mut remote = futures::executor::block_on(PortalRemote::select_owned_virtual()).expect("portal selection");
        let mut capture = PipewireCapture::<[u32;2]>::from_portal_remote(
            Arc::from("vr-platform-active-watch"), &mut remote).expect("portal fd");
        let remote=Arc::new(remote);
        let watch=ClosedWatch::start(remote.clone());
        let start=Instant::now();
        while watch.status()==0 && start.elapsed()<Duration::from_secs(5) {
            std::thread::sleep(Duration::from_millis(20));
        }
        assert_eq!(watch.status(),1,"Closed subscription not ready");
        eprintln!("PORTAL_CLOSED_SUBSCRIBED=PASS");
        capture.init(&[], (), metadata);
        let start=Instant::now();
        let mut frames=0;
        while start.elapsed()<Duration::from_secs(15) && frames<3 {
            if let Some([w,h])=<PipewireCapture<[u32;2]> as WlxCapture<(),[u32;2]>>::receive(&mut capture) {
                frames+=1;
                if frames==1 { eprintln!("ACTIVE_FIRST_FRAME={}x{}",w,h); }
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        eprintln!("ACTIVE_FRAME_SAMPLES={frames}");
        if frames!=3 {
            let _=futures::executor::block_on(remote.revoke());
            panic!("active capture failed");
        }
        let mut job=CloseJob::start(remote.clone());
        let start=Instant::now();
        let mut closed=false;
        while start.elapsed()<Duration::from_secs(5) {
            match job.poll() {
                CloseState::Done=>closed=true,
                CloseState::Failed=>panic!("async close failed"),
                CloseState::Pending=>{}
            }
            if closed && capture.worker_finished() && watch.status()>=2 { break; }
            std::thread::sleep(Duration::from_millis(20));
        }
        assert!(closed,"close response timeout");
        assert!(capture.worker_finished(),"capture worker still active");
        eprintln!("ACTIVE_CLOSE_WORKER_EXIT=PASS");
        eprintln!("EXPLICIT_CLOSE_SIGNAL_STATE={}", watch.status());
        drop(capture);
        eprintln!("ACTIVE_CAPTURE_DROP=PASS");
        eprintln!("STATUS=ACTIVE_CAPTURE_CLOSE_PASS");
        // Explicit Close is not an external revocation test.
        eprintln!("EXTERNAL_REVOCATION=NOT_RUN");
    }
"""+s[end:]
p.write_text(s)
