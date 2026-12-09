{ config, lib, pkgs, ... }:
let
  cfg = config.services.europagps;
  inherit (lib) mkOption mkEnableOption mkIf types;
in {
  options.services.europagps = {
    enable = mkEnableOption "Europa GPS map server";

    package = mkOption {
      type = types.package;
      default = pkgs.callPackage ./package.nix { };
    };

    host = mkOption { type = types.str; default = "127.0.0.1"; };
    port = mkOption { type = types.port; default = 8000; };

    dataDir = mkOption {
      type = types.path;
      default = "/var/lib/europagps/gpx";
      description = "Directory with daily GPX files (or a `raw/` subdirectory of it).";
    };

    sync = {
      enable = mkEnableOption "periodic sync of GPX files from Jottacloud with rclone";
      remotePath = mkOption {
        type = types.str;
        example = "jotta:Sync/europagps/raw";
        description = "rclone remote path holding the daily GPX files.";
      };
      configFile = mkOption {
        type = types.path;
        description = ''
          rclone.conf containing the Jottacloud remote (created with `rclone config`).
          Keep it outside the Nix store (e.g. via agenix/sops-nix), as it holds a token.
        '';
      };
      interval = mkOption {
        type = types.str;
        default = "15min";
        description = "How often to sync (systemd time span).";
      };
    };
  };

  config = mkIf cfg.enable {
    users.users.europagps = { isSystemUser = true; group = "europagps"; };
    users.groups.europagps = { };
    systemd.tmpfiles.rules = [ "d ${toString cfg.dataDir} 0755 europagps europagps -" ];

    systemd.services.europagps = {
      description = "Europa GPS map server";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      environment = {
        EUROPAGPS_DATA = toString cfg.dataDir;
        EUROPAGPS_CACHE = "/var/cache/europagps";
      };
      serviceConfig = {
        ExecStart = "${cfg.package}/bin/europagps serve --host ${cfg.host} --port ${toString cfg.port}";
        User = "europagps";
        Group = "europagps";
        CacheDirectory = "europagps";
        StateDirectory = "europagps";
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        NoNewPrivileges = true;
        Restart = "on-failure";
      };
    };

    systemd.services.europagps-sync = mkIf cfg.sync.enable {
      description = "Sync GPX files from Jottacloud";
      after = [ "network-online.target" ];
      wants = [ "network-online.target" ];
      serviceConfig = {
        Type = "oneshot";
        User = "europagps";
        Group = "europagps";
        StateDirectory = "europagps";
        # rclone refreshes the Jottacloud token in its config, so it needs a writable copy.
        LoadCredential = "rclone.conf:${toString cfg.sync.configFile}";
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        NoNewPrivileges = true;
        ReadWritePaths = [ (toString cfg.dataDir) ];
      };
      script = ''
        conf="$STATE_DIRECTORY/rclone.conf"
        [ -e "$conf" ] || cp "$CREDENTIALS_DIRECTORY/rclone.conf" "$conf"
        mkdir -p ${lib.escapeShellArg (toString cfg.dataDir)}
        ${pkgs.rclone}/bin/rclone sync \
          --config "$conf" \
          --include '*.gpx' \
          --max-delete 20 \
          ${lib.escapeShellArg cfg.sync.remotePath} ${lib.escapeShellArg (toString cfg.dataDir)}
      '';
    };

    systemd.timers.europagps-sync = mkIf cfg.sync.enable {
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnBootSec = "2min";
        OnUnitActiveSec = cfg.sync.interval;
      };
    };
  };
}
