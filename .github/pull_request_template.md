## Summary

<!-- What changes and why. Link the issue, if any. -->

## Operational impact

<!-- Affected profiles (prod, dev, grafana, lens, openwebui, security), services,
     data stores, and whether a deployment needs a restart, migration, or
     backup first. Write "None" if the change is documentation only. -->

## Checklist

- [ ] `./scripts/ci/validate.sh` passes.
- [ ] Connected surfaces from `SKILL.md` are updated (Compose, LiteLLM config,
      Grafana assets, `.env*.example`, `docs/`).
- [ ] `diagrams/*.mmd` are updated (standard Mermaid), or no service, network,
      profile, data store, or flow changed.
- [ ] A changed core guide's reader version in `docs-site/human/` is updated and
      stamped, or none of the five core guides changed.
- [ ] `mkdocs.yml` `nav:` is updated and `./scripts/maintenance.py docs build` passes,
      or no Markdown file was added, moved, or removed.
- [ ] New images are pinned by digest and new actions by commit SHA.
- [ ] `CHANGELOG.md` has an entry under `[Unreleased]`.
- [ ] No secrets, `.env` files, or private keys are committed.
