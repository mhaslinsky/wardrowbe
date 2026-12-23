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
const liveHost = "wardrobe.haslinsky.net";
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
const freeGigabytes = { deploy: 2, fullBuild: 2, refresh: 1.5 };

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

type Settings = { runner?: Runner; log?: (line: string) => void; devUrl?: string };

export function deploy(args: string[], { runner = run, log = console.log, devUrl = "https://wardrobe-dev.haslinsky.net" }: Settings = {}) {
  const options = parseArgs(args);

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
    if (result.status !== 0) throw new Error(`${step} failed on ${host} (exit ${result.status}).`);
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

  function checkDisk() {
    const needed = freeGigabytes.deploy + (options.fullBuild ? freeGigabytes.fullBuild : 0) +
      (options.mode === "dev" && options.refreshData ? freeGigabytes.refresh : 0);
    const free = Number(remote("df -Pk /var/lib/docker | awk 'NR==2 {print $4}'", { dry: "999999999" })) / 1024 ** 2;
    if (!(free >= needed)) throw new Error(`Not enough disk on ${host}: ${free.toFixed(1)} GB free, ${needed} GB needed.`);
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
    if (label(backend, "") !== commit) {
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

  // Waits for the backend's health check and the sign-in page, on the host itself.
  const answers = (container: string, port: number, hostHeader = "") =>
    `answers() { for attempt in $(seq 1 60); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' ${container})" = healthy ] &&
  [ "$(curl -s -o /dev/null -w '%{http_code}' -m 4 ${hostHeader ? `-H 'Host: ${hostHeader}' ` : ""}http://127.0.0.1:${port}/login)" = 200 ] && return 0
  sleep 2; done; return 1; }
answers`;

  function prune() {
    const rows = remote(`docker image ls --no-trunc --filter label=${builtBy} --format '{{.Repository}}:{{.Tag}} {{.ID}}'`);
    const kept = new Set(remote(`for name in backend frontend backend-previous frontend-previous backend-full; do
  docker image inspect -f '{{.Id}}' wardrowbe-home:$name 2>/dev/null || true
done
docker ps -aq | xargs -r docker inspect -f '{{.Image}}'`).split("\n"));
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
docker exec wardrobe_postgres sh -c 'pg_dump -Fc -U $POSTGRES_USER -d $POSTGRES_DB' > "$work/live.dump"
echo 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;' > "$work/restore.sql"
docker exec -i wardrobe_dev_postgres pg_restore --no-owner --no-privileges -f - < "$work/live.dump" >> "$work/restore.sql"
cat >> "$work/restore.sql" <<'WARDROWBE_SQL'
RESET search_path;
${scrubSql}
WARDROWBE_SQL
docker exec -i wardrobe_dev_postgres psql -X -q -v ON_ERROR_STOP=1 --single-transaction -U wardrobe_dev -d wardrobe_dev < "$work/restore.sql" > /dev/null`,
      { step: "database copy" });
    remote(`docker run --rm --network none --user 0:0 --entrypoint sh -v wardrowbe_uploads_data:/live:ro -v wardrobe_dev_uploads_data:/data ${backend} -c 'find /data -mindepth 1 -delete && cp -a /live/. /data/'`,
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
${devCompose} run --rm --no-deps backend alembic upgrade head
${devCompose} up -d --no-build
${devCompose} up -d --no-build --no-deps --force-recreate nginx`, { step: "dev start" });
    remote(answers("wardrobe_dev_backend", 8090), { step: "dev health check" });
  }

  function startLive(commit: string, images: ReturnType<typeof build>, tag: string, allowMigration: boolean) {
    const query = (sql: string) => remote(
      `echo '${sql}' | docker exec -i wardrobe_postgres sh -c 'psql -X -At -U $POSTGRES_USER -d $POSTGRES_DB'`,
      { dry: "head" });
    const current = query("select version_num from alembic_version");
    const target = remote(`docker run --rm --network none --entrypoint alembic ${images.backend} heads`, { dry: "head (head)" })
      .split(" ")[0];
    const migrate = current !== target;
    if (migrate && !allowMigration) {
      throw new Error(`${tag} holds a migration (${current} to ${target}). Run again with --allow-migration.`);
    }
    remote(`docker tag "$(docker inspect -f '{{.Image}}' wardrobe_backend)" wardrowbe-home:backend-previous
docker tag "$(docker inspect -f '{{.Image}}' wardrobe_frontend)" wardrowbe-home:frontend-previous`, { step: "way back" });
    const stamp = new Date().toISOString().replaceAll(/[-:]|\..*/g, "");
    const dump = `${liveDirectory}/backups/pre-${tag}-${stamp}Z.dump`;
    remote(`umask 077
docker exec wardrobe_postgres sh -c 'pg_dump -Fc -U $POSTGRES_USER -d $POSTGRES_DB' > ${dump}
docker exec -i wardrobe_postgres pg_restore -l < ${dump} | grep -q 'TABLE DATA'`, { step: "database dump" });
    log(`dumped to ${dump}`);
    const counts = () => log(`migration and counts: ${["select version_num from alembic_version",
      "select count(*) from clothing_items", "select count(*) from outfits", "select count(*) from outfit_wears"]
      .map(query).join(" ")}`);
    counts();
    const tagAs = (backend: string, frontend: string) =>
      `docker tag ${backend} wardrowbe-home:backend\ndocker tag ${frontend} wardrowbe-home:frontend`;
    // nginx keeps the old container addresses until it restarts.
    const up = `cd ${liveDirectory}
${compose} up -d --no-deps --no-build --pull never backend worker image-worker frontend
docker restart wardrobe_nginx`;
    const check = answers("wardrobe_backend", 8080, liveHost);
    try {
      if (migrate) {
        remote(`${tagAs(images.backend, images.frontend)}
cd ${liveDirectory} && ${compose} run --rm --no-deps backend alembic upgrade head`, { step: "migration" });
      }
      remote(`${tagAs(images.backend, images.frontend)}\n${up}`, { step: "switch" });
      remote(check, { step: "health check" });
    } catch (error) {
      const reason = error instanceof Error ? error.message : String(error);
      log(`NOT released: ${reason} Going back.`);
      remote(`${tagAs("wardrowbe-home:backend-previous", "wardrowbe-home:frontend-previous")}\n${up}\n${check}`,
        { step: `going back (the site may be down; the dump is ${dump})` });
      const schema = migrate ? ` The migration may have run; the dump from before it is ${dump}.` : "";
      throw new Error(`${reason} The old version answers again.${schema}`);
    }
    counts();
    log("site answers");
  }

  const commit = resolveCommit();
  remote(`mkdir -p ${state} && mkdir ${state}/lock`, {
    step: `taking the lock (another deploy holds it; if none runs, remove ${state}/lock)`,
  });
  const scratch = mkdtempSync(join(tmpdir(), "wardrowbe-deploy-"));
  try {
    const stamp = `${state}/dev-sha`;
    if (options.mode === "dev" && options.ifChanged && !options.refreshData &&
        remote(`cat ${stamp} 2>/dev/null || true`) === commit) {
      log(`dev already runs ${commit}`);
      return;
    }
    checkDisk();
    const before = options.mode === "dev" ? snapshot() : undefined;
    try {
      const images = build(commit, scratch);
      if (options.mode === "dev") {
        remote(`rm -f ${stamp}`);
        startDev(commit, images);
        remote(`echo ${commit} > ${stamp}`);
      } else {
        startLive(commit, images, options.tag, options.allowMigration);
      }
      prune();
    } finally {
      if (before !== undefined) {
        const after = snapshot();
        log(`live before:\n${before}\nlive after:\n${after}`);
        if (after !== before) throw new Error("Live containers changed during the dev deploy.");
        log("live containers untouched");
      }
    }
    log(`${options.mode} ${options.dryRun ? "dry run for" : "deployed"} ${commit}`);
  } finally {
    rmSync(scratch, { recursive: true, force: true });
    remote(`rmdir ${state}/lock`);
  }
}

if (import.meta.main) {
  try {
    deploy(process.argv.slice(2), { devUrl: process.env.WARDROWBE_DEV_URL });
  } catch (error) {
    console.error(error instanceof Error ? error.message : "Deploy failed.");
    process.exitCode = 1;
  }
}
