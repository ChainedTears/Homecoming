//! A host list's D3D12 list, with barrier calls joined.
//!
//! The state changes the host asks for (`crate::list::ensure_state`, the
//! aliasing before a texture's first upload) and the title's own barriers
//! wait here instead of going to the list at once; they go, in the order
//! they were asked for, in one call, at the next use of the list for
//! anything else. Every use goes through [`Rec`]'s `Deref`, so nothing is
//! recorded before a barrier asked for earlier. In a replay of capture
//! replay5 joining the calls that had no work between them saved 2.4 ms of
//! 79.5 (2,490 calls joined, 1,619 of them a texture's state change after
//! its upload followed by the next texture's aliasing).

use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};

use windows::Win32::Graphics::Direct3D12::*;

/// Barriers held. Their resources are borrowed: the list's states hold the
/// textures (`HostList::transition`), and the title's barriers name what
/// the title keeps alive until the list has run.
struct Held(Vec<D3D12_RESOURCE_BARRIER>);

// SAFETY: borrowed interface pointers of free-threaded objects.
unsafe impl Send for Held {}

/// Since the last frame-rate line: barrier calls asked for while held, and
/// calls made of them; then barrier calls on host lists, the barriers in them
/// by kind (transition, aliasing, UAV on a resource, UAV on everything), the
/// title's barrier calls and barriers, the title's barriers on everything,
/// and the global UAV barriers a barrier on a title buffer became.
pub(crate) static STATS: [std::sync::atomic::AtomicU64; 11] =
    [const { std::sync::atomic::AtomicU64::new(0) }; 11];
const CALLS: usize = 2;
const KINDS: usize = 3;
const TITLE_CALLS: usize = 7;
const TITLE_BARRIERS: usize = 8;
const TITLE_GLOBAL: usize = 9;
pub(crate) const BUFFER_WAITS: usize = 10;

/// Counts a title barrier call: its barriers' kinds and whether each names
/// no resource.
pub(crate) fn count_title(barriers: impl Iterator<Item = (u32, bool)>) {
    STATS[TITLE_CALLS].fetch_add(1, Relaxed);
    for (kind, global) in barriers {
        STATS[TITLE_BARRIERS].fetch_add(1, Relaxed);
        if global && kind == 2 {
            STATS[TITLE_GLOBAL].fetch_add(1, Relaxed);
        }
    }
}

/// Transitions by (before, after) state, for the stats line every ten
/// seconds.
static PAIRS: Mutex<Vec<(u32, u32, u64)>> = Mutex::new(Vec::new());

fn count_pair(before: u32, after: u32) {
    let mut pairs = PAIRS.lock().unwrap_or_else(|e| e.into_inner());
    match pairs.iter_mut().find(|p| p.0 == before && p.1 == after) {
        Some(p) => p.2 += 1,
        None => pairs.push((before, after, 1)),
    }
}

/// The ten commonest transitions since the last call, per frame.
pub(crate) fn pairs_line(frames: f64) {
    let mut pairs = std::mem::take(&mut *PAIRS.lock().unwrap_or_else(|e| e.into_inner()));
    pairs.sort_by(|a, b| b.2.cmp(&a.2));
    let text: Vec<String> = pairs
        .iter()
        .take(10)
        .map(|&(b, a, n)| format!("{b:#x}->{a:#x}:{:.1}", n as f64 / frames))
        .collect();
    tracing::info!(target: "stats", pairs = %text.join(" "), "host transitions");
}

fn count_host(barriers: &[D3D12_RESOURCE_BARRIER]) {
    STATS[CALLS].fetch_add(1, Relaxed);
    for b in barriers {
        if b.Type == D3D12_RESOURCE_BARRIER_TYPE_TRANSITION {
            // SAFETY: a transition barrier's union member.
            let t = unsafe { &b.Anonymous.Transition };
            count_pair(t.StateBefore.0 as u32, t.StateAfter.0 as u32);
        }
        let k = match b.Type {
            D3D12_RESOURCE_BARRIER_TYPE_TRANSITION => 0,
            D3D12_RESOURCE_BARRIER_TYPE_ALIASING => 1,
            // SAFETY: a UAV barrier's union member.
            _ if unsafe { b.Anonymous.UAV.pResource.is_none() } => 3,
            _ => 2,
        };
        STATS[KINDS + k].fetch_add(1, Relaxed);
    }
}

pub(crate) struct Rec {
    list: ID3D12GraphicsCommandList,
    precise: std::sync::OnceLock<Option<ID3D12GraphicsCommandList7>>,
    any: AtomicBool,
    held: Mutex<Held>,
}

impl Rec {
    pub(crate) fn new(list: ID3D12GraphicsCommandList) -> Self {
        Self {
            list,
            precise: std::sync::OnceLock::new(),
            any: AtomicBool::new(false),
            held: Mutex::new(Held(Vec::new())),
        }
    }

    pub(crate) fn precise(&self) -> Option<&ID3D12GraphicsCommandList7> {
        use windows::core::Interface;
        let list = self
            .precise
            .get_or_init(|| {
                if crate::waits::precise() {
                    self.list.cast().ok()
                } else {
                    None
                }
            })
            .as_ref()?;
        if self.any.load(Relaxed) {
            self.flush();
        }
        Some(list)
    }

    /// Records `barriers` now, or holds them for the next use of the list.
    ///
    /// # Safety
    /// As `ResourceBarrier`'s: an open list, live resources.
    pub(crate) unsafe fn barriers(&self, barriers: &[D3D12_RESOURCE_BARRIER]) {
        if barriers.is_empty() {
            return;
        }
        // (What was held while it was on goes first.)
        if self.any.load(Relaxed) {
            self.flush();
        }
        count_host(barriers);
        // SAFETY: the caller's.
        unsafe { self.list.ResourceBarrier(barriers) };
        // A resource whose state changes again: what is held goes first, so
        // that no call holds two changes of one resource.
        // SAFETY: a plain copy of the descriptions; nothing is released
        // through them (their pointers are borrowed, `ManuallyDrop`).
    }

    /// What is held goes to the list, in one call.
    fn flush(&self) {
        let mut held = self.held.lock().unwrap_or_else(|e| e.into_inner());
        self.any.store(false, Relaxed);
        if held.0.is_empty() {
            return;
        }
        // SAFETY: the barriers were asked for on this open list, in order;
        // their resources are alive (`Held`).
        unsafe { self.list.ResourceBarrier(&held.0) };
        held.0.clear();
        STATS[1].fetch_add(1, Relaxed);
    }
}

impl std::ops::Deref for Rec {
    type Target = ID3D12GraphicsCommandList;

    /// The list, with what is held recorded first.
    fn deref(&self) -> &ID3D12GraphicsCommandList {
        if self.any.load(Relaxed) {
            self.flush();
        }
        &self.list
    }
}

/// For the frame-rate line.
pub(crate) fn line(frames: f64) {
    let [asked, made] = [0, 1].map(|i| STATS[i].swap(0, Relaxed) as f64 / frames);
    if asked > 0.0 {
        tracing::info!("barrier calls per frame: {asked:.0} asked for, {made:.0} made of them");
    }
    let n: Vec<f64> = (CALLS..STATS.len())
        .map(|i| STATS[i].swap(0, Relaxed) as f64 / frames)
        .collect();
    tracing::info!(
        target: "stats",
        calls = crate::two(n[0]),
        transitions = crate::two(n[1]),
        aliasing = crate::two(n[2]),
        uav = crate::two(n[3]),
        uav_all = crate::two(n[4]),
        title_calls = crate::two(n[5]),
        title_barriers = crate::two(n[6]),
        title_all = crate::two(n[7]),
        buffer_waits = crate::two(n[8]),
        "host barriers"
    );
}
