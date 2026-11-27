//! Internal lifecycle controller. No external IPC entry point.
use std::{collections::BTreeMap, sync::Arc, time::{Duration, Instant}};
use wayvr_ipc::dynamic_screen::{Owner, Registry, Request, Response, Screen, Handle, Source, Extent};
use crate::{state::AppState, windowing::manager::OverlayWindowManager};
use super::{PendingCapture, Readiness, SourceResolver, register};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Phase { Pending, Ready([u32; 2]), CleanupPending, CleanupBlocked }
struct Entry { owner: Owner, screen: Screen, capture: PendingCapture, phase: Phase, attempts: u8, retry_at: Instant }
#[derive(Default)]
#[allow(dead_code)]
pub(crate) struct Lifecycle { registry: Registry, entries: BTreeMap<u64, Entry> }

#[allow(dead_code)]
impl Lifecycle {
    /// Returns a provisional handle, NOT a successful capture ACK.
    pub(crate) fn begin<T: Default>(&mut self, app: &mut AppState,
        manager: &mut OverlayWindowManager<T>, resolver: &mut dyn SourceResolver,
        owner: Owner, source: Source, extent: Extent) -> anyhow::Result<Handle> {
        let mut staged = self.registry.clone();
        let Response::Changed(screen) = staged.apply(owner, Request::Add { source, extent }) else {
            anyhow::bail!("registry rejected add");
        };
        let name: Arc<str> = format!("vr-platform-dynamic-{}", screen.handle.id).into();
        let capture = register(app, manager, resolver, source, extent, name)?;
        let handle = screen.handle;
        self.registry = staged;
        self.entries.insert(handle.id, Entry { owner, screen, capture, phase: Phase::Pending, attempts: 0, retry_at: Instant::now() });
        Ok(handle)
    }

    pub(crate) fn phase(&self, owner: Owner, handle: Handle) -> anyhow::Result<Phase> {
        let e = self.entries.get(&handle.id).ok_or_else(|| anyhow::anyhow!("unknown handle"))?;
        anyhow::ensure!(e.owner == owner && e.screen.handle == handle, "owner or generation mismatch");
        Ok(e.phase)
    }

    pub(crate) fn remove(&mut self, owner: Owner, handle: Handle) -> anyhow::Result<()> {
        let phase = self.phase(owner, handle)?;
        anyhow::ensure!(phase != Phase::CleanupBlocked, "cleanup requires operator reconciliation");
        self.entries.get_mut(&handle.id).expect("checked handle").phase = Phase::CleanupPending;
        Ok(())
    }

    /// Called by main/render thread in a future integration.
    /// Failed cleanup retains the entry and capacity reservation for retry.
    /// Removal from manager is not proof of GPU or capture thread release.
    pub(crate) fn tick<T: Default>(&mut self, app: &mut AppState,
        manager: &mut OverlayWindowManager<T>) -> Vec<(Handle, String)> {
        let mut events = Vec::new();
        let mut removed = Vec::new();
        for (&id, e) in &mut self.entries {
            if e.phase == Phase::Pending {
                match e.capture.poll(manager) {
                    Ok(Readiness::Pending) => {}
                    Ok(Readiness::FrameObserved(extent)) => {
                        e.phase = Phase::Ready(extent);
                        events.push((e.screen.handle, "frame_observed".into()));
                    }
                    Ok(Readiness::TimedOut) | Err(_) => {
                        e.phase = Phase::CleanupPending;
                        events.push((e.screen.handle, "capture_failed_or_timed_out".into()));
                    }
                }
            }
            if e.phase == Phase::CleanupPending && Instant::now() >= e.retry_at {
                e.attempts += 1;
                let mut staged = self.registry.clone();
                if staged.apply(e.owner, Request::Remove { handle: e.screen.handle })
                    != Response::Removed(e.screen.handle) {
                    e.phase = Phase::CleanupBlocked;
                    events.push((e.screen.handle, "registry_cleanup_rejected".into()));
                    continue;
                }
                match manager.drop_dynamic_screen(app, e.capture.id()) {
                    Ok(()) => {
                        self.registry = staged;
                        removed.push(id);
                        events.push((e.screen.handle, "manager_removed".into()));
                    }
                    Err(err) => {
                        if e.attempts >= 5 {
                            e.phase = Phase::CleanupBlocked;
                            events.push((e.screen.handle, format!("cleanup_blocked: {err}")));
                        } else {
                            e.retry_at = Instant::now() + Duration::from_millis(250);
                            events.push((e.screen.handle, format!("cleanup_pending: {err}")));
                        }
                    },
                }
            }
        }
        for id in removed { self.entries.remove(&id); }
        events
    }
}
