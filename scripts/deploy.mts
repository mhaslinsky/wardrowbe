#!/usr/bin/env node
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { copySignInMaps, createSecrets, devDirectory, devSettings, scrubSql, signInTemplate } from "./dev-site.mts";
import { run, type RunOptions, type Runner } from "./run.mts";

const usage = "Usage: deploy.mts dev [--if-changed] [--refresh-data] | live --tag <vYYYY.MM.DD[.n]> [--allow-migration]; both take [--full-build] [--dry-run]";
const host = "wardrobe-ct";
const state = "/opt/wardrowbe-deploy";
const liveDirectory = "/opt/wardrowbe";
const compose = "docker compose -f docker-compose.prod.yml -f docker-compose.override.yml";
const liveHost = "twill.haslinsky.net";
const liveContainers = ["backend", "worker", "image_worker", "frontend", "nginx", "postgres", "redis"]
  .map(name => `wardrobe_${name}`);
const devCompose = `cd ${devDirectory} && docker compose --env-file images.env --env-file secrets.env -f compose.yml`;
const builtBy = "wardrowbe.built-by=deploy";
const commitLabel = "wardrowbe.commit";
const fullImage = "wardrowbe-home:backend-full";
const liveProxyFile = `${liveDirectory}/local-patches/nginx-default.conf.template`;
// A change to any of these cannot be shipped by replacing the code layer alone.
const fullBuildFiles = ["Dockerfile", "requirements*.txt", "docker-entrypoint.sh", ".dockerignore"].map(file => `backend/${file}`);
const thinDockerfile = (base: string) =>
  `FROM ${base}\nWORKDIR /app\nRUN rm -rf /app/*\nCOPY --chown=appuser:appuser . .\n`;
const freeGigabytes = { deploy: 2, fullBuild: 2, refreshMargin: 1 };
const appServices = ["backend", "worker", "image_worker", "frontend"];

export type Options = { fullBuild: boolean; dryRun: boolean } & (
  | { mode: "dev"; ifChanged: boolean; refreshData: boolean }
  | { mode: "live"; tag: string; allowMigration: boolean }
);

export function parseArgs([mode, ...args]: string[]): Options {
  const flags = new Set<string>();
  let tag: string | undefined;
  const allowed = mode === "dev" ? ["--if-changed", "--refresh-data"] : ["--allow-migration"];
  while (args.length) {
    const flag = args.shift()!;
    if (flag === "--tag" && mode === "live" && tag === undefined) tag = args.shift() ?? "";
    else if ([...allowed, "--full-build", "--dry-run"].includes(flag) && !flags.has(flag)) flags.add(flag);
    else throw new Error(usage);
  }
  const common = { fullBuild: flags.has("--full-build"), dryRun: flags.has("--dry-run") };
  if (mode === "dev") {
    return { mode, ...common, ifChanged: flags.has("--if-changed"), refreshData: flags.has("--refresh-data") };
  }
  if (mode !== "live") throw new Error(usage);
  if (!/^v20\d{2}\.\d{2}\.\d{2}(\.\d+)?$/.test(tag ?? "")) throw new Error("live requires --tag vYYYY.MM.DD[.n].");
  return { mode, ...common, tag: tag!, allowMigration: flags.has("--allow-migration") };
}

// Thrown only when the command on the host is known to have ended.
class StepFailed extends Error {}

type Settings = { runner?: Runner; log?: (line: string) => void; devUrl?: string };

export function deploy(args: string[], { runner = run, log = console.log, devUrl = "https://twill-dev.haslinsky.net" }: Settings = {}) {
  const options = parseArgs(args);
  let keepLock = false;

  // `dry` is what a dry run pretends the command answered.
  function call(program: string, argv: string[], settings: RunOptions & { dry?: string } = {}) {
    const { dry = "", ...runOptions } = settings;
    const result = runner(program, argv, runOptions);
    if (result.status !== 0) throw new Error(`${program} ${argv[0]} failed (exit ${result.status}).`);
    return result.stdout.trim();
  }
  const git = (...argv: string[]) => call("git", ["-c", "core.autocrlf=false", ...argv]);
  function remote(script: string, settings: RunOptions & { dry?: string; step?: string } = {}) {
    const { dry = "", step = "remote command", stdinFile, ...runOptions } = settings;
    if (options.dryRun) {
      log(`[${host}] ${script}${stdinFile ? "  < (build output from this machine)" : ""}`);
      return dry;
    }
    const result = stdinFile
      ? runner("ssh", [host, script], { ...runOptions, stdinFile })
      : runner("ssh", [host, "sh -s"], { ...runOptions, input: `set -eu\n${script}\n` });
    if (result.status !== 0) {
      // ssh's own 255 means the connection broke, and the command may still be running there.
      const Failure = result.status === 255 ? Error : StepFailed;
      throw new Failure(`${step} failed on ${host} (exit ${result.status}).`);
    }
    return result.stdout.trim();
  }
  const local = (argv: string[], settings: RunOptions) => {
    if (options.dryRun) log(`[local] wsl -e ${argv.join(" ")}`);
    else call("wsl", ["-e", ...argv], settings);
  };

  function resolveCommit() {
    if (options.mode === "dev") {
      git("fetch", "--quiet", "origin", "deploy/home");
      return git("rev-parse", "--verify", "FETCH_HEAD^{commit}");
    }
    const ref = `refs/tags/${options.tag}`;
    if (!git("ls-remote", "--tags", "origin", ref)) throw new Error(`Release tag ${options.tag} is not on origin.`);
    git("fetch", "--quiet", "origin", `${ref}:${ref}`);
    return git("rev-parse", "--verify", `${ref}^{commit}`);
  }

  // A failure while cleaning up is reported, but never takes the place of the failure before it.
  function withCleanup<Result>(body: () => Result, cleanup: () => void): Result {
    let failed = true;
    try {
      const result = body();
      failed = false;
      return result;
    } finally {
      try {
        cleanup();
      } catch (error) {
        if (!failed) throw error;
        log(`Cleanup also failed: ${error instanceof Error ? error.message : error}`);
      }
    }
  }

  const query = (sql: string, dry = "head") => remote(
    `echo '${sql}' | docker exec -i wardrobe_postgres sh -c 'psql -X -At -U $POSTGRES_USER -d $POSTGRES_DB'`, { dry });
  const volumeKilobytes = (volume: string) => `path=$(docker volume inspect -f '{{.Mountpoint}}' ${volume})
size=$(du -sk "$path")
echo "\${size%%[!0-9]*}"`;

  function checkDisk() {
    const gigabytes = (kilobytes: string) => Number(kilobytes || NaN) / 1024 ** 2;
    const build = freeGigabytes.deploy + (options.fullBuild ? freeGigabytes.fullBuild : 0);
    const free = gigabytes(remote("df -Pk /var/lib/docker | awk 'NR==2 {print $4}'", { dry: "999999999" }));
    let needed = build;
    if (options.mode === "dev" && options.refreshData) {
      const uploads = gigabytes(remote(volumeKilobytes("wardrowbe_uploads_data"), { dry: "0", step: "uploads size" }));
      const database = gigabytes(String(Number(query("select pg_database_size(current_database())", "0") || NaN) / 1024));
      // Dev's old uploads are deleted before the copy, but only after the build has had its room.
      const old = gigabytes(remote(`if docker volume inspect wardrobe_dev_uploads_data >/dev/null 2>&1; then
${volumeKilobytes("wardrobe_dev_uploads_data")}
else echo 0; fi`, { dry: "0", step: "dev uploads size" }));
      needed = Math.max(build, build + uploads + database + freeGigabytes.refreshMargin - old);
    }
    if (!(free >= needed)) {
      throw new Error(`Not enough disk on ${host}: ${free.toFixed(1)} GB free, ${needed.toFixed(1)} GB needed.`);
    }
  }

  const label = (image: string, dry: string) => remote(
    `docker image inspect -f '{{index .Config.Labels "${commitLabel}"}}' ${image} 2>/dev/null || true`, { dry });

  function needsFullBuild(commit: string) {
    if (options.fullBuild) return true;
    const base = label(fullImage, commit);
    const unchanged = /^[a-f0-9]{7,40}$/.test(base) &&
      runner("git", ["diff", "--quiet", base, commit, "--", ...fullBuildFiles]).status === 0;
    if (!unchanged) {
      throw new Error(`The backend needs a full build (${base ? "its build files changed" : `no ${fullImage} image yet`}). Run again with --full-build.`);
    }
    return false;
  }

  function build(commit: string, scratch: string) {
    const short = commit.slice(0, 12);
    const backend = `wardrowbe-home:backend-${short}`;
    const frontend = `wardrowbe-home:frontend-${short}`;
    const labels = `--label ${commitLabel}=${commit} --label ${builtBy}`;
    const context = (directory: string, extra: string[] = []) => {
      const file = join(scratch, `${directory}.tar`);
      git("archive", "--format=tar", `--output=${file}`, ...extra, `${commit}:${directory}`);
      return file;
    };
    if (options.fullBuild || label(backend, "") !== commit) {
      if (needsFullBuild(commit)) {
        remote(`docker build -t ${backend} -t ${fullImage} ${labels} -`,
          { stdinFile: context("backend"), step: "backend full build", showErrors: true });
      } else {
        const file = context("backend", [`--add-virtual-file=Dockerfile.thin:${thinDockerfile(fullImage)}`]);
        remote(`docker build -f Dockerfile.thin -t ${backend} ${labels} -`,
          { stdinFile: file, step: "backend build", showErrors: true });
      }
    }
    if (label(frontend, "") !== commit) {
      const image = join(scratch, "frontend-image.tar");
      local(["docker", "build", "-t", frontend, ...labels.split(" "), "-"],
        { stdinFile: context("frontend"), showErrors: true });
      local(["docker", "save", frontend], { stdoutFile: image, showErrors: true });
      remote("docker load", { stdinFile: image, step: "frontend image load" });
      local(["docker", "rmi", frontend], {});
    }
    for (const image of [backend, frontend]) {
      if (label(image, commit) !== commit) throw new Error(`${image} is not labelled with ${commit}.`);
    }
    return { backend, frontend };
  }

  // Healthy means two samples in a row in which nothing restarted, so a crash loop cannot slip through.
  const answers = (prefix: string, images: { backend: string; frontend: string }, port: number, hostHeader = "") => {
    const runs = appServices.map(service => {
      const image = service === "frontend" ? images.frontend : images.backend;
      return `  [ "$(docker inspect -f '{{.Image}} {{.State.Status}}' ${prefix}${service})" = "$(docker image inspect -f '{{.Id}}' ${image}) running" ] &&`;
    }).join("\n");
    return `answers() { seen=; for attempt in $(seq 1 60); do
  if [ "$(docker inspect -f '{{.State.Health.Status}}' ${prefix}backend)" = healthy ] &&
${runs}
  [ "$(curl -s -o /dev/null -w '%{http_code}' -m 4 ${hostHeader ? `-H 'Host: ${hostHeader}' ` : ""}http://127.0.0.1:${port}/login)" = 200 ]; then
    now=$(docker inspect -f '{{.State.StartedAt}} {{.RestartCount}}' ${appServices.map(service => prefix + service).join(" ")})
    [ "$now" = "$seen" ] && return 0
    seen=$now
  else seen=; fi
  sleep 5; done; return 1; }
answers`;
  };

  function prune() {
    const rows = remote(`docker image ls --no-trunc --filter label=${builtBy} --format '{{.Repository}}:{{.Tag}} {{.ID}}'`);
    const kept = new Set(remote(`for name in backend frontend backend-previous frontend-previous backend-full; do
  docker image inspect -f '{{.Id}}' wardrowbe-home:$name 2>/dev/null || true
done
containers=$(docker ps -aq)
if [ -n "$containers" ]; then docker inspect -f '{{.Image}}' $containers; fi`).split("\n"));
    const old = rows.split("\n").map(row => row.split(" "))
      .filter(([name, id]) => /^wardrowbe-home:(backend|frontend)-[a-f0-9]{12}$/.test(name) && !kept.has(id))
      .map(([name]) => name);
    if (old.length) remote(`docker rmi ${old.join(" ")}`, { step: "old image removal" });
  }

  const snapshot = () => remote(`docker container inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}}' ${liveContainers.join(" ")}`,
    { dry: "snapshot", step: "live container snapshot" });

  function refreshData(backend: string) {
    remote(`${devCompose} stop backend worker image-worker frontend nginx
${devCompose} up -d --wait dev-postgres`, { step: "dev database start" });
    remote(`umask 077
work=$(mktemp -d ${state}/refresh.XXXXXX)
trap 'rm -rf "$work"' EXIT
docker exec wardrobe_postgres sh -c 'pg_dump -Fc -U $POSTGRES_USER -d $POSTGRES_DB' < /dev/null > "$work/live.dump"
echo 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;' > "$work/restore.sql"
docker exec -i wardrobe_dev_postgres pg_restore --no-owner --no-privileges -f - < "$work/live.dump" >> "$work/restore.sql"
cat >> "$work/restore.sql" <<'WARDROWBE_SQL'
RESET search_path;
${scrubSql}
WARDROWBE_SQL
docker exec -i wardrobe_dev_postgres psql -X -q -v ON_ERROR_STOP=1 --single-transaction -U wardrobe_dev -d wardrobe_dev < "$work/restore.sql" > /dev/null`,
      { step: "database copy" });
    remote(`docker run --rm --network none --user 0:0 --entrypoint sh -v wardrowbe_uploads_data:/live:ro -v wardrobe_dev_uploads_data:/data ${backend} -c 'find /data -mindepth 1 -delete && cp -a /live/. /data/' < /dev/null`,
      { step: "uploads copy" });
    log("dev data refreshed from live, without its channels and tokens");
  }

  function startDev(commit: string, images: ReturnType<typeof build>) {
    const file = (name: string, content: string) =>
      `cat > ${devDirectory}/${name} <<'WARDROWBE_FILE'\n${content.trimEnd()}\nWARDROWBE_FILE`;
    const lines = (values: Record<string, string>) => Object.entries(values).map(([key, value]) => `${key}=${value}`).join("\n");
    remote([
      `mkdir -p ${devDirectory}`,
      file("compose.yml", readFileSync(new URL("./dev-site.compose.yml", import.meta.url), "utf8").replaceAll("\r", "")),
      file("nginx.conf", git("show", `${commit}:nginx/nginx.conf`)),
      file("default.conf.template", signInTemplate(git("show", `${commit}:nginx/templates/default.conf.template`))),
      file("settings.env", lines(devSettings(devUrl))),
      file("images.env", lines({ BACKEND_IMAGE: images.backend, FRONTEND_IMAGE: images.frontend })),
      createSecrets,
    ].join("\n"), { step: "dev configuration" });
    remote(copySignInMaps(liveProxyFile, `${devDirectory}/maps.conf`),
      { step: "sign-in map copy (live's proxy file must hold exactly three map blocks)" });
    if (options.mode === "dev" && options.refreshData) refreshData(images.backend);
    remote(`${devCompose} up -d --wait dev-postgres dev-redis
${devCompose} run --rm --no-deps backend alembic upgrade head < /dev/null
${devCompose} up -d --no-build
${devCompose} up -d --no-build --no-deps --force-recreate nginx`, { step: "dev start" });
    remote(answers("wardrobe_dev_", images, 8090), { step: "dev health check" });
  }

  function startLive(commit: string, images: ReturnType<typeof build>, tag: string, allowMigration: boolean) {
    const version = () => query("select version_num from alembic_version");
    const head = (image: string, dry: string) => remote(
      `docker run --rm --network none --entrypoint alembic ${image} heads < /dev/null`, { dry }).split(" ")[0];
    const current = version();
    const target = head(images.backend, "head (head)");
    // A dry run has no real heads to compare, so the flag alone shows the migration's steps.
    const migrate = current !== target || (options.dryRun && allowMigration);
    if (migrate && !allowMigration) {
      throw new Error(`${tag} holds a migration (${current} to ${target}). Run again with --allow-migration.`);
    }
    // Names the dump that fits the previous images once a migration has moved the database past them.
    const record = `${state}/pre-migration-dump`;
    let dumped = "";
    let migrationStarted = false;
    let movedDuringDump = false;
    const previous = { backend: "wardrowbe-home:backend-previous", frontend: "wardrowbe-home:frontend-previous" };
    // A retry finds the new images running; tagging those would lose the release before.
    remote(`backend=$(docker inspect -f '{{.Image}}' wardrobe_backend)
frontend=$(docker inspect -f '{{.Image}}' wardrobe_frontend)
new_backend=$(docker image inspect -f '{{.Id}}' ${images.backend})
new_frontend=$(docker image inspect -f '{{.Id}}' ${images.frontend})
if [ "$backend" != "$new_backend" ] && [ "$frontend" != "$new_frontend" ]; then
  # A recorded dump belongs to the way back it was taken beside.
  [ "$(docker image inspect -f '{{.Id}}' ${previous.backend} 2>/dev/null || true)" = "$backend" ] || rm -f ${record}
  docker tag "$backend" ${previous.backend}
  docker tag "$frontend" ${previous.frontend}
fi
docker image inspect ${previous.backend} ${previous.frontend} >/dev/null`, { step: "way back" });
    let previousHead = migrate ? head(previous.backend, "head (head)") : undefined;
    const stamp = new Date().toISOString().replaceAll(/[-:]|\..*/g, "");
    const dump = `${liveDirectory}/backups/pre-${tag}-${stamp}Z.dump`;
    const counts = () => log(`migration and counts: ${[version(), ...["clothing_items", "outfits", "outfit_wears"]
      .map(table => query(`select count(*) from ${table}`))].join(" ")}`);
    const tagAs = (from: { backend: string; frontend: string }) =>
      `docker tag ${from.backend} wardrowbe-home:backend\ndocker tag ${from.frontend} wardrowbe-home:frontend`;
    // nginx keeps the old container addresses until it restarts.
    const up = `cd ${liveDirectory}
${compose} up -d --no-deps --no-build --pull never backend worker image-worker frontend
docker restart wardrobe_nginx`;

    // The old code may only start on the schema it was built for.
    function goBack(reason: string): never {
      let recorded: string;
      try {
        recorded = remote(`cat ${record} 2>/dev/null || true`);
      } catch {
        recorded = `the path in ${record}, if that file exists`;
      }
      let database: string | undefined;
      try {
        previousHead ??= head(previous.backend, "head (head)");
        database = version();
      } catch {
        // Unconfirmed is treated as not fitting.
      }
      const images = `${previous.backend} and ${previous.frontend}`;
      if (previousHead === undefined) {
        throw new Error(`${reason} The database could not be compared with the previous images (${images}), so the old version was NOT started. If ${record} exists, it names the dump that fits them.`);
      }
      // This run's dump fits the previous images only if the database still did when it was taken.
      const fitted = current === previousHead && !movedDuringDump;
      const fitting = fitted ? dumped : recorded;
      const byHand = fitting
        ? `Dump: ${fitting}. Previous images: ${images}. The old version was NOT started; going back means restoring the dump by hand, which loses everything saved after it was taken.`
        : `No recorded dump fits the previous images (${images}), so the old version was NOT started. Fix the release and deploy again; going back would mean finding a dump from before the migration by hand in ${liveDirectory}/backups.`;
      if (database === undefined) {
        if (fitted && !migrationStarted) {
          throw new Error(`${reason} The database version could not be read. Nothing was migrated. Start ${images} by hand.`);
        }
        throw new Error(`${reason} The database version could not be read. ${byHand}`);
      }
      if (database !== previousHead) throw new Error(`${reason} The database does not match the old version. ${byHand}`);
      log(`NOT released: ${reason} Going back.`);
      remote(`${tagAs(previous)}\n${up}\n${answers("wardrobe_", previous, 8080, liveHost)}\nrm -f ${record}`,
        { step: `going back (the site may be down; the dump is ${fitting || "not completed"})` });
      throw new Error(`${reason} The old version answers again.`);
    }

    try {
      // Nothing may write between the dump and the migration, and old code must not meet the new schema.
      if (migrate) {
        remote(`cd ${liveDirectory} && ${compose} stop backend worker image-worker`, { step: "stopping the writers" });
      }
      // The host's default ACL beats umask, so the modes are set by name, before any content.
      remote(`umask 077
: > ${dump}.part
chmod 600 ${dump}.part
docker exec wardrobe_postgres sh -c 'pg_dump -Fc -U $POSTGRES_USER -d $POSTGRES_DB' < /dev/null > ${dump}.part
docker exec -i wardrobe_postgres pg_restore -l < ${dump}.part | grep -q 'TABLE DATA'
mv ${dump}.part ${dump}`, { step: "database dump" });
      // A migration left over from a lost connection may commit first; this dump would then replace the one that fits.
      if (migrate && version() !== current) {
        movedDuringDump = true;
        throw new Error("An earlier migration changed the database during the dump. Run the same command again.");
      }
      dumped = dump;
      log(`dumped to ${dump}`);
      counts();
      if (migrate) {
        const keepDump = current === previousHead ? `: >> ${record}; chmod 600 ${record}; echo ${dump} > ${record}\n` : "";
        migrationStarted = true;
        try {
          remote(`${keepDump}${tagAs(images)}
cd ${liveDirectory} && ${compose} run --rm --no-deps backend alembic upgrade head < /dev/null`, { step: "migration" });
        } catch (error) {
          keepLock = !(error instanceof StepFailed);
          throw error;
        }
      }
      remote(`${tagAs(images)}\n${up}`, { step: "switch" });
      remote(answers("wardrobe_", images, 8080, liveHost), { step: "health check" });
    } catch (error) {
      if (keepLock) {
        throw new Error(`The connection to ${host} was lost during the migration, which may still be running. The site is down, nothing was started, and the deploy lock stays.
1. Wait until this lists no container: ssh ${host} docker ps --filter label=com.docker.compose.oneoff=True
2. Remove the lock: ssh ${host} rmdir ${state}/lock
3. Run the same command again.`);
      }
      goBack(error instanceof Error ? error.message : String(error));
    }
    remote(`rm -f ${record}`);
    counts();
    log("site answers");
  }

  const commit = resolveCommit();
  remote(`mkdir -p ${state} && mkdir ${state}/lock`, {
    step: `taking the lock (another deploy holds it; if none runs, remove ${state}/lock)`,
  });
  const scratch = mkdtempSync(join(tmpdir(), "wardrowbe-deploy-"));
  function locked() {
    const stamp = `${state}/dev-sha`;
    if (options.mode === "dev" && options.ifChanged && !options.refreshData &&
        remote(`cat ${stamp} 2>/dev/null || true`) === commit) {
      log(`dev already runs ${commit}`);
      return false;
    }
    checkDisk();
    if (options.mode === "live") {
      startLive(commit, build(commit, scratch), options.tag, options.allowMigration);
      prune();
      return true;
    }
    const before = snapshot();
    withCleanup(() => {
      const images = build(commit, scratch);
      remote(`rm -f ${stamp}`);
      startDev(commit, images);
      remote(`echo ${commit} > ${stamp}`);
      prune();
    }, () => {
      const after = snapshot();
      log(`live before:\n${before}\nlive after:\n${after}`);
      if (after !== before) throw new Error("Live containers changed during the dev deploy.");
      log("live containers untouched");
    });
    return true;
  }
  const done = withCleanup(locked, () => {
    rmSync(scratch, { recursive: true, force: true });
    if (!keepLock) remote(`rmdir ${state}/lock`, { step: "lock removal" });
  });
  if (done) log(`${options.mode} ${options.dryRun ? "dry run for" : "deployed"} ${commit}`);
}

if (import.meta.main) {
  try {
    deploy(process.argv.slice(2), { devUrl: process.env.WARDROWBE_DEV_URL });
  } catch (error) {
    console.error(error instanceof Error ? error.message : "Deploy failed.");
    process.exitCode = 1;
  }
}
