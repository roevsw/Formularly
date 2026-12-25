//! Sequence alignment with `difflib.SequenceMatcher`-compatible opcodes
//! (`autojunk=False`), used by the AST diff and three-way merge.

use std::collections::HashMap;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Tag {
    Equal,
    Replace,
    Delete,
    Insert,
}

pub type Opcode = (Tag, usize, usize, usize, usize);

fn find_longest_match(
    a: &[String],
    b: &[String],
    b2j: &HashMap<&str, Vec<usize>>,
    alo: usize,
    ahi: usize,
    blo: usize,
    bhi: usize,
) -> (usize, usize, usize) {
    let mut besti = alo;
    let mut bestj = blo;
    let mut bestsize = 0usize;
    let mut j2len: HashMap<usize, usize> = HashMap::new();
    for i in alo..ahi {
        let mut newj2len: HashMap<usize, usize> = HashMap::new();
        if let Some(js) = b2j.get(a[i].as_str()) {
            for &j in js {
                if j < blo {
                    continue;
                }
                if j >= bhi {
                    break;
                }
                let k = j2len.get(&(j.wrapping_sub(1))).copied().unwrap_or(0) + 1;
                newj2len.insert(j, k);
                if k > bestsize {
                    besti = i + 1 - k;
                    bestj = j + 1 - k;
                    bestsize = k;
                }
            }
        }
        j2len = newj2len;
    }
    // Extend the match to the left and right (no junk elements with autojunk=False).
    while besti > alo && bestj > blo && a[besti - 1] == b[bestj - 1] {
        besti -= 1;
        bestj -= 1;
        bestsize += 1;
    }
    while besti + bestsize < ahi && bestj + bestsize < bhi && a[besti + bestsize] == b[bestj + bestsize] {
        bestsize += 1;
    }
    (besti, bestj, bestsize)
}

fn matching_blocks(a: &[String], b: &[String]) -> Vec<(usize, usize, usize)> {
    let la = a.len();
    let lb = b.len();
    let mut b2j: HashMap<&str, Vec<usize>> = HashMap::new();
    for (i, item) in b.iter().enumerate() {
        b2j.entry(item.as_str()).or_default().push(i);
    }
    let mut queue: Vec<(usize, usize, usize, usize)> = vec![(0, la, 0, lb)];
    let mut blocks: Vec<(usize, usize, usize)> = Vec::new();
    while let Some((alo, ahi, blo, bhi)) = queue.pop() {
        let (i, j, k) = find_longest_match(a, b, &b2j, alo, ahi, blo, bhi);
        if k > 0 {
            blocks.push((i, j, k));
            if alo < i && blo < j {
                queue.push((alo, i, blo, j));
            }
            if i + k < ahi && j + k < bhi {
                queue.push((i + k, ahi, j + k, bhi));
            }
        }
    }
    blocks.sort();
    let mut collapsed: Vec<(usize, usize, usize)> = Vec::new();
    let (mut i1, mut j1, mut k1) = (0usize, 0usize, 0usize);
    for (i2, j2, k2) in blocks {
        if i1 + k1 == i2 && j1 + k1 == j2 {
            k1 += k2;
        } else {
            if k1 > 0 {
                collapsed.push((i1, j1, k1));
            }
            i1 = i2;
            j1 = j2;
            k1 = k2;
        }
    }
    if k1 > 0 {
        collapsed.push((i1, j1, k1));
    }
    collapsed.push((la, lb, 0));
    collapsed
}

/// Opcodes `(tag, i1, i2, j1, j2)` compatible with the classic matcher.
pub fn get_opcodes(a: &[String], b: &[String]) -> Vec<Opcode> {
    let mut out = Vec::new();
    let (mut i, mut j) = (0usize, 0usize);
    for (ai, bj, size) in matching_blocks(a, b) {
        let mut tag: Option<Tag> = None;
        if i < ai && j < bj {
            tag = Some(Tag::Replace);
        } else if i < ai {
            tag = Some(Tag::Delete);
        } else if j < bj {
            tag = Some(Tag::Insert);
        }
        if let Some(tag) = tag {
            out.push((tag, i, ai, j, bj));
        }
        i = ai + size;
        j = bj + size;
        if size > 0 {
            out.push((Tag::Equal, ai, ai + size, bj, bj + size));
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn keys(items: &[&str]) -> Vec<String> {
        items.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn opcodes_match_difflib_examples() {
        let ops = get_opcodes(&keys(&["a", "b", "c"]), &keys(&["a", "x", "c"]));
        assert_eq!(ops, vec![(Tag::Equal, 0, 1, 0, 1), (Tag::Replace, 1, 2, 1, 2), (Tag::Equal, 2, 3, 2, 3)]);
        let ops = get_opcodes(&keys(&["a", "b", "c"]), &keys(&["a", "b", "x", "c"]));
        assert_eq!(ops, vec![(Tag::Equal, 0, 2, 0, 2), (Tag::Insert, 2, 2, 2, 3), (Tag::Equal, 2, 3, 3, 4)]);
        let ops = get_opcodes(&keys(&["a", "b", "c"]), &keys(&["c"]));
        assert_eq!(ops, vec![(Tag::Delete, 0, 2, 0, 0), (Tag::Equal, 2, 3, 0, 1)]);
        let ops = get_opcodes(&keys(&["x", "a", "b"]), &keys(&["a", "b"]));
        assert_eq!(ops, vec![(Tag::Delete, 0, 1, 0, 0), (Tag::Equal, 1, 3, 0, 2)]);
    }

    #[test]
    fn insertion_in_middle_aligns() {
        let old = keys(&["x", "+", "y", "=", "1"]);
        let new = keys(&["x", "+", "y", "+", "2", "=", "1"]);
        let ops = get_opcodes(&old, &new);
        assert!(ops.iter().any(|(tag, _, _, _, _)| *tag == Tag::Insert));
    }
}
