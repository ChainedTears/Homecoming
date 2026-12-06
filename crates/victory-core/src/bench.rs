//! The benchmark run the menu starts: `run.sh` restarts the game with
//! `VICTORY_BENCH=rt` or `nort` over the user's settings, and the game
//! closes itself after `VICTORY_BENCH_MINUTES`. Here: what was asked, and
//! the frame rate figures.

/// Minutes at the start left out of the figures (loading and menus), in
/// runs of at least twice this.
pub const SKIPPED_SECONDS: f64 = 60.0;

/// Whether this process is a benchmark run.
pub fn running() -> bool {
    std::env::var("VICTORY_BENCH").is_ok_and(|v| v == "rt" || v == "nort")
}

/// How long the run lasts: `VICTORY_BENCH_MINUTES`, 5 without it.
pub fn minutes() -> u64 {
    std::env::var("VICTORY_BENCH_MINUTES")
        .ok()
        .and_then(|v| v.trim().parse().ok())
        .filter(|m| (1..=240).contains(m))
        .unwrap_or(5)
}

/// `VICTORY_BENCH_WORLD=1`: the run is timed from the world, not from the
/// first frame. The world is taken to be there once the draws a frame make
/// stay above `VICTORY_BENCH_WORLD_DRAWS` (2000 without it); the figures then
/// start `VICTORY_BENCH_SETTLE` seconds later (15 without it), so loading,
/// menus and the first moments of streaming are left out whatever they take.
pub fn world_gated() -> bool {
    std::env::var("VICTORY_BENCH_WORLD").is_ok_and(|v| v.trim() == "1")
}

/// Draws per frame above which a frame counts as one of the world's.
pub fn world_draws() -> u64 {
    std::env::var("VICTORY_BENCH_WORLD_DRAWS")
        .ok()
        .and_then(|v| v.trim().parse().ok())
        .unwrap_or(2000)
}

/// Seconds between the world appearing and the figures starting.
pub fn settle_seconds() -> f64 {
    std::env::var("VICTORY_BENCH_SETTLE")
        .ok()
        .and_then(|v| v.trim().parse().ok())
        .filter(|s: &f64| (0.0..=600.0).contains(s))
        .unwrap_or(15.0)
}

/// Minutes a world-gated run waits for the world before it gives up.
pub fn world_timeout_minutes() -> u64 {
    std::env::var("VICTORY_BENCH_WORLD_TIMEOUT")
        .ok()
        .and_then(|v| v.trim().parse().ok())
        .filter(|m| (1..=60).contains(m))
        .unwrap_or(8)
}

static WORLD: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();

/// The world is on screen (set once, by the presenter); true the first time.
pub fn world_reached() -> bool {
    WORLD.set(std::time::Instant::now()).is_ok()
}

/// How long the world has been on screen.
pub fn since_world() -> Option<std::time::Duration> {
    WORLD.get().map(std::time::Instant::elapsed)
}

/// The right stick a benchmark run holds once the world has settled:
/// `VICTORY_BENCH_PAN=<x>` turns the camera at that stick deflection (-1 to
/// 1), so a run looks all around instead of at one wall. With
/// `VICTORY_BENCH_PAN_FLIP=<seconds>` it turns the other way every so often;
/// `VICTORY_BENCH_WALK=<y>` also holds the left stick forward (gameplay runs),
/// `VICTORY_BENCH_STEER=<x>` holds it sideways (turning the other way with the
/// camera), and `VICTORY_BENCH_THROTTLE=<t>` holds the right trigger (a
/// vehicle's throttle).
/// `[left_x, left_y, right_x, right_y, right_trigger]`, `None` when nothing
/// is held.
pub fn held_sticks() -> Option<[f32; 5]> {
    if !running() {
        return None;
    }
    static PAN: std::sync::OnceLock<Option<(f32, f64, f32, f32, f32)>> = std::sync::OnceLock::new();
    let (x, flip, walk, steer, throttle) = (*PAN.get_or_init(|| {
        let num = |name: &str| -> Option<f32> { std::env::var(name).ok()?.trim().parse().ok() };
        let x = num("VICTORY_BENCH_PAN").unwrap_or(0.0);
        let walk = num("VICTORY_BENCH_WALK").unwrap_or(0.0);
        let steer = num("VICTORY_BENCH_STEER").unwrap_or(0.0);
        let throttle = num("VICTORY_BENCH_THROTTLE").unwrap_or(0.0);
        if x == 0.0 && walk == 0.0 && steer == 0.0 && throttle == 0.0 {
            return None;
        }
        let flip = std::env::var("VICTORY_BENCH_PAN_FLIP")
            .ok()
            .and_then(|v| v.trim().parse().ok())
            .unwrap_or(0.0);
        Some((
            x.clamp(-1.0, 1.0),
            flip,
            walk.clamp(-1.0, 1.0),
            steer.clamp(-1.0, 1.0),
            throttle.clamp(0.0, 1.0),
        ))
    }))?;
    let t = since_world()?.as_secs_f64();
    if t < settle_seconds() * 0.5 {
        return None;
    }
    let sign = if flip > 0.0 && ((t / flip) as u64) % 2 == 1 { -1.0 } else { 1.0 };
    Some([steer * sign, walk, x * sign, 0.0, throttle])
}

/// The keys a benchmark run holds down once the world has settled (from half the
/// settling time on, as the sticks): `VICTORY_BENCH_HOLD=<keys>`, letters and
/// digits (`W`: forward, a vehicle's throttle), as virtual-key codes.
pub fn held_keys() -> &'static [u8] {
    static KEYS: std::sync::OnceLock<Vec<u8>> = std::sync::OnceLock::new();
    let keys = KEYS.get_or_init(|| {
        if !running() {
            return Vec::new();
        }
        std::env::var("VICTORY_BENCH_HOLD")
            .unwrap_or_default()
            .bytes()
            .filter(u8::is_ascii_alphanumeric)
            .map(|b| b.to_ascii_uppercase())
            .collect()
    });
    match since_world() {
        Some(t) if !keys.is_empty() && t.as_secs_f64() >= settle_seconds() * 0.5 => keys,
        _ => &[],
    }
}

/// The seconds from the title's first look at the input in which a benchmark
/// run presses Enter, to get past the start screens.
const ENTER_SECONDS: std::ops::Range<f64> = 5.0..65.0;

/// Whether Enter is down at `seconds`: briefly, once a second.
fn enter_down(seconds: f64) -> bool {
    // A world-gated run keeps pressing until the world is there (a slow
    // load), up to its timeout.
    let end = if world_gated() {
        (world_timeout_minutes() * 60) as f64
    } else {
        ENTER_SECONDS.end
    };
    (ENTER_SECONDS.start..end).contains(&seconds) && seconds.fract() < 0.15
}

static FIRST_RUN: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// This is a first run that gets into the world by itself.
pub fn set_first_run() {
    FIRST_RUN.store(true, std::sync::atomic::Ordering::Relaxed);
}

/// Whether a benchmark or a first run holds Enter down now.
pub fn presses_enter() -> bool {
    static SINCE: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();
    (running() || FIRST_RUN.load(std::sync::atomic::Ordering::Relaxed))
        && !(world_gated() && WORLD.get().is_some())
        && enter_down(
            SINCE
                .get_or_init(std::time::Instant::now)
                .elapsed()
                .as_secs_f64(),
        )
}

/// The times between presented frames, in seconds.
#[derive(Default)]
pub struct Recorder {
    frames: Vec<f64>,
}

#[derive(Debug, PartialEq)]
pub struct Summary {
    /// The seconds the figures cover, and the frames in them.
    pub seconds: f64,
    pub frames: usize,
    pub average: f64,
    /// The frame rate of the frame 99% are quicker than.
    pub low_1pct: f64,
    /// The slowest and quickest whole second.
    pub lowest: f64,
    pub highest: f64,
    /// Frame times in milliseconds: median, 95th and 99th percentile, worst.
    pub p50_ms: f64,
    pub p95_ms: f64,
    pub p99_ms: f64,
    pub max_ms: f64,
    /// Frames slower than 50 ms and 100 ms (hitches), and slower than twice
    /// the median (stutters, relative to the run's own pace).
    pub over_50ms: usize,
    pub over_100ms: usize,
    pub over_2x_median: usize,
}

impl Recorder {
    pub fn add(&mut self, seconds: f64) {
        if seconds > 0.0 {
            self.frames.push(seconds);
        }
    }

    pub fn summary(&self) -> Option<Summary> {
        let total: f64 = self.frames.iter().sum();
        // (A 2 minute run's frames add up to just under 2 minutes: the last
        // one is not among them.)
        let skip = if world_gated() {
            // Only frames after the world settled were recorded.
            0.0
        } else if total >= 2.0 * SKIPPED_SECONDS - 10.0 {
            SKIPPED_SECONDS
        } else {
            0.0
        };
        let mut at = 0.0;
        let first = self.frames.iter().position(|dt| {
            at += dt;
            at > skip
        })?;
        let frames = &self.frames[first..];
        let seconds: f64 = frames.iter().sum();
        let average = frames.len() as f64 / seconds;
        let mut sorted = frames.to_vec();
        sorted.sort_by(f64::total_cmp);
        let slow = sorted[((sorted.len() as f64 * 0.99) as usize).min(sorted.len() - 1)];
        let (mut lowest, mut highest) = (f64::INFINITY, 0.0f64);
        let (mut span, mut count) = (0.0, 0u32);
        for dt in frames {
            span += dt;
            count += 1;
            if span >= 1.0 {
                let fps = f64::from(count) / span;
                lowest = lowest.min(fps);
                highest = highest.max(fps);
                (span, count) = (0.0, 0);
            }
        }
        if highest == 0.0 {
            (lowest, highest) = (average, average);
        }
        let at = |q: f64| sorted[((sorted.len() as f64 * q) as usize).min(sorted.len() - 1)] * 1000.0;
        let median = at(0.5);
        Some(Summary {
            seconds,
            frames: frames.len(),
            average,
            low_1pct: 1.0 / slow,
            lowest,
            highest,
            p50_ms: median,
            p95_ms: at(0.95),
            p99_ms: at(0.99),
            max_ms: sorted[sorted.len() - 1] * 1000.0,
            over_50ms: frames.iter().filter(|&&dt| dt > 0.050).count(),
            over_100ms: frames.iter().filter(|&&dt| dt > 0.100).count(),
            over_2x_median: frames.iter().filter(|&&dt| dt * 1000.0 > 2.0 * median).count(),
        })
    }

    /// Every frame time recorded, in seconds.
    pub fn frames(&self) -> &[f64] {
        &self.frames
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_first_minute_of_a_long_run_is_left_out() {
        let mut r = Recorder::default();
        (0..60).for_each(|_| r.add(1.0));
        (0..3000).for_each(|_| r.add(0.02));
        (0..300).for_each(|_| r.add(0.1));
        let s = r.summary().unwrap();
        assert_eq!(s.frames, 3300);
        assert!((s.average - 3300.0 / 90.0).abs() < 0.01);
        assert!((s.lowest - 10.0).abs() < 0.5 && (s.highest - 50.0).abs() < 0.5);
        assert!((s.low_1pct - 10.0).abs() < 0.01);
    }

    #[test]
    fn enter_is_tapped_once_a_second_for_the_first_minute() {
        assert!(!enter_down(1.05));
        assert!(enter_down(5.05) && !enter_down(5.5) && enter_down(64.1));
        assert!(!enter_down(65.05));
    }

    #[test]
    fn a_two_minute_run_leaves_the_first_minute_out_too() {
        let mut r = Recorder::default();
        (0..2399).for_each(|_| r.add(0.05));
        assert!(r.summary().unwrap().seconds < 60.0);
    }

    #[test]
    fn a_short_run_keeps_every_frame() {
        let mut r = Recorder::default();
        (0..100).for_each(|_| r.add(0.05));
        assert_eq!(r.summary().unwrap().frames, 100);
        assert_eq!(Recorder::default().summary(), None);
    }
}
