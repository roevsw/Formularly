//! Polyline helpers shared by the metafile writers: dashed strokes and
//! deterministic circle flattening.

use crate::geom::Point;

/// Split a polyline into the "on" runs of a dash pattern.  Pattern lengths
/// are in the same unit as the points; an odd-length pattern is repeated so
/// that the dash alternation is even.  Zero/negative entries are ignored.
pub fn dash_polyline(points: &[Point], pattern: &[f64]) -> Vec<Vec<Point>> {
    if points.len() < 2 {
        return Vec::new();
    }
    let mut pat: Vec<f64> = pattern.iter().copied().filter(|v| v.is_finite() && *v > 1e-12).collect();
    if pat.is_empty() {
        return vec![points.to_vec()];
    }
    if pat.len() % 2 == 1 {
        let first = pat[0];
        pat.push(first);
    }
    let mut out: Vec<Vec<Point>> = Vec::new();
    let mut cur: Vec<Point> = Vec::new();
    let mut pi = 0usize;
    let mut remain = pat[0];
    let mut on = true;
    for seg in points.windows(2) {
        let mut a = seg[0];
        let b = seg[1];
        let mut seg_len = a.distance(b);
        if seg_len <= 1e-12 {
            continue;
        }
        let dir = ((b.x - a.x) / seg_len, (b.y - a.y) / seg_len);
        while seg_len > 1e-12 {
            let step = remain.min(seg_len);
            let next = Point::new(a.x + dir.0 * step, a.y + dir.1 * step);
            if on {
                if cur.is_empty() {
                    cur.push(a);
                }
                if cur.last().map_or(true, |p| p.distance(next) > 1e-12) {
                    cur.push(next);
                }
            }
            a = next;
            seg_len -= step;
            remain -= step;
            if remain <= 1e-9 {
                if on && cur.len() >= 2 {
                    out.push(std::mem::take(&mut cur));
                } else {
                    cur.clear();
                }
                pi = (pi + 1) % pat.len();
                remain = pat[pi];
                on = !on;
            }
        }
    }
    if on && cur.len() >= 2 {
        out.push(cur);
    }
    out
}

/// Deterministic polygonal approximation of a circle whose chord sagitta is
/// at most `tolerance`.  The first point sits at angle 0.
pub fn circle_points(cx: f64, cy: f64, r: f64, tolerance: f64) -> Vec<Point> {
    let r = r.abs();
    if !(r > 0.0) || !r.is_finite() {
        return Vec::new();
    }
    let tol = tolerance.max(1e-6).min(r * 0.5);
    let ratio = (1.0 - tol / r).clamp(-1.0, 1.0);
    let theta_max = 2.0 * ratio.acos();
    let n = if theta_max <= 1e-9 {
        2048usize
    } else {
        ((std::f64::consts::TAU / theta_max).ceil() as usize).clamp(16, 2048)
    };
    (0..n)
        .map(|i| {
            let t = std::f64::consts::TAU * (i as f64) / (n as f64);
            Point::new(cx + r * t.cos(), cy + r * t.sin())
        })
        .collect()
}
