# Europa GPS

Web map of car trips from daily GPX files (`YYYY-MM-DD-from-to.gpx`).
FastAPI backend + Leaflet frontend. Tracks are simplified at four levels of
detail and cached; finer levels load as you zoom. New/changed files are picked
up automatically (rescan at most every 10 s).

## Run locally

```bash
python -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/europagps serve --data /path/to/europagps --cache ./.cache
```

`--data` may point at the folder containing the files, or at a folder with a `raw/` subfolder.
Merged files (`2019.gpx`) and sync-conflict copies are ignored.

## NixOS

The app uses only relative URLs, so it works both at a domain root and under a
sub-path such as `https://raaserv.no/europa/`.

### Why a sub-path (basic auth)

Browsers only reuse saved Basic-auth credentials within one origin (same host),
so `a.raaserv.no` and `b.raaserv.no` never share a password. Serving the app under
`raaserv.no`, which already has `basicAuthFile`, means phones reuse the login they
already have. (Sharing across subdomains would need cookie-based SSO, e.g. Authelia
or oauth2-proxy with a `.raaserv.no` cookie.)

### Non-flake config (like bobserv-nixos)

```nix
let
  europagps = builtins.fetchGit { url = "https://github.com/berland/europagps.git"; ref = "main"; };
in {
  imports = [ "${europagps}/nix/module.nix" ];

  services.europagps = {
    enable = true;                                 # listens on 127.0.0.1:8000
    sync = {
      enable = true;
      remotePath = "jotta:Sync/europagps/raw";     # see `rclone lsd jotta:`
      configFile = config.sops.secrets.rclone_conf.path;
    };
  };

  services.nginx.virtualHosts."raaserv.no".locations = {
    "= /europa".return = "301 /europa/";
    "/europa/".proxyPass = "http://127.0.0.1:8000/";   # trailing slash strips the prefix
  };
}
```

The `raaserv.no` vhost's `basicAuthFile` is inherited by the new locations.

With flakes, use `inputs.europagps.nixosModules.default` instead of the import.

### Jottacloud via rclone

rclone has a native Jottacloud backend, so no jotta-cli daemon is needed.
On any machine: `rclone config` → new remote `jotta`, type `jottacloud`, and use a
*personal login token* (Jottacloud web → Settings → Security). Copy the resulting
`rclone.conf` to the server. Test with `rclone lsd jotta:`.

### Alternative: pull from a home server

Skip `sync.enable` and add a timer running `rsync -a --include='*.gpx' home-server:/path/raw/ /var/lib/europagps/gpx/`
as user `europagps`.
