import assert from "node:assert/strict";
import { test } from "node:test";
import { runTick } from "../src/index.js";
import { PRICES_ENABLED, londonParts, workflowsFor } from "../src/schedule.js";

const at = (iso) => new Date(iso);
// Every tick of one UTC day: minutes 7, 22, 37, 52.
const ticks = (day) => {
  const out = [];
  for (let h = 0; h < 24; h++) for (const m of [7, 22, 37, 52]) out.push(new Date(`${day}T${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:00Z`));
  return out;
};
const count = (day, wf, opts) => ticks(day).filter((t) => workflowsFor(t, opts).includes(wf));

test("London time follows GMT in winter and BST in summer", () => {
  assert.deepEqual(londonParts(at("2026-12-21T08:07:00Z")).hhmm, 8 * 60 + 7);
  assert.deepEqual(londonParts(at("2026-07-05T07:07:00Z")).hhmm, 8 * 60 + 7);
});

test("daily once a day at 08:07 London, winter and summer", () => {
  for (const [day, utc] of [["2026-12-21", "08:07"], ["2026-07-06", "07:07"]]) {
    const runs = count(day, "daily.yml");
    assert.equal(runs.length, 1);
    assert.equal(runs[0].toISOString().slice(11, 16), utc);
  }
});

test("prices.yml is not dispatched while the live price refresh is off", () => {
  assert.equal(PRICES_ENABLED, false);
  assert.equal(count("2026-12-21", "prices.yml").length, 0);
  assert.equal(count("2026-07-06", "prices.yml").length, 0);
});

test("when turned back on: prices every tick from 10:07 to 22:22 London only", () => {
  const on = { prices: true };
  const runs = count("2026-12-21", "prices.yml", on);
  assert.equal(runs.length, 50); // 10:07 .. 22:22 is 50 quarter hours
  assert.equal(runs[0].toISOString().slice(11, 16), "10:07");
  assert.equal(runs.at(-1).toISOString().slice(11, 16), "22:22");
  const summer = count("2026-07-06", "prices.yml", on);
  assert.equal(summer[0].toISOString().slice(11, 16), "09:07"); // 10:07 BST
});

test("backfill every 2 hours: 12 a day at odd London hours :37", () => {
  for (const day of ["2026-12-21", "2026-07-06"]) {
    const runs = count(day, "backfill.yml");
    assert.equal(runs.length, 12);
    for (const t of runs) {
      const p = londonParts(t);
      assert.equal(p.hour % 2, 1);
      assert.equal(p.minute, 37);
    }
  }
  assert.ok(!workflowsFor(at("2026-12-21T08:07:00Z")).includes("backfill.yml")); // not with daily
});

test("retrain on Sunday night only, 22:07 and 23:07 London", () => {
  const sunday = count("2026-12-20", "retrain.yml").map((t) => londonParts(t));
  assert.deepEqual(sunday.map((p) => [p.weekday, p.hour, p.minute]), [[0, 22, 7], [0, 23, 7]]);
  assert.equal(count("2026-12-21", "retrain.yml").length, 0);
  const summer = count("2026-07-05", "retrain.yml").map((t) => t.toISOString().slice(11, 16));
  assert.deepEqual(summer, ["21:07", "22:07"]);
});

test("dispatch posts force=false with the token and logs GitHub errors", async () => {
  const calls = [];
  const fake = async (url, init) => {
    calls.push({ url, init });
    return url.includes("daily.yml")
      ? new Response(null, { status: 204 })
      : new Response('{"message":"Bad credentials"}', { status: 401 });
  };
  const env = { GITHUB_TOKEN: "t0ken", GITHUB_REPO: "owner/repo", GITHUB_REF: "main" };
  const logs = [];
  const orig = [console.log, console.error];
  console.log = (s) => logs.push(["log", s]);
  console.error = (s) => logs.push(["error", s]);
  try {
    // 08:07 London: daily (accepted) and, at 11:37, backfill (GitHub refuses the token).
    const res = [
      ...(await runTick(Date.parse("2026-12-21T08:07:00Z"), env, fake)),
      ...(await runTick(Date.parse("2026-12-21T11:37:00Z"), env, fake)),
    ];
    assert.deepEqual(res.map((r) => [r.workflow, r.ok, r.status]), [["daily.yml", true, 204], ["backfill.yml", false, 401]]);
  } finally {
    [console.log, console.error] = orig;
  }
  assert.equal(calls[0].url, "https://api.github.com/repos/owner/repo/actions/workflows/daily.yml/dispatches");
  assert.equal(calls[0].init.headers.Authorization, "Bearer t0ken");
  assert.deepEqual(JSON.parse(calls[0].init.body), { ref: "main", inputs: { force: "false" } });
  assert.equal(logs[0][0], "log");
  assert.equal(JSON.parse(logs[0][1]).event, "dispatch");
  assert.equal(logs[1][0], "error");
  assert.match(logs[1][1], /github_error.*Bad credentials/);
  assert.ok(!logs.some(([, s]) => s.includes("t0ken")), "the token is never logged");
});

test("missing token: nothing sent, error logged", async () => {
  const errors = [];
  const orig = console.error;
  console.error = (s) => errors.push(s);
  let called = false;
  try {
    const res = await runTick(Date.parse("2026-12-21T08:07:00Z"), { GITHUB_REPO: "o/r" }, async () => {
      called = true;
    });
    assert.equal(res[0].ok, false);
  } finally {
    console.error = orig;
  }
  assert.equal(called, false);
  assert.match(errors[0], /GITHUB_TOKEN secret is not set/);
});
