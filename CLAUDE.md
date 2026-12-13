# docker-honeypot-ssh

## Workflow

À chaque nouvelle feature :
1. `scripts/test.sh` (tests locaux via Docker).
2. Commit + push sur `origin/main`.
3. Release GitHub si nécessaire : tag `vX.Y.Z` + `gh release create`.
4. `scripts/release.sh` : build amd64+arm64 et push `registry.bldwebagency.fr/docker-honeypot-ssh:latest` (+ tag de version si HEAD taggé). Lancer après le tag pour pousser aussi la version.

CI GitHub : `.github/workflows/test.yml` (tests sur PR), `release.yml` (build multi-arch + push GHCR + registry privé à la publication d'une release).
