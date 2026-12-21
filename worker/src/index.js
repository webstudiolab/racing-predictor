// Cloudflare Worker: one cron trigger every 15 minutes; dispatches GitHub workflows (workflow_dispatch)
// with force=false, so the Python clock gates still decide whether each job does anything.
import { londonParts, workflowsFor } from "./schedule.js";

export async function dispatch(env, workflow, fetchImpl = fetch) {
  const url = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${workflow}/dispatches`;
  const res = await fetchImpl(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "racepred-scheduler",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: env.GITHUB_REF || "main", inputs: { force: "false" } }),
  });
  if (res.status === 204) return { workflow, ok: true, status: 204 };
  const body = (await res.text()).slice(0, 500);
  return { workflow, ok: false, status: res.status, error: body };
}

export async function runTick(scheduledTime, env, fetchImpl = fetch) {
  const when = new Date(scheduledTime);
  const london = londonParts(when);
  const stamp = `${String(london.hour).padStart(2, "0")}:${String(london.minute).padStart(2, "0")}`;
  const workflows = workflowsFor(when);
  if (!workflows.length) {
    console.log(JSON.stringify({ event: "tick", utc: when.toISOString(), london: stamp, dispatched: [] }));
    return [];
  }
  if (!env.GITHUB_TOKEN) {
    console.error(JSON.stringify({ event: "error", error: "GITHUB_TOKEN secret is not set", workflows }));
    return workflows.map((workflow) => ({ workflow, ok: false, status: 0, error: "GITHUB_TOKEN missing" }));
  }
  const results = [];
  for (const wf of workflows) {
    let r;
    try {
      r = await dispatch(env, wf, fetchImpl);
    } catch (e) {
      r = { workflow: wf, ok: false, status: 0, error: String(e) };
    }
    const line = JSON.stringify({ event: r.ok ? "dispatch" : "github_error", utc: when.toISOString(), london: stamp, ...r });
    if (r.ok) console.log(line);
    else console.error(line);
    results.push(r);
  }
  return results;
}

export default {
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(runTick(controller.scheduledTime, env));
  },
  async fetch() {
    return new Response("racepred scheduler: cron only\n", { status: 404 });
  },
};
