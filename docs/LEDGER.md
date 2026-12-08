# The overhead ledger

[Back to README](../README.md)

**Goal: the only thing between the game and the hardware is the hardware.** A game run through
Homecoming should be limited by the machine itself (its GPU, CPU and memory) the way a native
PC port is, not by the layers that make it run. Every millisecond the translation adds is a
tax; this file lists the taxes, what has been tried against each, and every improvement,
however small.

Machine: Ryzen AI Max+ 395 (Radeon 8060S, gfx1151), the `rt` cutscene benchmark
(`tools/strix/bench.sh`), Series X profile at 1706x960 unless noted. The title asks for a frame
every 33.333 ms there, so averages are capped at 30 fps (kept on by default); gains show in long
frames, or uncapped (`VICTORY_FRAME_INTERVAL_MS=0`).

## Where the frame goes (2026-12-05)

GPU-bound (the GPU busy some 99 % in the world). By xmem's own timestamps, serialized:

| per frame | GPU time | how many |
|---|---|---|
| compute dispatches | ~38 ms | ~2,300 |
| mesh draws | ~15 ms | ~2,200 |
| other draws | ~6 ms | ~1,100 |
| xmem's own GPU work (barriers, copies, uploads) | ~1 ms | |

(Serialized times overlap in a real frame of ~35 ms.) Details: [NATIVE-CS.md](NATIVE-CS.md).

## The taxes

| tax | what is known | status |
|---|---|---|
| Shader translation | the cost is spilling, not length (the three compute programs that spill most are among the 583 that can run natively, so `VICTORY_NATIVE_CS` already removes their share): translated compute programs that spill over 1,000 scalar registers run a median 28 % slower than the console's own code, the others 2 to 7 % (153 programs), though translations are ~2.7 times longer either way. Such pipelines hold 25 % of compute time and 11 % of mesh and pixel time (`tools/strix/pipeline_stats.py`) | being worked on (translator register pressure) |
| Memory model | 9.3 GB of title memory is paged, not on the card at the title's addresses; ray-tracing walkers reach it node by node through a directory | open |
| Work xmem adds | ~1.3 ms a frame of GPU time in all (`VICTORY_PORT_TIMES=1`, diag build, 3 min, run port-3, 2026-12-06): the indirect-argument clamp passes 0.43 ms (~141 batched passes, ~3 µs each, nearly all the wait before the indirect executions read what they clamped: ~95 a frame open after a title wait that follows a shader able to store to buffers, ~53 because each command list needs its own pass, ~8 because a table filled up), barriers for the title's waits 0.42 ms (~890), depth twins ~0.27 ms (twin to depth 0.11, the depth plane's draw 0.09, depth to twin 0.07), uploads 0.13 ms, list preludes 0.04 ms. The copies for views placed over a texture in another format (0.30 ms before) are gone. The ray-tracing structure builder (~11 % of compute) is the title's own library, translated, not work added | copies gone (`VICTORY_ALIAS_CAST`); the clamp passes look structural (fewer would need to know which buffers the title's shaders write); the rest open |
| One host queue | the title's compute and graphics queues run on one host queue | parked once (cross-queue waits); open |
| CPU preparation | ~4 ms a frame on the submitting thread | open (not the limit today) |
| First-use pipelines | compiled during play: a cause of stutter in new places. Not in the benchmark: 5,518 of 5,538 host pipelines are made before its timing starts (earlier runs' pipelines are made at load), 20 during it | open for play |
| Scene cuts | the benchmark's long frames come at the same moments in every run (13, 21, 25, 37.5, 51 s, and the dense shot at 95 to 105 s): content, not compiles or uploads (CPU preparation < 4 ms, uploads < 1 ms a frame). At cuts the title's ray-tracing structure builder runs 2 to 5 times its usual 3 to 7 ms a frame (32 ms a frame over the first second, 820 instead of ~250 dispatches); in the dense shot mesh draws take 3.5 times their fastest. By GPU time (diag, 1440p, 2026-12-06): indoors mesh draws take ~2 ms a frame and compute ~18 ms; from the crocodile scene on (outdoors, dense vegetation) mesh draws take 6 to 7 ms and compute 22 to 24 ms, 33 to 36 ms in all against ~24 ms. At 4K with FSR Quality the crocodile scene is the slowest stretch (12.4 fps over 10 s, against ~21 indoors). The builder reads title memory by address, so it stays translated | measured |
| The title's waits | ~560 a frame with work on both sides; most separate real dependencies (`VICTORY_WAIT_DEPS=1`): perhaps 10 to 20 % could go | measured |

## Improvements

Every measured gain, newest last. Uncapped means `VICTORY_FRAME_INTERVAL_MS=0`.

| date | change | gain | how measured |
|---|---|---|---|
| 2026-12-04 | translator options `VICTORY_CLUSTER_GUEST_LOADS=1 VICTORY_RECORD_PLACES=1 VICTORY_RECORD_RANGES=1` (in the presets) | ~+6.5 % | cutscene benchmark |
| 2026-12-04 | `strix` presets (Series S profile, or Series X at render scale 0.5) | +30 to 40 % over Series X default | cutscene benchmark |
| 2026-12-05 | native compute: 338, then 583 of the title's compute programs run as the console's own code, rewritten for RDNA 3.5 (`VICTORY_NATIVE_CS`) | ~+2 % uncapped (29.3 -> 29.8 to 30.1 fps); capped, better 1 % lows and p99 in 2 of 3 runs; compute -7.6 % serialized | 4 translated and 5 native uncapped runs; per-dispatch stamps |
| 2026-12-05 | views the title places over a texture in another format (R9G9B9E5 over R32_UINT, ~74 a frame) read that texture itself, made castable, instead of a copy of it (`VICTORY_ALIAS_CAST`, on by default) | ~+9 % uncapped (28.6 -> 31.2 fps; 29.3/27.5/29.0 -> 30.8/31.3/31.5), median frame 34.2 -> 31.3 ms, 1 % lows better in 2 of 3 pairs; same picture | 3 alternating pairs of 3-minute uncapped runs |
| 2026-12-06 | native compute measured again on current main (alias copies gone), with the 578 programs `tools/native/make-programs.sh` makes from the game files (`VICTORY_NATIVE_CS_DIR`) | **+3.5 % uncapped** (31.6/30.6/30.9 -> 32.0/31.9/32.5 fps), 1 % lows 13.6/13.4/13.6 -> 14.0/13.7/14.3, median frame 31.1-31.8 -> 29.9-30.6 ms: better in every pair; the picture as translated | 3 alternating pairs of 3-minute uncapped runs |
| 2026-12-06 | upstream VIctory xmem merged (121 commits: benchmark routes, descriptor and texture-digest speed-ups, the sweep behind flights, SDK checks), its 8e3a119 (no slot touch for known records) left out: with it, native compute met a GPU fault (SQC data, permission) in 2 of 9 runs; without it, 0 of 9 | 1 % lows **+7.5 %** (13.2/12.8/13.4 -> 14.3/13.9/13.9 fps), p99 frame 75.8/78.3/74.5 -> 69.7/72.0/71.8 ms, average +0.7 % (31.4/31.5/31.8 -> 32.2/31.7/31.5), 3 alternating pairs, uncapped, native compute on |

## Tried, no gain

| date | what | result |
|---|---|---|
| 2026-12-04 | halving xmem's texture transitions (`VICTORY_TESTED_DEPTH_READ=1`) | nothing measurable |
| 2026-12-04 | async compute on a second host queue (`VICTORY_ASYNC_COMPUTE=1`) | +1 %, within noise; resets seen |
| 2026-12-05 | the title's waits for compute only, never for draws (experiment) | 29.4 vs 29.3 fps uncapped |
| 2026-12-05 | the title's waits without memory access (experiment) | no gain |
| 2026-12-05 | native ray-tracing walkers (title addresses moved to the card) | GPU faults: their memory is paged, off the card |
| 2026-12-06 | a depth target a draw only tests leaves its colour twin current (`VICTORY_TWIN_READ_ONLY=1`, off) | GPU time: copies of depth into its twin 2.0 -> 1.0 a frame, 0.070 -> 0.021 ms; frame rate 30.7/31.7/31.5 -> 31.7/31.2/31.0 fps uncapped, within noise (3 alternating pairs) |
| 2026-12-06 | native compute: the near-identical failing programs checked again (512416d9, 2.7 % of compute time, and 8 more; 4 then 8 checks) | not qualified: 1 to 4 far words in 19.6 M (up to ~7 ULP, and values near zero), from rounding, not a rewriter fault; widening to 16 ULP qualifies none of 42 (run wide-1) |
| 2026-12-06 | native compute: the programs whose output differs between two translated runs, compared without order (run unord-1) | 14 of 32 hold the translation's words in another order (appends), 0.79 % of compute time: not qualified (a per-place compare cannot see records that lose their pairing) |
| 2026-12-06 | native compute: the wholly wrong programs (16, mostly wave64 with swizzle reductions) | not the swizzle, its waits, a lane read after a write, or a transcendental result used at once: each tested on the GPU through the rewriter, 0 wrong of 262,144 threads; cause still open |
| 2026-12-05 | driver: reload read-only scalar descriptor loads in the blocks that use them instead of keeping them live (`RADV_REMAT_SMEM`, local RADV experiment) | spilled SGPRs -0.1 % over 13,181 shaders (3.97 M -> 3.97 M), the top pipelines unchanged: the spilled values are mostly not those loads; not pursued |
| 2026-12-07 | native compute: the 16 wholly wrong programs, next round (each load's descriptor dumped by the resolver, `NATIVE_DEBUG_EACH`; every wait made full, `NATIVE_SERIALIZE=1`; CU instead of WGP mode; the translation checked against itself, `VICTORY_NATIVE_CHECK_SELF=1`) | 3 of 16, the three with atomics (an append counter, `image_atomic_or`), differ between two translated runs too: the check cannot judge them. The other 13 are stable translated and wrong native, and none of the above changes them: their stores' views are valid host textures, and their records come from the same title mirror the translation reads. Cause still open |
| 2026-12-07 | translator: a console load's dwords read by one call for up to four of them instead of a call each (`VICTORY_SHADER_OPT=127`, the `WIDE` bit) | spilled SGPRs unchanged over the compute programs (shader stats, runs stW0-1/stW1-1), and **slower**: 28.7/28.8/28.9 fps against 31.7/28.6/32.2 without it, 1 % lows 14.0/14.5/14.8 against 15.2/15.4/14.6 (3 alternating pairs of 3-minute uncapped runs, wB/wA) |
| 2026-12-07 | driver: no merging of storage-buffer loads across blocks, in NIR's CSE and ACO's value numbering (`RADV_NO_LOAD_CSE=1`, local RADV experiment), against register pressure | not settled: the run with it compiled 30,190 compute shaders against 41,101, and 1 of over 50,000 instructions against 628, the ones that spill (1,257 spilling shaders against 30). The large shaders likely compile far slower without the merging and had not finished in the run, so the counts compare different shaders. Next: compile the top spilling programs offline with and without it |
| 2026-12-07 | native compute: 2 of the wholly wrong programs (3d002bca, f753697c) read 16-bit tables in their own code that start between two of the rewriter's 4-byte data labels; the label did not exist, llvm-mc left a relocation and objcopy dropped it, so the table's address was wrong. The rewriter now labels such data as the word's label plus the bytes into it, and refuses any label used but not placed | fixed: far words in 4 checks each 4,481-291,567 and 5,891-292,217 before, 0 and 0 after (what differs is within rounding); the 651 qualified programs come out byte for byte as before |
| 2026-12-07 | native compute: the 2 fixed programs qualified (653 in all) | 0 far words in 4 checks each; all 653 native together for 3 uncapped minutes, no GPU fault (28.3 fps, 1 % low 14.2, as the day's other runs) |
| 2026-12-07 | native compute: 8 of the wholly wrong programs saw thread id Y as 0. RADV's native prologue unpacks Y and Z from v0, but the hardware fills them only as far as the host pipeline's TIDIG_COMP_CNT asks, and RADV derived that from the translation (which can read a flat index instead). The RADV patch now asks for every component the console program declares; make-programs.sh stops if the driver was built from an older patch. Found with `VICTORY_NATIVE_CHECK_DUMP`: in each 8x8 tile only row 0 was written | fixed: far words in 4 checks each up to 2.25 M before, 0 after for 8 (7 of them word for word), then all 661 qualified programs native together for 3 uncapped minutes without a fault (29.1 fps, 1 % low 14.8); 2 more (2f03a2df, df11dcd0) from 2.1 M and 6.5 M to 2-2,000, a second cause left |
| 2026-12-07 | driver: no merging of storage-buffer loads across blocks (`RADV_NO_LOAD_CSE=1`), measured cleanly: every used pipeline compiled both ways (no prepared pipeline reused from any folder; stats per compile process, `RADV_STATS_DIR` in the side driver) | no gain: 226 of 25,462 shaders change, spilled SGPRs 3,681,756 -> 3,682,471 (+0.02 %), 4,483 shaders spill either way, the 8 that spill most identical (6,125-7,418 each). Supersedes the unsettled row above. The pressure is in the translated program, not in merged loads |
| 2026-12-07 | native compute: 661 against 651 programs (the 10 fixed today), 3 alternating pairs of 3-minute uncapped runs | no measurable gain: 32.3/33.0/33.1 against 32.9/(fault)/32.9 fps; 1 % lows 14.7/15.4/15.6 against 15.2/14.5. The 10 are a small share of compute time |
| 2026-12-07 | native compute: the thread-id fix given to every program (RADV asking for every component the console code declares; it changes 302 of the 651, which declare more than their translation reads) | **GPU faults**: 2 of 7 runs with all programs native met a fault (SQC data, permission, about 2.5 minutes into the run), against 0 of 26 before the fix. Now per program: only the 8 listed in config/native-cs-declared-threads.txt ask for it (`threads declared` in their .meta, bit 31 of the header's rsrc2); the rest run as they were qualified. Then 0 faults in 6 runs (32.4-32.8 fps), the 8 still word for word or within rounding |
| 2026-12-08 | native compute: GPU failures over one evening, per setup (3-minute uncapped runs) | the thread-id fix for every program: 2 memory faults (SQC data, permission) in 7 runs. Per program (main since 1aded26): 0 memory faults in 20 runs, the v0.2.3 archive's own driver, binary and programs included. The old behaviour (fix off, 651 programs; side driver, alternated with the new): 0 in 5. A different failure, the device lost with nothing of ours on the card for 6-9 s about 75-90 s in and our context "innocent", came once in each (1 of 20 and 1 of 5): it is not the fix; its cause is not known (the kernel log needs the adm group) |
| 2026-12-08 | native compute: the last two nearly fixed programs, both results dumped whole (run dump2-3, with the thread-id fix) | df11dcd0: what differs is rounding only, 1 unit in the last place of 16-bit floats in ~0.1 % of texels and 3-7 units in 28 of 1.6 M (the far words): not qualified under the rule of 2026-12-06 (rounding-level far words are not accepted). 2f03a2df: two float outputs differ by 1 unit in the last place in 0.1 % of texels; the real difference is one R32_UINT output, a word per 8x8 tile with 4 byte fields, of which half the words differ, each byte field by ±1 (0e09050b against 0f0a050c): quantized values on the other side of a rounding step, not lost or extra bits (the LDS word the atomic OR takes is cleared and filled within one wave64). Native rounds as the console does (separate multiply and add), the translation's compiler may fuse: both programs are most likely right to rounding. Whether such programs qualify is a decision of the rule, not of the rewriter |
| 2026-12-08 | translator register pressure: where spills meet GPU time. Every used pipeline compiled with a name line per shader (side driver, `RADV_STATS_NAMES`), joined to per-pipeline GPU time (diagnostics build, `VICTORY_RT_STAMPS`/`VICTORY_MESH_STAMPS`, `VICTORY_LOG_SHADER_HASHES`), as played (661 native) | pixel shaders spill most (3.34 M SGPRs in 16,941 of 189,608 shaders; compute 3.15 M). But of 9.65 ms a frame of stamped translated GPU time, pipelines that spill over 1,000 SGPRs hold 0.85 ms; the time-heavy ones spill 0-1,250 (the walker 6d7fe774: 0.83 ms, 468). Heavy spills are not a large lever: at their measured ~28 % cost, removing them would give about 0.2-0.3 ms a frame. Item 3 is lower priority than thought |
