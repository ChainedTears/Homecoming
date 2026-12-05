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

static VIEWS: OnceLock<HeapPlace> = OnceLock::new();
static SAMPLERS: OnceLock<HeapPlace> = OnceLock::new();

/// Asks vkd3d-proton where `heap` lies, and keeps the answer for the view
/// or sampler heap. A vkd3d-proton without the question says nothing.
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
    let _ = if sampler { SAMPLERS.set(place) } else { VIEWS.set(place) };
}

pub(crate) fn view_heap() -> Option<&'static HeapPlace> {
    VIEWS.get()
}

pub(crate) fn sampler_heap() -> Option<&'static HeapPlace> {
    SAMPLERS.get()
}
