mod common;

use std::collections::HashMap;

use formularly_ole::cfb::{
    cfb_name_key, clsid_from_str, clsid_to_str, is_cfb, read_cfb, write_cfb, Entry, Storage,
    COLOR_RED, ENDOFCHAIN, NOSTREAM, OBJ_ROOT, OBJ_STREAM,
};

use common::{handcrafted_cfb, stream_bytes};

#[test]
fn handcrafted_fixture_parses() {
    let data = handcrafted_cfb();
    let container = read_cfb(&data).unwrap();
    assert_eq!(container.major_version, 3);
    assert_eq!(container.sector_size, 512);
    assert_eq!(container.list_streams(), vec!["Alpha", "Beta"]);
    assert!(container.list_storages().is_empty());
    assert_eq!(container.read_stream("Alpha").unwrap(), b"Hello");
    assert_eq!(container.read_stream("Beta").unwrap().len(), 5000);
    assert_eq!(container.stream_location("Alpha").unwrap(), "mini");
    assert_eq!(container.stream_location("Beta").unwrap(), "regular");
    assert_eq!(clsid_to_str(&container.root_clsid),
               "{44332211-6655-8877-99AA-BBCCDDEEFF00}");
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    assert!(report.warnings.is_empty(), "{:?}", report.warnings);
    assert!(is_cfb(&data));
    assert!(!is_cfb(b"not a compound file"));
}

#[test]
fn missing_stream_raises() {
    let container = read_cfb(&handcrafted_cfb()).unwrap();
    assert!(container.read_stream("Nope").is_err());
    assert!(container.entry("Nope").is_err());
}

#[test]
fn root_and_entry_lookup() {
    let container = read_cfb(&handcrafted_cfb()).unwrap();
    assert_eq!(container.entry("").unwrap().object_type, OBJ_ROOT);
    let beta = container.entry("Beta").unwrap();
    assert_eq!(beta.object_type, OBJ_STREAM);
    assert_eq!(beta.stream_size, 5000);
    let walk: Vec<String> = container.walk().into_iter().map(|(path, _)| path).collect();
    assert_eq!(walk, vec!["", "Alpha", "Beta"]);
}

fn make_tree() -> Storage {
    let sizes = [0usize, 1, 2, 63, 64, 65, 127, 128, 511, 512, 4095, 4096, 4097, 9000];
    let mut root = Storage::root();
    for (i, size) in sizes.iter().enumerate() {
        root.add_stream(&format!("s{i:02}_{size}"), &stream_bytes(*size, i));
    }
    let clsid: [u8; 16] = core::array::from_fn(|i| i as u8);
    let storage = root.add_storage("Sub", clsid, 0x1234);
    storage.add_stream("inner.bin", &b"inner data ".repeat(40));
    let clsid2: [u8; 16] = core::array::from_fn(|i| (i + 16) as u8);
    let deep = storage.add_storage("Deep", clsid2, 0);
    deep.add_stream("x", b"deep");
    root
}

#[test]
fn roundtrip_version3() {
    let tree = make_tree();
    let clsid = clsid_from_str("{12345678-1234-5678-9ABC-DEF012345678}").unwrap();
    let data = write_cfb(&tree, 3, Some(clsid)).unwrap();
    let container = read_cfb(&data).unwrap();
    assert_eq!(container.major_version, 3);
    assert_eq!(container.sector_size, 512);
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    assert!(report.warnings.is_empty(), "{:?}", report.warnings);
    for (name, value) in &tree.children {
        if let Entry::Stream(bytes) = value {
            assert_eq!(&container.read_stream(name).unwrap(), bytes, "{name}");
        }
    }
    assert_eq!(container.read_stream("Sub/inner.bin").unwrap(), b"inner data ".repeat(40));
    assert_eq!(container.read_stream("Sub/Deep/x").unwrap(), b"deep");
    assert_eq!(container.get_clsid("").unwrap(), clsid);
    assert_eq!(container.get_clsid("Sub").unwrap(), core::array::from_fn::<u8, 16, _>(|i| i as u8));
    assert_eq!(container.get_clsid("Sub/Deep").unwrap(),
               core::array::from_fn::<u8, 16, _>(|i| (i + 16) as u8));
    assert_eq!(container.entry("Sub").unwrap().state_bits, 0x1234);
    assert_eq!(container.list_storages(), vec!["Sub", "Sub/Deep"]);
}

#[test]
fn roundtrip_version4() {
    let tree = make_tree();
    let data = write_cfb(&tree, 4, None).unwrap();
    let container = read_cfb(&data).unwrap();
    assert_eq!(container.major_version, 4);
    assert_eq!(container.sector_size, 4096);
    let header_dir_sectors = u32::from_le_bytes([data[0x28], data[0x29], data[0x2A], data[0x2B]]);
    assert!(header_dir_sectors > 0);
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    assert!(report.warnings.is_empty(), "{:?}", report.warnings);
    for (name, value) in &tree.children {
        if let Entry::Stream(bytes) = value {
            assert_eq!(&container.read_stream(name).unwrap(), bytes, "{name}");
        }
    }
    assert_eq!(container.read_stream("Sub/Deep/x").unwrap(), b"deep");
}

#[test]
fn mini_stream_cutoff_boundary() {
    for (size, expected) in [(4095usize, "mini"), (4096, "regular"), (4097, "regular"), (0, "empty")] {
        let mut tree = Storage::root();
        tree.add_stream("s", &stream_bytes(size, 1));
        let data = write_cfb(&tree, 3, None).unwrap();
        let container = read_cfb(&data).unwrap();
        assert_eq!(container.read_stream("s").unwrap(), stream_bytes(size, 1), "{size}");
        assert_eq!(container.stream_location("s").unwrap(), expected, "{size}");
    }
}

#[test]
fn zero_length_stream_and_empty_root() {
    let mut tree = Storage::root();
    tree.add_stream("empty", b"");
    let data = write_cfb(&tree, 3, None).unwrap();
    let container = read_cfb(&data).unwrap();
    assert_eq!(container.entry("empty").unwrap().start_sector, ENDOFCHAIN);
    assert_eq!(container.read_stream("empty").unwrap(), Vec::<u8>::new());
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);

    let empty = write_cfb(&Storage::root(), 3, None).unwrap();
    let container = read_cfb(&empty).unwrap();
    assert!(container.list_streams().is_empty());
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    assert!(report.warnings.is_empty(), "{:?}", report.warnings);
}

#[test]
fn output_is_deterministic() {
    let tree = make_tree();
    assert_eq!(write_cfb(&tree, 3, None).unwrap(), write_cfb(&tree, 3, None).unwrap());
}

#[test]
fn to_bytes_roundtrip_preserves_streams_and_structure() {
    let original = read_cfb(&handcrafted_cfb()).unwrap();
    let rewritten = original.to_bytes(None).unwrap();
    let again = read_cfb(&rewritten).unwrap();
    assert_eq!(again.list_streams(), original.list_streams());
    for name in original.list_streams() {
        assert_eq!(again.read_stream(&name).unwrap(), original.read_stream(&name).unwrap());
    }
    assert_eq!(again.root_clsid, original.root_clsid);
    let report = again.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    assert!(report.warnings.is_empty(), "{:?}", report.warnings);

    let tree = make_tree();
    let container = read_cfb(&write_cfb(&tree, 3, None).unwrap()).unwrap();
    let rebuilt = container.as_tree();
    assert_eq!(rebuilt.clsid, container.root_clsid);
    assert!(rebuilt.children.contains_key("Sub"));
    match rebuilt.children.get("Sub").unwrap() {
        Entry::Storage(sub) => {
            assert_eq!(sub.children["inner.bin"], Entry::Stream(b"inner data ".repeat(40)));
        }
        _ => panic!("Sub must be a storage"),
    }
}

#[test]
fn name_ordering_key_and_limits() {
    let mut names = vec!["\x01Ole", "\x01CompObj", "\x03ObjInfo", "Equation Native"];
    names.sort_by(|a, b| cfb_name_key(a).cmp(&cfb_name_key(b)));
    assert_eq!(names, vec!["\x01Ole", "\x01CompObj", "\x03ObjInfo", "Equation Native"]);
    assert!(cfb_name_key("beta") < cfb_name_key("Alpha"));
    assert!(cfb_name_key("abc") < cfb_name_key("abcd"));
    assert_eq!(cfb_name_key("ABC"), cfb_name_key("abc"));

    let ok = "x".repeat(31);
    let mut tree = Storage::root();
    tree.add_stream(&ok, b"1");
    tree.add_stream("\x01CompObj", b"2");
    tree.add_stream("\x05SummaryInformation", b"3");
    let container = read_cfb(&write_cfb(&tree, 3, None).unwrap()).unwrap();
    assert!(container.list_streams().contains(&ok));
    assert!(container.list_streams().contains(&"\x01CompObj".to_string()));
    assert!(container.list_streams().contains(&"\x05SummaryInformation".to_string()));

    for bad in ["", &"x".repeat(32), "a/b", "a\\b", "a:b", "a!b", "a\u{0}b"] {
        let mut bad_tree = Storage::root();
        bad_tree.add_stream(bad, b"1");
        assert!(write_cfb(&bad_tree, 3, None).is_err(), "{bad:?}");
    }
    let mut mixed = Storage::root();
    mixed.add_stream("abc", b"1");
    mixed.add_stream("ABC", b"2");
    assert!(write_cfb(&mixed, 3, None).is_err());
}

#[test]
fn many_entries_produce_a_strict_tree() {
    let mut tree = Storage::root();
    let mut names: Vec<String> = Vec::new();
    for i in 0..300usize {
        let letter = (b'A' + (i % 26) as u8) as char;
        let name = format!("entry_{i:03}_{}", letter.to_string().repeat(i % 7 + 1));
        tree.add_stream(&name, format!("value {i}").as_bytes());
        names.push(name);
    }
    let data = write_cfb(&tree, 3, None).unwrap();
    let container = read_cfb(&data).unwrap();
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    assert!(report.warnings.is_empty(), "{:?}", report.warnings);
    let mut have = container.list_streams();
    have.sort();
    names.sort();
    assert_eq!(have, names);
    for name in &names {
        assert_eq!(container.read_stream(name).unwrap(), format!("value {}", names.iter().position(|n| n == name).unwrap()).as_bytes());
    }
}

#[test]
fn difat_chain_version3() {
    let payload = stream_bytes(9000, 3).repeat(1000); // 9,000,000 bytes
    let mut tree = Storage::root();
    tree.add_stream("Big", &payload);
    tree.add_stream("tiny", b"ok");
    let data = write_cfb(&tree, 3, None).unwrap();
    let num_fat = u32::from_le_bytes([data[0x2C], data[0x2D], data[0x2E], data[0x2F]]);
    let first_difat = u32::from_le_bytes([data[0x44], data[0x45], data[0x46], data[0x47]]);
    let num_difat = u32::from_le_bytes([data[0x48], data[0x49], data[0x4A], data[0x4B]]);
    assert!(num_fat > 109, "num_fat={num_fat}");
    assert_ne!(first_difat, ENDOFCHAIN);
    assert!(num_difat >= 1);
    let container = read_cfb(&data).unwrap();
    assert_eq!(container.read_stream("Big").unwrap(), payload);
    assert_eq!(container.read_stream("tiny").unwrap(), b"ok");
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    assert!(report.warnings.is_empty(), "{:?}", report.warnings);
}

#[test]
fn large_stream_version4() {
    let payload = stream_bytes(1000, 9).repeat(20000); // 20,000,000 bytes
    let mut tree = Storage::root();
    tree.add_stream("Big", &payload);
    let data = write_cfb(&tree, 4, None).unwrap();
    let container = read_cfb(&data).unwrap();
    assert_eq!(container.read_stream("Big").unwrap(), payload);
    let report = container.validate(true);
    assert!(report.errors.is_empty(), "{:?}", report.errors);
    assert!(report.warnings.is_empty(), "{:?}", report.warnings);
}

#[test]
fn corrupt_inputs_are_rejected() {
    let mut tree = Storage::root();
    tree.add_stream("a", &vec![b'x'; 5000]);
    let good = write_cfb(&tree, 3, None).unwrap();
    let mut extra = good.clone();
    extra.push(0);
    let mut bad_byte_order = good.clone();
    bad_byte_order[0x1C] = 0;
    bad_byte_order[0x1D] = 0;
    let cases: Vec<Vec<u8>> = vec![
        Vec::new(),
        b"short".to_vec(),
        vec![0u8; 600],
        good[..100].to_vec(),
        extra,
        bad_byte_order,
    ];
    for data in cases {
        assert!(read_cfb(&data).is_err());
    }
}

#[test]
fn bad_header_fields_are_rejected() {
    let mut tree = Storage::root();
    tree.add_stream("a", &vec![b'x'; 5000]);
    let good = write_cfb(&tree, 3, None).unwrap();
    for (offset, value) in [(0x1Cusize, 0x1234u16), (0x1E, 10), (0x20, 7)] {
        let mut bad = good.clone();
        bad[offset..offset + 2].copy_from_slice(&value.to_le_bytes());
        assert!(read_cfb(&bad).is_err(), "offset {offset:#x}");
    }
}

#[test]
fn fat_cycle_is_rejected() {
    let mut tree = Storage::root();
    tree.add_stream("Big", &vec![b'x'; 5000]);
    let mut data = write_cfb(&tree, 3, None).unwrap();
    let first_dir = u32::from_le_bytes([data[0x30], data[0x31], data[0x32], data[0x33]]) as usize;
    let dir_offset = 512 + first_dir * 512;
    let start = u32::from_le_bytes([
        data[dir_offset + 128 + 116], data[dir_offset + 128 + 117],
        data[dir_offset + 128 + 118], data[dir_offset + 128 + 119],
    ]) as usize;
    let fat_sector = u32::from_le_bytes([data[0x4C], data[0x4D], data[0x4E], data[0x4F]]) as usize;
    let fat_offset = 512 + fat_sector * 512;
    let start_bytes = (start as u32).to_le_bytes();
    data[fat_offset + start * 4..fat_offset + start * 4 + 4].copy_from_slice(&start_bytes);
    let container = read_cfb(&data).unwrap();
    assert!(container.read_stream("Big").is_err());
}

#[test]
fn directory_cycle_is_rejected() {
    let mut tree = Storage::root();
    tree.add_stream("Big", &vec![b'x'; 5000]);
    let mut data = write_cfb(&tree, 3, None).unwrap();
    let first_dir = u32::from_le_bytes([data[0x30], data[0x31], data[0x32], data[0x33]]) as usize;
    let dir_offset = 512 + first_dir * 512;
    // root child points at root.
    data[dir_offset + 76..dir_offset + 80].copy_from_slice(&0u32.to_le_bytes());
    assert!(read_cfb(&data).is_err());
}

#[test]
fn clsid_roundtrip() {
    let raw: [u8; 16] = [0x03, 0xCE, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00,
                         0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46];
    assert_eq!(clsid_to_str(&raw), "{0002CE03-0000-0000-C000-000000000046}");
    assert_eq!(clsid_from_str("{0002CE03-0000-0000-C000-000000000046}").unwrap(), raw);
    assert_eq!(clsid_from_str("0002CE03-0000-0000-C000-000000000046").unwrap(), raw);
    assert!(clsid_from_str("{too-short}").is_err());
}

#[test]
fn validation_detects_bad_tree() {
    // A red parent with a red child is an error; order violations are errors.
    use formularly_ole::cfb::{validate_rb_tree, DirEntry};
    let mut entries = vec![
        Some(DirEntry { name: "Root Entry".into(), object_type: OBJ_ROOT, child: 1, ..Default::default() }),
        Some(DirEntry { name: "beta".into(), object_type: OBJ_STREAM, color: COLOR_RED,
                        left: 2, right: NOSTREAM, ..Default::default() }),
        Some(DirEntry { name: "alpha".into(), object_type: OBJ_STREAM, color: COLOR_RED,
                        ..Default::default() }),
    ];
    let (errors, _warnings) = validate_rb_tree(&entries, 1, "root", false);
    assert!(errors.iter().any(|m| m.contains("red child")), "{errors:?}");
    entries[2].as_mut().unwrap().name = "zzz".into();
    entries[1].as_mut().unwrap().left = 2;
    let (errors, warnings) = validate_rb_tree(&entries, 1, "root", false);
    assert!(!errors.is_empty() || !warnings.is_empty());
}

#[test]
fn multi_storage_roundtrip_preserves_clsid_and_times() {
    let mut root = Storage::root();
    let mut a = Storage::new("A");
    a.creation_time = 12345;
    a.modified_time = 67890;
    a.state_bits = 7;
    a.add_stream("one", b"1");
    let mut b = Storage::new("B");
    b.add_stream("two", b"22");
    a.add_storage_node("B", b);
    root.add_storage_node("A", a);
    root.clsid = clsid_from_str("{14209B92-0A1B-571E-AF61-84383679BB38}").unwrap();
    let data = write_cfb(&root, 3, None).unwrap();
    let container = read_cfb(&data).unwrap();
    assert_eq!(container.get_clsid("").unwrap(), root.clsid);
    let entry_a = container.entry("A").unwrap();
    assert_eq!(entry_a.creation_time, 12345);
    assert_eq!(entry_a.modified_time, 67890);
    assert_eq!(entry_a.state_bits, 7);
    assert_eq!(container.read_stream("A/B/two").unwrap(), b"22");
    let mut paths: HashMap<String, usize> = HashMap::new();
    paths.insert("A/B/two".into(), 2);
    assert_eq!(container.read_stream("A\\B\\two").unwrap(), b"22");
    assert!(container.exists("A/B/two"));
}
