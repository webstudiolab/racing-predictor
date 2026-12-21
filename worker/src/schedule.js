// Which workflows to dispatch on a tick, decided in Europe/London time.
// The Python clock gates check again when each job starts (spec 11.1), so a stray tick does no harm.

// Keep in step with config.yaml: schedule.racing_window_london, daily_hour_london, retrain_weekday.
export const RACING_WINDOW = ["10:00", "22:30"];
export const DAILY_AT = "08:07";
export const BACKFILL_MINUTE = 37; // odd London hours, every 2 hours, away from daily and the :07 ticks
export const RETRAIN_HOURS = [22, 23]; // Sunday night; the second tick is a retry, the gate allows one run
export const TICK_MINUTES = 15;

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export function londonParts(date) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/London",
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    })
      .formatToParts(date)
      .map((p) => [p.type, p.value]),
  );
  const hour = Number(parts.hour);
  const minute = Number(parts.minute);
  return { weekday: WEEKDAYS.indexOf(parts.weekday), hour, minute, hhmm: hour * 60 + minute };
}

const toMin = (s) => {
  const [h, m] = s.split(":").map(Number);
  return h * 60 + m;
};

// True if this tick is the one that covers `target` minutes after midnight.
const tickCovers = (hhmm, target) => hhmm >= target && hhmm < target + TICK_MINUTES;

// Workflow files to dispatch at `date` (the tick's scheduled time).
export function workflowsFor(date) {
  const t = londonParts(date);
  const out = [];
  if (tickCovers(t.hhmm, toMin(DAILY_AT))) out.push("daily.yml");
  if (t.hhmm >= toMin(RACING_WINDOW[0]) && t.hhmm <= toMin(RACING_WINDOW[1])) out.push("prices.yml");
  if (t.hour % 2 === 1 && tickCovers(t.minute, BACKFILL_MINUTE)) out.push("backfill.yml");
  if (t.weekday === 0 && RETRAIN_HOURS.includes(t.hour) && tickCovers(t.minute, 7)) out.push("retrain.yml");
  return out;
}
