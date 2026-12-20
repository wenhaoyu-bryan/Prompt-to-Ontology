# Product screenshots and recordings

## Building an ontology with the CLI

**Prompt-to-Ontology [v0.6.0](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/tree/c60226920027bbc1476bfca889b7fbda4a884136) · 1:25 · English · 1080p** · [Open MP4](https://github.com/user-attachments/assets/749f8fec-b160-4c6a-aa73-3a7224707815) · [English captions](prompt-to-ontology.en.srt)

> Build an ontology that explains which items I can return 20 days after delivery.

https://github.com/user-attachments/assets/749f8fec-b160-4c6a-aa73-3a7224707815

| Start | What to look for |
| --- | --- |
| 0:00 | A coding agent reads the prompt and [four synthetic files](../sample-data/retail-returns/). A shared order ID connects each item to its order. |
| 0:12 | The agent models shipments and deliveries as separate types. Only delivery starts the return window. |
| 0:20 | The [CLI](../docs/ontology-cli.md) previews and applies the agent’s model, then validates 5 object types, 4 link types, 20 objects and 18 links. |
| 0:29 | The model graph shows allowed relationships. The object graph connects an order to the policy in effect at purchase. |
| 0:46 | The same day-20 check returns three outcomes. The evidence for `LINE-B` leads to a 14-day policy. |
| 1:00 | A 21-day preview changes the result and leaves the saved policy intact. |
| 1:08 | An agent queries the built-in retail package over MCP. The final case shows why `LINE-C` stays unknown. |

The graph footage shows the custom workspace built for the film. The decision trace and policy comparison animate actual CLI responses. The MCP segment uses the separate built-in package from the [quick start](../README.md#quick-start). Both use the same public inputs.

The video combines accelerated terminal input, edited browser captures, English on-screen text and an original instrumental score.

## Retail Returns in Graph Explorer

These captures show the running application with the [public sample](../sample-data/retail-returns/) at `2026-12-06T12:00:00Z`. [Open the walkthrough](../README.md#trace-a-decision-to-its-sources) · [查看中文说明](../README.zh-CN.md#从判定追到原始记录)

| View | English | 中文 |
| --- | --- | --- |
| LINE-B, 20 days after delivery | [Decision trace](retail-returns/trace-en.png) | [判定依据](retail-returns/trace-zh.png) |
| Order to policy binding | [Model](retail-returns/model-en.png) | [模型](retail-returns/model-zh.png) |
| ORD-B expanded | [Objects](retail-returns/objects-en.png) | [对象关系](retail-returns/objects-zh.png) |
| LINE-C, delivery missing | [Evidence gap](retail-returns/gap-en.png) | [证据缺口](retail-returns/gap-zh.png) |

The [design study](../docs/graph/graph-views.md) preserves the earlier prototype separately.

## Pet Food recording archive

This early Pet Food workflow was recorded on **2026-11-02** in the light theme. The video follows one small assisted import through review, application, verification, and a live DeepSeek query about the imported data.

The [recording manifest](demo-capture.json) records the original capture version, commit, and file checksum. The historical source is pinned at [`archive/v0.6.0`](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/tree/refs/tags/archive/v0.6.0). Current software is available from [Latest release](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest).

## Archived Pet Food workflow recording

https://github.com/user-attachments/assets/0e0b9ad5-71e1-483a-8989-9ebf2512f713

[Download archived MP4 (1:43, 1080p)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/download/archive/v0.6.0/prompt-to-ontology-v0.6.0-demo.mp4)

The 103.2-second MP4 uses H.264 video at 1920 × 1080, 30 fps, and AAC instrumental music. Short English captions sit above the actual application viewport. There is no synthetic narration. Navigation, idle time, and four repetitive approvals are cut; several real frames are held for readability. The opening graph is a result teaser. The goal/upload close-up is a second take using the same inputs, joined to the original successful model run. Application content and model outputs are not fabricated or replaced.

### What the recording demonstrates

- The [three source files](recording-sample/) add **PF101** (Harbor Cat Chicken Recipe), **ING101** (chicken), **ING102** (brown rice), and two `CONTAINS` relationships to an already seeded Pet Food graph. This is an incremental import, not an empty-graph rebuild.
- The assisted-build run calls DeepSeek against the existing ontology. Its proposal omitted the optional `ingredient_order` property; the recording shows the human mapping correction before confirmation.
- All five candidates are approved through Review Queue and applied. The runtime verification returns `applied: true`, `graph_matched: true`, and `status: matched`, finding all three expected objects and both relationships.
- The typed question is **“Which ingredients are in PF101? Show the supporting relationships.”** The recorded response reports `planner_llm_used: true` and `answer_llm_used: true`, provider `deepseek`, model `deepseek-flash`, and the actual tool `get_product_risk_explanation`.
- The answer returns chicken and brown rice, with two supporting runtime relationships. The path view opens Graph Explorer, which independently reports a matching relationship. These returned relationships are not original file-row or document citations. The video makes no food-safety or general Agent-accuracy claim.

The recording uses an isolated, disposable Docker stack, synthetic source files, and a privately configured backend key. It does not reset the regular acceptance environment or capture credentials. Raw recordings, runtime state, and full API responses remain outside Git history.

| Start | Scene |
| --- | --- |
| 0:00 | Explore the graph |
| 0:05 | Describe the goal and upload sources |
| 0:15 | DeepSeek mapping proposal |
| 0:25 | Human relationship-mapping correction |
| 0:32 | Preview candidate changes |
| 0:38 | Submit for review |
| 0:42 | Inspect and approve a candidate |
| 0:52 | Apply the approved batch |
| 0:58 | Verify against the runtime graph |
| 1:02 | Ask the Analyst Agent about PF101 |
| 1:11 | Inspect the answer, tool call, and model run |
| 1:25 | Follow the returned relationship path |
| 1:32 | Check the runtime relationship |
| 1:38 | Explore the code and music credit |

### Music credit

“[Inspired](https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1600022)” — Kevin MacLeod ([incompetech.com](https://incompetech.com/)). Licensed under [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/).

The track is a 103.2-second excerpt with fades and loudness adjustment. This credit also appears in the end card. The third-party music retains its CC BY 4.0 license; the repository's MIT license does not replace it. The video binary is hosted as a GitHub video attachment and a Release asset, outside Git history.

## Screenshots from the Pet Food workflow

All screenshots are unretouched captures of the actual 1600 × 900 application viewport. The fixed reference test is separate from the live Agent query.

| File | Captured state |
| --- | --- |
| `dashboard.png` | Seeded graph before the incremental import |
| `build-sources.png` | Goal and three uploaded source files |
| `data-profile.png` | Source field profiles in assisted build |
| `data-pipeline.png` | Product source-to-ontology mappings |
| `build-preview.png` | Three object candidates and two relationship candidates |
| `build-verified.png` | Applied import matched against the runtime graph |
| `review-queue.png` | Pending PF101 candidate in the detail drawer |
| `ontology-manager.png` | PetFoodProduct definition drawer |
| `graph.png` | Runtime graph overview after the incremental import |
| `verified-questions.png` | Fixed Q03 reference answer and checked-in CSV evidence |
| `graph-evidence.png` | PF101 neighborhood and matching runtime relationship |
| `analyst-agent.png` | Actual DeepSeek answer about PF101's ingredients |
| `query-tools.png` | Recorded query tool and arguments |
| `query-model.png` | Run details, provider, and model |
| `query-evidence.png` | React Flow path for the returned relationship |
| `demo-poster.png` | Actual Graph Explorer frame for sharing |

## Refresh the captures

1. Start an isolated stack from the version being demonstrated. Use English, the light theme, and a 1600 × 900 viewport. Configure the backend privately and keep keys and model configuration forms out of captures.
2. Capture Dashboard before importing. Upload the three files in `recording-sample/` and enter the build goal: “Connect this cat food to its ingredients, then help me inspect the recipe.” Inspect the actual model proposal; resolve missing or ambiguous mappings rather than hiding them.
3. Confirm mappings and inspect the preview. Submit the plan to Review Queue, inspect each candidate, approve the five changes, and apply the batch. Verify that the expected objects and relationships match Neo4j. Preserve the distinction between submission, approval, application, and graph verification.
4. Ask the PF101 question above through the Analyst Agent. Confirm the response's planner/answer model flags, inspect the recorded tool and returned relationships, and open the path in Graph Explorer. A fallback run must be labeled as a fallback, not as a live model result.
5. Separately capture the PetFoodProduct definition drawer and Q03 reference test. Wait for the Q03 answer to include `ING001 is first`; its checked-in CSV evidence is separate from the runtime Agent evidence.
6. Edit the real captures into a video shorter than two minutes. Use brief captions and restrained music; remove idle time and redundant actions. Check every cut for leftover recording overlays, errors, stale UI, and secrets. Decode the complete final file, inspect its frames and audio level, and check duration, codecs, dimensions, and size.
7. Refresh both READMEs, the screenshots, poster, capture metadata, and chapter times together. Verify public playback and download after publishing.

### Publish the inline player

Use a GitHub CLI version that supports native attachments (`gh pr create --help` must list `--attach`; this refresh used **2.103.3**). Upload the finished MP4 with a normal PR body, for example:

```bash
gh pr create --title 'docs: refresh product demo' \
  --body-file /tmp/demo-pr.md \
  --attach /absolute/path/to/prompt-to-ontology-workflow-demo.mp4
```

Use a version-neutral attachment filename so the player title describes the workflow. Renaming or reuploading the same recording does not change its captured version, original filename, or SHA-256 in `demo-capture.json`.

Copy the returned `https://github.com/user-attachments/assets/...` URL into a standalone paragraph in the project history section of both READMEs and in the recording notes. GitHub renders a native video player. Keep a Release asset as the MP4 download fallback; append an asset only when the existing release permits it, and never move an existing release tag to publish media. If an attachment command reports a partial failure, inspect the PR before retrying so it is not duplicated.

This is a documentation/media change with release impact **None**. It does not require a new product version. CI and branch protection still apply to the PR.
