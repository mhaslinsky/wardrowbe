import assert from "node:assert/strict";
import { test } from "node:test";
import { release, releaseTag } from "./release.mts";
import type { Runner } from "./run.mts";

const head = "a".repeat(40);
const older = "b".repeat(40);
const evening = new Date("2026-12-24T03:00:00Z");

function fake({ tags = "", releases = "[]", base = head } = {}) {
  const calls: string[] = [];
  let notes = "";
  const runner: Runner = (program, args, options) => {
    calls.push(`${program} ${args.join(" ")}`);
    let stdout = "";
    if (args[0] === "rev-parse") stdout = head;
    if (args[0] === "merge-base") stdout = base;
    if (args[0] === "ls-remote") stdout = tags;
    if (args[0] === "log") stdout = `${head}\tWAR-2: second (#12)\n${older}\tWAR-1: first (#11)`;
    if (args[1] === "list") stdout = releases;
    if (args[1] === "create") notes = options!.input!;
    return { status: 0, stdout };
  };
  return { runner, calls, notes: () => notes };
}

test("the tag takes the Eastern date and counts up", () => {
  assert.equal(releaseTag([], evening), "v2026.12.23");
  assert.equal(releaseTag(["v2026.12.23", "v2026.12.23.3", "v2026.12.22"], evening), "v2026.12.23.4");
});

test("tags a commit and lists what merged since the last release", () => {
  const host = fake({ tags: `${older}\trefs/tags/v2026.12.22`, releases: '[{"tagName":"v2026.12.22"}]' });
  assert.match(release([head], host.runner, evening), /^Tag: v2026\.12\.23\nNext: deploy\.mts live --tag v2026\.12\.23$/);
  assert.equal(host.notes(), "- WAR-2: second (https://github.com/mhaslinsky/wardrowbe/pull/12)");
  assert.ok(host.calls.includes("git push --no-follow-tags origin refs/tags/v2026.12.23"));
});

test("refuses a commit off the branch or already released, and writes nothing on a dry run", () => {
  assert.throws(() => release([head], fake({ base: older }).runner), /not on origin\/deploy\/home/);
  const done = fake({ tags: `${head}\trefs/tags/v2026.12.22`, releases: '[{"tagName":"v2026.12.22"}]' });
  assert.throws(() => release([head], done.runner), /already released as v2026\.12\.22/);
  const dry = fake();
  release([head, "--dry-run"], dry.runner, evening);
  assert.ok(!dry.calls.some(call => / (tag -a|push|release create) /.test(call)));
});
