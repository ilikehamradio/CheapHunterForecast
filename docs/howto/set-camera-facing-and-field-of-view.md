---
title: Set where a camera is, which way it faces, and how far it sees
summary: In the Cameras card, type the camera's Location, drag Facing and Field of view, and set Sees up to; a small compass shows the cone.
keywords: facing, direction, compass, field of view, cone, degrees, angle, location, range, sees up to, distance
synonyms: camera direction, which way does my camera point, camera angle, view cone, north facing, how wide does it see, camera coordinates, camera range, how far does my camera see
section: Cameras and properties
order: 70
image: settings-cameras.webp
disclaimers: none
---
1. Open **Settings → Cameras & properties → Cameras** and click the camera to open it.
2. **Location:** the camera's latitude and longitude ([find them](find-your-latitude-and-longitude.md)). It's
   filled in from the photos when they carry GPS.
3. **Facing:** drag its slider, or type the degrees: `0` is north, `90` east, `180` south, `270` west. Stand behind
   the camera and point your phone's compass app the way the camera looks.
4. **Field of view:** how wide it sees, in degrees (`1` to `360`). Most trail cameras see about 40 to 60 degrees;
   the manual or box usually says.
5. **Sees up to:** how far it notices animals, in meters (`3` to `150`). Leave it blank for the usual 30 m (about
   what a trail camera's trigger and flash reach).
6. Click **Save**.

![The Cameras card with a camera open: Location, the Facing and Field of view sliders with the small compass, Sees up to and Same spot as](../images/settings-cameras.webp)

- **In the [new pages](open-the-new-pages.md)**, the direction, the width and **How far it sees** are lists to pick
  from: click the camera in **Settings → Cameras & properties**.
- The small compass shows a cone as wide as the field of view, pointing the way the camera faces (north is up).
- Facing and field of view start as *not set*. Unchecking **Set facing** or **Set field of view** clears it again.
- With a location and a facing, the server works out which cameras look at the same ground, so a deer that walks
  past two of them counts once ([same spot](tell-it-which-cameras-watch-the-same-spot.md)).
- Nothing is processed again, and nothing is fetched from a map service. A share key never sees any of
  it, except a [Privileged key](share-with-a-property-owner.md) with **Camera places** checked.
- Paired as admin, the CheapHunter app can send a map spot's location, facing and field of view here, and set
  Sees up to ([link a map spot](link-a-map-spot-to-a-camera.md)).

<details>
<summary>More detail</summary>

With a facing but no field of view, the cone is drawn dashed at a typical width (50 degrees), and that width is
used to work out the same spot too. Weather and sun times always come from the camera's property, or the default
location, never from the camera's own location.

</details>
