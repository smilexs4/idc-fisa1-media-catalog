# Local catalog run

```json
{
  "files": 39,
  "status": {
    "error": 8,
    "ok": 30,
    "skipped": 1
  },
  "statusAgreement": "39/39",
  "fieldAccuracy": {
    "real files (reference)": "96/96",
    "synthetic (ground truth)": "30/30"
  },
  "previews": 30,
  "reprocessing": {
    "recordsBefore": 39,
    "recordsAfter": 39,
    "identical": true
  },
  "duplicateGroups": [
    [
      "edge/afise/broken__empty.png",
      "edge/clipuri/broken__empty.mp4"
    ],
    [
      "edge/afise/broken__not_an_image.jpg",
      "edge/clipuri/broken__not_a_video.mp4",
      "edge/misc/notes_uploaded_by_mistake.txt"
    ],
    [
      "edge/afise/elephants_dream__afiș_românesc.jpg",
      "edge/afise/MV5BMzI3NTFlOGUtOWE2MS00NDliLWJmODgtYTY3NDA5MmIzMjg5XkEyXkFqcGc@._V1_.jpg",
      "raw/afise/elephants_dream__poster.jpg"
    ],
    [
      "edge/afise/Screenshot (12).png",
      "raw/afise/own__screenshot_1920x1080.png"
    ],
    [
      "edge/clipuri/sintel__trailer_480p_copy.mp4",
      "raw/clipuri/sintel__trailer_480p.mp4"
    ]
  ],
  "processingMs": {
    "image": {
      "median": 95,
      "max": 262,
      "n": 15
    },
    "video": {
      "median": 255,
      "max": 641,
      "n": 23
    },
    "other": {
      "median": 1,
      "max": 1,
      "n": 1
    }
  }
}
```

## Mismatches

| file | field | expected | got |
|---|---|---|---|
| none | | | |
