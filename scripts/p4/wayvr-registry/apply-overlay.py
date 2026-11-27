"""Apply narrow, fail-closed source edits to pinned WayVR worktree."""
from pathlib import Path

def edit(path, old, new):
    file = Path(path)
    data = file.read_text()
    if data.count(old) != 1:
        raise RuntimeError(f"unexpected source anchor: {path}")
    file.write_text(data.replace(old, new, 1))

edit("wayvr/src/overlays/screen/capture.rs", """        self.extentf = extentf;
        self.offsetf = offsetf;
        self.pass.clear();

        self.mouse = Self::create_mouse_pass(app, self.pipeline.clone(), extentf, offsetf)?;""", """        // Allocate first: on failure preserve the previous render state.
        let mouse = Self::create_mouse_pass(app, self.pipeline.clone(), extentf, offsetf)?;
        self.extentf = extentf;
        self.offsetf = offsetf;
        self.pass.clear();
        self.mouse = mouse;""")

edit("wayvr/src/windowing/manager.rs", """    #[allow(clippy::too_many_lines)]
    pub fn handle_task""", """    /// Internal bridge only. The caller must supply a capture configuration
    /// obtained from an authorized source, never a raw untrusted IPC node ID.
    /// Success means registered with the manager, NOT first frame displayed.
    #[allow(dead_code)]
    pub(crate) fn register_dynamic_screen(
        &mut self,
        app: &mut AppState,
        config: crate::windowing::window::OverlayWindowConfig,
    ) -> anyhow::Result<OverlayID> {
        anyhow::ensure!(matches!(config.category, OverlayCategory::Screen), "not a screen");
        anyhow::ensure!(config.name.starts_with("vr-platform-dynamic-"), "invalid namespace");
        anyhow::ensure!(self.lookup(&config.name).is_none(), "duplicate overlay");
        let count = self.overlays.values().filter(|o| {
            o.config.name.starts_with("vr-platform-dynamic-")
        }).count();
        anyhow::ensure!(count < 6, "dynamic screen capacity");
        let name = config.name.clone();
        let id = self.add(
            OverlayWindowData {
                birthframe: FRAME_COUNTER.load(Ordering::Relaxed),
                ..OverlayWindowData::from_config(config)
            },
            app,
        );
        anyhow::ensure!(self.lookup(&name) == Some(id), "registration mismatch");
        Ok(id)
    }

    /// Only remove an exact dynamic overlay handle. A same-frame drop may
    /// be deferred by upstream; report that explicitly, never falsely ACK.
    #[allow(dead_code)]
    pub(crate) fn drop_dynamic_screen(
        &mut self,
        app: &mut AppState,
        id: OverlayID,
    ) -> anyhow::Result<()> {
        let overlay = self.overlays.get(id).context("unknown overlay")?;
        anyhow::ensure!(
            matches!(overlay.config.category, OverlayCategory::Screen)
                && overlay.config.name.starts_with("vr-platform-dynamic-"),
            "not a managed dynamic screen"
        );
        anyhow::ensure!(
            overlay.birthframe < FRAME_COUNTER.load(Ordering::Relaxed),
            "drop deferred until next frame"
        );
        self.handle_task(app, OverlayTask::Drop(OverlaySelector::Id(id)))?;
        anyhow::ensure!(self.overlays.get(id).is_none(), "overlay still registered");
        Ok(())
    }

    #[allow(clippy::too_many_lines)]
    pub fn handle_task""")
