//! Linux x86_64 isolated peer-authenticated mock endpoint.
use crate::dynamic_screen::{Owner, Registry};
use crate::dynamic_transport::{Message, Reply, Session, receive, send};
use std::{io, os::{fd::AsRawFd, unix::net::UnixStream}};
use std::ffi::c_int;
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Peer { pub pid: c_int, pub uid: u32, pub gid: u32 }
// Linux x86_64 ABI: SOL_SOCKET=1, SO_PEERCRED=17, socklen_t=u32.
unsafe extern "C" {
    fn getsockopt(fd: c_int, level: c_int, opt: c_int, value: *mut Peer, len: *mut u32) -> c_int;
}
pub fn peer(stream: &UnixStream) -> io::Result<Peer> {
    let mut cred = Peer { pid: 0, uid: 0, gid: 0 };
    let mut len = std::mem::size_of::<Peer>() as u32;
    // SAFETY: live socket fd and writable ABI-compatible credential and length buffers.
    let rc = unsafe { getsockopt(stream.as_raw_fd(), 1, 17, &mut cred, &mut len) };
    if rc != 0 { return Err(io::Error::last_os_error()); }
    if len as usize != std::mem::size_of::<Peer>() || cred.pid <= 0 {
        return Err(io::ErrorKind::InvalidData.into());
    }
    Ok(cred)
}
pub fn authorize(stream: &UnixStream, expected: Peer) -> io::Result<()> {
    if peer(stream)? != expected { return Err(io::ErrorKind::PermissionDenied.into()); }
    Ok(())
}
/// Bounded mock session only. Expected credentials and owner are server inputs.
/// No real screen side effects. No reconnect or persistent registry.
pub fn serve_mock(stream: &mut UnixStream, expected: Peer, owner: Owner, calls: usize) -> io::Result<()> {
    authorize(stream, expected)?;
    if calls > 256 { return Err(io::ErrorKind::InvalidInput.into()); }
    let mut registry = Registry::default();
    let mut session = Session::new(owner);
    let message: Message = receive(stream)?;
    let reply = session.dispatch(&mut registry, message, false);
    send(stream, &reply)?;
    if reply != Reply::Ready { return Err(io::ErrorKind::PermissionDenied.into()); }
    for _ in 0..calls {
        let message = receive(stream)?;
        let reply = session.dispatch(&mut registry, message, false);
        send(stream, &reply)?;
    }
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    use crate::dynamic_screen::{Request, Response, Source, Extent, EXTENSION_VERSION};
    use std::{fs, os::unix::{fs::DirBuilderExt, net::UnixListener}, path::PathBuf, sync::atomic::{AtomicU64, Ordering}};
    unsafe extern "C" { fn geteuid() -> u32; fn getegid() -> u32; }
    fn self_peer() -> Peer {
        // SAFETY: no arguments or pointer access.
        Peer { pid: std::process::id() as c_int, uid: unsafe { geteuid() }, gid: unsafe { getegid() } }
    }
    fn hello() -> Message { Message::Hello { version: EXTENSION_VERSION } }
    #[test] fn kernel_peer_identity() {
        let (a, b) = UnixStream::pair().unwrap();
        assert_eq!(peer(&a).unwrap(), self_peer());
        authorize(&b, self_peer()).unwrap();
    }
    #[test] fn peer_mismatch_denied() {
        let (mut a, _b) = UnixStream::pair().unwrap();
        let mut expected = self_peer(); expected.uid ^= 1;
        assert_eq!(serve_mock(&mut a, expected, Owner(1), 0).unwrap_err().kind(), io::ErrorKind::PermissionDenied);
    }
    #[test] fn bad_handshake_denied() {
        let (mut a, mut b) = UnixStream::pair().unwrap();
        send(&mut a, &Message::Hello { version: 0 }).unwrap();
        assert_eq!(serve_mock(&mut b, self_peer(), Owner(1), 0).unwrap_err().kind(), io::ErrorKind::PermissionDenied);
        assert!(matches!(receive::<Reply>(&mut a).unwrap(), Reply::Reject { .. }));
    }
    struct PrivateDir(PathBuf);
    impl Drop for PrivateDir {
        fn drop(&mut self) {
            let _ = fs::remove_file(self.0.join("ipc.sock"));
            let _ = fs::remove_dir(&self.0);
        }
    }
    #[test] fn named_socket_lifecycle() {
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let path = std::env::temp_dir().join(format!("wvr-peer-{}-{}", std::process::id(), SEQ.fetch_add(1, Ordering::Relaxed)));
        fs::DirBuilder::new().mode(0o700).create(&path).unwrap();
        let dir = PrivateDir(path);
        let listener = UnixListener::bind(dir.0.join("ipc.sock")).unwrap();
        let mut client = UnixStream::connect(dir.0.join("ipc.sock")).unwrap();
        let (mut server, _) = listener.accept().unwrap();
        let expected = self_peer();
        let thread = std::thread::spawn(move || serve_mock(&mut server, expected, Owner(1), 3).unwrap());
        send(&mut client, &hello()).unwrap();
        assert_eq!(receive::<Reply>(&mut client).unwrap(), Reply::Ready);
        let request = Request::Add { source: Source { node_id: 1, object_serial: 2 }, extent: Extent { width: 1920, height: 1080 } };
        let msg = Message::Call { id: 1, request };
        send(&mut client, &msg).unwrap();
        let ack = receive::<Reply>(&mut client).unwrap();
        let screen = match &ack { Reply::Ack { id: 1, result: Response::Changed(s) } => *s, _ => panic!("unexpected ACK") };
        send(&mut client, &msg).unwrap();
        assert_eq!(receive::<Reply>(&mut client).unwrap(), ack);
        send(&mut client, &Message::Call { id: 2, request: Request::Remove { handle: screen.handle } }).unwrap();
        assert_eq!(receive::<Reply>(&mut client).unwrap(), Reply::Ack { id: 2, result: Response::Removed(screen.handle) });
        thread.join().unwrap();
    }
}
