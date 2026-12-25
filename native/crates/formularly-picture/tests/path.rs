//! SVG path data parsing and flattening.

use formularly_picture::{arc_to_cubics, Affine, Path, Point, Segment};
use formularly_picture::path::Curve;

fn approx(a: f64, b: f64) -> bool {
    (a - b).abs() < 1e-6
}

#[test]
fn parses_absolute_and_relative_commands() {
    let p = Path::parse("M 1 2 L 3 4 H 5 V 6 Z").unwrap();
    let subs = p.to_subpaths();
    assert_eq!(subs.len(), 1);
    let sp = &subs[0];
    assert_eq!(sp.start, Point::new(1.0, 2.0));
    assert_eq!(sp.curves.len(), 3);
    assert_eq!(sp.curves[0], Curve::Line(Point::new(3.0, 4.0)));
    assert_eq!(sp.curves[1], Curve::Line(Point::new(5.0, 4.0)));
    assert_eq!(sp.curves[2], Curve::Line(Point::new(5.0, 6.0)));
    assert!(sp.closed);

    let r = Path::parse("m 10 10 l 5 0 v 5 h -5 z").unwrap();
    let sp = &r.to_subpaths()[0];
    assert_eq!(sp.start, Point::new(10.0, 10.0));
    assert_eq!(sp.curves[0], Curve::Line(Point::new(15.0, 10.0)));
    assert_eq!(sp.curves[1], Curve::Line(Point::new(15.0, 15.0)));
    assert_eq!(sp.curves[2], Curve::Line(Point::new(10.0, 15.0)));
    assert!(sp.closed);
}

#[test]
fn implicit_lineto_after_moveto_and_compact_numbers() {
    let p = Path::parse("M0 0 10 0 10 10").unwrap();
    let sp = &p.to_subpaths()[0];
    assert_eq!(sp.curves.len(), 2);
    assert_eq!(sp.curves[0], Curve::Line(Point::new(10.0, 0.0)));
    assert_eq!(sp.curves[1], Curve::Line(Point::new(10.0, 10.0)));

    let q = Path::parse("M1e1-2L.5.5").unwrap();
    let sp = &q.to_subpaths()[0];
    assert_eq!(sp.start, Point::new(10.0, -2.0));
    assert_eq!(sp.curves[0], Curve::Line(Point::new(0.5, 0.5)));

    // Repeated pairs after a curve command repeat that command.
    let r = Path::parse("M 0 0 L 1 1 2 2 3 3").unwrap();
    assert_eq!(r.to_subpaths()[0].curves.len(), 3);
}

#[test]
fn smooth_curves_reflect_the_previous_control_point() {
    let p = Path::parse("M 0 0 C 0 10 10 10 10 0 S 20 -10 20 0").unwrap();
    let segs = &p.segments;
    assert_eq!(segs.len(), 3);
    match &segs[2] {
        Segment::CubicTo { c1, c2, to } => {
            assert_eq!(*c1, Point::new(10.0, -10.0));
            assert_eq!(*c2, Point::new(20.0, -10.0));
            assert_eq!(*to, Point::new(20.0, 0.0));
        }
        other => panic!("unexpected {other:?}"),
    }
    let q = Path::parse("M 0 0 Q 5 10 10 0 T 20 0").unwrap();
    match &q.segments[2] {
        Segment::QuadTo { ctrl, to } => {
            assert_eq!(*ctrl, Point::new(15.0, -10.0));
            assert_eq!(*to, Point::new(20.0, 0.0));
        }
        other => panic!("unexpected {other:?}"),
    }
}

#[test]
fn arcs_become_cubics_on_the_ellipse() {
    // Quarter circle centred at (0, 10) from (0, 0) to (10, 10).
    let cubics = arc_to_cubics(Point::new(0.0, 0.0), 10.0, 10.0, 0.0, false, true, Point::new(10.0, 10.0));
    assert_eq!(cubics.len(), 1);
    let (_, _, end) = cubics[0];
    assert!(approx(end.x, 10.0) && approx(end.y, 10.0));

    let p = Path::parse("M 0 0 A 10 10 0 0 1 10 10").unwrap();
    let sp = &p.to_subpaths()[0];
    assert_eq!(sp.start, Point::new(0.0, 0.0));
    let pts = sp.flatten(0.05);
    assert!(pts.len() > 4);
    let last = *pts.last().unwrap();
    assert!(approx(last.x, 10.0) && approx(last.y, 10.0));
    for pt in &pts {
        let d = ((pt.x - 0.0).powi(2) + (pt.y - 10.0).powi(2)).sqrt();
        assert!((d - 10.0).abs() < 0.25, "point {pt:?} radius {d}");
    }
    // The midpoint of the quarter circle is at 45° from the centre.
    let mid = pts[pts.len() / 2];
    assert!((mid.x - 7.07).abs() < 0.6 && (mid.y - 2.93).abs() < 0.6, "mid {mid:?}");
}

#[test]
fn arc_with_radii_too_small_is_scaled_up() {
    let cubics = arc_to_cubics(Point::new(0.0, 0.0), 1.0, 1.0, 0.0, false, true, Point::new(10.0, 0.0));
    assert!(!cubics.is_empty());
    let p = Path::parse("M 0 0 A 1 1 0 0 1 10 0").unwrap();
    let b = p.bounds().unwrap();
    assert!(b.width() >= 10.0 - 1e-6 && b.height() > 1.0);
}

#[test]
fn zero_radius_arc_is_a_line() {
    let p = Path::parse("M 0 0 A 0 5 0 0 0 10 0").unwrap();
    let sp = &p.to_subpaths()[0];
    assert_eq!(sp.curves.len(), 1);
    assert_eq!(sp.curves[0], Curve::Line(Point::new(10.0, 0.0)));
}

#[test]
fn close_then_new_subpath_and_bounds() {
    let p = Path::parse("M 0 0 L 10 0 L 10 10 Z M 20 20 L 30 20 L 30 30 Z").unwrap();
    let subs = p.to_subpaths();
    assert_eq!(subs.len(), 2);
    assert!(subs[0].closed && subs[1].closed);
    let b = p.bounds().unwrap();
    assert_eq!((b.left, b.top, b.right, b.bottom), (0.0, 0.0, 30.0, 30.0));
}

#[test]
fn flattening_respects_tolerance_and_endpoints() {
    let p = Path::parse("M 0 0 C 0 10 10 10 10 0").unwrap();
    let pts = p.to_subpaths()[0].flatten(0.1);
    assert!(pts.len() > 8, "only {} points", pts.len());
    assert_eq!(pts[0], Point::new(0.0, 0.0));
    assert_eq!(*pts.last().unwrap(), Point::new(10.0, 0.0));
    for pt in &pts {
        assert!(pt.y >= -1e-9 && pt.y <= 8.0, "control point bound violated: {pt:?}");
    }
    // A coarser tolerance produces fewer points.
    let coarse = p.to_subpaths()[0].flatten(1.5);
    assert!(coarse.len() < pts.len());
}

#[test]
fn transform_moves_and_scales_segments() {
    let p = Path::parse("M 1 1 L 2 2").unwrap();
    let t = p.transform(&Affine::translate(10.0, -5.0).multiply(&Affine::scale(2.0, 3.0)));
    match &t.segments[0] {
        Segment::MoveTo(pt) => assert_eq!(*pt, Point::new(12.0, -2.0)),
        other => panic!("unexpected {other:?}"),
    }
    match &t.segments[1] {
        Segment::LineTo(pt) => assert_eq!(*pt, Point::new(14.0, 1.0)),
        other => panic!("unexpected {other:?}"),
    }
}

#[test]
fn rounded_rect_has_curves_and_expected_size() {
    let p = Path::rounded_rect(1.0, 2.0, 20.0, 10.0, 3.0, 3.0);
    let b = p.bounds().unwrap();
    assert_eq!((b.left, b.top, b.right, b.bottom), (1.0, 2.0, 21.0, 12.0));
    let sp = &p.to_subpaths()[0];
    assert!(sp.closed);
    assert!(sp.curves.iter().any(|c| matches!(c, Curve::Cubic { .. })));
    let pts = sp.flatten(0.05);
    assert!(pts.len() > 20);
    assert_eq!(*pts.last().unwrap(), sp.start);
}

#[test]
fn malformed_paths_report_errors() {
    assert!(Path::parse("M 1").is_err());
    assert!(Path::parse("M 0 0 X 1 2").is_err());
    assert!(Path::parse("M 0 0 A 10 10 0 2 0 5 5").is_err());
    assert!(Path::parse("M 0 0 L").is_err());
    assert!(Path::parse("M 0 0 C 1 2 3 4").is_err());
}

#[test]
fn empty_path_is_empty() {
    let p = Path::parse("").unwrap();
    assert!(p.is_empty());
    assert!(p.to_subpaths().is_empty());
    assert!(p.bounds().is_none());
}

#[test]
fn flatten_closed_subpath_ends_at_start() {
    let p = Path::parse("M 1 1 L 5 1 L 5 5 Z").unwrap();
    let pts = p.to_subpaths()[0].flatten(0.01);
    assert_eq!(pts.first(), Some(&Point::new(1.0, 1.0)));
    assert_eq!(pts.last(), Some(&Point::new(1.0, 1.0)));
    assert_eq!(pts.len(), 4);
}
