# Contributing

## Documentation is part of a change

A change is not complete until its user-facing documentation matches the implemented behavior, including the README, relevant how-to sources, install guides, API/configuration reference and screenshots where affected.

- Update the source pages in `docs/howto/`, not just the generated guide. Run `node tools/docs/build.mjs` to refresh the combined guide and bundled help; run `node tools/docs/build.mjs --check`, `node tools/docs/check-links.mjs` and build the help site before submitting.
- Capture affected UI screenshots from the actual running application using the repository's screenshot tools and disposable demo data. Never use real keys, personal locations or private photos. Do not edit screenshots to simulate behavior. Review the resulting images, alt text and all references. If capture is blocked, explicitly record which images still need to be replaced.
- Keep both CheapHunter and CheapHunterForecast guides consistent when shared UI changes. Forecast pins the app source in its Dockerfile; verify the pinned version rather than describing unreleased behavior as shipped.
- Run the relevant test/build commands in the README. Record any untested platform or external dependency and do not claim a test passed if it wasn't run.
- Preserve human and third-party license credits. Do not add automated contributor credits or co-author trailers.

