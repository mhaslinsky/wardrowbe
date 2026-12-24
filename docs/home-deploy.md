# Deploying the home install

The home install runs on the host reached by `ssh wardrobe-ct`. It has a main site (port 8080) and a dev site (port 8090). Both scripts run from a checkout on a machine with Node 24 and git. The deploy script also needs ssh and Docker inside WSL.

## Dev site

```bash
node scripts/deploy.mts dev                  # the tip of deploy/home
node scripts/deploy.mts dev --if-changed     # does nothing when dev already runs it
node scripts/deploy.mts dev --refresh-data   # also copies live's database and uploads in
```

The dev site has its own containers, network, database, Redis, uploads and secrets. It has no AI, mail, notification, Home Assistant or PostHog keys. A refresh removes notification channels, pending notifications, access tokens, family invites and saved AI endpoints from the copy. The deploy fails if a live container's ID or start time changes while it runs.

The dev site is served at `https://twill-dev.haslinsky.net` behind Cloudflare Access; set `WARDROWBE_DEV_URL` for another address. Its proxy accepts only the tunnel host and the host itself. The maps from an Access email to an account are copied on the host from live's `/opt/wardrowbe/local-patches/nginx-default.conf.template`; they hold addresses and stay out of this repository.

### Keeping it up to date

`node scripts/follow-dev.mts` brings dev to the tip of `deploy/home` and does nothing when it is already there. It checks out the new commit where it runs, so give it a checkout of its own. A scheduled task on the build machine, `wardrowbe-dev-follow`, runs it every 10 minutes. After three failures in a row it posts one Operator Ask and leaves that commit alone; the next commit is tried again. An update that reached dev but ended with an error is reported too. Its log and state are in `~/.local/state/wardrowbe-dev-follow`. Delete `state.json` there to try the same commit again.

## Main site

A release is a `vYYYY.MM.DD[.n]` tag on a commit of `deploy/home`.

```bash
node scripts/release.mts <sha>                    # tags it, with the changes in the tag's message
node scripts/deploy.mts live --tag v2026.12.23    # puts the tag on the main site
```

`live` dumps the database into `/opt/wardrowbe/backups`, switches the images and checks that the site answers and every app container runs the new images, twice in a row without a restart. When that fails, it puts the previous images back and exits with an error.

A release that holds a migration stops unless `--allow-migration` is given. With it, `live` stops the backend and both workers, dumps, migrates and then switches. If the run fails once the database has moved to the new version, or its version cannot be read, the old images are not started. Going back then means restoring the dump by hand and starting `wardrowbe-home:backend-previous` and `frontend-previous`. The error names the dump only if it fits those images, and says so when none is recorded. `/opt/wardrowbe-deploy/pre-migration-dump` holds its path until a release ends well.

If the connection to the host is lost while the migration runs, the script cannot know whether it finished. It starts nothing, leaves the site down and keeps the deploy lock, which also blocks dev deploys. The error lists three steps: wait until no migration container runs, remove the lock, and run the same command again.

## Options and failures

- `--dry-run` prints every command for the host and changes nothing there.
- Deploys replace only the code layer of `wardrowbe-home:backend-full`. `--full-build` builds that image again, and is needed whenever `backend/Dockerfile`, the requirements files, the entrypoint or `.dockerignore` change.
- A new host has no `backend-full` image. Either run the first deploy with `--full-build`, or label a backend image that is already there, naming the commit it was built from: `echo 'FROM <image>' | docker build --label wardrowbe.commit=<sha> -t wardrowbe-home:backend-full -`.
- The script refuses to start when the host is low on disk. It removes only older images that it built, never the live ones or the ones before them.
- One deploy runs at a time. If a run was killed and left its lock behind, first check that `ssh wardrobe-ct docker ps --filter label=com.docker.compose.oneoff=True` lists no migration, then remove the lock with `ssh wardrobe-ct rmdir /opt/wardrowbe-deploy/lock`.
