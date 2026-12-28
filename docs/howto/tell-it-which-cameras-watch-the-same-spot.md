---
title: Tell it which cameras watch the same spot
summary: Cameras that look at the same ground count a deer once. The server works it out from each camera's location and facing; Same spot as in the Cameras card sets it by hand.
keywords: same spot, same view, overlap, two cameras, double count, counted twice, view group, same land
synonyms: two cameras same deer, cameras pointing at the same place, deer counted twice, cameras overlap, combine cameras, cameras on the same food plot
section: Cameras and properties
order: 75
image: settings-camera-views.webp
disclaimers: none
---
Two cameras pointed at the same food plot see the same deer. Counted on their own, one deer walking by would be
two visits, and the forecast would think the spot is busier than it is. Cameras that watch the same spot count as
one: their photos within the visit gap (10 minutes) are one visit, even when the cameras are on different
properties (in a view with both), and the time they were running counts once. Each property still has its own
forecast.

**From the map (the usual way).** Give each camera its **Location** and **Facing** (and the **Field of view** and
**Sees up to**, if they differ from the usual 50 degrees and 30 m) ([how](set-camera-facing-and-field-of-view.md)).
The server works out which cameras' view cones overlap, and the top of the **Cameras** card lists them, for
example "Creek crossing and Meadow (from the map)".

**By hand.** Open the camera in **Settings → Cameras & properties → Cameras**, pick under **Same spot as**, and click
**Save**:

- **Work it out from the map:** the server decides (the starting setting).
- **No other camera:** counted on its own, whatever the map says.
- **These cameras:** check every camera that covers the same area, one or more. They all become one group with this
  camera, and each one's form shows the same group. Clear a check to take that camera out; the others stay together.
  A camera that's in another group already brings that group along: a line says which cameras join too, before you
  save. Cameras on another property can be checked as well (each property keeps its own forecast).

![The Cameras card: the cameras that watch the same spot listed at the top, and a camera open with Same spot as: These cameras, two of them checked](../images/settings-camera-views.webp)

- A setting by hand always wins over the map. Under the box, a line says what's set now and why.
- The forecast and its self-check are worked out again after a change; the Season log follows at once.
- In the CheapHunter app, a linked camera spot shows **Same spot as** and **Sees up to** too, with the same choices
  ([link a map spot](link-a-map-spot-to-a-camera.md)).
- These groups are for you only: a share key never sees them. It never sees where your cameras are either, unless it's a
  [Privileged key](share-with-a-property-owner.md) with **Camera places** checked.

<details>
<summary>More detail</summary>

Each camera sees a cone on the ground: as wide as its field of view, pointing the way it faces, as long as it sees.
Two cameras watch the same spot when at least a fifth of the smaller cone is inside the other one; cameras linked
through a shared neighbor are one group too. A camera with no location or no facing is never grouped from the map
(set it by hand if you know). Every property keeps its own visits and forecast. When the cameras of a group are on
different properties, a view with both counts the shared spot's visits and running hours once, on the property
whose cameras took more photos; the other property's copies are left out of the combined numbers only. A view of
one property alone is never changed. The list of single visits in the API
(`/api/v1/visits`) still keeps each property's own. See [how the numbers are made](read-how-the-numbers-are-made.md)
and docs/forecast-math.md.

</details>
