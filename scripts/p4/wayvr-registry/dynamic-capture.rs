//! Internal bridge, deliberately not reachable from IPC.
//! An authorized source resolver must be supplied before runtime enablement.
use std::{sync::Arc, time::{Duration, Instant}};
use wlx_capture::{WlxCapture, frame::Transform, pipewire::PipewireCapture};
use wayvr_ipc::dynamic_screen::{Source, Extent};
use crate::{state::AppState, windowing::{OverlayID, manager::OverlayWindowManager}};
use super::{create_screen_from_backend, backend::{CaptureType, ScreenBackend}, capture::{MainThreadWlxCapture, new_wlx_capture}};

/// Trusted, server-local resolver contract. Must independently establish consent,
/// node identity, serial, and validity on the actual PipeWire remote.
/// No concrete resolver is provided and this bridge is not invoked by IPC.
pub(crate) trait SourceResolver {
    fn resolve_authorized(&mut self, requested: Source) -> anyhow::Result<Source>;
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Readiness {
    Pending,
    FrameObserved([u32; 2]),
    TimedOut,
}
fn readiness(extent: Option<[u32; 2]>, elapsed: Duration) -> Readiness {
    if elapsed >= Duration::from_secs(10) { return Readiness::TimedOut; }
    match extent {
        Some([w, h]) if w > 0 && h > 0 => Readiness::FrameObserved([w, h]),
        _ => Readiness::Pending,
    }
}

#[allow(dead_code)]
pub(crate) struct PendingCapture { id: OverlayID, started: Instant }
#[allow(dead_code)]
impl PendingCapture {
    pub(crate) fn id(&self) -> OverlayID { self.id }
    pub(crate) fn poll<T: Default>(&self, manager: &mut OverlayWindowManager<T>) -> anyhow::Result<Readiness> {
        Ok(readiness(manager.dynamic_frame_extent(self.id)?, self.started.elapsed()))
    }
}

/// Internal construction only. The upstream capture opens the default PipeWire
/// remote by node ID; the resolver must therefore certify that same remote.
/// A resolver snapshot cannot eliminate node reuse races; runtime activation is
/// blocked until capture-side identity verification is added.
#[allow(dead_code)]
pub(crate) fn register<T: Default>(
    app: &mut AppState, manager: &mut OverlayWindowManager<T>,
    resolver: &mut dyn SourceResolver, requested: Source, extent: Extent,
    name: Arc<str>,
) -> anyhow::Result<PendingCapture> {
    anyhow::ensure!(requested.node_id != u32::MAX && requested.object_serial != 0, "invalid source");
    anyhow::ensure!((320..=7680).contains(&extent.width) && (240..=4320).contains(&extent.height), "invalid extent");
    anyhow::ensure!(name.starts_with("vr-platform-dynamic-"), "invalid namespace");
    let resolved = resolver.resolve_authorized(requested)?;
    anyhow::ensure!(resolved == requested, "source identity mismatch");
    // Not an authorization guarantee at stream connection time.
    let capture = new_wlx_capture!(app.gfx_extras.queue_capture, PipewireCapture::new(name.clone(), resolved.node_id));
    let backend = ScreenBackend::new_raw(name.clone(), app.xr_backend, CaptureType::PipeWire, capture);
    let mut config = create_screen_from_backend(name, Transform::Undefined, &app.session, Box::new(backend));
    // View-only until trusted logical desktop coordinates and input routing exist.
    config.default_state.interactable = false;
    config.keyboard_focus = None;
    config.show_on_spawn = true;
    let id = manager.register_dynamic_screen(app, config)?;
    Ok(PendingCapture { id, started: Instant::now() })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn pending_without_frame() {
        assert_eq!(readiness(None, Duration::ZERO), Readiness::Pending);
        assert_eq!(readiness(Some([0,1080]), Duration::ZERO), Readiness::Pending);
    }
    #[test] fn observed_frame() {
        assert_eq!(readiness(Some([1920,1080]), Duration::from_secs(1)), Readiness::FrameObserved([1920,1080]));
    }
    #[test] fn deadline_is_strict() {
        assert_eq!(readiness(Some([1920,1080]), Duration::from_secs(10)), Readiness::TimedOut);
    }
}
