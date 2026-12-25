# CheapHunter Forecast: rules for Claude

## Legal review before every commit and push

Before any `git commit`, `git push`, or anything else that publishes (a release, a tag, a Docker image, a deploy),
do a full legal review of what's about to go in or out. **Commit or push only if the overall legal risk is low.**
If anything is medium or high, don't commit or push. Instead, list each issue (what it is, which law or license,
how risky, the fix) and wait for the user. Say the outcome in your reply either way, e.g. "Legal review: low
risk, committed and pushed", plus anything notable. Agents working for a coordinator report the outcome to it.
On anything above low they stop, so the user can decide.

These are the same rules as the CheapHunter mobile app (`CLAUDE.md` in that repo), applied to the server. Review
the changes, and the server as a whole wherever the changes touch it:

1. **No owner data.** The server must never request, store, show, export, back up or share data about private
   landowners (names, addresses, values, legal descriptions, sale data or any other record attribute). A property
   is only the user's own label, note and an optional location they enter. Never add bulk export, mail merge or
   other mailing features for people. New Jersey (Daniel's Law, P.L.2020, c.125) and other protected-person
   address laws apply to anything the server might hold about other people.
2. **Data source terms.** For every outside data source (weather, now Open-Meteo, CC BY 4.0; cloud storage via
   rclone; anything new), record in docs/ who publishes it, its license or terms of use, the attribution it
   requires (shown in the web app and the README), rate limits, and whether caching and redistribution are
   allowed. Don't scrape sites that turn away automated clients.
3. **Third-party sites and lookups.** Fetch only from services the features need. No people-search sites or
   commercial data aggregators. Nothing about the user is sent anywhere except the requests those features need.
4. **Open-source licenses.** The server is GPL-3.0-or-later, so every new dependency must be compatible with it.
   That includes Python packages, the Docker base image and its packages, and **model weights and model code**:
   check the detector's and embedder's licenses, and note that YOLOv5/Ultralytics code is AGPL. Record licenses
   and attributions in the README or a third-party licenses file. Export tooling that only runs once keeps its
   own dependencies out of the server's runtime.
5. **Service usage policies.** Respect each provider's terms and rate limits (Open-Meteo free tier is
   non-commercial; cloud providers' API terms), and send an identifying User-Agent where asked. Cloud sign-in uses
   the provider's official OAuth flows, with no credential scraping. Never test with the user's real accounts.
6. **Location and personal data.** Keep the privacy wording (README and the web app) accurate whenever a new
   service is contacted. Photos and data stay on the user's own server. Weather requests send only rounded
   coordinates. No analytics, telemetry, phone-home or third-party accounts without a privacy review (CCPA and
   other state privacy laws, COPPA). Keep stored secrets (tokens, share keys, cloud credentials) out of logs and
   API responses.
7. **Hunting-specific laws.** Several states ban or restrict transmitting live game locations or trail-camera
   images for hunting. Share keys and the API must not expose trail-camera images or live sightings to other
   people unless a deliberate, documented, opt-in feature has passed a legal review. Never present forecasts,
   legal shooting hours, seasons or access as authoritative. Keep the "check your state's regulations" notes.
8. **Impersonation and trademarks.** Don't present another company's or agency's name, logo or branding as the
   server's own, and claim no endorsement. Reference projects (DeerCam, MegaDetector, BioCLIP) are credited, not
   rebranded.

"Low risk" means every item above either doesn't apply or is handled. When unsure, treat the risk as not low and ask.

## Other standing rules

- The repo will be public. Keep it generic: no personal names, real locations, coordinates, camera ids or paths.
- Never test with real Google or other provider accounts, and never open sign-in pages. Use local or fake data only.
- The user's photo archive is read-only. Ask before any write to it.
- Write unit tests and run sanity checks as you go. Fix any regression immediately, with a test.
- Clean up what you start: stop any servers or processes you launched for a task.
- Admin settings (photo source, cloud sign-in, folders, storage, backup and merge, detection models, Teach,
  location, animals, Advanced) live only in the server's own Settings; the mobile app opens them signed in and
  doesn't rebuild them. Field-use settings and features (camera spots, the forecast view, logging a visit, share
  links) must stay mirrored: if one is added to or removed from the server (web app or API), update the app to
  match, and vice versa.
- Sanity checks include a UX-gap pass with realistic, clustered data:
  - clutter (many cameras, long names, empty states, overlapping items);
  - selection and focus (a picked item is clearly shown, and there's an obvious close back to the full view);
  - no dead ends (every view of an item reaches its popular actions and edit; there's always a way back);
  - no blocking UI (nothing covers buttons, no tap-away to dismiss, no click-through);
  - ambiguous clicks on overlapping targets get a chooser.
  List any gaps found in the report.
