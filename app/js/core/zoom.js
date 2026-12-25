/**
 * Formularly — zoom limits and percentage parsing.
 *
 * Zoom scales the on-screen editor only. The presets reach 800% for fine
 * nudging; the Other… dialog accepts any percentage from 25% to 800% and
 * reports values outside that range instead of silently ignoring them.
 */

export const ZOOM_MIN_PERCENT = 25;
export const ZOOM_MAX_PERCENT = 800;
export const ZOOM_STEP_PERCENT = 5;
export const ZOOM_MIN = ZOOM_MIN_PERCENT / 100;
export const ZOOM_MAX = ZOOM_MAX_PERCENT / 100;

/** Clamp a zoom factor (1 = 100%) to the supported range; invalid values fall back to 100%. */
export function clampZoom(value) {
  const factor = Number(value);
  if (!Number.isFinite(factor)) return 1;
  return Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, factor));
}

/** Parse the Zoom percentage field. Returns the factor or a visible error. */
export function parseZoomPercent(raw) {
  const text = String(raw ?? '').trim();
  if (!text) return { ok: false, error: `Enter a zoom percentage between ${ZOOM_MIN_PERCENT}% and ${ZOOM_MAX_PERCENT}%.` };
  const value = Number(text);
  if (!Number.isFinite(value)) return { ok: false, error: `Enter a zoom percentage as a number between ${ZOOM_MIN_PERCENT}% and ${ZOOM_MAX_PERCENT}%.` };
  if (value < ZOOM_MIN_PERCENT || value > ZOOM_MAX_PERCENT) {
    return { ok: false, error: `Zoom must be between ${ZOOM_MIN_PERCENT}% and ${ZOOM_MAX_PERCENT}%.` };
  }
  return { ok: true, value: value / 100, percent: value };
}

export default { ZOOM_MIN_PERCENT, ZOOM_MAX_PERCENT, ZOOM_STEP_PERCENT, ZOOM_MIN, ZOOM_MAX, clampZoom, parseZoomPercent };
