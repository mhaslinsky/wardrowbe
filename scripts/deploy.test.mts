import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { deploy, parseArgs } from "./deploy.mts";
import { copySignInMaps, devSettings, signInTemplate } from "./dev-site.mts";
import type { Runner } from "./run.mts";

const commit = "a".repeat(40);
const template = readFileSync(new URL("../nginx/templates/default.conf.template", import.meta.url), "utf8")
  .replaceAll("\r", "");

type World = {
  free?: number; lockHeld?: boolean; heads?: string; wrongLabel?: boolean; noTag?: boolean;
  filesChanged?: boolean; baseImage?: boolean; healthFails?: number; liveChanges?: boolean; images?: string;
};

function fake(world: World = {}) {
  const scripts: string[] = [];
  const calls: string[] = [];
  const built = new Set<string>();
  let healthFailures = world.healthFails ?? 0;
  let snapshots = 0;
  const runner: Runner = (program, args, options) => {
    const line = `${program} ${args.join(" ")}`;
    calls.push(line);
    const ok = (stdout = "") => ({ status: 0, stdout });
    const fail = { status: 1, stdout: "" };
    if (program === "git") {
      if (args.includes("ls-remote")) return ok(world.noTag ? "" : `${commit}\trefs/tags/v2026.12.23`);
      if (args.includes("rev-parse")) return ok(commit);
      if (args.includes("diff")) return world.filesChanged ? fail : ok();
      if (args.includes("show")) return ok(line.endsWith(".template") ? template : "events {}");
      return ok();
    }
    if (program === "wsl") return ok();
    const script = options?.input ?? args[1];
    scripts.push(script);
    if (/docker build .* -t /.test(script)) built.add(/-t (\S+)/.exec(script)![1]);
    if (script.includes("docker load")) built.add(`wardrowbe-home:frontend-${commit.slice(0, 12)}`);
    if (script.includes("mkdir /opt/wardrowbe-deploy/lock")) return world.lockHeld ? fail : ok();
    if (script.includes("df -Pk")) return ok(String((world.free ?? 20) * 1024 ** 2));
    if (script.includes("index .Config.Labels")) {
      const image = /(wardrowbe-home:\S+)/.exec(script)![1];
      if (image.endsWith("backend-full")) return ok(world.baseImage === false ? "" : commit);
      return ok(built.has(image) ? (world.wrongLabel ? "b".repeat(40) : commit) : "");
    }
    if (script.includes("{{.Name}} {{.Id}}")) return ok(world.liveChanges && snapshots++ ? "changed" : "same");
    if (script.includes("alembic_version")) return ok("rev1");
    if (script.includes(" heads")) return ok(`${world.heads ?? "rev1"} (head)`);
    if (script.includes("docker image ls")) return ok(world.images ?? "");
    if (script.includes("docker ps -aq")) return ok("sha256:live\nsha256:before");
    if (script.includes("answers()") && healthFailures-- > 0) return fail;
    return ok();
  };
  return { runner, scripts, calls, output: [] as string[] };
}

function start(args: string[], world: World = {}) {
  const host = fake(world);
  const go = () => deploy(args, { runner: host.runner, log: line => host.output.push(line) });
  return { ...host, go, all: () => host.scripts.join("\n") };
}

const live = ["live", "--tag", "v2026.12.23"];

test("arguments", () => {
  assert.deepEqual(parseArgs(["dev", "--refresh-data", "--if-changed"]),
    { mode: "dev", fullBuild: false, dryRun: false, ifChanged: true, refreshData: true });
  assert.deepEqual(parseArgs([...live, "--allow-migration", "--full-build"]),
    { mode: "live", fullBuild: true, dryRun: false, tag: "v2026.12.23", allowMigration: true });
  for (const bad of [[], ["prod"], ["dev", "--tag", "v2026.12.23"], ["dev", "--if-changed", "--if-changed"],
    ["dev", "--allow-migration"], ["live"], ["live", "--tag"], ["live", "--tag", "v1.2.3"], [...live, "--refresh-data"]]) {
    assert.throws(() => parseArgs(bad), Error, bad.join(" "));
  }
});

test("refusals stop before anything starts", () => {
  const cases: [string[], World, RegExp][] = [
    [["dev"], { free: 1 }, /Not enough disk/],
    [["dev"], { lockHeld: true }, /lock/],
    [["dev"], { filesChanged: true }, /full build \(its build files changed\)/],
    [["dev"], { baseImage: false }, /full build \(no wardrowbe-home:backend-full/],
    [["dev"], { wrongLabel: true }, /is not labelled/],
    [live, { noTag: true }, /is not on origin/],
    [live, { heads: "rev2" }, /holds a migration \(rev1 to rev2\)/],
    [live, { wrongLabel: true }, /is not labelled/],
  ];
  for (const [args, world, message] of cases) {
    const host = start(args, world);
    assert.throws(host.go, message);
    assert.doesNotMatch(host.all(), /compose.* up |pg_dump/, String(message));
    assert.equal(host.all().includes("rmdir /opt/wardrowbe-deploy/lock"), !world.lockHeld && !world.noTag);
  }
});

test("a full build is allowed by its flag", () => {
  const host = start(["dev", "--full-build"], { filesChanged: true });
  host.go();
  assert.match(host.all(), /docker build -t wardrowbe-home:backend-a{12} -t wardrowbe-home:backend-full/);
});

test("a dev deploy only reads live", () => {
  const host = start(["dev", "--refresh-data"]);
  host.go();
  const liveName = /wardrobe_(backend|worker|image_worker|frontend|nginx|postgres|redis)\b|wardrowbe_\w+|\/opt\/wardrowbe\/|wardrowbe-home:(backend|frontend)(?![-:\w])/;
  const named = host.all().split("\n").filter(line => liveName.test(line) && !line.includes("docker image inspect -f '{{.Id}}'"));
  assert.ok(named.length >= 3);
  for (const line of named) {
    assert.match(line, /docker container inspect |pg_dump |-v wardrowbe_uploads_data:\/live:ro |for name in |^awk .* \/opt\/wardrowbe\/local-patches\/\S+ > \/opt\/wardrowbe-deploy\//);
  }
  assert.doesNotMatch(host.all(), /docker (tag|restart|stop|rm) /);
  assert.ok(host.output.includes("live containers untouched"));
  assert.match(host.all(), /--single-transaction/);
  assert.match(host.all(), /DELETE FROM public\.notification_settings;[\s\S]*DELETE FROM public\.personal_access_tokens;/);
  assert.match(host.all(), /echo a{40} > \/opt\/wardrowbe-deploy\/dev-sha/);
});

test("a changed live container fails the dev deploy", () => {
  assert.throws(start(["dev"], { liveChanges: true }).go, /Live containers changed/);
});

test("--if-changed leaves a current dev site alone", () => {
  const host = start(["dev", "--if-changed"]);
  const inner = host.runner;
  deploy(["dev", "--if-changed"], {
    log: line => host.output.push(line),
    runner: (program, args, options) => options?.input?.includes("dev-sha") ? { status: 0, stdout: commit } : inner(program, args, options),
  });
  assert.deepEqual(host.output, [`dev already runs ${commit}`]);
  assert.doesNotMatch(host.all(), /docker/);
});

test("live dumps, switches and checks in that order", () => {
  const host = start(live);
  host.go();
  const all = host.all();
  const order = ["backend-previous", "pg_dump", "wardrowbe-home:backend\n", "up -d --no-deps --no-build", "answers()"]
    .map(step => all.indexOf(step));
  assert.deepEqual(order, [...order].sort((first, second) => first - second));
  assert.ok(order.every(position => position >= 0));
  assert.doesNotMatch(all, /alembic upgrade|docker compose.* down/);
});

test("live goes back when the site does not answer", () => {
  const host = start(live, { healthFails: 1 });
  assert.throws(host.go, /health check failed.*The old version answers again/);
  assert.match(host.scripts.at(-2)!, /docker tag wardrowbe-home:backend-previous wardrowbe-home:backend\n[\s\S]*up -d[\s\S]*answers/);
  assert.throws(start(live, { healthFails: 2 }).go, /going back \(the site may be down; the dump is/);
});

test("an allowed migration runs on the new image before the switch", () => {
  const host = start([...live, "--allow-migration"], { heads: "rev2" });
  host.go();
  assert.ok(host.all().indexOf("alembic upgrade head") > host.all().indexOf("pg_dump"));
  assert.ok(host.all().indexOf("alembic upgrade head") < host.all().indexOf("up -d --no-deps --no-build"));
});

test("only unused images that the script built are removed", () => {
  const images = [
    "wardrowbe-home:backend-111111111111 sha256:old",
    "wardrowbe-home:backend-222222222222 sha256:live",
    "wardrowbe-home:frontend-333333333333 sha256:before",
    "wardrowbe-home:backend-full sha256:base",
    "wardrowbe-home:backend-new-look sha256:hand",
  ].join("\n");
  const host = start(live, { images });
  host.go();
  assert.deepEqual(host.scripts.filter(script => script.includes("docker rmi")),
    ["set -eu\ndocker rmi wardrowbe-home:backend-111111111111\n"]);
});

test("the dev env is a fixed list with no key in it", () => {
  assert.deepEqual(Object.keys(devSettings("http://dev")).sort(), [
    "AI_INTERNAL_ENABLED", "AI_TEXT_ENABLED", "AI_VISION_ENABLED", "APP_URL", "BACKEND_URL", "BG_REMOVAL_PROVIDER",
    "NEXTAUTH_URL", "REDIS_URL", "STORAGE_PATH", "STUDIO_DISABLED", "TRUSTED_PROXY_COUNT",
  ]);
  const host = start(["dev"]);
  host.go();
  assert.doesNotMatch(host.all(), /(API_KEY|FAL_KEY|SMTP_|NTFY_|OPENROUTER|HA_TOKEN|POSTHOG)/);
});

test("secrets are made on the host and never reach output", () => {
  const host = start(["dev", "--refresh-data", "--dry-run"]);
  host.go();
  const output = host.output.join("\n");
  // Every secret line writes a value generated there, never a literal.
  for (const [, value] of output.matchAll(/(?:SECRET\w*|PASSWORD)=([^"\n]*)/g)) assert.match(value, /^\$/);
  assert.match(output, /umask 077/);
  assert.equal(host.calls.filter(call => /^(ssh|wsl) /.test(call)).length, 0);
});

test("the sign-in headers reach every proxied location", () => {
  const result = signInTemplate(template);
  const locations = result.split("location ").slice(1);
  assert.ok(locations.length >= 4);
  for (const location of locations) {
    assert.match(location, /Remote-User \$fa_user;[\s\S]*Remote-Email \$fa_email;[\s\S]*Remote-Name \$fa_name;/);
    assert.match(location, /X-Forward-Auth-Secret "\$\{FORWARD_AUTH_SECRET\}";/);
  }
  const rules = "allow 10.0.0.206;\n    allow 172.16.0.0/12;\n    allow 127.0.0.1;\n    deny all;";
  assert.ok(result.indexOf(rules) > 0 && result.indexOf(rules) < result.indexOf("location "));
  assert.doesNotMatch(result, /\$\{(BACKEND|NGINX)_/);
});

test("only live's three maps are copied, and nothing is printed", () => {
  const directory = mkdtempSync(join(tmpdir(), "wardrowbe-maps-")).replaceAll("\\", "/");
  const block = (name: string) => `map $http_cf_access_authenticated_user_email $${name} {\n    default "";\n}\n`;
  const server = 'server {\n    proxy_set_header X-Forward-Auth-Secret "hidden";\n}\n';
  const copy = (content: string) => {
    writeFileSync(`${directory}/live`, content);
    rmSync(`${directory}/maps`, { force: true });
    return spawnSync("sh", ["-c", `set -eu\n${copySignInMaps(`${directory}/live`, `${directory}/maps`)}`], { encoding: "utf8" });
  };
  const maps = block("fa_user") + block("fa_email") + block("fa_name");
  try {
    const result = copy(maps + server);
    assert.deepEqual([result.status, result.stdout, result.stderr], [0, "", ""]);
    assert.equal(readFileSync(`${directory}/maps`, "utf8"), maps);
    for (const bad of [block("fa_user") + block("fa_email") + server, maps + block("extra"),
      block("fa_user") + block("fa_email") + 'map $a $fa_name {\n    proxy_set_header X-Forward-Auth-Secret "hidden";\n}\n',
      block("fa_user") + block("fa_email") + "map $a $fa_name {\n" + server.replace("}\n", "")]) {
      assert.notEqual(copy(bad).status, 0);
      assert.ok(!existsSync(`${directory}/maps`));
    }
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

test("a hand-labelled base with a short commit is accepted", () => {
  const host = start(["dev"]);
  deploy(["dev"], { log: () => {}, runner: (program, args, options) =>
    options?.input?.includes("backend-full 2>") ? { status: 0, stdout: "a4013ab7" } : host.runner(program, args, options) });
  assert.match(host.all(), /Dockerfile\.thin/);
});
