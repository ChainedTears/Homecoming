//! Native compute: the title's own compute programs, rewritten for the host's
//! GPU, run in place of their translations (`docs/NATIVE-CS.md`).
//!
//! What such a program needs from the host that a translation gets through
//! vkd3d-proton's bindings: where the host's view heap lies on the card (it
//! loads the host's descriptors itself), and where title memory does.

use std::sync::OnceLock;

use windows::Win32::Graphics::Direct3D12::ID3D12DescriptorHeap;
use windows::core::GUID;

/// vkd3d-proton's answer (patches/vkd3d.patch) to `GetPrivateData` of a
/// shader-visible heap with [`HEAP_PLACE`].
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub(crate) struct HeapPlace {
    /// The card's address of descriptor 0.
    pub(crate) va: u64,
    /// The host's mapping of descriptor 0 (0: none).
    pub(crate) host: u64,
    /// Bytes from one descriptor to the next.
    pub(crate) stride: u32,
    pub(crate) count: u32,
    /// Where in a descriptor a raw buffer view is packed (0: not packed).
    pub(crate) raw: u32,
    /// Where in a descriptor planar metadata is packed (0: not packed).
    pub(crate) metadata: u32,
}

const HEAP_PLACE: GUID = GUID::from_u128(0x7a3e5c11_0b6d_4c2e_9f41_58d2a1c0e6b3);

/// The shader-visible sampler heaps made so far: native programs that read
/// samplers from the heap take the one there is.
static SAMPLER_HEAPS: std::sync::Mutex<Vec<HeapPlace>> = std::sync::Mutex::new(Vec::new());

/// Asks vkd3d-proton where `heap` lies, for the log. A vkd3d-proton without
/// the question says nothing.
pub(crate) fn heap_made(heap: &ID3D12DescriptorHeap, sampler: bool) {
    let mut place = HeapPlace::default();
    let mut size = size_of::<HeapPlace>() as u32;
    // SAFETY: a live heap; `place` holds `size` bytes.
    let asked = unsafe { heap.GetPrivateData(&HEAP_PLACE, &mut size, Some((&raw mut place).cast())) };
    if asked.is_err() || size as usize != size_of::<HeapPlace>() || place.va == 0 {
        tracing::debug!(sampler, "native compute: the host does not say where its heap lies");
        return;
    }
    if sampler {
        SAMPLER_HEAPS.lock().unwrap_or_else(|e| e.into_inner()).push(place);
    }
    tracing::info!(
        sampler,
        va = format_args!("{:#x}", place.va),
        host = format_args!("{:#x}", place.host),
        stride = place.stride,
        count = place.count,
        raw = place.raw,
        metadata = place.metadata,
        "native compute: where the host's heap lies on the card"
    );
}

/// `VICTORY_NATIVE_CS=<hash>,...`: the console compute programs (container
/// hashes, as the log names shaders) to run natively. Their rewritten code
/// (`tools/native/resolve.py`: `<hash>.bin` and `<hash>.meta`) is read from
/// `VICTORY_NATIVE_FROM`, and handed to RADV through `RADV_NATIVE_DIR`.
pub(crate) fn wanted(hash: &str) -> bool {
    static LIST: OnceLock<Vec<String>> = OnceLock::new();
    LIST.get_or_init(|| {
        std::env::var("VICTORY_NATIVE_CS")
            .unwrap_or_default()
            .split(',')
            .map(|h| h.trim().to_owned())
            .filter(|h| !h.is_empty())
            .collect()
    })
    .iter()
    .any(|h| h == hash)
}

/// `VICTORY_NATIVE=0`: bind the translations even where a native program was
/// made (an A/B switch read once).
pub(crate) fn on() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| std::env::var("VICTORY_NATIVE").map_or(true, |v| v.trim() != "0"))
}

/// A Unix path as this process opens it (through drive Z:).
fn unix_path(path: &str) -> std::path::PathBuf {
    if path.starts_with('/') {
        std::path::PathBuf::from(format!("Z:{}", path.replace('/', "\\")))
    } else {
        std::path::PathBuf::from(path)
    }
}

const ROOT_PUSH: GUID = GUID::from_u128(0x3b1f7d2e_8c4a_4e5b_a6d0_91e2f4c7b805);

/// The push constant dword each root parameter of 32-bit constants starts at
/// (patches/vkd3d.patch), `u32::MAX` for the others.
fn root_push(root: &windows::Win32::Graphics::Direct3D12::ID3D12RootSignature) -> Option<Vec<u32>> {
    let mut size = 0u32;
    // SAFETY: a live root signature; first the size, then the words.
    unsafe {
        root.GetPrivateData(&ROOT_PUSH, &mut size, None).ok()?;
        let mut words = vec![0u32; size as usize / 4];
        root.GetPrivateData(&ROOT_PUSH, &mut size, Some(words.as_mut_ptr().cast()))
            .ok()?;
        Some(words)
    }
}

fn heap_place(heap: &ID3D12DescriptorHeap) -> Option<HeapPlace> {
    let mut place = HeapPlace::default();
    let mut size = size_of::<HeapPlace>() as u32;
    // SAFETY: a live heap; `place` holds `size` bytes.
    unsafe { heap.GetPrivateData(&HEAP_PLACE, &mut size, Some((&raw mut place).cast())) }.ok()?;
    (place.va != 0).then_some(place)
}

/// The root layout of a container's compute program.
fn layout_of(container: &[u8]) -> Option<Vec<victory_shader::native::RootParam>> {
    let c = victory_shader::Container::parse(container).ok()?;
    let part = c.part(victory_shader::FourCC::DXIL).or(c.part(victory_shader::FourCC::ACCC))?;
    let programs = victory_shader::native_programs(part.data).ok()?;
    programs.into_iter().find(|p| p.stage == victory_shader::HwStage::Cs).map(|p| p.layout)
}

struct Meta {
    sampler_tables: Vec<u32>,
    wave64: bool,
    vgprs: u32,
    sgprs: u32,
    rsrc2: u32,
    /// `threads declared`: RADV fills every thread-id component the console code declares, not
    /// only those the translation reads (config/native-cs-declared-threads.txt).
    declared_threads: bool,
    holes: Vec<(String, Vec<usize>)>,
}

fn read_meta(text: &str) -> Option<Meta> {
    let mut m = Meta {
        sampler_tables: Vec::new(),
        wave64: false,
        vgprs: 0,
        sgprs: 0,
        rsrc2: 0,
        declared_threads: false,
        holes: Vec::new(),
    };
    for line in text.lines() {
        let mut f = line.split_whitespace();
        match f.next()? {
            "wave64" => m.wave64 = f.next()? == "1",
            "vgprs" => m.vgprs = f.next()?.parse().ok()?,
            "sgprs" => m.sgprs = f.next()?.parse().ok()?,
            "rsrc2" => m.rsrc2 = f.next()?.parse().ok()?,
            "threads" => m.declared_threads = f.next()? == "declared",
            "sampler_tables" => m.sampler_tables = f.map(|x| x.parse().ok()).collect::<Option<Vec<u32>>>()?,
            "hole" => {
                let name = f.next()?.to_owned();
                let at = f.map(|x| x.parse().ok()).collect::<Option<Vec<usize>>>()?;
                m.holes.push((name, at));
            }
            _ => {}
        }
    }
    Some(m)
}

/// The native stand-in for compute shader `shader` (translated as `t`, its
/// user data in root parameter `user`), if it is one of [`wanted`]: a
/// pipeline of the translation with a marker naming the native program,
/// which RADV runs in the translation's place with the same bindings.
pub(crate) fn stub(
    device: &windows::Win32::Graphics::Direct3D12::ID3D12Device,
    root: &windows::Win32::Graphics::Direct3D12::ID3D12RootSignature,
    shader: &crate::pipeline::Shader,
    t: &crate::pipeline::Translated,
    user: Option<(u32, u32)>,
) -> Option<windows::Win32::Graphics::Direct3D12::ID3D12PipelineState> {
    if !wanted(&shader.hash) {
        return None;
    }
    match make_stub(device, root, shader, t, user) {
        Ok(pso) => Some(pso),
        Err(why) => {
            tracing::warn!(hash = %shader.hash, why, "native compute: the translation runs instead");
            None
        }
    }
}

fn make_stub(
    device: &windows::Win32::Graphics::Direct3D12::ID3D12Device,
    root: &windows::Win32::Graphics::Direct3D12::ID3D12RootSignature,
    shader: &crate::pipeline::Shader,
    t: &crate::pipeline::Translated,
    user: Option<(u32, u32)>,
) -> Result<windows::Win32::Graphics::Direct3D12::ID3D12PipelineState, &'static str> {
    use victory_shader::RootType;
    use windows::Win32::Graphics::Direct3D12::{
        D3D12_COMPUTE_PIPELINE_STATE_DESC, D3D12_SHADER_BYTECODE, ID3D12PipelineState,
    };
    if victory_shader::emit::records() == 0 || victory_shader::emit::records_carry_places() == 0 {
        return Err("needs view records whose places they carry (VICTORY_RECORD_PLACES=1)");
    }
    let from = std::env::var("VICTORY_NATIVE_FROM").map_err(|_| "VICTORY_NATIVE_FROM is not set")?;
    let to = std::env::var("RADV_NATIVE_DIR").map_err(|_| "RADV_NATIVE_DIR is not set")?;
    let from = unix_path(&from);
    let meta = std::fs::read_to_string(from.join(format!("{}.meta", shader.hash)))
        .map_err(|_| "no .meta")?;
    let meta = read_meta(&meta).ok_or("a .meta it cannot read")?;
    let mut code = std::fs::read(from.join(format!("{}.bin", shader.hash))).map_err(|_| "no .bin")?;
    let title = crate::um::title_on_card().ok_or("title memory not on the card at one distance")?;
    let places = crate::records::places_on_card().ok_or("no table of the views' slots")?;
    let heap = heap_place(&crate::records::canon().host.heap).ok_or("the host does not say where its view heap lies")?;
    let rtable = crate::records::table_on_card().ok_or("no table of the views by record")?;
    let debug = if meta.holes.iter().any(|(n, _)| n == "debug_lo") {
        let host = crate::host::host().ok_or("no host")?;
        let (buffer, data) = host.upload_buffer(256).ok_or("no buffer for debug words")?;
        // SAFETY: the buffer's 256 mapped bytes; a live buffer, kept for good.
        let gpu = unsafe {
            std::ptr::write_bytes(data, 0, 256);
            buffer.GetGPUVirtualAddress()
        };
        DEBUG_AT.store(data as u64, std::sync::atomic::Ordering::Relaxed);
        std::mem::forget(buffer);
        gpu
    } else {
        0
    };
    for (name, at) in &meta.holes {
        let value = match name.as_str() {
            "debug_lo" => debug as u32,
            "debug_hi" => (debug >> 32) as u32,
            "title_lo" => title as u32,
            "title_hi" => (title >> 32) as u32,
            "places_lo" => places as u32,
            "places_hi" => (places >> 32) as u32,
            "heap_lo" => heap.va as u32,
            "heap_hi" => (heap.va >> 32) as u32,
            "heap_stride" => heap.stride,
            "sampler_lo" | "sampler_hi" | "sampler_stride" => {
                let heaps = SAMPLER_HEAPS.lock().unwrap_or_else(|e| e.into_inner());
                let [only] = heaps.as_slice() else {
                    return Err("not one sampler heap");
                };
                match name.as_str() {
                    "sampler_lo" => only.va as u32,
                    "sampler_hi" => (only.va >> 32) as u32,
                    _ => only.stride,
                }
            }
            "rtable_lo" => rtable as u32,
            "rtable_hi" => (rtable >> 32) as u32,
            _ => return Err("a placeholder this build does not know"),
        };
        for &a in at {
            code.get_mut(a..a + 4).ok_or("a placeholder past the code")?.copy_from_slice(&value.to_le_bytes());
        }
    }
    // Each console user SGPR from the push constant dword the translation's
    // user data puts it in: tables are given 4 MiB below their title address
    // (`Draw::user_value`), the console's own value is the address.
    let (param, _) = user.ok_or("no user data")?;
    let push = root_push(root).ok_or("the host does not say where root constants lie")?;
    let base = *push.get(param as usize).filter(|&&p| p != u32::MAX).ok_or("user data is no root constants")?;
    let user_sgprs = (meta.rsrc2 >> 1) & 31;
    let layout = layout_of(shader.container()).ok_or("no root layout")?;
    let space = victory_shader::emit::RECORDS_SPACE;
    let word = |root: RootType, slot: u8, dword: u32| {
        t.host
            .user_data
            .iter()
            .find(|u| u.root == root && u.slot == slot && u.dword == dword)
            .map(|u| base + u.index)
    };
    let mut map = Vec::new();
    for k in 0..user_sgprs {
        let rp = layout
            .iter()
            .find(|p| p.sgprs > 0 && (u32::from(p.user_data)..u32::from(p.user_data) + p.sgprs).contains(&k));
        let entry = match rp {
            None => [u32::MAX, 0],
            Some(p) => {
                let dword = k - u32::from(p.user_data);
                match p.root {
                    // A table of samplers is given as its offset in the sampler heap.
                    RootType::Table if meta.sampler_tables.contains(&u32::from(p.user_data)) => {
                        word(RootType::Table, p.slot, dword).map_or([u32::MAX, 0], |w| [w, 0])
                    }
                    RootType::Table => word(RootType::Table, p.slot, dword).map_or([u32::MAX, 0], |w| [w, space]),
                    RootType::Constants => word(RootType::Constants, p.slot, dword).map_or([u32::MAX, 0], |w| [w, 0]),
                    // The view heap's title address, which the translation reads as the host's
                    // USER_RECORDS word (4 MiB below it).
                    RootType::ResourceHeap => word(RootType::Other(victory_shader::emit::USER_RECORDS), p.slot, 0)
                        .ok_or("the translation reads no records word for the heap")
                        .map(|w| [w, space])?,
                    RootType::SamplerHeap => [u32::MAX, 0],
                    _ => return Err("a user SGPR of a root parameter native programs do not take"),
                }
            }
        };
        map.extend(entry);
    }
    let lds = (meta.rsrc2 >> 15 & 0x1FF) * 512;
    let mut file = Vec::with_capacity(40 + map.len() * 4 + code.len());
    for w in [
        0x5343_4E52,
        2,
        meta.sgprs.max(106),
        meta.vgprs,
        lds,
        0xC0,
        user_sgprs,
        // Bit 31, which the console's register leaves unused: fill the thread-id components
        // it declares (the RADV patch reads it).
        meta.rsrc2 | u32::from(meta.declared_threads) << 31,
        u32::from(meta.wave64),
        code.len() as u32,
    ]
    .into_iter()
    .chain(map)
    {
        file.extend_from_slice(&w.to_le_bytes());
    }
    file.extend_from_slice(&code);
    let key = u64::from_le_bytes(blake3::hash(&file).as_bytes()[..8].try_into().expect("8 bytes"));
    let dir = unix_path(&to);
    let _ = std::fs::create_dir_all(&dir);
    std::fs::write(dir.join(format!("{key:016x}.bin")), &file).map_err(|_| "cannot write into RADV_NATIVE_DIR")?;
    // Translated once per native program file, for every pipeline of the shader.
    static MARKED: std::sync::Mutex<Option<std::collections::HashMap<u64, std::sync::Arc<Vec<u8>>>>> =
        std::sync::Mutex::new(None);
    let known = MARKED.lock().unwrap_or_else(|e| e.into_inner()).get_or_insert_with(Default::default).get(&key).cloned();
    let dxil = match known {
        Some(d) => d,
        None => {
            let marked = victory_shader::emit::with_native_marker(key, || {
                victory_shader::emit::translate(shader.container())
            })
            .map_err(|_| "the marked translation failed")?;
            if marked.user_data != t.host.user_data {
                return Err("the marked translation reads other user data");
            }
            let d = std::sync::Arc::new(marked.dxil);
            MARKED.lock().unwrap_or_else(|e| e.into_inner()).get_or_insert_with(Default::default).insert(key, d.clone());
            d
        }
    };
    let desc = D3D12_COMPUTE_PIPELINE_STATE_DESC {
        // SAFETY: a borrowed pointer the description never releases.
        pRootSignature: unsafe { std::mem::transmute_copy(root) },
        CS: D3D12_SHADER_BYTECODE {
            pShaderBytecode: dxil.as_ptr().cast(),
            BytecodeLength: dxil.len(),
        },
        ..Default::default()
    };
    // SAFETY: the description points at live data.
    let pso: ID3D12PipelineState =
        unsafe { device.CreateComputePipelineState(&desc) }.map_err(|_| "the host refused the stub pipeline")?;
    // As vkd3d-proton names a shader (its timestamp profile, its logs).
    let fnv1 = |bytes: &[u8]| {
        bytes.iter().fold(0xcbf2_9ce4_8422_2325u64, |h, &b| {
            h.wrapping_mul(0x0000_0100_0000_01b3) ^ u64::from(b)
        })
    };
    tracing::info!(
        hash = %shader.hash,
        translation = format_args!("{:016x}", fnv1(&t.host.dxil)),
        stub = format_args!("{:016x}", fnv1(&dxil)),
        key = format_args!("{key:016x}"),
        title = format_args!("{title:#x}"),
        places = format_args!("{places:#x}"),
        heap = format_args!("{:#x}", heap.va),
        stride = heap.stride,
        push = base,
        user_sgprs,
        "native compute: the console's program runs in the translation's place"
    );
    Ok(pso)
}

/// `VICTORY_NATIVE_CHECK=<n>`: the first `n` dispatches of each native
/// program (from frame `VICTORY_NATIVE_CHECK_AT` on, default 300) run twice
/// on the same input, translated then native, and what each wrote is
/// compared (logged as "native compute: check").
pub(crate) fn check_now(name: &str) -> bool {
    static EACH: OnceLock<u64> = OnceLock::new();
    static AT: OnceLock<u64> = OnceLock::new();
    static DONE: std::sync::Mutex<Option<std::collections::HashMap<String, u64>>> = std::sync::Mutex::new(None);
    let each = *EACH.get_or_init(|| {
        std::env::var("VICTORY_NATIVE_CHECK").ok().and_then(|v| v.trim().parse().ok()).unwrap_or(0)
    });
    if each == 0 {
        return false;
    }
    let at = *AT.get_or_init(|| {
        std::env::var("VICTORY_NATIVE_CHECK_AT").ok().and_then(|v| v.trim().parse().ok()).unwrap_or(300)
    });
    if crate::frame::current() < at {
        return false;
    }
    // `VICTORY_NATIVE_CHECK_ONLY=<hash>,...`: only those programs.
    static ONLY: OnceLock<Vec<String>> = OnceLock::new();
    let only = ONLY.get_or_init(|| {
        std::env::var("VICTORY_NATIVE_CHECK_ONLY")
            .unwrap_or_default()
            .split(',')
            .map(|h| h.trim().to_owned())
            .filter(|h| !h.is_empty())
            .collect()
    });
    if !only.is_empty() && !only.iter().any(|h| name.contains(h.as_str())) {
        return false;
    }
    let mut done = DONE.lock().unwrap_or_else(|e| e.into_inner());
    let n = done.get_or_insert_with(Default::default).entry(name.to_owned()).or_insert(0);
    *n += 1;
    *n <= each
}

/// Where this process sees a native program's debug words (`resolve.py`, NATIVE_DEBUG).
static DEBUG_AT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

fn debug_words() -> Option<String> {
    let at = DEBUG_AT.load(std::sync::atomic::Ordering::Relaxed);
    if at == 0 {
        return None;
    }
    let mut words = [0u32; 64];
    // SAFETY: the 256 bytes set aside for them.
    unsafe { std::ptr::copy_nonoverlapping(at as *const u32, words.as_mut_ptr(), 64) };
    Some(format!("{words:08x?}"))
}

/// Whether two words differ as rounding does: by a small step in their
/// lowest bits, in some way of reading them (one 32-bit value, two 16-bit
/// halves, 11/11/10-bit fields, four bytes).
fn near(a: u32, b: u32) -> bool {
    let step = |x: u32, y: u32, bits: &[(u32, u32)], most: u32| {
        bits.iter().all(|&(at, n)| {
            let m = (1u32 << n) - 1;
            ((x >> at) & m).abs_diff((y >> at) & m) <= most
        })
    };
    a.abs_diff(b) <= 4
        || step(a, b, &[(0, 16), (16, 16)], 2)
        || step(a, b, &[(0, 11), (11, 11), (22, 10)], 2)
        || step(a, b, &[(0, 8), (8, 8), (16, 8), (24, 8)], 1)
}

/// Whether `a` and `b` are normal 32-bit floats of the same sign at most
/// `ulps` apart. A measure for the check's log only: what [`near`] calls far
/// stays far.
fn near_float(a: u32, b: u32, ulps: u32) -> bool {
    let normal = |x: u32| matches!(x >> 23 & 0xFF, 1..=254);
    normal(a) && normal(b) && (a ^ b) >> 31 == 0 && a.abs_diff(b) <= ulps
}

/// A place a check copies: before the dispatch, after each run (read back).
struct Kept {
    saved: windows::Win32::Graphics::Direct3D12::ID3D12Resource,
    a: windows::Win32::Graphics::Direct3D12::ID3D12Resource,
    b: windows::Win32::Graphics::Direct3D12::ID3D12Resource,
    bytes: u64,
    footprints: Vec<windows::Win32::Graphics::Direct3D12::D3D12_PLACED_SUBRESOURCE_FOOTPRINT>,
}

/// What a dispatch writes, for [`check`]: title memory (start, length), or
/// a title texture (its host copy).
pub(crate) enum Target {
    Range(u64, u64),
    Texture(usize),
}

enum Place {
    /// A mirror of title memory, the offset in it, and the length.
    Mirror(windows::Win32::Graphics::Direct3D12::ID3D12Resource, u64, u64),
    /// A title texture and its host copy.
    Texture(usize, windows::Win32::Graphics::Direct3D12::ID3D12Resource),
}

/// Whether a dispatch of `p` can be run twice and compared: everything it
/// writes is a table's view the check copies and puts back. A shader that
/// writes through root views, by address, or through views it picks from the
/// heap may write what the check does not restore (an append counter run up
/// twice).
pub(crate) fn checkable(p: &crate::pipeline::host::HostPipeline) -> bool {
    let Some(stage) = p.stages.first() else {
        return false;
    };
    let t = stage.translated();
    let heap = t
        .host
        .user_data
        .iter()
        .any(|u| u.root == victory_shader::RootType::Other(victory_shader::emit::USER_RECORDS));
    let heap_stores = heap && t.stores && std::env::var("VICTORY_NATIVE_CHECK_HEAP_STORES").is_ok_and(|v| v.trim() == "0");
    t.host.root_uavs.is_empty() && !t.stores_by_address && !heap_stores
}

/// Runs a dispatch of `p` (its state bound but the pipeline) twice, the
/// translation's then the native program's, on the same contents of what it
/// writes (`written`), and compares what each left there. The native
/// program's result stays.
pub(crate) fn check(
    list: &crate::host::HostList,
    p: &crate::pipeline::host::HostPipeline,
    written: &[Target],
    dispatch: impl Fn(),
) {
    use crate::host::transition;
    use windows::Win32::Graphics::Direct3D12::*;
    use windows::Win32::Graphics::Dxgi::Common::DXGI_SAMPLE_DESC;
    let (Some(native), Some(host)) = (&p.native, crate::host::host()) else {
        dispatch();
        return;
    };
    let l = &list.list;
    let mut places = Vec::new();
    let mut seen = Vec::new();
    for t in written {
        match *t {
            Target::Range(start, len) if len > 0 && !seen.contains(&(start, len)) => {
                seen.push((start, len));
                if let Some((m, offset)) = crate::um::mirror_at(start, len) {
                    places.push(Place::Mirror(m, offset, len));
                }
            }
            Target::Texture(r) if !seen.contains(&(r as u64, 0)) => {
                seen.push((r as u64, 0));
                if let Some(h) = crate::resource::host_resource(r as crate::object::This) {
                    places.push(Place::Texture(r, h.clone()));
                }
            }
            _ => {}
        }
    }
    let buffer = |kind: D3D12_HEAP_TYPE, len: u64| -> Option<ID3D12Resource> {
        let heap = D3D12_HEAP_PROPERTIES { Type: kind, ..Default::default() };
        let desc = D3D12_RESOURCE_DESC {
            Dimension: D3D12_RESOURCE_DIMENSION_BUFFER,
            Width: len,
            Height: 1,
            DepthOrArraySize: 1,
            MipLevels: 1,
            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
            Layout: D3D12_TEXTURE_LAYOUT_ROW_MAJOR,
            ..Default::default()
        };
        let mut made: Option<ID3D12Resource> = None;
        // SAFETY: plain buffer creation.
        unsafe {
            host.device
                .CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST, None, &mut made)
                .ok()?;
        }
        made
    };
    // Per place: a copy to restore from, and the bytes each run leaves
    // (textures: every subresource at its copyable footprint).
    let mut kept = Vec::new();
    let mut total = 0u64;
    for place in &places {
        let k = match place {
            Place::Mirror(_, _, len) => (|| {
                Some(Kept {
                    saved: buffer(D3D12_HEAP_TYPE_DEFAULT, *len)?,
                    a: buffer(D3D12_HEAP_TYPE_READBACK, *len)?,
                    b: buffer(D3D12_HEAP_TYPE_READBACK, *len)?,
                    bytes: *len,
                    footprints: Vec::new(),
                })
            })(),
            Place::Texture(_, h) => (|| {
                // SAFETY: a live texture.
                let desc = unsafe { h.GetDesc() };
                let n = u32::from(desc.MipLevels) * u32::from(desc.DepthOrArraySize).max(1);
                let mut footprints = vec![D3D12_PLACED_SUBRESOURCE_FOOTPRINT::default(); n as usize];
                let mut bytes = 0u64;
                // SAFETY: arrays of `n`.
                unsafe {
                    host.device.GetCopyableFootprints(&desc, 0, n, 0, Some(footprints.as_mut_ptr()), None, None, Some(&mut bytes));
                }
                // (A layout the host cannot give: no check.)
                if bytes == 0 || bytes > 1 << 32 {
                    return None;
                }
                let heap = D3D12_HEAP_PROPERTIES { Type: D3D12_HEAP_TYPE_DEFAULT, ..Default::default() };
                let mut saved: Option<ID3D12Resource> = None;
                let plain = D3D12_RESOURCE_DESC { Flags: desc.Flags & D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS, ..desc };
                // SAFETY: plain texture creation.
                unsafe {
                    host.device
                        .CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &plain, D3D12_RESOURCE_STATE_COPY_DEST, None, &mut saved)
                        .ok()?;
                }
                Some(Kept {
                    saved: saved?,
                    a: buffer(D3D12_HEAP_TYPE_READBACK, bytes)?,
                    b: buffer(D3D12_HEAP_TYPE_READBACK, bytes)?,
                    bytes,
                    footprints,
                })
            })(),
        };
        let Some(k) = k else {
            tracing::warn!("native compute: check without its copies");
            // Unchecked: the translation, as the title would see it.
            // SAFETY: an open list with the dispatch's state set.
            unsafe { list.list.SetPipelineState(&p.pso) };
            dispatch();
            return;
        };
        total += k.bytes;
        kept.push(k);
    }
    if places.is_empty() || total > 768 << 20 {
        tracing::info!(name = %p.name, places = places.len(), mb = total >> 20, "native compute: check skipped (nothing to compare, or too much)");
        // Unchecked: the translation, as the title would see it.
            // SAFETY: an open list with the dispatch's state set.
            unsafe { list.list.SetPipelineState(&p.pso) };
            dispatch();
        return;
    }
    let uav = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    let (src, dst) = (D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_COPY_DEST);
    // A title texture's host copy into state `to`, and back to where it was.
    let texture_in = |r: usize, h: &ID3D12Resource, to: D3D12_RESOURCE_STATES, work: &dyn Fn()| {
        let before = crate::resource::host_transition(r as crate::object::This, to.0 as u32)
            .map_or(to.0 as u32, |(_, b)| b);
        let before = D3D12_RESOURCE_STATES(before as i32);
        // SAFETY: an open list; a live texture in `before`.
        unsafe {
            if before != to {
                l.ResourceBarrier(&[transition(h, before, to)]);
            }
            work();
            if before != to {
                l.ResourceBarrier(&[transition(h, to, before)]);
            }
        }
        crate::resource::host_transition(r as crate::object::This, before.0 as u32);
    };
    // What each place holds now, into `out` of its copies (0: saved, 1: a, 2: b).
    let copy_out = |out: usize| {
        for (place, k) in places.iter().zip(&kept) {
            let to = [&k.saved, &k.a, &k.b][out];
            match place {
                Place::Mirror(m, offset, len) => unsafe {
                    // SAFETY: an open list; live buffers, ranges inside them.
                    l.ResourceBarrier(&[transition(m, uav, src)]);
                    l.CopyBufferRegion(to, 0, m, *offset, *len);
                    l.ResourceBarrier(&[transition(m, src, uav)]);
                },
                Place::Texture(r, h) => texture_in(*r, h, src, &|| unsafe {
                    // SAFETY: an open list; live resources of one description,
                    // or footprints of it.
                    if out == 0 {
                        l.CopyResource(to, h);
                    } else {
                        for (n, f) in k.footprints.iter().enumerate() {
                            let dest = D3D12_TEXTURE_COPY_LOCATION {
                                pResource: std::mem::transmute_copy(to),
                                Type: D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT,
                                Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { PlacedFootprint: *f },
                            };
                            let source = D3D12_TEXTURE_COPY_LOCATION {
                                pResource: std::mem::transmute_copy(h),
                                Type: D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX,
                                Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { SubresourceIndex: n as u32 },
                            };
                            l.CopyTextureRegion(&dest, 0, 0, 0, &source, None);
                        }
                    }
                }),
            }
        }
    };
    let global_uav = || unsafe {
        // SAFETY: an open list.
        l.ResourceBarrier(&[D3D12_RESOURCE_BARRIER {
            Type: D3D12_RESOURCE_BARRIER_TYPE_UAV,
            ..Default::default()
        }]);
    };
    // The translation runs last unless `VICTORY_NATIVE_CHECK_KEEP=native`: what the title reads
    // after a checked dispatch is then the translation's, whatever the native program did.
    let native_last = std::env::var("VICTORY_NATIVE_CHECK_KEEP").is_ok_and(|v| v.trim() == "native");
    let self_check = std::env::var("VICTORY_NATIVE_CHECK_SELF").is_ok_and(|v| v.trim() == "1");
    let other = if self_check { &p.pso } else { native };
    let (first, second) = if native_last { (&p.pso, other) } else { (other, &p.pso) };
    copy_out(0);
    // SAFETY: an open list with the dispatch's state set.
    unsafe { l.SetPipelineState(first) };
    dispatch();
    global_uav();
    copy_out(1);
    for (place, k) in places.iter().zip(&kept) {
        match place {
            Place::Mirror(m, offset, len) => unsafe {
                // SAFETY: an open list; live buffers, ranges inside them.
                l.ResourceBarrier(&[transition(m, uav, dst), transition(&k.saved, dst, src)]);
                l.CopyBufferRegion(m, *offset, &k.saved, 0, *len);
                l.ResourceBarrier(&[transition(m, dst, uav)]);
            },
            Place::Texture(r, h) => {
                // SAFETY: an open list; a live texture.
                unsafe { l.ResourceBarrier(&[transition(&k.saved, dst, src)]) };
                texture_in(*r, h, dst, &|| unsafe {
                    // SAFETY: as above.
                    l.CopyResource(h, &k.saved);
                });
            }
        }
    }
    // SAFETY: an open list with the dispatch's state set.
    unsafe { l.SetPipelineState(second) };
    dispatch();
    global_uav();
    copy_out(2);
    let name = p.name.clone();
    let frame = crate::frame::current();
    let what: Vec<String> = places
        .iter()
        .map(|place| match place {
            Place::Mirror(_, offset, len) => format!("memory+{offset:#x}:{len:#x}"),
            // SAFETY: a live texture.
            Place::Texture(r, h) => {
                let d = unsafe { h.GetDesc() };
                format!("texture {r:#x} {}x{} f{}", d.Width, d.Height, d.Format.0)
            }
        })
        .collect();
    // The comparison reads back hundreds of megabytes: on a thread of its own, not the one that
    // runs `after_gpu` work between submissions.
    let ranges = std::sync::Arc::new(std::sync::Mutex::new(Some((kept, what, name, frame))));
    list.after_gpu(move || {
        let Some((kept, what, name, frame)) = ranges.lock().unwrap_or_else(|e| e.into_inner()).take() else {
            return;
        };
        std::thread::spawn(move || compare(kept, what, name, frame, native_last));
    });
}

#[allow(clippy::needless_pass_by_value)]
fn compare(kept: Vec<Kept>, what: Vec<String>, name: String, frame: u64, native_last: bool) {
    use windows::Win32::Graphics::Direct3D12::ID3D12Resource;
    {
        let mut text = String::new();
        let (mut words, mut differ, mut worst, mut far) = (0u64, 0u64, 0f32, 0u64);
        // Far words that are also more than 16 ULP apart as floats ([`near_float`]).
        let mut far16 = 0u64;
        // Far words in places whose words are not the other side's in
        // another order (an append, whose order the waves' timing decides).
        let mut far_unordered = 0u64;
        for (output, (k, what)) in kept.iter().zip(&what).enumerate() {
            let read = |r: &ID3D12Resource| -> Option<Vec<u8>> {
                usize::try_from(k.bytes).ok().filter(|&b| b <= 1 << 32)?;
                let mut data = std::ptr::null_mut();
                // SAFETY: a read-back buffer of `bytes` the GPU is done with.
                unsafe {
                    r.Map(0, None, Some(&mut data)).ok()?;
                    let v = std::slice::from_raw_parts(data.cast::<u8>(), k.bytes as usize).to_vec();
                    r.Unmap(0, None);
                    Some(v)
                }
            };
            // x: the translation's result, y: the native program's.
            let (ra, rb) = if native_last { (&k.a, &k.b) } else { (&k.b, &k.a) };
            let (Some(x), Some(y)) = (read(ra), read(rb)) else {
                continue;
            };
            // VICTORY_NATIVE_CHECK_DUMP=<folder>: both results of every output, whole, as
            // <program>-<frame>-<output>-{translated,native}.bin, and where each subresource
            // lies in them (-layout.txt: offset, width, height, depth, row pitch, format).
            if let Ok(dir) = std::env::var("VICTORY_NATIVE_CHECK_DUMP") {
                let stem = format!(
                    "{}-{frame}-{output}",
                    name.trim_matches(|c| c == '[' || c == ']').replace(' ', "-")
                );
                let dir = std::path::Path::new(&dir);
                let layout: String = k
                    .footprints
                    .iter()
                    .map(|f| {
                        let s = &f.Footprint;
                        format!(
                            "{} {} {} {} {} {}\n",
                            f.Offset, s.Width, s.Height, s.Depth, s.RowPitch, s.Format.0
                        )
                    })
                    .collect();
                let files = [
                    (format!("{stem}-translated.bin"), x.as_slice()),
                    (format!("{stem}-native.bin"), y.as_slice()),
                    (format!("{stem}-layout.txt"), layout.as_bytes()),
                ];
                for (file, data) in files {
                    if let Err(e) = std::fs::write(dir.join(&file), data) {
                        tracing::warn!(%e, file, "native compute: check dump not written");
                    }
                }
            }
            let (mut n, mut first, mut far_here) = (0u64, None, 0u64);
            // Far words that are both zeros of either sign, or both NaNs (as 32-bit floats).
            let (mut far_zero, mut far_nan) = (0u64, 0u64);
            let mut pairs = Vec::new();
            for (i, (p, q)) in x.chunks_exact(4).zip(y.chunks_exact(4)).enumerate() {
                if p != q {
                    n += 1;
                    first.get_or_insert(i * 4);
                    let (u, v) = (
                        u32::from_le_bytes(p.try_into().expect("4")),
                        u32::from_le_bytes(q.try_into().expect("4")),
                    );
                    if !near(u, v) {
                        far_here += 1;
                        if !near_float(u, v, 16) {
                            far16 += 1;
                        }
                        if (u | v) & 0x7FFF_FFFF == 0 {
                            far_zero += 1;
                        } else if f32::from_bits(u).is_nan() && f32::from_bits(v).is_nan() {
                            far_nan += 1;
                        }
                    }
                    if pairs.len() < 6 && (pairs.is_empty() || i % 4099 == 0) {
                        pairs.push(format!(
                            "{:#x}:{:08x}/{:08x}",
                            i * 4,
                            u32::from_le_bytes(p.try_into().expect("4")),
                            u32::from_le_bytes(q.try_into().expect("4"))
                        ));
                    }
                    let (f, g) = (
                        f32::from_le_bytes(p.try_into().expect("4")),
                        f32::from_le_bytes(q.try_into().expect("4")),
                    );
                    if f.is_finite() && g.is_finite() {
                        worst = worst.max((f - g).abs() / f.abs().max(g.abs()).max(1e-6));
                    }
                }
            }
            words += k.bytes / 4;
            differ += n;
            far += far_here;
            let reordered = far_here > 0 && {
                let sorted = |d: &[u8]| {
                    let mut w: Vec<u32> = d
                        .chunks_exact(4)
                        .map(|c| u32::from_le_bytes(c.try_into().expect("4")))
                        .collect();
                    w.sort_unstable();
                    w
                };
                sorted(&x) == sorted(&y)
            };
            if !reordered {
                far_unordered += far_here;
            }
            use std::fmt::Write;
            let _ = write!(
                text,
                "; {what}: {n} ({far_here} far, {far_zero} of them +0/-0, {far_nan} NaN/NaN{}) of {}{} {}",
                if reordered { ", the same words in another order" } else { "" },
                k.bytes / 4,
                first.map_or(String::new(), |f| format!(" from {f:#x}")),
                pairs.join(" ")
            );
        }
        if let Some(d) = debug_words() {
            tracing::info!(words = %d, "native compute: debug words");
        }
        tracing::info!(
            %name,
            frame,
            words,
            differ,
            far,
            worst_relative = worst,
            far16,
            far_unordered,
            places = %text,
            "native compute: check, translated against native"
        );
    }
}
