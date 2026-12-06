//! Diagnostics (`VICTORY_WAIT_DEPS=1`, diagnostics builds): whether the title's waits stand
//! between work that depends on each other. Between two waits the dispatches' reads and writes
//! are gathered (the views of their tables: textures by host resource, buffers by title range);
//! a wait is
//! - needed when what is written before it is read or written after it, or what is read before
//!   it is written after it;
//! - unknown when either side has an access this cannot follow (a draw, a root view, a view
//!   picked by a computed index, memory read by address);
//! - free otherwise: the work on its two sides touches nothing in common.
//!
//! Nothing changes: the waits are recorded as before, only counted.

use std::sync::atomic::{AtomicU64, Ordering::Relaxed};

#[derive(Clone, Copy, Debug)]
pub(crate) enum Res {
    Texture(usize),
    /// Start and length in title memory.
    Range(u64, u64),
}

fn overlaps(a: &Res, b: &Res) -> bool {
    match (a, b) {
        (Res::Texture(x), Res::Texture(y)) => x == y,
        (Res::Range(s, n), Res::Range(t, m)) => *s < t + m && *t < s + n,
        _ => false,
    }
}

#[derive(Default)]
struct Side {
    reads: Vec<Res>,
    writes: Vec<Res>,
    /// Why some access cannot be followed: [`Why`] bits.
    unknown: u8,
    work: u32,
}

/// Why a dispatch's accesses cannot be followed.
pub(crate) mod why {
    pub(crate) const DRAW: u8 = 1;
    pub(crate) const ROOT_VIEW: u8 = 2;
    pub(crate) const INDEXED: u8 = 4;
    pub(crate) const MEMORY: u8 = 8;
    pub(crate) const VIEW: u8 = 16;
    pub(crate) const NAMES: [&str; 5] = [
        "draws",
        "root views",
        "computed indices",
        "memory by address",
        "views not followed",
    ];
}

/// Unknown waits by the reasons on their two sides (bit `i`: reason `i` on either side).
static WHY: [AtomicU64; 5] = [const { AtomicU64::new(0) }; 5];

/// One title list's work since its last wait, and the side before that wait.
#[derive(Default)]
pub(crate) struct Seg {
    now: Side,
    before: Option<Side>,
}

/// Waits: needed, unknown, free, with no work on one side; dispatches seen.
static COUNTS: [AtomicU64; 5] = [const { AtomicU64::new(0) }; 5];

pub(crate) fn on() -> bool {
    static ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ON.get_or_init(|| std::env::var_os("VICTORY_WAIT_DEPS").is_some_and(|v| v == "1"))
}

impl Seg {
    /// A dispatch's accesses; `None`: some it does cannot be followed.
    pub(crate) fn dispatch(&mut self, accesses: Result<(Vec<Res>, Vec<Res>), u8>) {
        COUNTS[4].fetch_add(1, Relaxed);
        self.now.work += 1;
        match accesses {
            Ok((reads, writes)) => {
                self.now.reads.extend(reads);
                self.now.writes.extend(writes);
            }
            Err(why) => self.now.unknown |= why,
        }
    }

    /// A draw (its accesses are not followed).
    pub(crate) fn draw(&mut self) {
        self.now.work += 1;
        self.now.unknown |= why::DRAW;
    }

    /// A wait of the title's: the one before it is judged by the work between them.
    pub(crate) fn wait(&mut self) {
        let now = std::mem::take(&mut self.now);
        if let Some(before) = self.before.take() {
            judge(&before, &now);
        }
        self.before = Some(now);
    }
}

fn judge(a: &Side, b: &Side) {
    let at = if a.work == 0 || b.work == 0 {
        3
    } else if a.unknown | b.unknown != 0 {
        let bits = a.unknown | b.unknown;
        for (i, w) in WHY.iter().enumerate() {
            if bits & (1 << i) != 0 {
                w.fetch_add(1, Relaxed);
            }
        }
        1
    } else {
        let hit = |xs: &[Res], ys: &[Res]| xs.iter().any(|x| ys.iter().any(|y| overlaps(x, y)));
        if hit(&a.writes, &b.reads) || hit(&a.writes, &b.writes) || hit(&a.reads, &b.writes) {
            0
        } else {
            2
        }
    };
    COUNTS[at].fetch_add(1, Relaxed);
}

/// For the frame-rate line: the counts since the last one, per frame.
pub(crate) fn line(frames: f64) {
    if !on() || frames <= 0.0 {
        return;
    }
    let n: Vec<f64> = COUNTS
        .iter()
        .map(|c| c.swap(0, Relaxed) as f64 / frames)
        .collect();
    let reasons: Vec<String> = WHY
        .iter()
        .zip(why::NAMES)
        .map(|(w, name)| format!("{name} {:.0}", w.swap(0, Relaxed) as f64 / frames))
        .collect();
    tracing::info!(
        "unknown waits per frame by what is on their sides: {}",
        reasons.join(", ")
    );
    tracing::info!(
        "waits by what they separate per frame (VICTORY_WAIT_DEPS=1): {:.0} needed, {:.0} unknown (draws, root views, computed indices, memory by address), {:.0} free, {:.0} with no work on one side; {:.0} dispatches",
        n[0],
        n[1],
        n[2],
        n[3],
        n[4]
    );
}
