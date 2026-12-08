# Running the title's compute programs as native RDNA 3.5 code (feasibility study)

Branch `native-cs-study`, 2026-12-04, Radeon 8060S (gfx1151), compute only.

xmem translates every console compute program (RDNA 2 machine code) to DXIL. vkd3d-proton
turns the DXIL into SPIR-V and RADV compiles that for gfx1151. This study asks whether the
console's own code could run on the host GPU instead, and skip that chain.

## Answer

**It can be done, but it is not a quick win.**

- **Instructions.** Moving the code from RDNA 2 to RDNA 3.5 is mechanical. A rewriter built for
  this study turns **2,664 of the 2,682** compute programs into gfx1151 code that LLVM
  assembles. Those programs carry **81.9 % of the profiled compute time** (the profile could be
  matched for 82.8 %). The rewriter adds about 1 % to the instruction count.
- **Entry into RADV.** Getting a ready binary into RADV is small. It took one ~160-line function
  plus a 6-line hook, and it ran on this GPU: two test kernels, 262,144 threads each, gave
  **0 wrong results** against the CPU.
- **Bindings (the real work).** The program must find real gfx11 descriptors where it reads its
  tables, and its user SGPRs must hold what the console put there. xmem's descriptor heap holds
  *records*, not hardware descriptors. Bridging that is new host-side machinery.

  It is doable because no costly program indexes its descriptors at run time: every
  descriptor it reads sits at a fixed table offset. A per-dispatch resolve step can therefore
  build the table the program expects.
- **Not measured.** No GPU time was measured for a real title program, because that needs the
  bindings work first.
- **Upside.** For the costliest programs, the console's code is 4–6 times smaller than their
  SPIR-V translation, and ACO spills thousands of SGPRs on the translations. This is where a
  gain would come from.
- **Limit.** The profile is flat (top 1 program 3 %, top 10 14.5 %, top 100 56.5 % of compute
  time). A gain needs most programs on the native path, not a handful.
- **Effort.** About **6–8 weeks** for a dependable native compute path. About **2–3 weeks** to a
  first in-game A/B on one program (see "Next step").

## 1. How native code can enter RADV

**Where.** The cleanest seam is in `radv_compile_cs` (`radv_pipeline_compute.c`), right after
`radv_declare_shader_args`. At that point RADV has already done three things from a stub
SPIR-V module:

- worked out the user-SGPR layout (push constants, inline push constants);
- placed the system SGPRs (work-group ids, `tg_size`);
- placed the packed thread-id VGPR.

Instead of `radv_shader_nir_to_asm`, the hook builds a `radv_shader_binary_legacy` from the
ready code. It then calls the same `radv_postprocess_binary_config` that ACO's binaries go
through. That function derives `COMPUTE_PGM_RSRC1/2/3` from the binary's config (SGPRs, VGPRs,
`FLOAT_MODE`, LDS bytes, WGP mode, `MEM_ORDERED`) and its info (which group ids and thread ids
are used, wave size). After that, everything is unchanged: `radv_shader_create`, upload,
register emission, user-SGPR emission and dispatch.

**The prototype** is part of `patches/mesa.patch` (it began as a separate
`mesa-native-cs.patch`); it has no code comments, per Mesa's rules, and does nothing unless
`RADV_NATIVE_DIR` is set. It works like this:

- **Marker.** The stub SPIR-V names the program with
  `OpModuleProcessed "radv.native:<16 hex>"`. spirv_to_nir ignores that instruction, so the
  stub still compiles to NIR and RADV's info and argument passes run as usual.
- **Program file.** The program is `$RADV_NATIVE_DIR/<key>.bin`, written by
  `tools/native/pack.py`: ten header words (SGPRs, VGPRs, LDS, `FLOAT_MODE`, the console's
  user-SGPR count and `COMPUTE_PGM_RSRC2`, wave64), then the code. If the file is missing or
  the wave size does not match, the stub compiles normally.
- **Prologue.** RADV puts a prologue of up to 22 dwords in front of the program. It:
  - copies the user-data pointer (the first two push-constant dwords) and the three group ids
    to s100–s105;
  - loads the console's user SGPRs, `s[0:N)`, from that pointer;
  - moves the group ids and `tg_size` to the console's positions (after its user SGPRs, as its
    `RSRC2` enables them);
  - unpacks the gfx11 packed thread ids from v0 into v0/v1/v2, the way RDNA 2 delivers them.

**What RADV needs around the binary:**

| Item | How it is handled |
|---|---|
| Register setup | `radv_postprocess_binary_config` from the header and the stub's info (shown above). The stub must use `gl_WorkGroupID.xyz` and `gl_LocalInvocationID`, so that RADV enables those inputs. |
| User SGPRs | RADV's own layout from the stub's pipeline layout. The prologue maps it to the console's layout through a user-data block in memory (one 64-bit push constant). |
| Descriptors | None from RADV: the native code loads its own from its tables (section 3). |
| Scratch | Not needed: the census found no compute program with scratch enabled (`RSRC2` bit 0 in none of 2,682). |
| Wave size | Must match the code (1,151 programs are wave64). The stub pipeline asks for it with `VkPipelineShaderStageRequiredSubgroupSizeCreateInfo`, as vkd3d does for DXIL with `WaveSize`; the hook refuses a mismatch. |
| LDS, WGP mode | LDS size comes from the console's `RSRC2` LDS field. The RDNA 2 compiler wrote the code for the same 64 KiB per group. |

**Getting the stub to RADV in the game.** Under the game, the pipeline arrives through vkd3d.
vkd3d can already replace a shader by its hash from a directory (`vkd3d_shader_replace`,
`VKD3D_SHADER_OVERRIDE`). A stub SPIR-V module carrying the marker could ride that path, or a
one-line dxil-spirv change could emit the marker for an operation of xmem's. The latter is the
same route the ray-node operation (`OP_BVH64_INTERSECT_RAY` → `RADV.bvh64`) already takes.

**Runtime proof.** `tools/native/test/run.sh OUTDIR` runs the whole chain on this GPU:

1. A test kernel in the console compiler's style is assembled for gfx1010. It loads buffer
   descriptors from a table, uses SDWA byte/word selects, `v_mac_f32`, `v_mad_f32`,
   `v_madak_f32` and a divergent `s_and_saveexec` branch.
2. xmem's decoder decodes it, `rdna3.py` rewrites it and `pack.py` packs it.
3. The patched RADV runs it in wave32 and wave64, with descriptors from RADV's
   `vkGetDescriptorEXT`.

Results:

```
radv: native compute 0000000000000032: 48 prologue + 180 bytes, 13 VGPRs, 106 SGPRs, wave32
wave32, 262144 threads: 0 wrong
radv: native compute 0000000000000064: 48 prologue + 184 bytes, 13 VGPRs, 106 SGPRs, wave64
wave64, 262144 threads: 0 wrong
(control, the same pipeline without RADV_NATIVE_DIR: 262144 wrong)
```

## 2. Which RDNA 2 instructions change on RDNA 3.5, and whether rewriting them is mechanical

**Census.** `cargo run --release -p victory-shader --example native_cs_census -- OUT.tsv
<game>/shaders.rpf` decodes every compute program with xmem's own decoder (`gfx10::decode`).
The executable holds no compute programs of its own.

- **Scope:** 2,682 distinct compute programs, 15.54 M instructions, 1,151 of them wave64.
- **Classification:** each opcode is checked against Mesa's ACO opcode table, which gives every
  instruction's gfx10 and gfx11 number.
- **Time weighting:** the translations were matched to vkd3d's GPU timestamp profile
  (`runs/prof-rt-1`, Series X, ray tracing on) by re-translating every program and hashing the
  DXIL as vkd3d does. 2,505 programs matched exactly, covering 82.8 % of compute time.

| Kind | Instructions | Programs | Share of profiled compute time | Rewrite |
|---|---|---|---|---|
| Same opcode, same encoding | 62.5 % | all | – | none |
| Renumbered opcode or changed field layout (SOP*, VOPC, VOP3 numbers; SMEM cache bits; MUBUF/MTBUF/MIMG/FLAT layouts; `s_waitcnt` fields; hardware-register ids) | 37.0 % (s_waitcnt alone 5.9 %) | all | all | re-encode; mechanical |
| SDWA (no SDWA on RDNA 3) | 17,453 | 1,613 | 62 % | 1–4 instructions each (`v_bfe`, `v_cvt_f32_ubyteN`, `v_bfi`/shift for the result select), up to 2 scratch VGPRs |
| `v_mac_f32`, `v_mad_f32`, `v_madak_f32` (console-only; separately rounded, as the translator runs them) | 72,397 | 1,479 | 67 % | `v_mul_f32` + `v_add_f32` on a scratch VGPR; exact, given the same denormal mode |
| `v_mad_legacy_f32` (0x140; on RDNA 2 the fused legacy FMA) | 14,449 | 1,219 | – | 1:1 `v_fma_dx9_zero_f32` |
| `image_bvh(64)_intersect_ray`, NSA form | 716 | 64 | none in the matched profile | RDNA 3 wants origin, direction and inverse direction as three runs of three VGPRs: up to 9 `v_mov`s into scratch VGPRs |
| `ds_cmpst_rtn_b32` | 2 | 2 | – | `ds_cmpstore_rtn_b32` with the data operands swapped |
| 16-bit VOP1/VOP2 with a VGPR above v127 | 249 | – | – | the VOP3 form (RDNA 3's 16-bit short forms address v0–v127 only) |
| `image_gather4_l_o` (gone on RDNA 3; `image_gather4_l` without offset remains) | 174 | 16 | 1.1 % | **not mechanical**: emulate the texel offset |
| DPP16 / DPP8 | 23,679 | 919 | – | supported on RDNA 3; none |
| `s_setreg` of `FLAT_SCRATCH_LO/HI` (a constant, 1,221 programs) and `MODE` (569) | – | – | – | same ids and fields on gfx11 |

**Behaviour that changes beyond encodings:**

- **Thread ids** arrive packed in v0 on gfx11 (10 bits each); the prologue unpacks them.
- **Software hazards.** On gfx11.5, ACO handles three: `VALUPartialForwardingHazard` and
  `VALUMaskWriteHazard` (wave64 only), and `VcmpxPermlaneHazard`; RDNA 2 code is not written for
  them. The rewriter inserts `s_waitcnt_depctr` conservatively in wave64 programs: after every
  SALU exec write and every SALU write of an SGPR a VALU read as a lane mask. That is 41 waits
  per 1,000 instructions, a cost to recover later with ACO's exact rules
  (`aco_insert_NOPs.cpp`).
- **Constant data and long jumps.** Programs keep constant data after the code and reach it,
  and long jumps, through `s_getpc_b64` + `s_add_u32`/`s_sub_u32`. The rewriter labels the
  2,108 such references and recomputes them, because code grows.
- **Header words.** Each program begins with two 12-byte VOP3 `v_nop`s that carry data. On gfx11
  those words would decode as other instructions; they become `s_nop`s.

**Rewriter result.** `tools/native/rdna3.py` uses LLVM's gfx1030 disassembler as the reader and
LLVM's gfx1151 assembler as the encoder (`/opt/rocm/llvm`). LLVM's RDNA 3 assembler accepts
RDNA 2 spellings and re-encodes them. Re-encoding is therefore LLVM's own; the rewriter only
supplies the text changes in the table above.

| | |
|---|---|
| Assembled for gfx1151 | 2,664 of 2,682 programs |
| Share of profiled compute time | 81.9 % |
| Instructions | 15.46 M → 15.61 M (+1.0 %) |
| Code bytes | +1.2 % |
| Scratch VGPRs added | 0 for 834 programs, 1 for 1,743, 2–9 for the rest; none goes past 256 |
| Failures | 16 with `image_gather4_l_o`; 2 whose growth pushes a branch past ±128 KiB (they need a long-jump rewrite, which the console compiler itself uses elsewhere) |

The rewritten forms were checked on the GPU only by the test kernel. A title program has not
run natively yet.

## 3. How the console's descriptors and user registers map to what xmem sets up

What the native code expects (from the decoded programs' root layouts, used-resource lists and
code):

- **Descriptor tables.** A user SGPR holds a 32-bit table address. The code adds a fixed byte
  offset and forms the 64-bit base with `s_mov_b32 s<hi>, 0`: the console heap lies below 4 GiB
  of title address space. It then loads 4-dword V#s (`s_load_dwordx4`, 407 k) and 8-dword T#s
  (`s_load_dwordx8`, 118 k) and uses them directly in `buffer_*`, `image_*` and
  `s_buffer_load_*`.
- **Immediate samplers** are not loaded at all: the compiler writes the S# words into the code
  as `s_mov_b32` constants. gfx10 and gfx11 S# differ only in where the border-colour pointer
  sits.
- **Root constants** arrive as user SGPRs.

What xmem sets up for the translation:

- **User data.** Each root parameter's dword is placed at `b0, space 0` as root constants. A
  table is passed as a *byte offset* into the heap, not an address.
- **The title's heap** holds *records*: 32 bytes per slot, with the tag `vVIE`, the view's key
  and a host-slot hint, plus `VICTORY_RECORD_PLACES` or `VICTORY_RECORD_RANGES` words. The
  translated code resolves a record to a host heap slot through the places table, then uses
  vkd3d's descriptor there.

So a native program reading its table in the title's heap gets a record, not a T#. Rewriting
that in place is not possible: a T# is all 32 bytes.

**Formats differ too.** The gfx10 and gfx11 V# and T# formats differ (Mesa
`ac_descriptors.c`):

- the buffer `SWIZZLE_ENABLE` field moved;
- out-of-bounds semantics differ per `OOB_SELECT`;
- the image `MIN_LOD`/`MAX_MIP` fields moved;
- the format enumerations differ.

Title textures are also laid out for the console's tiling (pipe count). Console descriptor
*bits* must therefore never reach the hardware; the host's own descriptors must.

**The mapping that works:**

1. **Static tables.** None of the matched programs picks heap views at a computed index: their
   translations have no `SLOT_STRIDES` root SRV. Every descriptor a costly program reads is at a
   constant offset of a table its used-resource list names.
2. **Per-dispatch resolve.** Just before each native dispatch, a small GPU step (in-order with
   the title's own descriptor writes, as the records' lookup is today) does the following for
   each used entry:
   1. read the record at `table + offset` in title memory;
   2. find the host slot the same way the translations do;
   3. copy the host descriptor's raw bytes (gfx11 format, from vkd3d's heap buffer) into a
      per-dispatch *native table* at the same offset.

   The prototype harness shows the source of such bytes: `vkGetDescriptorEXT`, and the program
   used them unchanged. In the game they would come from vkd3d's descriptor heap, whose address
   and stride xmem would need from vkd3d, which means a vkd3d patch.
3. **User data block.** Per dispatch, a block of the console's user SGPR values (≤ 32 dwords).
   Root constants go in as they are; each table entry becomes the native table's address
   (low 32 bits).
4. **High halves.** The program's `s_mov_b32 s<hi>, 0` must yield the native table's high bits.
   Either the native tables live below 4 GiB of GPU address (xmem's patched winsys already
   reserves and maps its own VA ranges; RADV itself allocates high), or the rewriter patches
   those constants. The second needs scalar data-flow, which xmem's `resource.rs` already does
   for the translation.
5. **Samplers.** Immediate sampler constants can stay. Heap samplers resolve like views.
   Border-colour pointers need the host's border-colour table.
6. **Raw title memory.** 64 programs, none in the matched profile, read title memory by raw
   address (the ray-tracing structure builder). They need title memory at its own GPU address
   or the translation, as today; they would stay translated.

## 4. Prototype status

| Piece | State |
|---|---|
| ISA census, time-weighted (`examples/native_cs_census.rs`) | done |
| RDNA 2 → RDNA 3.5 rewriter (`tools/native/rdna3.py`) | done; 2,664 / 2,682 programs |
| RADV native compute path (in `patches/mesa.patch`) | done; in the game's RADV since 2026-12-04, inert unless `RADV_NATIVE_DIR` is set |
| End-to-end GPU test, wave32 + wave64 (`tools/native/test/`) | 0 wrong of 262,144 threads each |
| One costly title program run natively in the game, compared, timed | **not done**: needs section 3 (resolve step, user-data block, a vkd3d interop for raw descriptors) |

**Programs to start with:**

- **First:** `34fb51b8a0312e82` (vkd3d `7ef6bf6e69f0f3f3`, 1.4 % of compute time, 1,416
  instructions, wave32, images and two CBVs from one table, no rewrites needed besides the
  header).
- **Then:** `512416d975ace48b` (vkd3d `d90602b60ef03e68`, the costliest at 3.0 %, 11,943
  instructions, 12 SDWA rewrites).

The costliest translated programs, compared with their console code:

| vkd3d hash | console program | console instructions | SPIR-V instructions (translated) |
|---|---|---|---|
| d90602b60ef03e68 | 512416d975ace48b | 11,943 | 49,594 |
| fa3977a04f9da3ce | a5dcdb5ab74beaeb | 19,576 (146 VGPRs, no spills) | 87,657 (ACO: ~80 k instructions, ~6,000 SGPR spills) |
| 1ec9a313a0f16a81 | 3b9d6c2ddaae83d8 | 16,824 | 81,281 |
| 7ef6bf6e69f0f3f3 | 34fb51b8a0312e82 | 1,416 | 7,702 |

## Effort (compute only)

| Work | Estimate |
|---|---|
| Rewriter into xmem (Rust; its own gfx11 encoder from ACO's tables instead of LLVM at run time), exact hazard pass, `image_gather4_l_o`, long branches, tests | 1.5–2 weeks |
| Host side: user-data block, per-dispatch descriptor resolve, vkd3d interop for raw host descriptors, high-half handling, samplers | 2–3 weeks |
| RADV and vkd3d glue: stub delivery (override directory or dxil-spirv marker), cache keys, wave size | days |
| Validation: per-program A/B against the translation (buffer and image dumps), hang hunting | 1–2 weeks |
| **Total for a dependable native compute path** | **~6–8 weeks** |
| First in-game A/B on one program | ~2–3 weeks |

## Risks

- **Silent corruption from missed hazards.** RDNA 2 code was not scheduled for gfx11.5's
  forwarding and lane-mask hazards. The conservative waits cover the known wave64 cases; an
  unknown one shows up as wrong pixels, not an error.
- **GPU hangs.** A bad native program hangs the GPU and resets the game (and anything else on
  it). The translation never runs foreign code; this path does.
- **Descriptor timing.** The title writes and copies descriptors late, which is why records
  exist. The resolve step must run on the GPU in order with those writes, per dispatch. Its
  cost (one small dispatch, or a few copies, per native dispatch) eats into the gain for
  small dispatches, which are about a third of compute time ([OVERNIGHT.md](OVERNIGHT.md), 03:20).
- **Unmeasured gain.** The console code is far smaller than the translation, but on RDNA 3.5 it
  is RDNA 2-scheduled code:
  - no dual issue (VOPD);
  - no `s_delay_alu` hints;
  - conservative hazard waits.

  Until one program runs in the game, the gain per program is unknown. The flat profile means
  a gain only shows once most programs are native.
- **Float mode.** `FLOAT_MODE` is taken as 0xC0 (fp32 denormals flushed); the console's own
  value is not in the program record. Many programs set `MODE` themselves; those that do not
  depend on the default.
- **Two compute backends.** Native and translated programs must agree on everything xmem tracks
  per dispatch: views written, barriers, record lookups.

## Plan to a first measurement (2026-12-04)

Stop after M4 and report; the decision to scale up is taken then.

| # | Milestone | Done when |
|---|---|---|
| M0 | The native path in the game's RADV (inert unless `RADV_NATIVE_DIR` is set); profile `34fb51b8a0312e82` as translated; record its dispatches and the table entries it reads | the game runs as before; a GPU time to compare with |
| M1 | Descriptor spike: how native code gets host descriptors (A: per-dispatch copy into a native table; B: index vkd3d's descriptor-buffer heap); where the tables' high halves come from | a test kernel in the game process reads a texture through a descriptor resolved from a record |
| M2 | `34fb51b8a0312e82` native in the game behind `VICTORY_NATIVE_CS`: stub through vkd3d's shader override, user-data block, resolve step | it runs in a frame without a GPU reset |
| M3 | Correctness: the translation into a shadow copy, the native program into the real output, compared per dispatch; a soak in the benchmark harness | outputs agree; no resets |
| M4 | GPU time, native against translated, for `34fb51b8a0312e82` and `512416d975ace48b` | numbers reported |

## Progress (2026-12-04, evening)

**M0.** The native path is in the game's RADV (`patches/mesa.patch`); it does nothing unless
`RADV_NATIVE_DIR` is set, and the GPU test passes on it.

**How a native program reaches the GPU (M1, M2).**

- **The stub is the translation.** xmem translates the program a second time with one
  operation of ours (`OP_NATIVE_PROGRAM`), which dxil-spirv turns into
  `OpModuleProcessed "radv.native:<key>"`. The stub pipeline therefore has the translation's root
  signature, and xmem binds it exactly as it binds the translation; only the pipeline state
  differs (`VICTORY_NATIVE=0` binds the translation).
- **User SGPRs.** RADV's prologue (program file version 2) builds the console's user SGPRs
  from the translation's push constants through a map xmem writes: tables are pushed 4 MiB below
  their title address; the view heap's address comes from the records word. vkd3d-proton says
  where each root parameter's constants lie in the push constants
  (`VKD3D_XMEM_ROOT_PUSH_GUID`).
- **Descriptors (option C, neither A nor B).** The program resolves its own descriptors, the
  way a translated shader does: every descriptor load becomes scalar code
  (`tools/native/resolve.py`) that reads xmem's record at the same title address, then:
  - a texture: the slot at one of the two places the record carries, then vkd3d-proton's
    descriptor at that slot of the view heap;
  - a typed buffer: the same, at the places its key hashes to;
  - a raw or constant buffer: a raw buffer descriptor built around the range the record names
    (`record_carried`).

  No resolve step on the host, no copies, and the timing of the title's descriptor writes is
  right by construction, as for the translation.
- **Facts from the running game.** vkd3d-proton's view heap lies at a card address with
  32-byte slots (`VKD3D_XMEM_HEAP_PLACE_GUID`); title memory lies on the card at one distance
  from its own addresses (`0xffff80019cc00000` here); the table of the views' slots has its own
  card address. They are placeholders in the rewritten code that xmem fills in.
- **Switches.** `VICTORY_NATIVE_CS=<hash>,...`, `VICTORY_NATIVE_FROM=<dir of resolve.py's
  output>`, `RADV_NATIVE_DIR=<dir>`. Needs `VICTORY_RECORD_PLACES=1`.

**M2.** `34fb51b8a0312e82` runs natively in the game: RADV takes it (88-byte prologue,
16,784 bytes of code, 63 VGPRs, wave32), no GPU reset in its runs, the frame looks the same.

**M3.** `VICTORY_NATIVE_CHECK=<n>` runs a native program's dispatch twice on the same input
(the translation, then, with what it wrote put back, the native program) and compares what
each wrote, word by word. The translation against itself: 0 words differ. 34fb natively, 40
dispatches, 9.0 M words each: five of its eight outputs agree exactly every time; the two
outputs computed in floating point (R11G11B10, and R32_UINT holding packed values) differ in
isolated words by one unit in the last place of a field (a few hundred to 130,000 words of 1.66
M). The native code rounds as the console does (`v_mac`/`v_mad` as separate multiply and add);
ACO is free to fuse or reorder the translation's float arithmetic.

The first native run (before the check) had a real bug: buffer views whose records carry their
range were read as constant buffers, so the program read a wrong bounds constant and skipped
its work. The check found it; debug words (`NATIVE_DEBUG`) showed which load.

**M3, `512416d975ace48b`.** Bindless: 13 of its descriptor loads pick views from the heap by an
index the program computes; it reads typed and raw buffers and 230 of its buffer reads go by
index (`idxen`). Three things were needed beyond 34fb: loads at an offset register, typed
buffers (the view's own descriptor, at the slot its key hashes to), and the element stride in
buffer descriptors read by index (without it every index read element 0; the check found it).
Then, over 20 dispatches of 19.7 M words: 2 to 57 words differ in each, by one unit in the last
place.

**M4: GPU time** (vkd3d-proton's timestamp profile, 3 min of the save's opening cutscene, Series
X, 1440p, ray tracing on, the translator switches on; translated (T) and native (N) runs
alternated):

| | 34fb51b8a0312e82 per invocation | 512416d975ace48b per dispatch | compute, whole run |
|---|---|---|---|
| T, three runs | 0.306 / 0.322 / 0.326 ns | 24.8 / 24.7 / 24.3 µs | 3.70 / 3.62 / 3.71 s |
| N, three runs (512416d native in the last two) | 0.266 / 0.311 / 0.287 ns | 19.7 / 18.9 µs | 3.70 / 3.54 / 3.71 s |
| native against translated | about 10 % less (3 to 18 %) | about 21 % less | within the runs' spread |

- The native programs take less GPU time than their translations even though every
  descriptor is looked up in the program (46 and 264 lookups) and the code is RDNA
  2-scheduled. 512416d's code grows from 64 KB to 116 KB with those lookups.
- Frame rate is unchanged (soak: translated 26.7, 26.8 fps; native 34fb 26.8, 26.7, 26.8):
  the two programs are about 4 % of compute time between them, and the time they save is a
  few tenths of a percent of the frame.
- No GPU reset in a native run (14 runs). One translated run hung at start-up (no native code
  in it).

## M5: many programs (2026-12-05)

**The rewriter over every program.** `resolve.py` now also handles samplers from the sampler
heap, buffers read by index from the heap (stride from xmem's records table), loads at offset
registers, atomics, constants kept in the code, texture descriptors whose fields the program
reads, programs without spare SGPRs (the lookup's temporaries kept in VGPR lanes around it,
after the program's own scalar loads have landed) and branches that no longer reach (islands:
an `s_branch` half way that the code around it jumps over). 2,477 of the 2,682 compute programs
rewrite; they carry 79 % of the profiled compute time (93 % of the time the profile names a
program for).

**Qualification.** Batches of programs native, each dispatch checked (`VICTORY_NATIVE_CHECK`,
now per program and for indirect dispatches too); a word counts as *far* where it does not
differ as rounding does. A batch that loses the GPU is split until the program is found.
Programs whose translation differs from itself (atomics, append order) cannot be judged this
way. First rounds, of the 571 programs the scene runs:

| | programs | compute time |
|---|---|---|
| pass (no far word in any check) | 274 | 45.9 % |
| real differences | 42 | 10.7 % |
| translation not deterministic | 23 | 3.1 % |
| not checked (stub refused, or not run in the window) | 232 | 19.5 % |

Bugs found and fixed on the way: lookups' temporaries borrowed from the program while one of
its scalar loads was still in flight (three programs hung the GPU); 16-bit SDWA results kept
their high half where SDWA's padding zeroes it; heap programs whose translation reads no
records word (the translation now reads it in native experiments). `ds_swizzle` in wave64,
suspected, behaves as on RDNA 2 (harness `HARNESS_DUMP`, 0 wrong).

**First frame-rate result.** The 274 programs that pass, native, against the translation (save
cutscene, Series X 1440p, ray tracing on, translator switches on):

| | compute time (vkd3d profile) | avg fps | p50 | p99 |
|---|---|---|---|---|
| translated | 3.696 s | 26.6, 26.6 | 34.8 ms | 84.2 ms |
| 274 programs native | 3.358 s (-9.1 %) | 27.0, 27.1 | 34.1 ms | 81.2 ms |

The native programs take about 20 % less GPU time than their translations, as in M4; the frame
rate gains 1.7 %.

### 338 programs, with sensors (2026-12-05, afternoon)

Three translated and three native runs, alternating, with the GPU's clock, temperature, power
and load logged every second (`local/native/sensors.sh`):

| | avg fps | 1 % low | p99 |
|---|---|---|---|
| translated | 26.8, 27.0 (third run: device removed after 134 s) | 12.1, 12.3 | 82.4, 81.0 ms |
| 338 programs native | 26.9, 27.2, 27.0 | 13.1, 13.0, 12.2 | 76.5, 76.7, 82.1 ms |

- Compute time in the profile: 3.72 s translated, 3.31 s native (-11 %).
- The clocks were the same in both (2.75 to 2.77 GHz mean while busy, 77 to 80 °C, 129 W): no
  throttling difference.
- The frame rate gains about 0.5 %, inside the spread of runs. The 1.7 % of the 274-program
  runs was mostly noise.
- The third translated run lost its device with no native program in it.

Why so little. A first reading of vkd3d's timestamp profile (about 3.3 s of compute in a run of
some 280 s) suggested compute was 2 to 3 % of the frame. That was wrong: the profile counts only
some 2 % of the dispatches (449,528 commands in a run that records about 72,000 dispatches a
second). xmem's own stamps (diagnostics build) give the real split:

| per frame | GPU time | how many |
|---|---|---|
| compute dispatches (`VICTORY_PASS_SAMPLE=1`, sampled) | 23.4 ms | 2,671 |
| mesh draws | 10.7 ms | 3,271 |
| other draws | 5.6 ms | 1,087 |
| xmem's own work (`VICTORY_PORT_TIMES=1`: barriers, copies, uploads) | about 1 ms | 1,028 named barriers |

With a stamp pair around every dispatch (`VICTORY_RT_STAMPS=1 VICTORY_RT_STAMPS_TOP=3000`, which
runs them one after another), compute is 37.9 ms a frame translated and 35.0 ms with the 338
programs native (-7.6 %). The qualified programs are 44 % of that time and native saves 16 % on
them. In ordinary runs, where the card overlaps dispatches, the frame gains only 0.5 %: it is
held by what serializes the work (some 2,260 dispatches of about 14 µs each and a thousand
barriers a frame), not by how fast each program runs.

The benchmark is also capped: in the world the title asks for a frame every 33.333 ms
(`frame interval ... title=33.333ms` in the log), so its average cannot pass 30 fps; at half
render scale it reaches 29.1. A GPU gain shows in the long frames only, or with the cap off
(`VICTORY_FRAME_INTERVAL_MS=0`):

| uncapped | avg fps | p50 | p99 |
|---|---|---|---|
| translated | 28.8, 29.5 | 34.1, 32.8 ms | 81.6, 78.3 ms |
| 338 programs native | 29.6, 30.5 | 33.1, 31.8 ms | 81.9, 74.5 ms |

About +3 % (+0.8 and +1.0 fps in each pair), the clocks the same. The qualified programs are
44 % of compute; 31 % is in programs outside the campaign (not rewritten, or never ranked: the
ray-tracing structure builder and walkers among them), 11 % unchecked, 10 % with differences.

What the remaining differences are:

- 7 of the 42 programs with far words differ by rounding only (worst relative difference
  9e-6 or less: `512416d975ace48b`, `e30970f1727063fd`, `b22a16a178976e1b`,
  `82a2ad6d07417d36`, `36e010b53acffd77`, `fb332f777bae57fb`, `a97f7e8b86eb064f`; 4.2 % of
  compute). They pass.
- 12 of the rest use bitmask `ds_swizzle` (SWAP 1 or 2, which no passing program has). The
  hardware does what the RDNA 2 ISA says (`ds_swizzle` SWAP 1, 2, 8 and 9 in wave32 and wave64,
  0 wrong), and so does the translation (new test
  `a_bitmask_swizzle_reads_the_lane_its_xor_names`). The cause is elsewhere in those programs.
- The console's float mode is `0xC0` in every compute program (+0x44 of the program record),
  as the native path sets it.
- In `df11dcd012cd7382` one store's descriptor is an empty heap slot, but the title binds that
  view (key 6/1, slot 7, empty in the host heap when recorded): the translation's stores through
  it are dropped too. The difference is elsewhere.

### Where the frame goes (2026-12-05, evening)

With a timestamp pair around every mesh draw too (`VICTORY_MESH_STAMPS=1`), mesh draws take
15.3 ms a frame (serialized) in some 2,200 executions, the top 50 pipelines 75 % of it. In the
slowest seconds of the benchmark mesh time is 3.5 times that of the fastest, compute 1.25 times:
the dips are dense geometry.

The title's waits: some 650 to 1,000 barrier groups a frame (500 to 750 also for draws) and
110 to 170 clamp passes. Experiments, uncapped, not kept in the code:

| title's barrier groups | avg fps |
|---|---|
| as now | 29.3 (four runs) |
| not recorded at all | 38.7, picture broken |
| waiting for compute only, never for draws | 29.4 |
| the waits kept, no memory access in them | 27.5 |

With `VICTORY_WAIT_DEPS=1`, of some 560 waits a frame that have work on both sides, 212
stand between work that shares a resource (needed), 48 between work that shares none (free),
251 have work on a side whose accesses are not followed (162 views not followed, 54 programs
that read memory by address, 46 draws, 6 root views). As more accesses are followed most turn
out needed (128 -> 212, free 22 -> 48): perhaps 10 to 20 % of the waits could go.

Waiting for draws costs nothing measurable, nor do the caches. Without the waits the frame is
some 30 % faster, but the picture is wrong, and wrong culling may change the work too: an upper
bound, not a promise. What costs is likely the drain of compute work at each wait, between
thousands of small dispatches. Skipping a wait safely needs to know that nothing the dispatches
before it write is read by those after it.

### Programs that read title memory by address (2026-12-05, evening)

The largest programs left translated (the ray-tracing walkers: 6d7fe774, f22a76fc, a1b20bc4,
b58eb3ca, 3592426e, 36f04a4e, f607780a; some 5.7 ms a frame serialized) read the structures by
address (`global_load` with pointers from constant buffers and from ray-tracing structure
descriptors, which the title's tables hold as the console's raw words). A rewrite that adds
the distance from title memory to the card to every such access, and moves a structure
descriptor's base to the card, assembles for all seven (`local/native/resolve-addressed.py`, not
in the tool). Five of seven lose the device at once (GPUVM faults): the structures lie in
paged title memory (9.3 GB, none of it on the card at the title's addresses), which the
translation reaches through its directory of host copies, node by node. A native program
would have to do the same lookup on every access. Not pursued.

## Making the programs on your PC (2026-12-06)

The programs are the console's code, rewritten: they are never committed or shipped. Each PC makes
its own from its own game files with one command:

```sh
tools/native/make-programs.sh            # --game DIR, --out DIR (default local/native-cs), --help
```

1. **Census** of `<game>/shaders.rpf` (`native_cs_census`, built by cargo in a checkout, shipped
   as `tools/native/bin/native-cs-census` in a release): about 2.5 minutes, 2,682 programs.
2. **Rewrite** of the qualified programs (`resolve.py`, in parallel): under a minute.
3. **Check**: a program is kept only if its code hashes as the qualified program's did
   (`config/native-cs-qualified.txt`, `tools/native/verify.py`). The checksums only recognise two
   copies of the same program; they hold nothing of the game.
4. **run.conf**: `VICTORY_NATIVE_CS_DIR=<out>`. `run.sh` then sets `VICTORY_NATIVE_CS`,
   `VICTORY_NATIVE_FROM`, `RADV_NATIVE_DIR` and the record switches the programs need.

LLVM: ROCm's (`/opt/rocm/llvm`, version 23, the one the programs were qualified with) or LLVM 21
or 22 from the distribution (`llvm-21`, `llvm-22` on Debian 13). LLVM 19 cannot read some of the
RDNA 2 code. LLVM 21 and 22 put `s0` where ROCm's LLVM puts an inline 0 in the source fields a
VOP3 or VOP3P instruction does not read; the hardware ignores those fields and the check reads
both as the same. Measured on the reference PC, from scratch: the census matches the one the
programs were made from byte for byte, and all 583 programs pass the check with ROCm's LLVM and
with LLVM 22 (about 140 to 190 s in all).

Frame rate with 578 of them (current main, alias copies gone; 3 alternating pairs of 3-minute
uncapped runs of the cutscene benchmark): translated 31.6 / 30.6 / 30.9 fps, native 32.0 / 31.9 /
32.5, **+3.5 %**, 1 % lows and median frames better in every pair.

Five programs were first qualified as an earlier version of the rewriter made them (`all2`); the
rewriter now makes them otherwise (80 bytes more in `29be03ccaa4e353a`). Checked again in the game
as made now (`VICTORY_NATIVE_CHECK=2`, run chk5-2): every word they wrote is the translation's, so
the list holds all 583 again.

**More programs (2026-12-06).** 158 programs the earlier rounds never saw run (their stubs were
made, but they did not run inside 1-minute check windows) were checked over 3-minute windows
(`local/native/campaign/run-u.sh`, four batches of 40, no reset): 68 pass, 5 differ, the rest
still did not run or were refused ("not one sampler heap", 7). The 68 carry another 6.3 % of
the profiled compute time (the 583: about 51 %). All 651 ran natively together without a fault
(31.9 fps uncapped, run nat651-1), and `make-programs.sh` makes and verifies all 651.

## Next step

Run `34fb51b8a0312e82` natively in the game behind a switch, with:

- the per-dispatch resolve step for its one table;
- a user-data block;
- the stub delivered through vkd3d's shader override directory.

Then compare its outputs against the translation frame by frame, and read its GPU time from
vkd3d's timestamp profile.

## The 16 wholly wrong programs (2026-12-07)

Diagnosis options of the rewriters, for a program the check finds wrong:

- `NATIVE_DEBUG=<offset,...>` (resolve.py): debug words, what the listed loads read.
- `NATIVE_DEBUG_EACH=1`: with it, only the descriptor each listed texture or buffer load ends
  with, the k-th listed offset at words 8 + 8k (up to seven).
- `NATIVE_DEBUG_BEFORE=<offset>`: also s0-s7 just before the instruction at that offset, at
  words 56-63.
- `NATIVE_SERIALIZE=1` (rdna3.py): every counter waited to zero and a pause after each
  instruction. A program still wrong this way is wrong in what an instruction does, not when.

What they showed (LEDGER, 2026-12-07): 3 of the 16 use atomics (an append counter,
`image_atomic_or`) and differ between two translated runs as well, so the check can't judge
them. The other 13 stay wrong with serialized waits and in CU mode. Their stores go to valid
views of host textures, and they read their records from the same title mirror the translation
reads. The cause was still open then.

Found later the same day:

- **2 programs** read 16-bit tables inside their own code that start between two of the
  rewriter's 4-byte data labels. The label did not exist; llvm-mc kept a relocation that objcopy
  dropped, so the table's address was wrong. The rewriter now addresses such data from the word's
  label plus the bytes into it, and stops on any label used but not placed.
- **8 programs** saw thread id Y as 0. A full dump of both results
  (`VICTORY_NATIVE_CHECK_DUMP=<folder>`) showed only row 0 of every 8x8 tile written. RADV's
  prologue unpacks Y and Z from v0, but the hardware fills them only as far as the host pipeline's
  `TIDIG_COMP_CNT` asks, and RADV derived that from the translation, which may read a flat index
  instead. The RADV patch asks for every component the console program declares, for the
  programs listed in `config/native-cs-declared-threads.txt` only: their `.meta` says
  `threads declared`, and xmem sets bit 31 of the header's `rsrc2` (unused by the console's
  register). Asking for it for every program was tried first: 302 of the 651 qualified programs
  declare more components than their translation reads, and with all of them given the rest,
  2 of 7 runs met a GPU fault (SQC data, permission), against 0 of 26 before. Each program now
  runs as it was qualified. `make-programs.sh` stops when the driver was built from an older
  `patches/mesa.patch`, since `update.sh` does not rebuild it.
- Left: 2f03a2df and df11dcd0 (a few hundred to 2,000 far words of millions, a second cause),
  39f0e9ae (declares X only: another cause), and the 3 with atomics the check cannot judge.

`NATIVE_DEBUG_SLOTS=1` (resolve.py, with `NATIVE_DEBUG_EACH=1`): each listed texture load's
record tag and the heap slot its places gave, at words 8 + 2k and 9 + 2k.

## Files

- `crates/victory-shader/examples/native_cs_census.rs`: census, translation hashes,
  `NATIVE_EXPORT`, `NATIVE_DISASM`, `--raw`
- `tools/native/make-programs.sh`: census, rewrite and check in one command
- `tools/native/resolve.py`: the rewriter with descriptor lookups (what the game runs)
- `tools/native/verify.py`, `config/native-cs-qualified.txt`: the check against the qualified code
- `tools/native/rdna3.py`: the rewriter
- `tools/native/pack.py`: RADV's file format
- `tools/native/test/run.sh`, `harness.c`: the GPU test
- `patches/mesa.patch`: RADV's native path (`radv_pipeline_compute.c`, `radv_shader.c`)

Game-derived outputs (census tables, exports, rewritten programs) stay in `local/native/`.
