"""Add single-use Portal-authorized remote transport; leave legacy paths unchanged."""
from pathlib import Path
p = Path("wlx-capture/src/pipewire.rs")
s = p.read_text()
def edit(old, new):
    global s
    if s.count(old) != 1:
        raise RuntimeError(f"unexpected anchor: {old[:80]}")
    s = s.replace(old, new, 1)
edit("use std::any::Any;", """use std::any::Any;
use std::os::fd::OwnedFd;""")
edit("#[derive(Default)]\nstruct StreamData", """/// A single user-selected virtual stream. The session remains owned by the caller.
pub struct PortalRemote<'a> {
    session: ashpd::desktop::Session<'a, Screencast<'a>>,
    node_id: u32,
    fd: Option<OwnedFd>,
}
impl<'a> PortalRemote<'a> {
    /// Explicit interactive selection, no restore token or persistent permission.
    pub async fn select_virtual(proxy: &Screencast<'a>) -> Result<Self, AshpdError> {
        let session = proxy.create_session().await?;
        let selected = async {
            proxy.select_sources(&session, CursorMode::Hidden, SourceType::Virtual.into(),
                false, None, PersistMode::DoNot).await?;
            let response = proxy.start(&session, None).await?.response()?;
            if response.streams().len() != 1 {
                return Err(ashpd::Error::NoResponse);
            }
            let node_id = response.streams()[0].pipe_wire_node_id();
            let fd = proxy.open_pipe_wire_remote(&session).await?;
            Ok((node_id, fd))
        }.await;
        match selected {
            Ok((node_id, fd)) => Ok(Self { session, node_id, fd: Some(fd) }),
            Err(e) => { let _ = session.close().await; Err(e) }
        }
    }
    pub fn node_id(&self) -> u32 { self.node_id }
    /// The caller must retain this session until capture ends.
    pub fn take_remote(&mut self) -> Option<OwnedFd> { self.fd.take() }
    pub async fn close(self) -> Result<(), AshpdError> { self.session.close().await }
}

#[derive(Default)]
struct StreamData""")
edit("    handle: Option<JoinHandle<Result<(), Error>>>,", """    handle: Option<JoinHandle<Result<(), Error>>>,
    portal_remote: Option<OwnedFd>,
    portal_only: bool,""")
edit("            handle: None,", """            handle: None,
            portal_remote: None,
            portal_only: false,""")
edit("impl<R> Drop for PipewireCapture<R>", """impl<R: Any + Send> PipewireCapture<R> {
    /// No default-remote fallback. Caller must keep the Portal session alive.
    /// This experimental path is not exposed to dynamic IPC.
    pub fn from_portal_remote(name: Arc<str>, remote: &mut PortalRemote<'_>) -> Option<Self> {
        let fd = remote.take_remote()?;
        let mut capture = Self::new(name, remote.node_id());
        capture.portal_remote = Some(fd);
        capture.portal_only = true;
        Some(capture)
    }
}

impl<R> Drop for PipewireCapture<R>""")
edit("        let (tx_frame, rx_frame) = mpsc::sync_channel(2);", """        if self.portal_only && self.portal_remote.is_none() {
            log::error!("portal capture cannot be initialized twice");
            return;
        }
        let portal_remote = self.portal_remote.take();
        let (tx_frame, rx_frame) = mpsc::sync_channel(2);""")
edit("                    node_id,\n                    formats,", """                    node_id,
                    portal_remote,
                    formats,""")
edit("    node_id: u32,\n    dmabuf_formats: Vec<DrmFormat>,", """    node_id: u32,
    portal_remote: Option<OwnedFd>,
    dmabuf_formats: Vec<DrmFormat>,""")
edit("    let core = context.connect(None)?;", """    let portal_only = portal_remote.is_some();
    let core = match portal_remote {
        Some(fd) => context.connect_fd(fd, None)?,
        None => context.connect(None)?,
    };""")
edit("    let stream = Stream::new(\n        &core,\n        &name,\n        properties! {", """    let mut props = properties! {""")
edit('            *pw::keys::MEDIA_ROLE => "Screen",\n        },\n    )?;', """            *pw::keys::MEDIA_ROLE => "Screen",
        };
    if portal_only {
        props.insert("node.dont-reconnect", "true");
    }
    let stream = Stream::new(&core, &name, props)?;""")
p.write_text(s)
