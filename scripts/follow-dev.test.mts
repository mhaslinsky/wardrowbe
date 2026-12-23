import assert from "node:assert/strict";
import { test } from "node:test";
import { follow, type Parts } from "./follow-dev.mts";

const tip = "a".repeat(40);
const next = "b".repeat(40);

function fake() {
  const host = { tip, dev: next, reachable: true, deployStatus: 0, alertWorks: true };
  const seen = { deploys: 0, alerts: [] as string[], calls: [] as string[], log: [] as string[] };
  let state: ReturnType<Parts["read"]>;
  const check = () => follow({
    runner: (program, args) => {
      seen.calls.push(`${program} ${args.join(" ")}`);
      if (program === "ssh") return { status: host.reachable ? 0 : 255, stdout: host.dev };
      return { status: 0, stdout: args[0] === "ls-remote" && host.tip ? `${host.tip}\trefs/heads/deploy/home` : "" };
    },
    deploy: () => {
      seen.deploys += 1;
      if (host.deployStatus === 0) host.dev = host.tip;
      return host.deployStatus;
    },
    alert: commit => {
      if (!host.alertWorks) throw new Error("no alert");
      seen.alerts.push(commit);
    },
    read: () => state,
    write: value => { state = value; },
    log: line => seen.log.push(line),
  });
  return { host, seen, check };
}

test("deploys a new tip from its own checkout, then only looks", () => {
  const { seen, check } = fake();
  assert.equal(check(), 0);
  assert.ok(seen.calls.includes(`git checkout --quiet --detach ${tip}`));
  const callsBefore = seen.calls.length;
  assert.equal(check(), 0);
  assert.equal(seen.deploys, 1);
  assert.equal(seen.calls.length - callsBefore, 2);
});

test("a commit that keeps failing is tried three times and alerted once; the next commit is tried again", () => {
  const { host, seen, check } = fake();
  host.deployStatus = 1;
  assert.deepEqual([check(), check(), check(), check(), check()], [1, 1, 1, 1, 1]);
  assert.equal(seen.deploys, 3);
  assert.deepEqual(seen.alerts, [tip]);
  Object.assign(host, { tip: next, dev: tip, deployStatus: 0 });
  assert.equal(check(), 0);
  assert.equal(seen.deploys, 4);
});

test("a host that cannot be read is a failure, alerted once, and never a deploy", () => {
  const { host, seen, check } = fake();
  host.reachable = false;
  for (let attempt = 0; attempt < 5; attempt += 1) assert.equal(check(), 1);
  assert.equal(seen.deploys, 0);
  assert.equal(seen.alerts.length, 1);
  host.reachable = true;
  assert.equal(check(), 0);
  assert.equal(seen.deploys, 1);
});

test("an unreachable host does not use up the tries of a commit", () => {
  const { host, seen, check } = fake();
  host.deployStatus = 1;
  check();
  host.reachable = false;
  check();
  check();
  Object.assign(host, { reachable: true, deployStatus: 0 });
  assert.equal(check(), 0);
  assert.equal(seen.deploys, 2);
  assert.deepEqual(seen.alerts, []);
});

test("a missing branch is a failure, and an alert that was not sent is sent at the next check", () => {
  const { host, seen, check } = fake();
  Object.assign(host, { tip: "", alertWorks: false });
  check();
  check();
  assert.throws(check, /no alert/);
  host.alertWorks = true;
  assert.equal(check(), 1);
  assert.equal(seen.alerts.length, 1);
});
