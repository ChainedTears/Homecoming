//! A census of the title's native compute programs, for the question whether they could run as
//! they are on an RDNA 3.5 host: every compute program's code decoded with the translator's own
//! decoder (`gfx10::decode`), each opcode counted by name, and the forms RDNA 3 changes (SDWA,
//! DPP, `s_waitcnt` fields, hardware registers, messages, scratch) noted.
//!
//! cargo run --release -p victory-shader --example native_cs_census -- OUT.tsv FILE...
//!
//! `OUT.tsv`: one line per distinct compute program: the container hash (the 16 hex digits a
//! run's log names a shader by), wave64, VGPRs, `COMPUTE_PGM_RSRC2`, the group size, the
//! instruction count, the code bytes, the root layout (`type@user_sgpr` each), the FNV-1 hash of
//! its translation (as vkd3d-proton names a shader; `-` unless `NATIVE_TRANSLATE=1`), then
//! `:` and H if it picks heap views at computed indices, M if it reads title memory by
//! address, R if it has root-indexed views and its
//! opcodes (`name=count` each; `!form=count` for the forms above). With `NATIVE_TRANSLATE=1` the
//! translator is set up as the game sets it up on this host (waves of 32 and 64, an RDNA host,
//! 2^21 views, records on); the translator's switches (`VICTORY_RECORD_PLACES`...) apply.
//!
//! `NATIVE_EXPORT=<file>` writes every program's code and decoded instructions (offset,
//! encoding, name, words) for `tools/native/rdna3.py`. `NATIVE_DISASM=<hash>` also prints that program's code.
//!
//! `--raw CODE.bin WAVE64 VGPRS EXPORT` writes one raw program (a test kernel) in the export
//! format instead.
//!
//! The output is derived from the game: keep it outside the repository.

use std::collections::{BTreeMap, HashSet};
use std::io::Write;

use victory_game::sgd5;
use victory_shader::gfx10::{self, Encoding, Fields};
use victory_shader::native::StageIo;
use victory_shader::{Container, FourCC, HwStage, native_programs};

fn fnv1(bytes: &[u8]) -> u64 {
    bytes.iter().fold(0xcbf2_9ce4_8422_2325u64, |h, &b| {
        h.wrapping_mul(0x0000_0100_0000_01b3) ^ u64::from(b)
    })
}

fn containers(data: &[u8]) -> Vec<Vec<u8>> {
    let mut out = Vec::new();
    if sgd5::is_sgd5(data) {
        out.extend(sgd5::records(data).filter_map(|r| r.unpack()));
    }
    for at in memchr::memmem::find_iter(data, b"DXBC") {
        if Container::parse(&data[at..]).is_ok() {
            out.push(data[at..].to_vec());
        }
    }
    out
}

/// `--raw CODE.bin WAVE64 VGPRS EXPORT`: one program's code (a test kernel) in the export format.
fn raw(args: Vec<String>) {
    let [code, wave64, vgprs, export] = &args[..] else {
        panic!("--raw CODE.bin WAVE64 VGPRS EXPORT");
    };
    let code = std::fs::read(code).expect("read");
    let wave64 = wave64 == "1";
    let insts = gfx10::decode(&code).expect("decode");
    let mut e = std::io::BufWriter::new(std::fs::File::create(export).expect("create"));
    let hex: String = code.iter().map(|b| format!("{b:02x}")).collect();
    writeln!(e, "P {} {} {vgprs} {hex}", "0".repeat(16), u8::from(wave64)).expect("write");
    for i in &insts {
        let words: Vec<String> = i.words.iter().map(|w| format!("{w:08x}")).collect();
        writeln!(
            e,
            "{:x} {:?} {} {}",
            i.offset,
            i.encoding,
            i.name().unwrap_or("?"),
            words.join(",")
        )
        .expect("write");
    }
}

/// The program's root layout and its scalar loads, as the translator's resource tracker sees
/// them, for `tools/native/rdna3.py` to resolve descriptors in the program itself:
///
/// - `L <param> <root type> <user SGPR> <SGPRs> <table offset dwords>` per root parameter;
/// - `U <kind> <root type> <user SGPR> <table offset dwords> <stride> <dwords>` per used resource;
/// - `S <offset> <param|C|M> <byte offset> <computed 0/1> <uses>` per scalar load (`C`: the
///   program's own code, `M`: title memory by an address no root parameter gives), `<uses>` the instructions that use dwords of it as a descriptor:
///   `<name>@<offset>:<R|S>:<first dword>` each, comma-separated (`-`: none);
/// - `K <offset> <name> <R|S> <dwords>` per descriptor written in the code (an immediate
///   sampler);
/// - `X <why>` where the tracker gave up, `W` if the program has waterfall loops or keeps
///   descriptors per lane.
fn export_sites(e: &mut impl Write, n: &victory_shader::NativeProgram) {
    use victory_shader::resource::{Role, Source};
    for (i, l) in n.layout.iter().enumerate() {
        writeln!(
            e,
            "L {i} {:?} {} {} {}",
            l.root, l.user_data, l.sgprs, l.table_offset_dwords
        )
        .expect("export");
    }
    for u in &n.used {
        writeln!(
            e,
            "U {:?} {:?} {} {} {} {}",
            u.kind, u.root, u.user_data, u.table_offset_dwords, u.stride, u.dwords
        )
        .expect("export");
    }
    let tracked = victory_shader::spill::build(n).and_then(|p| {
        let st = victory_shader::structure::structure(&p).ok();
        victory_shader::resource::track(&p, &n.layout, n.stage, st.as_ref()).map(|r| (p, r))
    });
    let (p, r) = match tracked {
        Ok(x) => x,
        Err(why) => {
            writeln!(e, "X {why}").expect("export");
            return;
        }
    };
    let at = |(b, i): (usize, usize)| p.blocks[b].insts[i].machine.offset;
    let name = |(b, i): (usize, usize)| p.blocks[b].insts[i].name();
    if !r.lane_copied.is_empty() || !r.waterfall.loads.is_empty() {
        writeln!(e, "W").expect("export");
    }
    let mut uses: BTreeMap<usize, Vec<String>> = BTreeMap::new();
    for d in &r.descriptors {
        let role = if d.role == Role::Sampler { 'S' } else { 'R' };
        for leaf in d.source.leaves() {
            match leaf {
                Source::Loaded { load, first } => uses.entry(at(*load)).or_default().push(format!(
                    "{}@{:x}:{role}:{first}",
                    name(d.site),
                    at(d.site)
                )),
                Source::Constant(words) => {
                    let w: Vec<String> = words.iter().map(|w| format!("{w:08x}")).collect();
                    writeln!(e, "K {:x} {} {role} {}", at(d.site), name(d.site), w.join(","))
                        .expect("export");
                }
                other => writeln!(e, "X descriptor at {:x}: {other:?}", at(d.site)).expect("export"),
            }
        }
    }
    for (site, a) in &r.scalar {
        let param = if a.param < n.layout.len() {
            a.param.to_string()
        } else if a.param == victory_shader::resource::CODE {
            "C".to_owned()
        } else {
            "M".to_owned()
        };
        let u = uses.get(&at(*site)).map_or("-".to_owned(), |u| u.join(","));
        writeln!(
            e,
            "S {:x} {param} {:x} {} {u}",
            at(*site),
            a.offset,
            u8::from(a.dynamic.is_some())
        )
        .expect("export");
    }
}

fn main() {
    let mut args = std::env::args().skip(1);
    let out_path = args.next().expect("OUT.tsv FILE...");
    if out_path == "--raw" {
        raw(args.collect());
        return;
    }
    let translate = std::env::var("NATIVE_TRANSLATE").is_ok_and(|v| v == "1");
    if translate {
        victory_shader::emit::set_host_max_wave(64);
        victory_shader::emit::set_host_rdna(true);
        let views = 1u32 << 21;
        victory_shader::emit::set_view_heap_limit(views - 1);
        victory_shader::emit::set_records(
            views - 1 - (2 * victory_shader::emit::RECORDS_CHUNKS + 2),
        );
        victory_shader::emit::set_record_twins(victory_shader::emit::RECORD_TWINS);
    }
    let mut out = std::io::BufWriter::new(std::fs::File::create(&out_path).expect("create"));
    let mut export = std::env::var("NATIVE_EXPORT")
        .ok()
        .map(|p| std::io::BufWriter::new(std::fs::File::create(p).expect("create export")));
    let mut seen = HashSet::new();
    let (mut programs, mut failed) = (0usize, 0usize);
    for path in args {
        let data = std::fs::read(&path).expect("read");
        for bytes in containers(&data) {
            let Ok(container) = Container::parse(&bytes) else {
                continue;
            };
            let Some(part) = container
                .part(FourCC::DXIL)
                .or(container.part(FourCC::ACCC))
            else {
                continue;
            };
            let Ok(natives) = native_programs(part.data) else {
                continue;
            };
            let Some(n) = natives.iter().find(|n| n.stage == HwStage::Cs) else {
                continue;
            };
            let hash = blake3::hash(&bytes).to_hex()[..16].to_owned();
            if !seen.insert(hash.clone()) {
                continue;
            }
            let Ok(insts) = gfx10::decode(&n.code) else {
                failed += 1;
                continue;
            };
            programs += 1;
            if let Some(e) = export.as_mut() {
                let code: String = n.code.iter().map(|b| format!("{b:02x}")).collect();
                writeln!(e, "P {hash} {} {} {code}", u8::from(n.wave64), n.vgprs).expect("export");
                for i in &insts {
                    let words: Vec<String> = i.words.iter().map(|w| format!("{w:08x}")).collect();
                    writeln!(
                        e,
                        "{:x} {:?} {} {}",
                        i.offset,
                        i.encoding,
                        i.name().unwrap_or("?"),
                        words.join(",")
                    )
                    .expect("export");
                }
                export_sites(e, n);
            }
            if std::env::var("NATIVE_DISASM").is_ok_and(|h| h == hash) {
                println!("{:?}", n.layout);
                println!("{:?}", n.used);
                println!("{:?}", n.io);
                for i in &insts {
                    println!("{:6x}  {}", i.offset, i.text(n.wave64));
                }
            }
            let mut ops: BTreeMap<String, u32> = BTreeMap::new();
            let mut bump = |k: String| *ops.entry(k).or_default() += 1;
            for i in &insts {
                let name = i.name().map_or_else(
                    || format!("?{:?}:{:#x}", i.encoding, i.opcode),
                    str::to_owned,
                );
                match i.fields(n.wave64) {
                    Fields::Valu(v) => {
                        if v.sdwa.is_some() {
                            bump("!sdwa".into());
                            bump(format!("!sdwa:{name}"));
                        }
                        if let Some(d) = v.dpp {
                            bump(format!(
                                "!dpp:{}",
                                if matches!(d, gfx10::Dpp::Row { .. }) {
                                    "16"
                                } else {
                                    "8"
                                }
                            ));
                        }
                        if v.omod != 0 {
                            bump("!omod".into());
                        }
                    }
                    Fields::Sop { imm: Some(imm), .. }
                        if matches!(
                            name.as_str(),
                            "s_getreg_b32" | "s_setreg_b32" | "s_setreg_imm32_b32"
                        ) =>
                    {
                        bump(format!("!hwreg:{}", imm & 0x3f));
                    }
                    Fields::Sopp { imm } if name.starts_with("s_sendmsg") => {
                        bump(format!("!msg:{}", imm & 0xff));
                    }
                    Fields::Buffer { lds: true, .. } | Fields::Flat { lds: true, .. } => {
                        bump("!lds_dma".into());
                    }
                    _ => {}
                }
                if i.encoding == Encoding::Scratch {
                    bump("!scratch_insn".into());
                }
                bump(name);
            }
            let (rsrc2, threads) = match &n.io {
                StageIo::Cs(c) => (c.rsrc2, c.threads),
                _ => (0, [0; 3]),
            };
            let layout: Vec<String> = n
                .layout
                .iter()
                .map(|p| format!("{:?}@{}x{}", p.root, p.user_data, p.sgprs))
                .collect();
            let fnv = if translate {
                match victory_shader::emit::translate(&bytes) {
                    Ok(s) => format!(
                        "{:016x}:{}{}{}",
                        fnv1(&s.dxil),
                        if s.root_srvs.contains(&victory_shader::emit::SLOT_STRIDES) {
                            "H"
                        } else {
                            ""
                        },
                        if s.root_srvs.contains(&victory_shader::emit::SLOT_MEMORY) {
                            "M"
                        } else {
                            ""
                        },
                        if s.root_indexed_views.is_empty() {
                            ""
                        } else {
                            "R"
                        }
                    ),
                    Err(_) => "fail".into(),
                }
            } else {
                "-".into()
            };
            let ops: Vec<String> = ops.iter().map(|(k, v)| format!("{k}={v}")).collect();
            writeln!(
                out,
                "{hash}\t{}\t{}\t{rsrc2:#x}\t{}x{}x{}\t{}\t{}\t{}\t{fnv}\t{}",
                u8::from(n.wave64),
                n.vgprs,
                threads[0],
                threads[1],
                threads[2],
                insts.len(),
                n.code.len(),
                layout.join(","),
                ops.join(" ")
            )
            .expect("write");
        }
    }
    eprintln!("{programs} compute programs, {failed} not decoded");
}
