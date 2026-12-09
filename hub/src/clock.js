// The one source of "now" for the hub. Every timestamp and expiry reads it, so a test or a
// demo can move time and the whole system follows.
//
// A controllable clock keeps running: it is real time plus an offset, so `set` and `advance`
// move the offset and events still get distinct, increasing timestamps afterwards.
// The control methods throw on a clock that was not created controllable, and the HTTP
// routes that reach them exist only when the hub was started with DEMO_CLOCK=1.

export function createClock({ controllable = false, real = () => Date.now() } = {}) {
  let offset = 0;
  const guard = () => {
    if (!controllable) throw new Error('clock is not controllable');
  };
  return {
    controllable,
    now: () => real() + offset,
    iso: () => new Date(real() + offset).toISOString(),
    get offsetMs() {
      return offset;
    },
    set(iso) {
      guard();
      const t = Date.parse(iso);
      if (Number.isNaN(t)) throw new Error('not a valid ISO time');
      offset = t - real();
    },
    advance(ms) {
      guard();
      if (!Number.isFinite(ms) || ms < 0) throw new Error('advance takes a non-negative number of milliseconds');
      offset += ms;
    },
    reset() {
      guard();
      offset = 0;
    },
    // Puts back an offset that an earlier process saved, so a restarted hub is still at the
    // demo's time. Ignored on a clock that cannot be moved.
    restore(ms) {
      if (controllable && Number.isFinite(ms)) offset = ms;
    },
  };
}

// Wall-clock time of an instant in an IANA zone: { hhmm: 'HH:MM', minutes, weekday }.
export function localTime(ms, tz) {
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone: tz, hour: '2-digit', minute: '2-digit', weekday: 'short', hourCycle: 'h23' }).formatToParts(new Date(ms));
  const get = (t) => parts.find((p) => p.type === t).value;
  const h = Number(get('hour'));
  const m = Number(get('minute'));
  return { hhmm: `${get('hour')}:${get('minute')}`, minutes: h * 60 + m, weekday: get('weekday') };
}

export function validTimeZone(tz) {
  try {
    new Intl.DateTimeFormat('en-GB', { timeZone: tz });
    return typeof tz === 'string' && tz.length > 0;
  } catch {
    return false;
  }
}

// hours is 'HH:MM-HH:MM' in the member's own zone; a range that ends before it starts
// wraps past midnight. Returns null for a malformed value.
export function parseHours(hours) {
  const m = /^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$/.exec(String(hours));
  if (!m) return null;
  return { start: Number(m[1]) * 60 + Number(m[2]), end: Number(m[3]) * 60 + Number(m[4]) };
}

// Scheduled presence: is this instant inside the member's working hours?
export function withinHours(ms, tz, hours) {
  const h = parseHours(hours);
  if (!h) return false;
  const { minutes } = localTime(ms, tz);
  return h.start <= h.end ? minutes >= h.start && minutes < h.end : minutes >= h.start || minutes < h.end;
}
