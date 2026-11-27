"""06B/C: internal capture factory and render-readiness bridge; no IPC exposure."""
from pathlib import Path

def edit(path, old, new):
    file = Path(path)
    data = file.read_text()
    if data.count(old) != 1:
        raise RuntimeError(f"unexpected source anchor: {path}")
    file.write_text(data.replace(old, new, 1))

edit("wayvr/src/overlays/screen/mod.rs", "pub mod pw;", """pub mod pw;
#[cfg(feature = "pipewire")]
pub(crate) mod dynamic;""")

edit("wayvr/src/windowing/manager.rs", """    /// Only remove an exact dynamic overlay handle.""", """    /// Query the frame metadata of an exact managed screen, not XR presentation.
    #[allow(dead_code)]
    pub(crate) fn dynamic_frame_extent(
        &mut self,
        id: OverlayID,
    ) -> anyhow::Result<Option<[u32; 2]>> {
        let o = self.overlays.get_mut(id).context("unknown overlay")?;
        anyhow::ensure!(
            matches!(o.config.category, OverlayCategory::Screen)
                && o.config.name.starts_with("vr-platform-dynamic-"),
            "not a dynamic screen"
        );
        Ok(o.config.backend.frame_meta().map(|meta| meta.extent))
    }

    /// Only remove an exact dynamic overlay handle.""")
