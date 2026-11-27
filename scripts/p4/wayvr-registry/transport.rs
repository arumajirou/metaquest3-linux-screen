//! Isolated experimental transport; never binds the production WayVR socket.
use crate::dynamic_screen::{Owner, Registry, Request, Response, EXTENSION_VERSION};
use serde::{Deserialize, Serialize};
use std::{io::{self, Read, Write}, os::unix::net::UnixStream, time::{Duration, Instant}};
const LIMIT: usize = 128 * 1024;
const MAX_REQUESTS: u64 = 256;
const DEADLINE: Duration = Duration::from_secs(2);
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub enum Message { Hello { version: u32 }, Call { id: u64, request: Request } }
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub enum Reply { Ready, Ack { id: u64, result: Response }, Reject { reason: String } }
fn invalid() -> io::Error { io::Error::new(io::ErrorKind::InvalidData, "invalid frame") }
fn remaining(start: Instant) -> io::Result<Duration> {
    DEADLINE.checked_sub(start.elapsed()).filter(|d| !d.is_zero())
        .ok_or_else(|| io::Error::new(io::ErrorKind::TimedOut, "frame deadline"))
}
fn read_all(s: &mut UnixStream, mut buf: &mut [u8], start: Instant) -> io::Result<()> {
    while !buf.is_empty() {
        s.set_read_timeout(Some(remaining(start)?))?;
        match s.read(buf) {
            Ok(0) => return Err(io::ErrorKind::UnexpectedEof.into()),
            Ok(n) => buf = &mut buf[n..],
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        }
    }
    Ok(())
}
pub fn receive<T: serde::de::DeserializeOwned>(s: &mut UnixStream) -> io::Result<T> {
    let start = Instant::now();
    let mut header = [0; 4];
    read_all(s, &mut header, start)?;
    let len = u32::from_be_bytes(header) as usize;
    if len == 0 || len > LIMIT { return Err(invalid()); }
    let mut data = vec![0; len];
    read_all(s, &mut data, start)?;
    serde_json::from_slice(&data).map_err(|_| invalid())
}
fn encode<T: Serialize>(value: &T) -> io::Result<Vec<u8>> {
    let data = serde_json::to_vec(value).map_err(|_| invalid())?;
    if data.is_empty() || data.len() > LIMIT { return Err(invalid()); }
    let mut frame = (data.len() as u32).to_be_bytes().to_vec();
    frame.extend(data);
    Ok(frame)
}
pub fn send<T: Serialize>(s: &mut UnixStream, value: &T) -> io::Result<()> {
    let frame = encode(value)?;
    let start = Instant::now();
    let mut buf = frame.as_slice();
    while !buf.is_empty() {
        s.set_write_timeout(Some(remaining(start)?))?;
        match s.write(buf) {
            Ok(0) => return Err(io::ErrorKind::WriteZero.into()),
            Ok(n) => buf = &buf[n..],
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        }
    }
    Ok(())
}
/// Owner must come from trusted caller. This is NOT peer credential authentication.
pub struct Session {
    owner: Owner,
    ready: bool,
    last: Option<(u64, Request, Reply)>,
}
impl Session {
    pub fn new(owner: Owner) -> Self { Self { owner, ready: false, last: None } }
    fn reject(reason: &str) -> Reply { Reply::Reject { reason: reason.into() } }
    pub fn dispatch(&mut self, registry: &mut Registry, msg: Message, mock_fail: bool) -> Reply {
        match msg {
            Message::Hello { version } if !self.ready && version == EXTENSION_VERSION => {
                self.ready = true; Reply::Ready
            }
            Message::Hello { .. } => Self::reject("handshake"),
            Message::Call { .. } if !self.ready => Self::reject("handshake required"),
            Message::Call { id, request } => {
                if let Some((old, previous, reply)) = &self.last {
                    if id == *old && request == *previous { return reply.clone(); }
                    if id <= *old { return Self::reject("stale or conflicting id"); }
                }
                if id == 0 || id > MAX_REQUESTS { return Self::reject("id out of range"); }
                let mut staged = registry.clone();
                let result = staged.apply(self.owner, request.clone());
                let reply = if mock_fail { Self::reject("mock backend failure") }
                    else { *registry = staged; Reply::Ack { id, result } };
                self.last = Some((id, request, reply.clone()));
                reply
            }
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    use crate::dynamic_screen::{Source, Extent};
    fn add() -> Request { Request::Add { source: Source { node_id: 1, object_serial: 9 }, extent: Extent { width: 1920, height: 1080 } } }
    fn hello() -> Message { Message::Hello { version: EXTENSION_VERSION } }
    fn call(id: u64, request: Request) -> Message { Message::Call { id, request } }
    #[test] fn handshake_and_replay() {
        let mut r = Registry::default(); let mut s = Session::new(Owner(1));
        assert!(matches!(s.dispatch(&mut r, call(1, add()), false), Reply::Reject { .. }));
        assert_eq!(s.dispatch(&mut r, hello(), false), Reply::Ready);
        let a = s.dispatch(&mut r, call(1, add()), false);
        assert!(matches!(a, Reply::Ack { result: Response::Changed(_), .. }));
        assert_eq!(s.dispatch(&mut r, call(1, add()), false), a);
        assert!(matches!(s.dispatch(&mut r, call(1, Request::List), false), Reply::Reject { .. }));
    }
    #[test] fn rollback_and_owner() {
        let mut r = Registry::default(); let mut s = Session::new(Owner(1));
        s.dispatch(&mut r, hello(), false);
        assert!(matches!(s.dispatch(&mut r, call(1, add()), true), Reply::Reject { .. }));
        assert_eq!(r.apply(Owner(1), Request::List), Response::List(vec![]));
        assert!(matches!(s.dispatch(&mut r, call(2, add()), false), Reply::Ack { result: Response::Changed(_), .. }));
        assert_eq!(r.apply(Owner(2), Request::List), Response::List(vec![]));
    }
    #[test] fn fragmented_socket() {
        let (mut a, mut b) = UnixStream::pair().unwrap();
        let worker = std::thread::spawn(move || {
            let frame = encode(&hello()).unwrap();
            for byte in frame { a.write_all(&[byte]).unwrap(); }
            assert_eq!(receive::<Reply>(&mut a).unwrap(), Reply::Ready);
        });
        let mut s = Session::new(Owner(1)); let mut r = Registry::default();
        let m = receive::<Message>(&mut b).unwrap();
        send(&mut b, &s.dispatch(&mut r, m, false)).unwrap();
        worker.join().unwrap();
    }
    #[test] fn invalid_length() {
        let (mut a, mut b) = UnixStream::pair().unwrap();
        a.write_all(&((LIMIT + 1) as u32).to_be_bytes()).unwrap();
        assert_eq!(receive::<Message>(&mut b).unwrap_err().kind(), io::ErrorKind::InvalidData);
    }
    #[test] fn timeout() {
        let (_a, mut b) = UnixStream::pair().unwrap();
        let e = receive::<Message>(&mut b).unwrap_err();
        assert!(matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut));
    }
    #[test] fn truncated_frame() {
        let (mut a, mut b) = UnixStream::pair().unwrap();
        a.write_all(&[0,0,0,9,1]).unwrap(); drop(a);
        assert_eq!(receive::<Message>(&mut b).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
    }
}
