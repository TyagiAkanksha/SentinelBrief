const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** The pause date from the server-only `PAUSED_SINCE` env var, or null when not paused. */
export function pausedSince(): string | null {
  const value = process.env.PAUSED_SINCE;
  if (value === undefined || !DATE_RE.test(value)) {
    return null;
  }
  const date = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== value) {
    return null;
  }
  return value;
}
