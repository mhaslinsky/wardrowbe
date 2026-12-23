#!/usr/bin/env node
import { appendFileSync, closeSync, mkdirSync, openSync, readFileSync, writeFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { homedir } from "node:os";
import { join } from "node:path";
import { run, type Runner } from "./run.mts";

const triesBeforeAlert = 3;

type State = { commit: string; failures: number; alerted: boolean };
export type Parts = {
  runner: Runner;
  deploy: () => number;
  alert: (commit: string) => void;
  read: () => State | undefined;
  write: (state: State) => void;
  log: (line: string) => void;
};

/** Brings dev to the tip of deploy/home. After three failures in a row it alerts once and leaves that commit alone. */
export function follow({ runner, deploy, alert, read, write, log }: Parts): number {
  function call(program: string, args: string[], options = {}) {
    const result = runner(program, args, options);
    if (result.status !== 0) throw new Error(`${program} ${args[0]} failed (exit ${result.status}).`);
    return result.stdout.trim();
  }
  const clean = (commit: string): State => ({ commit, failures: 0, alerted: false });
  // Failures to look are counted under "", apart from failures to deploy a commit.
  let state = read() ?? clean("");
  let target = "";
  try {
    const tip = call("git", ["ls-remote", "origin", "refs/heads/deploy/home"]).split("\t")[0];
    if (!/^[a-f0-9]{40}$/.test(tip)) throw new Error("origin has no deploy/home.");
    // Read without the deploy lock, so a check never gets in the way of a release.
    const current = call("ssh", ["wardrobe-ct", "cat /opt/wardrowbe-deploy/dev-sha 2>/dev/null || true"]);
    if (current === tip) {
      if (state.failures) write(clean(tip));
      return 0;
    }
    target = tip;
    if (state.commit !== tip) state = clean(tip);
    if (state.failures < triesBeforeAlert) {
      log(`updating dev from ${current || "nothing"} to ${tip}`);
      call("git", ["fetch", "--quiet", "origin", "deploy/home"], { showErrors: true });
      call("git", ["checkout", "--quiet", "--detach", tip], { showErrors: true });
      const status = deploy();
      if (status !== 0) throw new Error(`deploy.mts dev failed (exit ${status}).`);
      write(clean(tip));
      log(`dev runs ${tip}`);
      return 0;
    }
  } catch (error) {
    if (state.commit !== target) state = clean(target);
    state = { ...state, failures: state.failures + 1 };
    write(state);
    log(`FAILED ${state.failures}: ${error instanceof Error ? error.message : error}`);
  }
  if (state.failures >= triesBeforeAlert && !state.alerted) {
    alert(target);
    write({ ...state, alerted: true });
    log("alert sent");
  }
  return 1;
}

if (import.meta.main) {
  const directory = join(homedir(), ".local", "state", "wardrowbe-dev-follow");
  const [stateFile, logFile, alertFile] = ["state.json", "log.txt", "alert.md"].map(name => join(directory, name));
  mkdirSync(directory, { recursive: true });
  const log = (line: string) => appendFileSync(logFile, `${new Date().toISOString()} ${line}\n`);
  try {
    process.exitCode = follow({
      runner: run,
      log,
      read: () => {
        try {
          return JSON.parse(readFileSync(stateFile, "utf8"));
        } catch {
          return undefined;
        }
      },
      write: state => writeFileSync(stateFile, JSON.stringify(state)),
      deploy: () => {
        const output = openSync(logFile, "a");
        try {
          // A new process, because the checkout may have brought a newer deploy script.
          const script = join(import.meta.dirname, "deploy.mts");
          return spawnSync(process.execPath, [script, "dev", "--if-changed"], { stdio: ["ignore", output, output] }).status ?? 1;
        } finally {
          closeSync(output);
        }
      },
      alert: commit => {
        const target = commit ? `to ${commit.slice(0, 8)} ` : "";
        writeFileSync(alertFile, `The wardrobe dev site could not update ${target}after ${triesBeforeAlert} tries. The main site is not affected.\n\nLog: ${logFile}\n`);
        const sent = run("cmd", ["/d", "/c", "cairn.cmd", "ask", "post", "--crew", "wardrobe-orch",
          "--title", "Wardrobe dev site is not updating", "--body-file", alertFile]);
        if (sent.status !== 0) throw new Error(`The alert was not sent (exit ${sent.status}).`);
      },
    });
  } catch (error) {
    log(`FAILED: ${error instanceof Error ? error.message : error}`);
    process.exitCode = 1;
  }
}
