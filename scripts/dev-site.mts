// What makes the dev site differ from live: its env, its sign-in proxy and its copy of the data.

export const devDirectory = "/opt/wardrowbe-deploy/dev";

// The only names the dev site is ever given. Nothing is read from live's env, so a key added
// there cannot reach dev.
export function devSettings(url: string): Record<string, string> {
  return {
    APP_URL: url,
    NEXTAUTH_URL: url,
    BACKEND_URL: "http://backend:8000",
    REDIS_URL: "redis://dev-redis:6379",
    STORAGE_PATH: "/data/uploads",
    TRUSTED_PROXY_COUNT: "1",
    BG_REMOVAL_PROVIDER: "rembg",
    AI_INTERNAL_ENABLED: "false",
    AI_VISION_ENABLED: "false",
    AI_TEXT_ENABLED: "false",
    STUDIO_DISABLED: "true",
  };
}

// Kept after the first deploy, because the database volume remembers its first password.
export const createSecrets = `umask 077
if [ ! -s ${devDirectory}/secrets.env ]; then
  random() { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \\n'; }
  password=$(random)
  : > ${devDirectory}/secrets.env.new
  chmod 600 ${devDirectory}/secrets.env.new
  {
    echo "SECRET_KEY=$(random)"
    echo "NEXTAUTH_SECRET=$(random)"
    echo "FORWARD_AUTH_SECRET=$(random)"
    echo "POSTGRES_PASSWORD=$password"
    echo "DATABASE_URL=postgresql+asyncpg://wardrobe_dev:$password@dev-postgres:5432/wardrobe_dev"
  } > ${devDirectory}/secrets.env.new
  mv ${devDirectory}/secrets.env.new ${devDirectory}/secrets.env
fi
# The host's default ACL beats umask, so the mode is set by name.
chmod 600 ${devDirectory}/secrets.env`;

// Only the tunnel host may send the Access header. 172.16.0.0/12 is Docker, which is where a
// request from the host itself comes from.
const allowed = ["10.0.0.206", "172.16.0.0/12", "127.0.0.1"];

// Live's maps from the Access email to an account hold people's addresses, so they are copied
// on the host, never read back and never written here.
export function copySignInMaps(source: string, target: string): string {
  const blocks = "/^map /{count++; open=1} open{print} open && /^}/{open=0} END{exit (count != 3 || open)}";
  return `umask 077
[ ! -e ${target} ] || chmod 600 ${target}
: > ${target}.new
chmod 600 ${target}.new
awk '${blocks}' ${source} > ${target}.new
# set -e ignores a command that starts with !, so this has to exit by hand.
if grep -qiE 'proxy_set_header|secret' ${target}.new; then exit 1; fi
mv ${target}.new ${target}`;
}

export function signInTemplate(template: string): string {
  const host = /^([ \t]*)proxy_set_header Host \$host;$/gm;
  if (!host.test(template)) throw new Error("The nginx template has no place for the sign-in headers.");
  const rules = [...allowed.map(address => `    allow ${address};`), "    deny all;"].join("\n");
  return template
    .replace(/^[ \t]*location /m, location => `${rules}\n\n${location}`)
    .replaceAll("${BACKEND_HOST}:${BACKEND_INTERNAL_PORT}", "backend:8000")
    .replaceAll("${NGINX_AI_TIMEOUT}", "600")
    .replaceAll("${NGINX_CLIENT_MAX_BODY_SIZE}", "50M")
    .replace(host, (line, indent) => [
      line,
      `${indent}proxy_set_header Remote-User $fa_user;`,
      `${indent}proxy_set_header Remote-Email $fa_email;`,
      `${indent}proxy_set_header Remote-Name $fa_name;`,
      `${indent}proxy_set_header X-Forward-Auth-Secret "\${FORWARD_AUTH_SECRET}";`,
    ].join("\n"));
}

// Runs in the same transaction as the restore, so the copy is never committed with them in it.
export const scrubSql = `DELETE FROM public.notification_settings;
DELETE FROM public.notifications WHERE status IN ('pending', 'retrying');
DELETE FROM public.personal_access_tokens;
DELETE FROM public.family_invites;
UPDATE public.user_preferences SET ai_endpoints = '[]';`;
