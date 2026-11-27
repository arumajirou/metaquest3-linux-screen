"""Own the session in the dormant lifecycle and explicitly close on cleanup.
Close currently uses the existing futures executor synchronously; runtime
activation remains blocked until nonblocking bounded cleanup is implemented.
"""
from pathlib import Path
p=Path("wayvr/src/overlays/screen/dynamic_lifecycle.rs")
s=p.read_text()
def edit(old,new):
    global s
    if s.count(old)!=1: raise RuntimeError(f"unexpected anchor: {old}")
    s=s.replace(old,new,1)
edit("struct Entry {","struct Entry<'a> {\n    remote: PortalRemote<'a>,")
edit("pub(crate) struct Lifecycle {","pub(crate) struct Lifecycle<'a> {")
edit("entries: BTreeMap<u64, Entry>,","entries: BTreeMap<u64, Entry<'a>>,")
edit("impl Lifecycle {","impl<'a> Lifecycle<'a> {")
edit("remote: &mut PortalRemote<'_>,","mut remote: PortalRemote<'a>,")
edit("register(app, manager, remote, source, extent, name)?;","""match register(app, manager, &mut remote, source, extent, name) {
            Ok(capture) => capture,
            Err(err) => {
                if let Err(close_err) = futures::executor::block_on(remote.close()) {
                    log::error!("portal close after registration failure: {close_err}");
                }
                return Err(err);
            }
        };""")
edit("            anyhow::bail!(\"registry rejected add\");","""            if let Err(err) = futures::executor::block_on(remote.close()) {
                log::error!("portal close after registry rejection: {err}");
            }
            anyhow::bail!("registry rejected add");""")
edit("            Entry {","            Entry {\n                remote,")
edit("                        self.registry = staged;","""                        // Retain the reservation if closing the session fails.
                        if let Err(err) = futures::executor::block_on(e.remote.revoke()) {
                            e.phase = Phase::CleanupBlocked;
                            events.push((e.screen.handle, format!("portal_close_blocked: {err}")));
                            continue;
                        }
                        self.registry = staged;""")
p.write_text(s)
