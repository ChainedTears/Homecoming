#!/bin/bash
# The patched RADV for a release: the same source and options as
# `./setup.sh mesa`, but built for /usr and installed into a staging folder,
# so the driver names no folder of the builder's (its drirc and amdgpu.ids
# paths are /usr/share/..., where the user's system keeps them). libdrm,
# linked in statically, is built the same way.
#
# usage: tools/release/build-mesa.sh [STAGE]   (default: local/release-build)
# Then: MESA_INST=STAGE/mesa-stage/usr tools/release/package.sh
#
# Needs deps/mesa (patched, from ./setup.sh mesa) and deps/src-libdrm.
set -euo pipefail
root=$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)
stage=${1:-$root/local/release-build}
mkdir -p "$stage"
stage=$(cd "$stage" && pwd)
[ -d "$root/deps/mesa" ] || { echo "no deps/mesa: run ./setup.sh mesa first"; exit 1; }
[ -d "$root/deps/src-libdrm" ] || { echo "no deps/src-libdrm (libdrm's source)"; exit 1; }
[ -d "$root/deps/venv/bin" ] && export PATH=$root/deps/venv/bin:$PATH

echo "libdrm (static, prefix /usr)"
libdrm_build=$root/deps/src-libdrm/build-release
rm -rf "$libdrm_build" "$stage/sysroot"
meson setup "$libdrm_build" "$root/deps/src-libdrm" -Dbuildtype=release -Dprefix=/usr -Dlibdir=lib \
  -Ddefault_library=static -Damdgpu=enabled -Dintel=disabled -Dradeon=disabled -Dnouveau=disabled \
  -Dvmwgfx=disabled -Dfreedreno=disabled -Detnaviv=disabled -Dvc4=disabled -Dexynos=disabled \
  -Domap=disabled -Dtegra=disabled -Dcairo-tests=disabled -Dvalgrind=disabled -Dman-pages=disabled \
  -Dtests=false > "$stage/libdrm-setup.log"
ninja -C "$libdrm_build" > "$stage/libdrm-build.log"
DESTDIR=$stage/sysroot meson install -C "$libdrm_build" > "$stage/libdrm-install.log"
# Mesa compiles against the staged libdrm (the path to amdgpu.ids is already in it).
mkdir -p "$stage/pc"
for f in libdrm libdrm_amdgpu; do
  sed "s|^prefix=.*|prefix=$stage/sysroot/usr|" "$stage/sysroot/usr/lib/pkgconfig/$f.pc" > "$stage/pc/$f.pc"
done
export PKG_CONFIG_PATH=$stage/pc${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}
[ -d "$root/deps/sysroot/share/pkgconfig" ] && PKG_CONFIG_PATH=$PKG_CONFIG_PATH:$root/deps/sysroot/share/pkgconfig

echo "Mesa (RADV, prefix /usr; several minutes)"
b=$root/deps/mesa/build-release
rm -rf "$b" "$stage/mesa-stage"
# The options of setup.sh's step_mesa, with the prefix changed.
meson setup "$b" "$root/deps/mesa" --prefix /usr --libdir lib/x86_64-linux-gnu --sysconfdir /etc \
  --buildtype release -Db_ndebug=true \
  -Dvulkan-drivers=amd -Dgallium-drivers= -Dplatforms=x11,wayland -Dllvm=disabled \
  -Dgles1=disabled -Dgles2=disabled -Dopengl=false -Dgbm=disabled -Dglx=disabled -Degl=disabled \
  -Dvideo-codecs= -Dvulkan-layers= -Dtools= > "$stage/mesa-setup.log"
ninja -C "$b" > "$stage/mesa-build.log"
DESTDIR=$stage/mesa-stage meson install -C "$b" > "$stage/mesa-install.log"
so=$stage/mesa-stage/usr/lib/x86_64-linux-gnu/libvulkan_radeon.so
n=$(grep -c -a -F "$HOME" "$so" || true)
echo "staged: $stage/mesa-stage/usr ($n places name $HOME in the driver)"
echo "next: MESA_INST=$stage/mesa-stage/usr tools/release/package.sh --dry-run"
