#!/usr/bin/env node
import { appendFileSync, closeSync, mkdirSync, openSync, readFileSync, writeFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { homedir } from "node:os";
import { join } from "node:path";
import { run, type Runner } from "./run.mts";

const triesBeforeAlert = 3;

type Count = { failures: number; alerted: boolean };
// Failed looks are counted apart, so an outage never gives a failing commit new tries.
type State = { look: Count; deploy: Count & { commit: string } };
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
  const clean = () => ({ failures: 0, alerted: false });
  const state = read() ?? { look: clean(), deploy: { ...clean(), commit: "" } };

  function call(program: string, args: string[], options = {}) {
    const result = runner(program, args, options);
    if (result.status !== 0) throw new Error(`${program} ${args[0]} failed (exit ${result.status}).`);
    return result.stdout.trim();
  }
  function failed(kind: "look" | "deploy", error: unknown) {
    state[kind].failures += 1;
    write(state);
    log(`FAILED ${kind} ${state[kind].failures}: ${error instanceof Error ? error.message : error}`);
  }
  function alertOnce(kind: "look" | "deploy") {
    if (state[kind].alerted) return;
    alert(kind === "deploy" ? state.deploy.commit : "");
    state[kind].alerted = true;
    write(state);
    log("alert sent");
  }

  let tip: string;
  let current: string;
  try {
    tip = call("git", ["ls-remote", "origin", "refs/heads/deploy/home"]).split("\t")[0];
    if (!/^[a-f0-9]{40}$/.test(tip)) throw new Error("origin has no deploy/home.");
    // Read without the deploy lock, so a check never gets in the way of a release.
    current = call("ssh", ["wardrobe-ct", "cat /opt/wardrowbe-deploy/dev-sha 2>/dev/null || true"]);
  } catch (error) {
    failed("look", error);
    if (state.look.failures >= triesBeforeAlert) alertOnce("look");
    return 1;
  }
  if (state.look.failures) {
    state.look = clean();
    write(state);
  }
  // Dev has the commit, but its run ended with an error, such as a changed live container.
  // Told before a newer commit takes over the record.
  if (state.deploy.failures && current === state.deploy.commit) alertOnce("deploy");
  if (state.deploy.commit !== tip) state.deploy = { ...clean(), commit: tip };
  if (current === tip) return 0;
  if (state.deploy.failures < triesBeforeAlert) {
    try {
      log(`updating dev from ${current || "nothing"} to ${tip}`);
      call("git", ["fetch", "--quiet", "origin", "deploy/home"], { showErrors: true });
      call("git", ["checkout", "--quiet", "--detach", tip], { showErrors: true });
      const status = deploy();
      if (status !== 0) throw new Error(`deploy.mts dev failed (exit ${status}).`);
      state.deploy = { ...clean(), commit: tip };
      write(state);
      log(`dev runs ${tip}`);
      return 0;
    } catch (error) {
      failed("deploy", error);
    }
  }
  if (state.deploy.failures >= triesBeforeAlert) alertOnce("deploy");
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
        const problem = commit ? `The update of the wardrobe dev site to ${commit.slice(0, 8)} ended with an error.` : "The dev site's server or GitHub could not be reached.";
        writeFileSync(alertFile, `${problem} The log says why, and whether the main site was touched.\n\nLog: ${logFile}\n`);
        const sent = run("cmd", ["/d", "/c", "cairn.cmd", "ask", "post", "--crew", "wardrobe-orch",
          "--title", "Wardrobe dev site: update problem", "--body-file", alertFile]);
        if (sent.status !== 0) throw new Error(`The alert was not sent (exit ${sent.status}).`);
      },
    });
  } catch (error) {
    log(`FAILED: ${error instanceof Error ? error.message : error}`);
    process.exitCode = 1;
  }
}
