---
title: Change how photos are checked and counted
summary: Settings → Advanced → Checking and counting: how often it checks, the visit gap, how sure it must be, and repeat detections. Changes save by themselves.
keywords: checking and counting, detection and counting, visit gap, how sure it must be, confidence, repeat detections, check interval, recount
synonyms: leaves counted as deer, too many false animals, animals missed, stump counted as a deer, check more often, recount visits
section: Models and counting
order: 40
image: settings-detection.webp
disclaimers: forecast-limits
---
1. Open **Settings → Advanced**. **Checking and counting** is at the top.
2. Change what you need. Each change saves by itself:
   - **Check for new photos**: how often the server looks for them (usually every 5 min). Rarely changed.
   - **Visit gap**: photos of the same animal closer together are one visit (usually 10 min). Changing it
     regroups every visit.
   - **How sure it must be**: how sure the detector must be to count an animal (usually 60% sure). Raise it if leaves
     and shadows count as animals; lower it if animals are missed.
   - **Ignore repeat detections**: leaves out a bucket or stump the camera keeps taking for an animal (usually on).
     Still see one? [Say so once](leave-out-a-stump-or-salt-block.md), and the server remembers it.

![The Advanced screen: Checking and counting with a list or switch for each setting, For a slow NAS or cloud storage, Recount with the Recount now button, and rows for Detection models and Sync photos with storage](../images/settings-detection.webp)

- If a change can't be saved, the setting goes back to what it was and a message says why.
- Changing how sure it must be, or the repeat detections switch, recounts every photo from what's already stored, in
  the background.
- **Recount now** does the same by hand. The line beside it says when it last ran, how many photos it checked and how
  many changed.
- After an update that changes how photos are counted, the server recounts every photo once by itself, in the
  background. Nothing goes through the models again.

<details>
<summary>More detail</summary>

Photos with animals that were never classified at the new value go through the models again. From a terminal:
`chforecast recount`. Slow NAS? See [the settings for slow storage](tune-reading-from-a-slow-nas.md).

A recount also counts each photo once: a photo saved twice with the same content (another name, folder or storage)
becomes a duplicate. It leaves the original alone, and it never touches your files. Two boxes of different
animals that cover one animal count as one animal. Frames of one camera less than a minute apart count as one
animal too, unless the second animal is beside the first in a photo, is in more of the frames, the model is
sure of it (75% or more, or surer than of the first animal), or you taught it.

</details>
