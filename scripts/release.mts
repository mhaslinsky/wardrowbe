#!/usr/bin/env node
import { run, type Runner } from "./run.mts";

const repo = "mhaslinsky/wardrowbe";
const branch = "deploy/home";
const releaseName = /^v20\d{2}\.\d{2}\.\d{2}(\.\d+)?$/;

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
  function call(program: string, argv: string[], input?: string) {
    const result = runner(program, argv, { input });
    if (result.status !== 0) throw new Error(`${program} ${argv.slice(0, 2).join(" ")} failed (exit ${result.status}).`);
    return result.stdout.trim();
  }
  const git = (...argv: string[]) => call("git", argv);

  git("fetch", "--quiet", "origin", branch);
  const commit = git("rev-parse", "--verify", "--end-of-options", `${revision}^{commit}`);
  if (git("merge-base", commit, "FETCH_HEAD") !== commit) throw new Error(`${revision} is not on origin/${branch}.`);

  // Peeled rows come after their tag object, so the commit wins.
  const tags = new Map(git("ls-remote", "--tags", "origin", "refs/tags/v20*").split("\n").filter(Boolean)
    .map(row => row.split("\t"))
    .map(([object, ref]) => [ref.replace("refs/tags/", "").replace("^{}", ""), object]));
  const releases: { tagName: string }[] = JSON.parse(
    call("gh", ["release", "list", "--repo", repo, "--limit", "200", "--json", "tagName"]));
  const atCommit = [...tags].filter(([tag, object]) => releaseName.test(tag) && object === commit).map(([tag]) => tag);
  const released = atCommit.find(tag => releases.some(({ tagName }) => tagName === tag));
  if (released) throw new Error(`${revision} is already released as ${released}.`);
  const tag = atCommit[0] ?? releaseTag([...tags.keys()], now);

  const tagged = new Set([...tags].filter(([name]) => releaseName.test(name)).map(([, object]) => object));
  const history = git("log", "--first-parent", "--max-count=200", "--format=%H%x09%s", commit).split("\n")
    .map(row => row.split("\t"));
  const previous = history.findIndex(([sha], index) => index > 0 && tagged.has(sha));
  const merged = history.slice(0, previous < 0 ? history.length : previous)
    .map(([, subject]) => subject).filter(subject => / \(#\d+\)$/.test(subject));
  // The full PR address, because a bare number would link upstream's in a fork.
  const notes = merged.length
    ? merged.map(subject => `- ${subject.replace(/\(#(\d+)\)$/, `(https://github.com/${repo}/pull/$1)`)}`).join("\n")
    : "No merged PRs.";
  const next = `Next: deploy.mts live --tag ${tag}`;
  if (flag === "--dry-run") return `Tag: ${tag}\n\n${notes}\n\n${next}`;

  if (!atCommit.length) {
    git("tag", "-a", "--no-sign", "-m", `Release ${tag}`, tag, commit);
    git("push", "--no-follow-tags", "origin", `refs/tags/${tag}`);
  }
  call("gh", ["release", "create", tag, "--repo", repo, "--verify-tag", "--title", tag, "--notes-file", "-"], notes);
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
