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
        let links_remove = links.clone();""")
edit("                if global.id != node_id || global.type_ != pw::types::ObjectType::Node { return; }", """                if global.type_ == pw::types::ObjectType::Link {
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
            move |stream, format| {
                if portal_only {
                    let own = stream.node_id();
                    let observed = links.borrow();
                    let mut incoming = observed.values().filter(|(_, input)| *input == own);
                    let expected = incoming.next().is_some_and(|(output, _)| *output == node_id)
                        && incoming.all(|(output, _)| *output == node_id);
                    if removed.get() || serial.get() != target_serial || !expected {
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
