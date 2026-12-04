//! A benchmark run ([`victory_core::bench`]): the frames presented are
//! timed from the first one, and when the time is up the frame about to be
//! presented, panel included, is saved as `screenshot.png` with the figures
//! (`bench_stats.txt`) in `VICTORY_BENCH_DIR`, and the game ends.

use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use victory_core::bench::{self, Recorder};
use windows::Win32::Graphics::Direct3D12::*;
use windows::Win32::Graphics::Dxgi::Common::*;

#[derive(Default)]
struct Run {
    started: Option<Instant>,
    last: Option<Instant>,
    sampled: Option<Instant>,
    frames: Recorder,
    vram_peak: u64,
    ram_peak: u64,
    /// World detection (`VICTORY_BENCH_WORLD=1`): the draw count at the last
    /// look, frames since it, and windows in a row above the threshold.
    draws_at: u64,
    window: u32,
    above: u32,
    first: Option<Instant>,
    snapped: Option<Instant>,
}

static RUN: Mutex<Option<Run>> = Mutex::new(None);

fn with<T>(f: impl FnOnce(&mut Run) -> T) -> T {
    let mut run = RUN.lock().unwrap_or_else(|e| e.into_inner());
    f(run.get_or_insert_with(Run::default))
}

/// Whether the frame being presented is the run's last.
pub(crate) fn due() -> bool {
    if !bench::running() {
        return false;
    }
    let time = Duration::from_secs(60 * bench::minutes());
    with(|r| {
        r.started.is_some_and(|s| s.elapsed() >= time)
            || (bench::world_gated()
                && r.started.is_none()
                && r.first.is_some_and(|f| {
                    f.elapsed() >= Duration::from_secs(60 * bench::world_timeout_minutes())
                }))
    })
}

/// World detection for a world-gated run: true once the world has been on
/// screen for the settle time (the figures start then).
fn world_settled(r: &mut Run) -> bool {
    if let Some(t) = bench::since_world() {
        return t.as_secs_f64() >= bench::settle_seconds();
    }
    const WINDOW: u32 = 16;
    r.window += 1;
    if r.window >= WINDOW {
        let drawn = crate::draw::drawn();
        let mean = drawn.saturating_sub(r.draws_at) / u64::from(r.window);
        let first = r.draws_at == 0;
        r.draws_at = drawn;
        r.window = 0;
        if !first && mean >= bench::world_draws() {
            r.above += 1;
            if r.above >= 3 && bench::world_reached() {
                tracing::info!(mean, "benchmark: the world is on screen");
            }
        } else {
            r.above = 0;
        }
    }
    false
}

/// A frame was presented; `memory` (video memory and the process's own, in
/// bytes) is asked once a second.
pub(crate) fn presented(memory: impl FnOnce() -> (u64, u64)) {
    if !bench::running() {
        return;
    }
    let now = Instant::now();
    with(|r| {
        r.first.get_or_insert(now);
        if bench::world_gated() && r.started.is_none() && !world_settled(r) {
            return;
        }
        if r.started.is_none() {
            tracing::info!("benchmark: timing starts");
        }
        r.started.get_or_insert(now);
        if let Some(last) = r.last.replace(now) {
            r.frames.add(now.duration_since(last).as_secs_f64());
        }
        if r.sampled
            .is_none_or(|s| now.duration_since(s) >= Duration::from_secs(1))
        {
            r.sampled = Some(now);
            let (vram, ram) = memory();
            r.vram_peak = r.vram_peak.max(vram);
            r.ram_peak = r.ram_peak.max(ram);
        }
    });
}

pub(crate) type ReadBack = (ID3D12Resource, D3D12_PLACED_SUBRESOURCE_FOOTPRINT);

/// Records a copy of `texture` (in the copy-source state) into a readback
/// buffer.
pub(crate) fn read_back(
    device: &ID3D12Device,
    list: &ID3D12GraphicsCommandList,
    texture: &ID3D12Resource,
) -> Option<ReadBack> {
    let mut footprint = D3D12_PLACED_SUBRESOURCE_FOOTPRINT::default();
    let mut total = 0;
    // SAFETY: a live texture; outputs for one subresource.
    unsafe {
        let desc = texture.GetDesc();
        device.GetCopyableFootprints(
            &desc,
            0,
            1,
            0,
            Some(&mut footprint),
            None,
            None,
            Some(&mut total),
        );
    }
    let heap = D3D12_HEAP_PROPERTIES {
        Type: D3D12_HEAP_TYPE_READBACK,
        ..Default::default()
    };
    let desc = D3D12_RESOURCE_DESC {
        Dimension: D3D12_RESOURCE_DIMENSION_BUFFER,
        Width: total,
        Height: 1,
        DepthOrArraySize: 1,
        MipLevels: 1,
        SampleDesc: DXGI_SAMPLE_DESC {
            Count: 1,
            Quality: 0,
        },
        Layout: D3D12_TEXTURE_LAYOUT_ROW_MAJOR,
        ..Default::default()
    };
    let mut buffer: Option<ID3D12Resource> = None;
    // SAFETY: plain creation; an open list; locations naming live resources.
    unsafe {
        device
            .CreateCommittedResource(
                &heap,
                D3D12_HEAP_FLAG_NONE,
                &desc,
                D3D12_RESOURCE_STATE_COPY_DEST,
                None,
                &mut buffer,
            )
            .ok()?;
        let buffer = buffer?;
        let to = D3D12_TEXTURE_COPY_LOCATION {
            pResource: std::mem::transmute_copy(&buffer),
            Type: D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT,
            Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 {
                PlacedFootprint: footprint,
            },
        };
        let from = D3D12_TEXTURE_COPY_LOCATION {
            pResource: std::mem::transmute_copy(texture),
            Type: D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX,
            Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 {
                SubresourceIndex: 0,
            },
        };
        list.CopyTextureRegion(&to, 0, 0, 0, &from, None);
        Some((buffer, footprint))
    }
}

/// Whether this frame is one of the periodic looks of a benchmark run:
/// `VICTORY_BENCH_SHOTS=<seconds>` saves a frame that often, as
/// `shot-<seconds since the first frame>.png` in the results folder (to see
/// where an unattended run went).
pub(crate) fn snap_due() -> bool {
    if !bench::running() {
        return false;
    }
    static EVERY: std::sync::OnceLock<Option<f64>> = std::sync::OnceLock::new();
    let Some(every) = *EVERY.get_or_init(|| {
        std::env::var("VICTORY_BENCH_SHOTS")
            .ok()
            .and_then(|v| v.trim().parse().ok())
            .filter(|s: &f64| *s >= 1.0)
    }) else {
        return false;
    };
    let now = Instant::now();
    with(|r| {
        if r.first.is_none() {
            return false;
        }
        if r.snapped
            .is_none_or(|t| now.duration_since(t).as_secs_f64() >= every)
        {
            r.snapped = Some(now);
            true
        } else {
            false
        }
    })
}

/// Saves a periodic look (read back like the last frame).
pub(crate) fn save_snap(shot: Option<ReadBack>) {
    let Some((buffer, footprint)) = shot else {
        return;
    };
    let folder = PathBuf::from(std::env::var_os("VICTORY_BENCH_DIR").unwrap_or_default());
    let secs = with(|r| r.first.map_or(0, |f| f.elapsed().as_secs()));
    let world = if bench::since_world().is_some() { "w" } else { "m" };
    let path = folder.join(format!("shot-{secs:04}{world}.png"));
    if let Err(e) = save(&buffer, &footprint, &path) {
        tracing::warn!(error = %e, "benchmark: no look saved");
    }
}

/// Writes the screenshot (if the last frame was read back) and the figures,
/// and ends the game.
pub(crate) fn finish(shot: Option<ReadBack>) -> ! {
    let folder = PathBuf::from(std::env::var_os("VICTORY_BENCH_DIR").unwrap_or_default());
    let mut text = String::new();
    if let Some((buffer, footprint)) = shot {
        match save(&buffer, &footprint, &folder.join("screenshot.png")) {
            Ok((w, h)) => text.push_str(&format!("width={w}\nheight={h}\n")),
            Err(e) => tracing::warn!(error = %e, "benchmark: no screenshot"),
        }
    }
    with(|r| {
        if let Some(s) = r.frames.summary() {
            text.push_str(&format!(
                "seconds={:.0}\nframes={}\naverage={:.1}\nlow_1pct={:.1}\nlowest={:.1}\nhighest={:.1}\n",
                s.seconds, s.frames, s.average, s.low_1pct, s.lowest, s.highest
            ));
            text.push_str(&format!(
                "p50_ms={:.2}\np95_ms={:.2}\np99_ms={:.2}\nmax_ms={:.1}\nover_50ms={}\nover_100ms={}\nover_2x_median={}\n",
                s.p50_ms, s.p95_ms, s.p99_ms, s.max_ms, s.over_50ms, s.over_100ms, s.over_2x_median
            ));
        }
        text.push_str(&format!(
            "world={}\n",
            if bench::since_world().is_some() { 1 } else { 0 }
        ));
        let times: String = r
            .frames
            .frames()
            .iter()
            .map(|dt| format!("{:.3}\n", dt * 1000.0))
            .collect();
        if let Err(e) = std::fs::write(folder.join("frametimes_ms.txt"), times) {
            tracing::warn!(error = %e, "benchmark: frame times not written");
        }
        let gb = |b: u64| b as f64 / f64::from(1u32 << 30);
        text.push_str(&format!(
            "vram_gb={:.1}\nram_gb={:.1}\n",
            gb(r.vram_peak),
            gb(r.ram_peak)
        ));
    });
    if let Err(e) = std::fs::write(folder.join("bench_stats.txt"), text) {
        tracing::warn!(error = %e, "benchmark: figures not written");
    }
    tracing::info!(folder = %folder.display(), "benchmark: done, closing");
    std::process::exit(0);
}

/// A read back frame as an 8-bit RGB PNG.
fn save(
    buffer: &ID3D12Resource,
    footprint: &D3D12_PLACED_SUBRESOURCE_FOOTPRINT,
    path: &std::path::Path,
) -> Result<(u32, u32), String> {
    let f = footprint.Footprint;
    let rgb: fn(&[u8]) -> [u8; 3] = match f.Format {
        DXGI_FORMAT_R8G8B8A8_UNORM | DXGI_FORMAT_R8G8B8A8_UNORM_SRGB => |p| [p[0], p[1], p[2]],
        DXGI_FORMAT_B8G8R8A8_UNORM | DXGI_FORMAT_B8G8R8A8_UNORM_SRGB => |p| [p[2], p[1], p[0]],
        DXGI_FORMAT_R10G10B10A2_UNORM => |p| {
            let v = u32::from_le_bytes([p[0], p[1], p[2], p[3]]);
            [0, 10, 20].map(|s| (v >> (s + 2)) as u8)
        },
        other => return Err(format!("format {} is not known", other.0)),
    };
    let mut raw = Vec::with_capacity((f.Width as usize * 3 + 1) * f.Height as usize);
    let mut data = std::ptr::null_mut();
    // SAFETY: the copy was waited for; the mapping spans the footprint's rows.
    unsafe {
        buffer
            .Map(0, None, Some(&mut data))
            .map_err(|e| e.to_string())?;
        let pitch = f.RowPitch as usize;
        for y in 0..f.Height as usize {
            let row =
                std::slice::from_raw_parts(data.cast::<u8>().add(y * pitch), f.Width as usize * 4);
            // Filter byte 0.
            raw.push(0);
            for p in row.chunks_exact(4) {
                raw.extend(rgb(p));
            }
        }
        buffer.Unmap(0, None);
    }
    std::fs::write(path, png(f.Width, f.Height, &raw)).map_err(|e| e.to_string())?;
    Ok((f.Width, f.Height))
}

/// A PNG of rows of RGB, each behind its filter byte.
fn png(width: u32, height: u32, raw: &[u8]) -> Vec<u8> {
    fn chunk(png: &mut Vec<u8>, kind: &[u8; 4], data: &[u8]) {
        png.extend((data.len() as u32).to_be_bytes());
        let start = png.len();
        png.extend(kind);
        png.extend(data);
        let mut crc = !0u32;
        for &b in &png[start..] {
            crc ^= u32::from(b);
            for _ in 0..8 {
                crc = (crc >> 1) ^ (0xedb8_8320 & (crc & 1).wrapping_neg());
            }
        }
        png.extend((!crc).to_be_bytes());
    }
    let mut png = b"\x89PNG\r\n\x1a\n".to_vec();
    let mut header = Vec::new();
    header.extend(width.to_be_bytes());
    header.extend(height.to_be_bytes());
    header.extend([8, 2, 0, 0, 0]); // 8-bit RGB
    chunk(&mut png, b"IHDR", &header);
    let mut compressed = vec![0u8; zlib_rs::compress_bound(raw.len())];
    let (idat, _) = zlib_rs::compress_slice(&mut compressed, raw, zlib_rs::DeflateConfig::new(3));
    chunk(&mut png, b"IDAT", idat);
    chunk(&mut png, b"IEND", &[]);
    png
}
