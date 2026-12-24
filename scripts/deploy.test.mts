import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { deploy, parseArgs } from "./deploy.mts";
import { copySignInMaps, createSecrets, devDirectory, devSettings, signInTemplate } from "./dev-site.mts";
import type { Runner } from "./run.mts";

const commit = "a".repeat(40);
const template = readFileSync(new URL("../nginx/templates/default.conf.template", import.meta.url), "utf8")
  .replaceAll("\r", "");

type World = {
  free?: number; lockHeld?: boolean; heads?: string; wrongLabel?: boolean; noTag?: boolean;
  filesChanged?: boolean; baseImage?: boolean; healthFails?: number; liveChanges?: boolean; images?: string;
  migrationFails?: boolean; after?: string; previousHead?: string; uploads?: number; devUploads?: number; lockStuck?: boolean; recorded?: string;
  migrationLost?: "exit 255" | "killed"; previousUnreadable?: boolean; movedDuringDump?: boolean;
};

function fake(world: World = {}) {
  const scripts: string[] = [];
  const calls: string[] = [];
  const built = new Set<string>();
  let healthFailures = world.healthFails ?? 0;
  let snapshots = 0;
  let broken = false;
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
    if (script.startsWith("set -eu\ncat /opt/wardrowbe-deploy/pre-migration-dump")) return ok(world.recorded ?? "");
    if (script.includes("du -sk")) {
      return ok(String((script.includes("wardrobe_dev_uploads") ? world.devUploads ?? 0 : world.uploads ?? 1) * 1024 ** 2));
    }
    if (script.includes("pg_dump -Fc") && world.movedDuringDump) broken = true;
    if (script.includes("pg_database_size")) return ok(String(20 * 1024 ** 2));
    if (script.includes("rmdir /opt")) return world.lockStuck ? fail : ok();
    if (script.includes("alembic upgrade head") && world.migrationLost) {
      if (world.migrationLost === "killed") throw new Error("ssh did not complete (SIGTERM).");
      return { status: 255, stdout: "" };
    }
    if (script.includes("alembic upgrade head") && world.migrationFails) {
      broken = true;
      return fail;
    }
    if (script.includes("backend-previous heads") && world.previousUnreadable) return fail;
    if (script.includes("backend-previous heads")) return ok(`${world.previousHead ?? "rev1"} (head)`);
    if (script.includes("mkdir /opt/wardrowbe-deploy/lock")) return world.lockHeld ? fail : ok();
    if (script.includes("df -Pk")) return ok(String((world.free ?? 20) * 1024 ** 2));
    if (script.includes("index .Config.Labels")) {
      const image = /(wardrowbe-home:\S+)/.exec(script)![1];
      if (image.endsWith("backend-full")) return ok(world.baseImage === false ? "" : commit);
      return ok(built.has(image) ? (world.wrongLabel ? "b".repeat(40) : commit) : "");
    }
    if (script.includes("{{.Name}} {{.Id}}")) return ok(world.liveChanges && snapshots++ ? "changed" : "same");
    if (script.includes("alembic_version")) {
      if (broken && world.after === "unreadable") return fail;
      return ok(broken ? world.after ?? "rev1" : "rev1");
    }
    if (script.includes(" heads")) return ok(`${world.heads ?? "rev1"} (head)`);
    if (script.includes("docker image ls")) return ok(world.images ?? "");
    if (script.includes("docker ps -aq")) return ok("sha256:live\nsha256:before");
    if (script.includes("answers()") && healthFailures-- > 0) {
      broken = true;
      return fail;
    }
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
    assert.match(line, /docker container inspect |pg_dump |-v wardrowbe_uploads_data:\/live:ro |for name in |^echo .select pg_database_size\(current_database\(\)\). \| docker exec -i wardrobe_postgres |docker volume inspect -f '\{\{\.Mountpoint\}\}' wardrowbe_uploads_data\)|^awk .* \/opt\/wardrowbe\/local-patches\/\S+ > \/opt\/wardrowbe-deploy\//);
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

// Runs a script the fake host received in a real shell, with docker and curl stood in for.
const shell = (stubs: string, script: string) => spawnSync("sh", ["-c", `${stubs}\n${script}`], { encoding: "utf8" });
const found = (scripts: string[], part: string) => scripts.find(script => script.includes(part))!;

test("the dev port is published on IPv4 only", () => {
  const file = readFileSync(new URL("./dev-site.compose.yml", import.meta.url), "utf8");
  assert.match(file, /^    ports: \["0\.0\.0\.0:8090:80"\]\r?$/m);
});

test("a migration stops the writers before the dump and the switch", () => {
  const host = start([...live, "--allow-migration"], { heads: "rev2" });
  host.go();
  const order = ["stop backend worker image-worker", "pg_dump", "alembic upgrade head", "up -d --no-deps --no-build"]
    .map(step => host.all().indexOf(step));
  assert.ok(order.every(position => position >= 0), String(order));
  assert.deepEqual(order, [...order].sort((first, second) => first - second));
});

test("old code is never started on a migrated or unreadable database", () => {
  const cases: World[] = [{ migrationFails: true, after: "rev2" }, { healthFails: 1, after: "rev2" },
    { migrationFails: true, after: "unreadable" }];
  for (const world of cases) {
    const host = start([...live, "--allow-migration"], { heads: "rev2", ...world });
    assert.throws(host.go, /pre-v2026\.12\.23-\S+\.dump.*backend-previous.*frontend-previous.*by hand/);
    assert.doesNotMatch(host.all(), /docker tag wardrowbe-home:backend-previous wardrowbe-home:backend\n/);
  }
  const unchanged = start([...live, "--allow-migration"], { heads: "rev2", migrationFails: true });
  assert.throws(unchanged.go, /The old version answers again/);
  // A retry after a migration has nothing pending, and its way back is still the older schema.
  const retry = start(live, { healthFails: 1, previousHead: "rev0" });
  assert.throws(retry.go, /by hand/);
});

test("no container command can read the rest of its script", () => {
  const scripts = [["dev", "--refresh-data"], live, [...live, "--allow-migration"]].flatMap((args, index) => {
    const host = start(args, index === 2 ? { heads: "rev2" } : {});
    host.go();
    return host.scripts.filter(script => script.startsWith("set -eu"));
  });
  const commands = scripts.join("\n").split("\n").filter(line => /docker (compose [^|]*)?(run|exec) /.test(line));
  assert.ok(commands.length >= 8);
  for (const line of commands) assert.match(line, /\| *docker |(^| )< ?\S/, line);
});

test("a retry keeps the way back of the release before", () => {
  const host = start(live);
  host.go();
  const script = found(host.scripts, "wardrowbe-home:backend-previous\n");
  const tags = (backend: string, frontend: string) => shell(`docker() { case "$*" in
    *wardrobe_backend) echo ${backend};;  *wardrobe_frontend) echo ${frontend};;
    tag*) echo "$*";;  *backend-aaa*) echo new-back;;  *frontend-aaa*) echo new-front;;  esac; }`, script).stdout;
  assert.equal(tags("old-back", "old-front").split("\n").filter(line => line.startsWith("tag ")).length, 2);
  for (const [backend, frontend] of [["new-back", "new-front"], ["new-back", "old-front"], ["old-back", "new-front"]]) {
    assert.equal(tags(backend, frontend), "", `${backend} ${frontend}`);
  }
});

test("healthy means every app container runs the new images", () => {
  for (const [args, prefix] of [[live, "wardrobe_"], [["dev"], "wardrobe_dev_"]] as [string[], string][]) {
    const host = start(args);
    host.go();
    const script = found(host.scripts, "answers()");
    const check = (name: string, image: string, status: string) => shell(`sleep() { :; }
curl() { echo 200; }
docker() { case "$*" in
  *State.Health*) echo healthy;;
  "image inspect"*backend-*) echo img-back;;  "image inspect"*frontend-*) echo img-front;;
  *${prefix}${name}) echo "${image} ${status}";;
  *frontend) echo "img-front running";;  *) echo "img-back running";;  esac; }`, script).status;
    assert.equal(check("none", "", ""), 0, prefix);
    for (const name of ["backend", "worker", "image_worker", "frontend"]) {
      assert.notEqual(check(name, "img-other", "running"), 0, `${prefix}${name} image`);
    }
    for (const name of ["worker", "image_worker"]) {
      const image = "img-back";
      assert.notEqual(check(name, image, "restarting"), 0, `${prefix}${name} status`);
    }
  }
});

test("a refresh needs room for what it copies", () => {
  const refresh = ["dev", "--refresh-data"];
  assert.throws(start(refresh, { free: 4.5, uploads: 2 }).go, /Not enough disk/);
  start(refresh, { free: 4.5, uploads: 1.3 }).go();
  // Dev's old uploads are deleted before the copy, so their room counts for it.
  start(refresh, { free: 3.1, uploads: 1.3, devUploads: 1.3 }).go();
  assert.throws(start(refresh, { free: 1, uploads: 1.3, devUploads: 9 }).go, /Not enough disk/);
});

test("a failing cleanup does not hide the first error", () => {
  assert.throws(start(live, { heads: "rev2", lockStuck: true }).go, /holds a migration/);
  assert.throws(start(["dev"], { filesChanged: true, lockStuck: true }).go, /full build/);
  assert.throws(start(["dev"], { lockStuck: true }).go, /failed on wardrobe-ct/);
});

test("removal stops when the container list cannot be read", () => {
  const host = start(live);
  host.go();
  const result = shell(`docker() { case "$1" in ps) return 1;; esac; }`, found(host.scripts, "docker ps -aq"));
  assert.notEqual(result.status, 0);
});

test("--full-build builds although an image for the commit exists", () => {
  const host = start(["dev", "--full-build"]);
  deploy(["dev", "--full-build"], { log: () => {}, runner: (program, args, options) =>
    options?.input?.includes("index .Config.Labels") ? { status: 0, stdout: commit } : host.runner(program, args, options) });
  assert.match(host.all(), /docker build -t wardrowbe-home:backend-a{12} -t wardrowbe-home:backend-full/);
});

test("the dump named for a restore is the one from before the migration", () => {
  const first = "/opt/wardrowbe/backups/pre-v2026.12.22-first.dump";
  const retry = start(live, { healthFails: 1, previousHead: "rev0", recorded: first });
  assert.throws(retry.go, error => /Dump: \S+first\.dump\./.test(String(error)) && !String(error).includes("pre-v2026.12.23"));

  const host = start([...live, "--allow-migration"], { heads: "rev2" });
  host.go();
  const all = host.all();
  assert.ok(all.indexOf("> /opt/wardrowbe-deploy/pre-migration-dump") < all.indexOf("alembic upgrade head"));
  assert.match(all, /rm -f \/opt\/wardrowbe-deploy\/pre-migration-dump/);

  const directory = mkdtempSync(join(tmpdir(), "wardrowbe-dump-")).replaceAll("\\", "/");
  const local = (script: string) => script.replaceAll("/opt/wardrowbe-deploy", directory).replaceAll("/opt/wardrowbe/backups", directory);
  try {
    // A dump that failed never gets the name of a dump.
    const failed = shell("docker() { return 1; }", local(found(host.scripts, "pg_restore -l")));
    assert.notEqual(failed.status, 0);
    assert.deepEqual(readdirSync(directory).filter(name => name.endsWith(".dump")), []);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

test("a crash-looping worker does not count as healthy", () => {
  const host = start(live);
  host.go();
  const directory = mkdtempSync(join(tmpdir(), "wardrowbe-health-")).replaceAll("\\", "/");
  const check = (restarts: string) => shell(`sleep() { :; }
curl() { echo 200; }
docker() { case "$*" in
  *State.Health*) echo healthy;;
  *StartedAt*) echo >> ${directory}/samples; ${restarts};;
  "image inspect"*backend-*) echo img-back;;  "image inspect"*frontend-*) echo img-front;;
  *frontend) echo "img-front running";;  *) echo "img-back running";;  esac; }`, found(host.scripts, "answers()")).status;
  try {
    assert.equal(check("echo same 0"), 0);
    assert.equal(readFileSync(directory + "/samples", "utf8").length, 2);
    assert.notEqual(check(`wc -l < ${directory}/samples`), 0);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

test("a dry run with --allow-migration shows the stop and the upgrade", () => {
  const host = start([...live, "--allow-migration", "--dry-run"]);
  host.go();
  assert.match(host.output.join("\n"), /stop backend worker image-worker[\s\S]*alembic upgrade head/);
});

test("an unreadable version without a migration does not advise a restore", () => {
  const host = start(live, { healthFails: 1, after: "unreadable" });
  assert.throws(host.go, error => {
    assert.match(String(error), /version could not be read\. Nothing was migrated\..*backend-previous.*frontend-previous/);
    assert.doesNotMatch(String(error), /restor/i);
    return true;
  });
});

// A default ACL on the host beats umask, so the mode has to be set by name.
test("secrets and sign-in maps are set to 600 before they are written, and again when already there", () => {
  const directory = mkdtempSync(join(tmpdir(), "wardrowbe-mode-")).replaceAll("\\", "/");
  // Windows keeps no file modes, so chmod is stood in for and records each file's size at that moment.
  const modes = (script: string) => {
    rmSync(directory + "/modes", { force: true });
    const result = shell(`set -eu\nchmod() { echo "$1 \${2##*/} $(wc -c < "$2" | tr -d ' ')" >> ${directory}/modes; }`, script);
    assert.equal(result.status, 0, result.stderr);
    return readFileSync(directory + "/modes", "utf8").trim().split("\n");
  };
  try {
    const secrets = createSecrets.replaceAll(devDirectory, directory);
    assert.equal(modes(secrets)[0], "600 secrets.env.new 0");
    assert.match(modes(secrets).join(), /^600 secrets\.env [1-9]\d*$/);
    writeFileSync(directory + "/live", ["a", "b", "c"].map(name => `map $x $${name} {\n}\n`).join(""));
    const maps = copySignInMaps(directory + "/live", directory + "/maps.conf");
    assert.deepEqual(modes(maps), ["600 maps.conf.new 0"]);
    assert.match(modes(maps).join(), /^600 maps\.conf [1-9]\d*,600 maps\.conf\.new 0$/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

test("the dump and its record are set to 600 before they are written", () => {
  const host = start([...live, "--allow-migration"], { heads: "rev2" });
  host.go();
  const directory = mkdtempSync(join(tmpdir(), "wardrowbe-private-")).replaceAll("\\", "/");
  const local = (script: string) => script.replaceAll("/opt/wardrowbe-deploy", directory).replaceAll("/opt/wardrowbe/backups", directory);
  const stubs = `set -eu
chmod() { echo "$1 \${2##*/} $(wc -c < "$2" | tr -d ' ')" >> ${directory}/modes; }
docker() { echo 'TABLE DATA'; }`;
  try {
    const dump = shell(stubs, local(found(host.scripts, "pg_restore -l")).replace(/^set -eu\n/, ""));
    assert.equal(dump.status, 0, dump.stderr);
    const record = local(found(host.scripts, "> /opt/wardrowbe-deploy/pre-migration-dump"))
      .split("\n").find(line => line.includes(`> ${directory}/pre-migration-dump`))!;
    assert.equal(shell(stubs, record).status, 0);
    assert.match(readFileSync(`${directory}/modes`, "utf8"), /^600 pre-\S+\.dump\.part 0\n600 pre-migration-dump 0\n$/);
    // An existing record is set again, and keeps what it holds.
    assert.equal(shell(stubs, record).status, 0);
    assert.match(readFileSync(`${directory}/modes`, "utf8"), /600 pre-migration-dump [1-9]\d*\n$/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

test("a connection lost during the migration starts nothing and keeps the lock", () => {
  for (const migrationLost of ["exit 255", "killed"] as const) {
    // The version still reads rev1, because the migration has not committed yet.
    const host = start([...live, "--allow-migration"], { heads: "rev2", migrationLost });
    assert.throws(host.go, /may still be running[\s\S]*docker ps --filter \S+\n[\s\S]*rmdir \/opt\/wardrowbe-deploy\/lock\n[\s\S]*same command again/);
    assert.match(host.scripts.at(-1)!, /alembic upgrade head/, migrationLost);
  }
});

test("a dump overtaken by an earlier migration never replaces the record", () => {
  const first = "/opt/wardrowbe/backups/pre-v2026.12.22-first.dump";
  const host = start([...live, "--allow-migration"], { heads: "rev2", movedDuringDump: true, after: "rev2", recorded: first });
  assert.throws(host.go, /during the dump/);
  for (const after of ["rev2", "unreadable"]) {
    const again = start([...live, "--allow-migration"], { heads: "rev2", movedDuringDump: true, after, recorded: first });
    assert.throws(again.go, error => {
      assert.match(String(error), /Dump: \S+first\.dump\.[\s\S]*loses everything saved after/);
      assert.doesNotMatch(String(error), /pre-v2026\.12\.23-|Nothing was migrated/);
      return true;
    });
    assert.ok(!again.scripts.some(script => script.includes("alembic upgrade head")));
  }
});

test("a migration from the version the previous images fit records its own dump", () => {
  const first = "/opt/wardrowbe/backups/pre-v2026.12.22-first.dump";
  const directory = mkdtempSync(join(tmpdir(), "wardrowbe-record-")).replaceAll("\\", "/");
  const recordAfter = (world: World) => {
    const host = start([...live, "--allow-migration"], { heads: "rev2", healthFails: 1, after: "rev2", recorded: first, ...world });
    let message = "";
    assert.throws(host.go, error => Boolean(message = String(error)));
    writeFileSync(`${directory}/pre-migration-dump`, first);
    const script = found(host.scripts, "alembic upgrade head").replaceAll("/opt/wardrowbe-deploy", directory);
    const result = shell("cd() { :; }\ndocker() { :; }", script);
    assert.equal(result.status, 0, result.stderr);
    return { message, record: readFileSync(`${directory}/pre-migration-dump`, "utf8") };
  };
  try {
    const anew = recordAfter({ previousHead: "rev1" });
    assert.match(anew.record, /pre-v2026\.12\.23-/);
    assert.match(anew.message, /Dump: \S+pre-v2026\.12\.23-\S+\.dump\./);
    assert.ok(!anew.message.includes(first));
    // A second migration on top of one that never went back: only the first dump fits the previous images.
    const kept = recordAfter({ previousHead: "rev0" });
    assert.equal(kept.record, first);
    assert.match(kept.message, /Dump: \S+first\.dump\./);
    assert.doesNotMatch(kept.message, /pre-v2026\.12\.23-/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

test("a failed redeploy after the migration names no dump that does not fit", () => {
  const host = start(live, { healthFails: 1, previousHead: "rev0" });
  assert.throws(host.go, error => {
    assert.match(String(error), /No recorded dump fits.*backend-previous.*frontend-previous/);
    assert.doesNotMatch(String(error), /\.dump\b/);
    return true;
  });
});

test("no dump is named when the previous images' version cannot be read", () => {
  assert.throws(start(live, { healthFails: 1, previousUnreadable: true }).go, error => {
    assert.match(String(error), /could not be compared.*NOT started/);
    assert.doesNotMatch(String(error), /\.dump\b/);
    return true;
  });
});

test("a leftover record is not named when the database still fits the previous images", () => {
  const first = "/opt/wardrowbe/backups/pre-v2026.12.22-first.dump";
  for (const world of [{ healthFails: 1, after: "unreadable" }, { healthFails: 2 }]) {
    assert.throws(start(live, { recorded: first, ...world }).go, error => !String(error).includes(first));
  }
});
