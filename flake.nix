{
  description = "Europa GPS - web map of GPX car trips";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (s: f nixpkgs.legacyPackages.${s});
    in {
      packages = forAll (pkgs: rec {
        europagps = pkgs.callPackage ./nix/package.nix { };
        default = europagps;
      });

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = [ (pkgs.python3.withPackages (p: with p; [ fastapi uvicorn numpy pytest httpx ])) ];
        };
      });

      nixosModules.default = import ./nix/module.nix;
    };
}
