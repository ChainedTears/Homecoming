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

struct Meta {
    wave64: bool,
    vgprs: u32,
    sgprs: u32,
    rsrc2: u32,
    holes: Vec<(String, Vec<usize>)>,
}

fn read_meta(text: &str) -> Option<Meta> {
    let mut m = Meta { wave64: false, vgprs: 0, sgprs: 0, rsrc2: 0, holes: Vec::new() };
    for line in text.lines() {
        let mut f = line.split_whitespace();
        match f.next()? {
            "wave64" => m.wave64 = f.next()? == "1",
            "vgprs" => m.vgprs = f.next()?.parse().ok()?,
            "sgprs" => m.sgprs = f.next()?.parse().ok()?,
            "rsrc2" => m.rsrc2 = f.next()?.parse().ok()?,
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
    for (name, at) in &meta.holes {
        let value = match name.as_str() {
            "title_lo" => title as u32,
            "title_hi" => (title >> 32) as u32,
            "places_lo" => places as u32,
            "places_hi" => (places >> 32) as u32,
            "heap_lo" => heap.va as u32,
            "heap_hi" => (heap.va >> 32) as u32,
            "heap_stride" => heap.stride,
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
    let mut map = Vec::new();
    for k in 0..user_sgprs {
        let entry = match t.host.user_data.iter().find(|u| u.index == k) {
            Some(u) if u.root == RootType::Table => [base + k, victory_shader::emit::RECORDS_SPACE],
            Some(u) if u.root == RootType::Constants => [base + k, 0],
            Some(_) => return Err("a user SGPR of the host's own"),
            None => [u32::MAX, 0],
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
        meta.rsrc2,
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
    let marked = victory_shader::emit::with_native_marker(key, || {
        victory_shader::emit::translate(shader.container())
    })
    .map_err(|_| "the marked translation failed")?;
    if marked.user_data != t.host.user_data {
        return Err("the marked translation reads other user data");
    }
    let desc = D3D12_COMPUTE_PIPELINE_STATE_DESC {
        // SAFETY: a borrowed pointer the description never releases.
        pRootSignature: unsafe { std::mem::transmute_copy(root) },
        CS: D3D12_SHADER_BYTECODE {
            pShaderBytecode: marked.dxil.as_ptr().cast(),
            BytecodeLength: marked.dxil.len(),
        },
        ..Default::default()
    };
    // SAFETY: the description points at live data.
    let pso: ID3D12PipelineState =
        unsafe { device.CreateComputePipelineState(&desc) }.map_err(|_| "the host refused the stub pipeline")?;
    tracing::info!(
        hash = %shader.hash,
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
