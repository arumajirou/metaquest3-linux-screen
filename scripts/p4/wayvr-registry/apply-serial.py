"""Resolve serial on the same restricted core, then request serial targeting.
Experimental: registry observation is not proof of the actual negotiated link.
"""
from pathlib import Path
p = Path("wlx-capture/src/pipewire.rs")
s = p.read_text()
def edit(old, new):
    global s
    if s.count(old) != 1:
        raise RuntimeError(f"unexpected anchor: {old[:80]}")
    s = s.replace(old, new, 1)
edit("    let mut props = properties! {", """    // Keep registry and listeners alive for the entire capture.
    let serial = std::rc::Rc::new(std::cell::Cell::new(None::<u64>));
    let removed = std::rc::Rc::new(std::cell::Cell::new(false));
    let registry = if portal_only { Some(core.get_registry()?) } else { None };
    let _registry_listener = registry.as_ref().map(|registry| {
        let serial = serial.clone();
        let removed = removed.clone();
        let loop_on_remove = main_loop.clone();
        registry.add_listener_local()
            .global(move |global| {
                if global.id != node_id || global.type_ != pw::types::ObjectType::Node { return; }
                if let Some(value) = global.props.as_ref().and_then(|p| p.get("object.serial"))
                    .and_then(|v| v.parse::<u64>().ok()).filter(|v| *v != 0) {
                    serial.set(Some(value));
                }
            })
            .global_remove(move |id| {
                if id == node_id {
                    removed.set(true);
                    loop_on_remove.quit();
                }
            }).register()
    });
    let target_serial = if portal_only {
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(3);
        while serial.get().is_none() && !removed.get() && std::time::Instant::now() < deadline {
            main_loop.loop_().iterate(std::time::Duration::from_millis(50));
        }
        if removed.get() || serial.get().is_none() {
            eprintln!("PORTAL_SOURCE_SERIAL=REJECTED");
            return Err(Error::CreationFailed);
        }
        let value = serial.get().expect("serial checked");
        eprintln!("PORTAL_SOURCE_SERIAL=OBSERVED node={} serial={}", node_id, value);
        Some(value)
    } else { None };
    let mut props = properties! {""")
edit('        props.insert("node.dont-reconnect", "true");', """        props.insert("node.dont-reconnect", "true");
        props.insert("node.dont-fallback", "true");
        props.insert("target.object", target_serial.expect("portal serial").to_string());""")
edit("        Some(node_id),\n        StreamFlags::AUTOCONNECT | StreamFlags::MAP_BUFFERS,", """        if portal_only { None } else { Some(node_id) },
        StreamFlags::AUTOCONNECT | StreamFlags::MAP_BUFFERS |
            if portal_only { StreamFlags::DONT_RECONNECT } else { StreamFlags::empty() },""")
p.write_text(s)
