"""Gate frame delivery on observed Link endpoints on the authorized core.
Restricted registries may hide Links; in that case no frames are delivered.
"""
from pathlib import Path
p = Path("wlx-capture/src/pipewire.rs")
s = p.read_text()
def edit(old, new):
    global s
    if s.count(old) != 1:
        raise RuntimeError(f"unexpected anchor: {old[:80]}")
    s = s.replace(old, new, 1)
edit("    let registry = if portal_only", """    let links = std::rc::Rc::new(std::cell::RefCell::new(std::collections::BTreeMap::<u32, (u32, u32)>::new()));
    let registry = if portal_only""")
edit("        let loop_on_remove = main_loop.clone();", """        let loop_on_remove = main_loop.clone();
        let links_add = links.clone();
        let observed_link_count = std::rc::Rc::new(std::cell::Cell::new(0u32));
        let links_remove = links.clone();""")
edit("                if global.id != node_id || global.type_ != pw::types::ObjectType::Node { return; }", """                if global.type_ == pw::types::ObjectType::Link {
                    let count = observed_link_count.get();
                    observed_link_count.set(count.saturating_add(1));
                    if count < 32 {
                        eprintln!("LINK_DIAG_GLOBAL id={} has_props={} output={:?} input={:?}", global.id, global.props.is_some(), global.props.as_ref().and_then(|p| p.get("link.output.node")), global.props.as_ref().and_then(|p| p.get("link.input.node")));
                    }
                    if let Some(p) = global.props.as_ref() {
                        if let (Some(output), Some(input)) = (
                            p.get("link.output.node").and_then(|v| v.parse::<u32>().ok()),
                            p.get("link.input.node").and_then(|v| v.parse::<u32>().ok()),
                        ) {
                            links_add.borrow_mut().insert(global.id, (output, input));
                        }
                    }
                }
                if global.id != node_id || global.type_ != pw::types::ObjectType::Node { return; }""")
edit("                if id == node_id {", """                links_remove.borrow_mut().remove(&id);
                if id == node_id {
                    eprintln!("PORTAL_SOURCE_REMOVED node={}", node_id);""")
edit("            let u = user_data;\n            move |stream, format| {", """            let u = user_data;
            let links = links.clone();
            let serial = serial.clone();
            let removed = removed.clone();
            let mut reported = false;
            let mut denied = 0u64;
            move |stream, format| {
                if portal_only {
                    let own = stream.node_id();
                    let observed = links.borrow();
                    let mut incoming = observed.values().filter(|(_, input)| *input == own);
                    let expected = incoming.next().is_some_and(|(output, _)| *output == node_id)
                        && incoming.all(|(output, _)| *output == node_id);
                    if removed.get() || serial.get() != target_serial || !expected {
                        denied = denied.saturating_add(1);
                        if denied == 1 || denied % 120 == 0 {
                            eprintln!("LINK_DIAG_DENIED count={} own={} source={} links={} serial_match={} removed={} expected={}", denied, own, node_id, observed.len(), serial.get() == target_serial, removed.get(), expected);
                        }
                        // Return buffers without exposing frames to the application.
                        while let Some(buffer) = stream.dequeue_buffer() { drop(buffer); }
                        return;
                    }
                    if !reported {
                        eprintln!("PORTAL_LINK=OBSERVED source={} sink={} serial={}", node_id, own, target_serial.unwrap());
                        reported = true;
                    }
                }""")
p.write_text(s)
