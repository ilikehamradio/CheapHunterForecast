---
title: Set where a camera is, which way it faces, and how far it sees
summary: In Settings → Cameras & properties → Cameras, tap the camera, set Where it is, which way it faces, how wide and how far it sees; a small compass shows the cone.
keywords: facing, direction, compass, field of view, cone, degrees, angle, location, range, sees up to, distance
synonyms: camera direction, which way does my camera point, camera angle, view cone, north facing, how wide does it see, camera coordinates, camera range, how far does my camera see
section: Cameras and properties
order: 70
image: settings-cameras.webp
disclaimers: none
---
1. Open **Settings → Cameras & properties → Cameras** and tap the camera to open it.
2. **Where it is:** paste the camera's latitude and longitude ([find them](find-your-latitude-and-longitude.md)), or
   stand at the camera and tap **Use mine** (it shows on a secure https:// page). It's
   filled in from the photos when they carry GPS.
3. **It faces:** pick the direction from the list. Stand behind
   the camera and point your phone's compass app the way the camera looks.
4. **How wide it sees** (its field of view): pick it from the list. Most trail cameras see about 40 to 60 degrees;
   the manual or box usually says.
5. **How far it sees:** how far it notices animals; pick it from the list. Leave **Usual (30 m)** if you're not sure (about
   what a trail camera's trigger and flash reach).
6. Tap **Save**.

![A camera open for editing: Where it is with Use mine, a small compass with a cone pointing southeast beside It faces, How wide it sees and How far it sees, then Same spot as and Save](../images/settings-cameras.webp)

- The small compass shows a cone as wide as the camera sees, pointing the way it faces (north is up).
- All of it is optional. Pick **Not set** to clear the direction or the width again.
- With a location and a direction, the server works out which cameras look at the same ground, so a deer that walks
  past two of them counts once ([same spot](tell-it-which-cameras-watch-the-same-spot.md)).
- Nothing is processed again, and nothing is fetched from a map service. A share key never sees any of
  it, except a [Privileged key](share-with-a-property-owner.md) with **Camera places** checked.
- Paired as admin, the CheapHunter app can send a map spot's location, facing and field of view here, and set
  how far it sees ([link a map spot](link-a-map-spot-to-a-camera.md)).

<details>
<summary>More detail</summary>

With a direction but no width, a typical width (50 degrees) is
used to work out the same spot. Weather and sun times come from the camera's property; a property with no location of
its own can use its cameras' spots.

</details>
