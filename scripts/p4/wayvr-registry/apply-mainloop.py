"""Wire lifecycle ticking into OpenXR; no externally reachable add path."""
from pathlib import Path
p = Path("wayvr/src/backend/openxr/mod.rs")
s = p.read_text()
def edit(old, new):
    global s
    if s.count(old) != 1:
        raise RuntimeError("unexpected OpenXR anchor")
    s = s.replace(old, new, 1)
edit("    let mut due_tasks = VecDeque::with_capacity(4);", """    let mut due_tasks = VecDeque::with_capacity(4);
    #[cfg(feature = "pipewire")]
    let mut dynamic_lifecycle = crate::overlays::screen::dynamic_lifecycle::Lifecycle::default();""")
edit("        while let Some(o) = overlays.pop_dropped() {", """        #[cfg(feature = "pipewire")]
        for (handle, event) in dynamic_lifecycle.tick(&mut app, &mut overlays) {
            log::info!("dynamic_screen id={} generation={} event={}", handle.id, handle.generation, event);
        }

        while let Some(o) = overlays.pop_dropped() {""")
p.write_text(s)
