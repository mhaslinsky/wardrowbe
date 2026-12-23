# Deploying the home install

The home install runs on the host reached by `ssh wardrobe-ct`. It has a main site (port 8080) and a dev site (port 8090). Both scripts run from a checkout on a machine with Node 24, git, ssh and Docker inside WSL.

## Dev site

```bash
node scripts/deploy.mts dev                  # the tip of deploy/home
node scripts/deploy.mts dev --if-changed     # does nothing when dev already runs it
node scripts/deploy.mts dev --refresh-data   # also copies live's database and uploads in
```

The dev site has its own containers, network, database, Redis, uploads and secrets. It has no AI, mail, notification, Home Assistant or PostHog keys. A refresh removes notification channels, pending notifications, access tokens, family invites and saved AI endpoints from the copy. The deploy fails if a live container's ID or start time changes while it runs.

Set `WARDROWBE_DEV_URL` when the dev site is served from an address other than `http://10.0.0.207:8090`.

## Release

```bash
node scripts/release.mts <sha>                    # tags it and writes the GitHub release
node scripts/deploy.mts live --tag v2026.12.23    # puts the tag on the main site
```

`live` dumps the database into `/opt/wardrowbe/backups`, switches the images and checks the site. When the site does not answer, it puts the previous images back and exits with an error.

A release that holds a migration stops unless `--allow-migration` is given. Going back does not undo a migration; restore the dump if the old version needs the old schema.

## Options and failures

- `--dry-run` prints every command for the host and changes nothing there.
- `--full-build` is needed the first time, and whenever `backend/Dockerfile`, the requirements files, the entrypoint or `.dockerignore` change. Other deploys replace only the code layer of the last full image.
- The script refuses to start when the host is low on disk. It removes only older images that it built, never the live ones or the ones before them.
- One deploy runs at a time. If a run was killed and left its lock behind, remove it with `ssh wardrobe-ct rmdir /opt/wardrowbe-deploy/lock`.
