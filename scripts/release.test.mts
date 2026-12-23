import assert from "node:assert/strict";
import { test } from "node:test";
import { release, releaseTag } from "./release.mts";
import type { Runner } from "./run.mts";

const head = "a".repeat(40);
const older = "b".repeat(40);
const oldest = "c".repeat(40);
const evening = new Date("2026-12-24T03:00:00Z");

function fake({ tags = "", base = head, pushFails = false, log = `${head}\tWAR-2: second, after #9 (#12)\n${older}\tWAR-1: first (#11)` } = {}) {
  const calls: string[] = [];
  let message = "";
  let shownErrors = false;
  const runner: Runner = (program, args, options) => {
    calls.push(`${program} ${args.join(" ")}`);
    let stdout = "";
    if (args[0] === "rev-parse") stdout = head;
    if (args[0] === "merge-base") stdout = base;
    if (args[0] === "ls-remote") stdout = tags;
    if (args[0] === "log") stdout = log;
    if (args[0] === "tag" && args[1] === "-a") message = options!.input!;
    if (args[0] === "push") shownErrors = options?.showErrors === true;
    return { status: args[0] === "push" && pushFails ? 1 : 0, stdout };
  };
  return { runner, calls, message: () => message, shownErrors: () => shownErrors };
}

test("the tag takes the Eastern date and counts up", () => {
  assert.equal(releaseTag([], evening), "v2026.12.23");
  assert.equal(releaseTag(["v2026.12.23", "v2026.12.23.3", "v2026.12.22"], evening), "v2026.12.23.4");
});

test("tags a commit with what merged since the last release, and pushes only that tag", () => {
  const host = fake({ tags: `${oldest}\trefs/tags/v2026.12.22\n${older}\trefs/tags/v2026.12.22.1^{}` });
  assert.match(release([head], host.runner, evening), /^Tag: v2026\.12\.23\nNext: deploy\.mts live --tag v2026\.12\.23$/);
  assert.equal(host.message(), "Release v2026.12.23\n\n- WAR-2: second, after 9 (https://github.com/mhaslinsky/wardrowbe/pull/12)\n");
  assert.deepEqual(host.calls.filter(call => call.startsWith("git push")), ["git push --no-follow-tags origin refs/tags/v2026.12.23"]);
  assert.ok(host.calls.every(call => call.startsWith("git ")));
});

test("without an earlier tag the notes say that older changes are left out", () => {
  const log = Array.from({ length: 201 }, (_, index) => `${index}\tchange ${index} (#${index + 1})`).join("\n");
  const host = fake({ log });
  release([head], host.runner, evening);
  assert.match(host.message(), /change 199 [^\n]*\n\nOlder changes are left out\.\n$/);
  assert.doesNotMatch(host.message(), /change 200 /);
});

test("a failed push removes the local tag and shows why", () => {
  const host = fake({ pushFails: true });
  assert.throws(() => release([head], host.runner, evening), /git push failed/);
  assert.equal(host.calls.at(-1), "git tag -d v2026.12.23");
  assert.ok(host.shownErrors());
});

test("refuses a commit off the branch or already released, and writes nothing on a dry run", () => {
  assert.throws(() => release([head], fake({ base: older }).runner), /not on origin\/deploy\/home/);
  const done = fake({ tags: `${head}\trefs/tags/v2026.12.22` });
  assert.throws(() => release([head], done.runner), /already released as v2026\.12\.22/);
  const dry = fake();
  assert.match(release([head, "--dry-run"], dry.runner, evening), /WAR-1: first/);
  assert.ok(!dry.calls.some(call => / (tag|push) /.test(call)));
});
