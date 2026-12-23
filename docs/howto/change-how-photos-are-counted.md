---
title: Change how photos are checked and counted
summary: Settings → Advanced → Detection and counting: the check interval, visit gap, minimum animal confidence and repeat filter; Save.
keywords: detection and counting, visit gap, confidence, repeat detections, check interval, recount
synonyms: leaves counted as deer, too many false animals, animals missed, stump counted as a deer, check more often, recount visits
section: Models and counting
order: 40
image: settings-detection.webp
disclaimers: forecast-limits
---
1. Open **Settings → Advanced** (click it to unfold), then **Detection and counting**.
2. Change what you need:
   - **Check for new photos every (min)**: how often it looks for new photos. Rarely changed.
   - **Visit gap (min)**: photos of the same animal closer together are one visit (default 10). Changing it
     regroups every visit.
   - **Minimum animal confidence**: how sure the detector must be (default 0.6). Raise it if leaves and shadows
     count as animals; lower it if animals are missed.
   - **Ignore repeat detections**: leaves out a bucket or stump the camera keeps calling an animal (default on).
3. Click **Save**.

![The Detection and counting card: check interval, visit gap, minimum animal confidence, ignore repeat detections, the folded expert settings, Save and Recount now](../images/settings-detection.webp)

- Changing the confidence or the repeat filter recounts every photo from the boxes already stored, in the
  background.
- **Recount now** does the same by hand, and shows when it last ran and what changed.

<details>
<summary>More detail</summary>

Photos with boxes that were never classified at the new value go through the models again. From a terminal:
`chforecast recount`. Slow NAS? See [the expert settings](tune-reading-from-a-slow-nas.md).

</details>
