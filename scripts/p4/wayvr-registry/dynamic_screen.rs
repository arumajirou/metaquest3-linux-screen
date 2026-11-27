//! Experimental registry. No socket or capture side effects.
use std::collections::BTreeMap;
use serde::{Deserialize, Serialize};
pub const EXTENSION_VERSION: u32 = 1;
pub const MAX_SCREENS: usize = 6;
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Source { pub node_id: u32, pub object_serial: u64 }
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Extent { pub width: u32, pub height: u32 }
impl Extent {
    fn valid(self) -> bool {
        (320..=7680).contains(&self.width) && (240..=4320).contains(&self.height)
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Handle { pub id: u64, pub generation: u64 }
#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub enum Request {
    Capabilities, List,
    Add { source: Source, extent: Extent },
    Update { handle: Handle, extent: Extent },
    Remove { handle: Handle },
}
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
pub struct Screen { pub handle: Handle, pub source: Source, pub extent: Extent }
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
pub enum Error { Invalid, Capacity, Duplicate, NotFound, Forbidden, Stale, Exhausted }
#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
pub enum Response { Capabilities { version: u32, max_screens: usize }, List(Vec<Screen>), Changed(Screen), Removed(Handle), Rejected(Error) }
/// Must be allocated by a trusted server, never decoded from a client request.
/// Session-scoped; reconnect and actual PipeWire validation are not implemented.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Owner(pub u64);
#[derive(Clone, Default)]
pub struct Registry { next_id: u64, screens: BTreeMap<u64, (Owner, Screen)> }
impl Registry {
    pub fn apply(&mut self, owner: Owner, request: Request) -> Response {
        self.apply_inner(owner, request).unwrap_or_else(Response::Rejected)
    }
    fn checked(&self, owner: Owner, handle: Handle) -> Result<Screen, Error> {
        let (actual, screen) = self.screens.get(&handle.id).ok_or(Error::NotFound)?;
        if *actual != owner { return Err(Error::Forbidden); }
        if screen.handle != handle { return Err(Error::Stale); }
        Ok(*screen)
    }
    fn apply_inner(&mut self, owner: Owner, request: Request) -> Result<Response, Error> {
        match request {
            Request::Capabilities => Ok(Response::Capabilities { version: EXTENSION_VERSION, max_screens: MAX_SCREENS }),
            Request::List => Ok(Response::List(self.screens.values().filter(|(o, _)| *o == owner).map(|(_, s)| *s).collect())),
            Request::Add { source, extent } => {
                if source.node_id == u32::MAX || source.object_serial == 0 || !extent.valid() { return Err(Error::Invalid); }
                if self.screens.values().any(|(_, s)| s.source.node_id == source.node_id || s.source.object_serial == source.object_serial) { return Err(Error::Duplicate); }
                if self.screens.len() >= MAX_SCREENS { return Err(Error::Capacity); }
                let id = self.next_id.checked_add(1).ok_or(Error::Exhausted)?;
                let screen = Screen { handle: Handle { id, generation: 1 }, source, extent };
                self.next_id = id;
                self.screens.insert(id, (owner, screen));
                Ok(Response::Changed(screen))
            }
            Request::Update { handle, extent } => {
                let mut screen = self.checked(owner, handle)?;
                if !extent.valid() { return Err(Error::Invalid); }
                screen.handle.generation = handle.generation.checked_add(1).ok_or(Error::Exhausted)?;
                screen.extent = extent;
                self.screens.insert(handle.id, (owner, screen));
                Ok(Response::Changed(screen))
            }
            Request::Remove { handle } => {
                self.checked(owner, handle)?;
                self.screens.remove(&handle.id);
                Ok(Response::Removed(handle))
            }
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    const A: Owner = Owner(1);
    const B: Owner = Owner(2);
    const E: Extent = Extent { width: 1920, height: 1080 };
    fn add(n: u32) -> Request { Request::Add { source: Source { node_id: n, object_serial: u64::from(n) + 100 }, extent: E } }
    fn created(r: Response) -> Screen { match r { Response::Changed(s) => s, _ => panic!("expected change: {r:?}") } }
    #[test] fn lifecycle() {
        let mut r = Registry::default();
        let s = created(r.apply(A, add(1)));
        let t = created(r.apply(A, Request::Update { handle: s.handle, extent: E }));
        assert_eq!(t.handle.generation, 2);
        assert_eq!(r.apply(A, Request::Remove { handle: s.handle }), Response::Rejected(Error::Stale));
        assert_eq!(r.apply(A, Request::Remove { handle: t.handle }), Response::Removed(t.handle));
        assert_ne!(created(r.apply(A, add(1))).handle.id, s.handle.id);
    }
    #[test] fn ownership() {
        let mut r = Registry::default(); let s = created(r.apply(A, add(1)));
        assert_eq!(r.apply(B, Request::List), Response::List(vec![]));
        assert_eq!(r.apply(B, Request::Remove { handle: s.handle }), Response::Rejected(Error::Forbidden));
        assert_eq!(r.apply(A, Request::List), Response::List(vec![s]));
    }
    #[test] fn capacity_and_duplicate() {
        let mut r = Registry::default();
        for n in 1..=6 { created(r.apply(A, add(n))); }
        assert_eq!(r.apply(B, add(1)), Response::Rejected(Error::Duplicate));
        assert_eq!(r.apply(A, add(7)), Response::Rejected(Error::Capacity));
    }
    #[test] fn invalid_update_atomic() {
        let mut r = Registry::default(); let s = created(r.apply(A, add(1)));
        assert_eq!(r.apply(A, Request::Update { handle: s.handle, extent: Extent { width: 0, height: 0 } }), Response::Rejected(Error::Invalid));
        assert_eq!(r.apply(A, Request::List), Response::List(vec![s]));
    }
    #[test] fn json_roundtrip_and_legacy() {
        let req = add(1); let encoded = serde_json::to_vec(&req).unwrap();
        assert_eq!(serde_json::from_slice::<Request>(&encoded).unwrap(), req);
        assert!(serde_json::from_str::<Request>(r#"{"Add":{"source":{"node_id":1,"object_serial":2},"extent":{"width":1920,"height":1080},"owner":1}}"#).is_err());
        assert_eq!(crate::ipc::PROTOCOL_VERSION, 3);
        let legacy = crate::packet_client::PacketClient::WvrWindowList(42);
        assert_eq!(serde_json::to_string(&legacy).unwrap(), r#"{"WvrWindowList":42}"#);
    }
}
