#!/usr/bin/env node
import { run, type RunOptions, type Runner } from "./run.mts";

const repo = "mhaslinsky/wardrowbe";
const branch = "deploy/home";
const releaseName = /^v20\d{2}\.\d{2}\.\d{2}(\.\d+)?$/;
const listedWithoutTag = 200;

export function releaseTag(tags: string[], now: Date): string {
  const eastern = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(now);
  const prefix = `v${eastern.replaceAll("-", ".")}`;
  const used = tags.filter(tag => tag === prefix || tag.startsWith(`${prefix}.`))
    .map(tag => Number(tag.slice(prefix.length + 1) || 1));
  return used.length ? `${prefix}.${Math.max(...used) + 1}` : prefix;
}

export function release(args: string[], runner: Runner = run, now = new Date()): string {
  const [revision, flag] = args;
  if (!revision || revision.startsWith("-") || args.length > 2 || (flag && flag !== "--dry-run")) {
    throw new Error("Usage: release.mts <sha> [--dry-run]");
  }
  function git(argv: string[], options: RunOptions = {}) {
    const result = runner("git", argv, options);
    if (result.status !== 0) throw new Error(`git ${argv[0]} failed (exit ${result.status}).`);
    return result.stdout.trim();
  }
  const remoteBranch = `refs/remotes/origin/${branch}`;

  git(["fetch", "--quiet", "origin", `+refs/heads/${branch}:${remoteBranch}`]);
  const commit = git(["rev-parse", "--verify", "--end-of-options", `${revision}^{commit}`]);
  if (git(["merge-base", commit, remoteBranch]) !== commit) throw new Error(`${revision} is not on origin/${branch}.`);

  // Peeled rows come after their tag object, so the commit wins.
  const tags = new Map(git(["ls-remote", "--tags", "origin", "refs/tags/v20*"]).split("\n").filter(Boolean)
    .map(row => row.split("\t"))
    .map(([object, ref]) => [ref.replace("refs/tags/", "").replace("^{}", ""), object]));
  const tagged = new Map([...tags].filter(([name]) => releaseName.test(name)).map(([name, object]) => [object, name]));
  const released = tagged.get(commit);
  if (released) throw new Error(`${revision} is already released as ${released}.`);
  const tag = releaseTag([...tags.keys()], now);

  const history = git(["log", "--first-parent", "--format=%H%x09%s", commit]).split("\n").map(row => row.split("\t"));
  const previous = history.findIndex(([sha]) => tagged.has(sha));
  const merged = history.slice(0, previous < 0 ? listedWithoutTag : previous)
    .map(([, subject]) => subject).filter(subject => / \(#\d+\)$/.test(subject));
  // The full PR address, because a bare number would link upstream's in a fork.
  const lines = merged.map(subject => {
    const [, title, number] = /^(.*) \(#(\d+)\)$/.exec(subject)!;
    return `- ${title.replace(/#(?=\d)/g, "")} (https://github.com/${repo}/pull/${number})`;
  });
  const leftOut = previous < 0 && history.length > listedWithoutTag ? "\n\nOlder changes are left out." : "";
  const notes = `${lines.join("\n") || "No merged PRs."}${leftOut}`;
  const next = `Next: deploy.mts live --tag ${tag}`;
  if (flag === "--dry-run") return `Tag: ${tag}\n\n${notes}\n\n${next}`;

  git(["tag", "-a", "--no-sign", "--cleanup=verbatim", "-F", "-", tag, commit], { input: `Release ${tag}\n\n${notes}\n` });
  try {
    git(["push", "--no-follow-tags", "origin", `refs/tags/${tag}`], { showErrors: true });
  } catch (error) {
    // Left behind, the local tag would make the retry fail on its name.
    git(["tag", "-d", tag]);
    throw error;
  }
  return `Tag: ${tag}\n${next}`;
}

if (import.meta.main) {
  try {
    console.log(release(process.argv.slice(2)));
  } catch (error) {
    console.error(error instanceof Error ? error.message : error);
    process.exitCode = 1;
  }
}
