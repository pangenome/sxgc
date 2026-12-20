//! Bounded 32-bit SA-IS suffix array for the token-order index.
//!
//! One implementation, no runtime choice: `suffix_array_u32` returns the
//! suffix array of a `u32` symbol sequence using SA-IS over an implicit
//! appended smallest sentinel. The token-order cyclic BWT calls it once per
//! shard on `Q_s = rotate_left(reverse(S_s), 1)`; because `TERM` is unique,
//! the suffix order of `Q_s` is the cyclic rotation order of `R_s`.
//!
//! Indices and values are 32-bit; a shard is bounded to `2^30` symbols
//! elsewhere, so `u32` positions are exact.

/// Suffix array of `symbols` (non-cyclic: suffixes of the whole slice).
/// The returned array holds 32-bit starting positions in ascending suffix
/// order. Empty input returns an empty array.
pub(crate) fn suffix_array_u32(symbols: &[u32]) -> Vec<u32> {
    let n = symbols.len();
    if n == 0 {
        return Vec::new();
    }
    let max = symbols.iter().copied().max().unwrap_or(0);
    // Shift symbols by one and append the unique smallest sentinel 0.
    // `upper` is the exclusive symbol bound of the shifted text.
    let upper = max as usize + 2;
    let mut text: Vec<u32> = Vec::with_capacity(n + 1);
    text.extend(symbols.iter().map(|&s| s + 1));
    text.push(0);
    let sa = sais(&text, upper);
    debug_assert_eq!(sa.first().copied(), Some(n as u32));
    // Drop the sentinel suffix; the remaining order is SA(symbols).
    sa.into_iter().skip(1).collect()
}

/// SA-IS for a text whose final symbol is the unique minimum 0 and whose
/// values are in `[0, upper)`.
fn sais(s: &[u32], upper: usize) -> Vec<u32> {
    let n = s.len();
    match n {
        0 => return Vec::new(),
        1 => return vec![0],
        2 => {
            return if s[0] < s[1] {
                vec![0, 1]
            } else {
                vec![1, 0]
            }
        }
        _ => {}
    }
    // S-type: suffix i is smaller than suffix i+1. The sentinel is S-type.
    let mut stype = vec![false; n];
    stype[n - 1] = true;
    for i in (0..n - 1).rev() {
        stype[i] = if s[i] < s[i + 1] {
            true
        } else if s[i] > s[i + 1] {
            false
        } else {
            stype[i + 1]
        };
    }

    let mut counts = vec![0usize; upper];
    for &c in s {
        counts[c as usize] += 1;
    }
    let mut head = vec![0usize; upper];
    let mut tail_end = vec![0usize; upper];
    let mut acc = 0usize;
    for c in 0..upper {
        head[c] = acc;
        acc += counts[c];
        tail_end[c] = acc;
    }

    // LMS positions: S-type immediately preceded by L-type.
    let mut lms: Vec<u32> = Vec::new();
    for i in 1..n {
        if stype[i] && !stype[i - 1] {
            lms.push(i as u32);
        }
    }
    let m = lms.len();

    let mut sa = vec![u32::MAX; n];
    induce(&mut sa, s, &stype, &head, &tail_end, &lms, n);

    if m == 0 {
        // No L->S transition (impossible with our sentinel, but keep exact).
        return sa;
    }

    let mut lms_index = vec![-1i32; n + 1];
    for (idx, &p) in lms.iter().enumerate() {
        lms_index[p as usize] = idx as i32;
    }

    let mut sorted_lms: Vec<u32> = Vec::with_capacity(m);
    for &p in &sa {
        if p != u32::MAX && lms_index[p as usize] >= 0 {
            sorted_lms.push(p);
        }
    }
    debug_assert_eq!(sorted_lms.len(), m);

    // Name LMS substrings in sorted order.
    let mut names = vec![0u32; m];
    let mut name = 0u32;
    for i in 1..m {
        let l = sorted_lms[i - 1] as usize;
        let r = sorted_lms[i] as usize;
        if !lms_substring_equal(s, &stype, &lms, &lms_index, l, r, m, n) {
            name += 1;
        }
        names[lms_index[r] as usize] = name;
    }
    let rec_upper = name as usize + 1;
    // Reduced string in text (LMS) order.
    let rec: Vec<u32> = names;

    // `rec` ends with the unique minimum 0 (the final LMS is the sentinel
    // position) so recursion reuses the same representation.
    let rec_sa = sais(&rec, rec_upper);
    let sorted_lms2: Vec<u32> = rec_sa.iter().map(|&i| lms[i as usize]).collect();
    induce(&mut sa, s, &stype, &head, &tail_end, &sorted_lms2, n);
    sa
}

#[allow(clippy::too_many_arguments)]
fn lms_substring_equal(
    s: &[u32],
    stype: &[bool],
    lms: &[u32],
    lms_index: &[i32],
    l: usize,
    r: usize,
    m: usize,
    n: usize,
) -> bool {
    let li = lms_index[l] as usize;
    let ri = lms_index[r] as usize;
    let end_l = if li + 1 < m { lms[li + 1] as usize } else { n };
    let end_r = if ri + 1 < m { lms[ri + 1] as usize } else { n };
    if end_l - l != end_r - r {
        return false;
    }
    for k in 0..(end_l - l) {
        if s[l + k] != s[r + k] || stype[l + k] != stype[r + k] {
            return false;
        }
    }
    true
}

#[allow(clippy::too_many_arguments)]
fn induce(
    sa: &mut [u32],
    s: &[u32],
    stype: &[bool],
    head_start: &[usize],
    tail_end: &[usize],
    lms_sorted: &[u32],
    n: usize,
) {
    sa.fill(u32::MAX);
    let mut tail = tail_end.to_vec();
    // Place the sorted LMS suffixes at the ends of their buckets.
    for &p in lms_sorted.iter().rev() {
        let c = s[p as usize] as usize;
        tail[c] -= 1;
        sa[tail[c]] = p;
    }
    // Induce L-type suffixes left to right.
    let mut head = head_start.to_vec();
    for i in 0..n {
        let p = sa[i];
        if p == u32::MAX || p == 0 {
            continue;
        }
        let j = (p - 1) as usize;
        if !stype[j] {
            let c = s[j] as usize;
            sa[head[c]] = j as u32;
            head[c] += 1;
        }
    }
    // Induce S-type suffixes right to left from a fresh set of bucket ends:
    // LMS seeds are among the S-type suffixes and are rewritten in place.
    let mut tail = tail_end.to_vec();
    for i in (0..n).rev() {
        let p = sa[i];
        if p == u32::MAX || p == 0 {
            continue;
        }
        let j = (p - 1) as usize;
        if stype[j] {
            let c = s[j] as usize;
            tail[c] -= 1;
            sa[tail[c]] = j as u32;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn naive_sa(s: &[u32]) -> Vec<u32> {
        let mut sa: Vec<u32> = (0..s.len() as u32).collect();
        sa.sort_by(|&a, &b| s[a as usize..].cmp(&s[b as usize..]));
        sa
    }

    fn lcg(state: &mut u64) -> u32 {
        *state = state
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        (*state >> 33) as u32
    }

    #[test]
    fn empty_and_single() {
        assert_eq!(suffix_array_u32(&[]), Vec::<u32>::new());
        assert_eq!(suffix_array_u32(&[7]), vec![0]);
        assert_eq!(suffix_array_u32(&[1, 2]), vec![0, 1]);
        assert_eq!(suffix_array_u32(&[2, 1]), vec![1, 0]);
    }

    #[test]
    fn matches_naive_on_repetitive_strings() {
        let cases: Vec<Vec<u32>> = vec![
            vec![5, 5, 5, 5],
            vec![1, 1, 2, 1, 1, 2, 1],
            vec![3, 1, 3, 1, 3, 1, 3],
            vec![0, 1, 0, 1, 0, 0, 1],
            vec![100279, 100278, 5, 100279, 5, 100278],
        ];
        for c in cases {
            assert_eq!(suffix_array_u32(&c), naive_sa(&c), "case {c:?}");
        }
    }

    #[test]
    fn matches_naive_on_random_strings() {
        let mut state = 0x1234_5678_9abc_def0u64;
        for n in 1..80usize {
            for alphabet in [2u32, 3, 5, 17] {
                let s: Vec<u32> = (0..n).map(|_| lcg(&mut state) % alphabet).collect();
                assert_eq!(
                    suffix_array_u32(&s),
                    naive_sa(&s),
                    "n={n} alphabet={alphabet} s={s:?}"
                );
            }
        }
    }

    #[test]
    fn matches_naive_with_wide_symbols() {
        let mut state = 0x0bad_f00d_cafe_beefu64;
        for n in 1..60usize {
            let s: Vec<u32> = (0..n)
                .map(|_| {
                    let r = lcg(&mut state);
                    match r % 3 {
                        0 => r % 4,
                        1 => 100_000 + (r % 280),
                        _ => 100_279,
                    }
                })
                .collect();
            assert_eq!(suffix_array_u32(&s), naive_sa(&s), "n={n}");
        }
    }
}
