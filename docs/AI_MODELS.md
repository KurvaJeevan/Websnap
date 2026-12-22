# Face-recognition models and licences

WedSnap detects faces with **YuNet** and creates face templates with **SFace**, both from the OpenCV Model Zoo, and runs
them locally through OpenCV. Nothing is sent to any cloud service. No age, gender, ethnicity or other attribute is inferred.

| Part | Code | Weights | Notes |
|---|---|---|---|
| YuNet (detection) | OpenCV (Apache-2.0) | MIT, per the Model Zoo | Check the terms of the face-detection training data before commercial use |
| SFace (recognition) | OpenCV (Apache-2.0) | Apache-2.0, per the Model Zoo | The training data is reported to derive from MS-Celeb-1M, a dataset Microsoft withdrew. Treat this as an open question for any commercial release |
| InsightFace pretrained | n/a | **Not used.** Weights are non-commercial | |

**Personal use:** fine to prototype with. **Before selling WedSnap:** have the dataset question reviewed (ideally by a
lawyer), and if needed switch to a model whose training data and weights are clearly licensed for commercial use.
Models sit behind the `Detector/Embedder` code in `backend/app/services/faces/`; each stored template records its
`model_version`, and templates from different models are not comparable, so a model change means re-processing photos.

`python -m app.scripts.download_models` saves the files to `backend/models/` and records their SHA-256 hashes in
`models/MODELS.json`.

## Accuracy: not yet measured
These models could not be downloaded or run in the environment where this code was written. Everything around them is tested
with a stand-in, but **matching quality on real wedding photos is unmeasured.** Run the protocol in
`docs/REAL_WEDDING_CHECKLIST.md` before trusting it, and tune the per-event "Matching strictness" setting
(default cosine 0.363).

Similarity scores are never shown as certainty. Guests see "possible matches", and "Likely you" only for stronger ones.
