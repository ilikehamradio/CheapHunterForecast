---
title: Set which way a camera faces, and how wide it sees
summary: In the Cameras card, drag Facing to the compass direction and Field of view to its width; a small compass shows the cone.
keywords: facing, direction, compass, field of view, cone, degrees, angle
synonyms: camera direction, which way does my camera point, camera angle, view cone, north facing, how wide does it see
section: Cameras and properties
order: 70
image: settings-cameras.webp
disclaimers: none
---
1. Open **Settings → Cameras & properties → Cameras** and click the camera to open it.
2. **Facing:** drag its slider, or type the degrees: `0` is north, `90` east, `180` south, `270` west. Stand behind
   the camera and point your phone's compass app the way the camera looks.
3. **Field of view:** how wide it sees, in degrees (`1` to `360`). Most trail cameras see about 40 to 60 degrees;
   the manual or box usually says.
4. Click **Save**.

![The Cameras card with Facing and Field of view sliders and the small compass with a cone](../images/settings-cameras.webp)

- The small compass shows a cone as wide as the field of view, pointing the way the camera faces (north is up).
- Each starts as *not set*. Unchecking **Set facing** or **Set field of view** clears it again.
- These are records only: nothing is processed again, nothing is fetched from a map service, and a share key never
  sees them.
- The CheapHunter app can copy them to a map spot ([link a map spot](link-a-map-spot-to-a-camera.md)).

<details>
<summary>More detail</summary>

With a facing but no field of view, the cone is drawn dashed at a typical width. A camera's own **Location** is
optional and only a record too (it's filled in from the photos when they carry GPS): weather and sun times always
come from the camera's property, or the default location.

</details>
