#!/bin/sh
# The native compute path, end to end, on this machine's GPU: an RDNA 2 test
# kernel written as the console compiler writes them (descriptors loaded from
# a table, SDWA selects, v_mac/v_mad/v_madak, a divergent branch) is assembled
# for gfx1010, decoded by xmem's decoder (native_cs_census --raw), rewritten
# for RDNA 3.5 (rdna3.py), packed (pack.py) and run by the harness through
# RADV's native path (patches/mesa-native-cs.patch, built into
# deps/mesa-inst-native) in wave32 and wave64; the harness checks every
# thread against the CPU.
# usage: run.sh OUTDIR    (pause the benchmark queue first: a hang resets the GPU)
set -e
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
out=$1
mkdir -p "$out/native-dir"
L=${LLVM_BIN:-/opt/rocm/llvm/bin}
cat > "$out/kernel.s" <<'KERNEL'
// RDNA 2 test kernel in the console compiler's style (assembled for gfx1010,
// which still has v_mac_f32/v_mad_f32 and SDWA). User SGPRs: s[0:1] a table
// of two buffer descriptors (input, output), s2 a float root constant; s3 the
// group id. 64 threads a group; v0 the thread id.
	s_load_dwordx4 s[8:11], s[0:1], 0x0
	s_load_dwordx4 s[12:15], s[0:1], 0x10
	v_lshl_add_u32 v3, s3, 6, v0
	v_lshlrev_b32 v4, 2, v3
	s_waitcnt lgkmcnt(0)
	buffer_load_dword v5, v4, s[8:11], 0 offen
	s_waitcnt vmcnt(0)
	v_cvt_f32_u32_sdwa v6, v5 dst_sel:DWORD dst_unused:UNUSED_PAD src0_sel:BYTE_1
	v_mov_b32 v7, 1.5
	v_mac_f32 v7, s2, v6
	v_mad_f32 v8, v6, v7, 0.5
	v_mov_b32 v9, v5
	v_add_nc_u32_sdwa v9, v5, v3 dst_sel:WORD_1 dst_unused:UNUSED_PRESERVE src0_sel:BYTE_0 src1_sel:DWORD
	v_cmp_gt_u32 vcc_lo, 20, v0
	s_and_saveexec_b32 s16, vcc_lo
	s_cbranch_execz SKIP
	v_madak_f32 v8, v8, v6, 0x40000000
	v_cndmask_b32 v7, v7, v6, vcc_lo
SKIP:
	s_or_b32 exec_lo, exec_lo, s16
	v_lshlrev_b32 v10, 4, v3
	buffer_store_dwordx4 v[6:9], v10, s[12:15], 0 offen
	s_endpgm
KERNEL
sed -e 's/vcc_lo/vcc/g; s/s_and_saveexec_b32 s16/s_and_saveexec_b64 s[16:17]/; s/s_or_b32 exec_lo, exec_lo, s16/s_or_b64 exec, exec, s[16:17]/' \
  "$out/kernel.s" > "$out/kernel64.s"
cat > "$out/stub.comp" <<'STUB'
#version 460
#extension GL_EXT_buffer_reference : require
#extension GL_EXT_buffer_reference_uvec2 : require
layout(local_size_x = 64) in;
layout(buffer_reference, std430) buffer Sink { uint v[]; };
layout(push_constant) uniform Push { uvec2 user_data; } pc;
void main()
{
    uvec3 g = gl_WorkGroupID;
    uvec3 l = gl_LocalInvocationID;
    if (g.x + g.y + g.z + l.x + l.y + l.z == 0xffffffffu)
        Sink(pc.user_data).v[0] = 1u;
}
STUB
cc -O2 -Wall -I"$root/deps/mesa-native/include" -o "$out/harness" "$here/harness.c" -l:libvulkan.so.1
glslangValidator -V --target-env vulkan1.3 -o "$out/stub.spv" "$out/stub.comp" >/dev/null
spirv-dis "$out/stub.spv" -o "$out/stub.spvasm"
census=$root/target/release/examples/native_cs_census
[ -x "$census" ] || (cd "$root" && cargo build --release -p victory-shader --example native_cs_census)
for wave in 32 64; do
  k=kernel; w64=0; flag=
  [ $wave = 64 ] && k=kernel64 && w64=1 && flag=--wave64
  key=00000000000000$wave
  "$L/llvm-mc" -triple=amdgcn -mcpu=gfx1010 -mattr=+wavefrontsize$wave -filetype=obj -o "$out/$k.o" "$out/$k.s"
  "$L/llvm-objcopy" -O binary --only-section=.text "$out/$k.o" "$out/$k.gfx10.bin"
  "$census" --raw "$out/$k.gfx10.bin" $w64 11 "$out/$k.export"
  python3 "$here/../rdna3.py" "$out/$k.export" "$out/rd-$k"
  python3 "$here/../pack.py" "$out/rd-$k/0000000000000000.bin" "$out/native-dir/$key.bin" \
    --vgprs 13 --user-sgprs 3 --rsrc2 0x86 $flag
  awk -v key="$key" '/OpDecorate/ && !done { print "OpModuleProcessed \"radv.native:" key "\""; done = 1 } { print }' \
    "$out/stub.spvasm" > "$out/stub-$key.spvasm"
  spirv-as --target-env vulkan1.3 "$out/stub-$key.spvasm" -o "$out/stub-$key.spv"
  VK_ICD_FILENAMES=$root/deps/mesa-inst-native/share/vulkan/icd.d/radeon_icd.x86_64.json \
  RADV_NATIVE_DIR=$out/native-dir MESA_SHADER_CACHE_DISABLE=true \
    timeout 60 "$out/harness" "$out/stub-$key.spv" $wave 4096
done
