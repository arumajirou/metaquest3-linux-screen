"""Latch source identity, expose explicit revocation and worker state.
No Link visibility assumption; actual link identity remains uncertified.
"""
from pathlib import Path
p = Path("wlx-capture/src/pipewire.rs")
s = p.read_text()
def edit(old,new):
    global s
    if s.count(old)!=1: raise RuntimeError(f"unexpected anchor: {old[:80]}")
    s=s.replace(old,new,1)
edit("    pub async fn close(self) -> Result<(), AshpdError>", """    pub async fn revoke(&self) -> Result<(), AshpdError> { self.session.close().await }
    pub async fn close(self) -> Result<(), AshpdError>""")
edit("    pub fn from_portal_remote(name: Arc<str>", """    pub fn worker_finished(&self) -> bool {
        self.handle.as_ref().is_some_and(|h| h.is_finished())
    }
    pub fn from_portal_remote(name: Arc<str>""")
edit("        let loop_on_remove = main_loop.clone();", """        let loop_on_remove = main_loop.clone();
        let loop_on_change = main_loop.clone();
        let invalid = removed.clone();""")
edit("                    serial.set(Some(value));", """                    match serial.get() {
                        None => serial.set(Some(value)),
                        Some(old) if old == value => {},
                        Some(_) => {
                            invalid.set(true);
                            loop_on_change.quit();
                            eprintln!("PORTAL_SERIAL_CHANGED=REJECTED");
                        }
                    }""")
edit("                if id == node_id {", """                if id == node_id {
                    eprintln!("PORTAL_SOURCE_REMOVED node={}", node_id);""")
edit("            let u = user_data;\n            move |stream, format| {", """            let u = user_data;
            let serial = serial.clone();
            let removed = removed.clone();
            move |stream, format| {
                if portal_only && (removed.get() || serial.get() != target_serial) {
                    while let Some(buffer) = stream.dequeue_buffer() { drop(buffer); }
                    return;
                }""")
p.write_text(s)
