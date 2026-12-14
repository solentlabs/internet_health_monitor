# Installing on NixOS

The other ways to install are in the
[README § Installation](../.github/README.md#installation).

IHM is not in nixpkgs. NixOS runs Home Assistant with a short PATH and
without installing Python packages, so the configuration has to supply
IHM's core package, `ping` and `traceroute`
([REFERENCES.md § R31](REFERENCES.md#r31-home-assistant-on-nixos)):

```nix
services.home-assistant = {
  extraComponents = [ "ping" ];  # puts ping on Home Assistant's PATH
  extraPackages = ps: [
    (ps.buildPythonPackage rec {
      pname = "solentlabs_internet_health_monitor_core";
      version = "0.3.1";
      pyproject = true;
      src = ps.fetchPypi {
        inherit pname version;
        hash = "sha256-hBJw9STdUXXXOhbkyMhM+WLsSNfhl7CYNefn0aChREg=";
      };
      build-system = [ ps.hatchling ];
      dependencies = [ ps.aiohttp ];
    })
  ];
};
systemd.services.home-assistant.path = [ pkgs.traceroute ];
```

1. Copy `custom_components/internet_health_monitor` from the matching
   release into `/var/lib/hass/custom_components`, owned by `hass`.
2. Run `nixos-rebuild switch`, then add the integration.

`version` and `hash` are for release 0.3.1; for another release, change
both to match it (PyPI lists each file's SHA256).
