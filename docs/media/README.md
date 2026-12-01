# A run through the receiving desk

[Watch the film](https://master-626.github.io/batchlanding/watch.html) · [Download the MP4](walkthrough.mp4) · [English captions](walkthrough.vtt) · [Reproduce the browser test](../../scripts/browser-check.md)

These are original captures from one real Chrome session, using the repository's deterministic sample drops. The figures below are results from the fixture, not throughput claims.

| In the workbench | What to look for |
| --- | --- |
| [Receiving desk](receiving.png) | Three sample drops staged in an isolated inbox. |
| [Review the contract](review.png) | The zero-padded identifier stays text; the reviewer chooses integer units and ISO dates. |
| [Inspect the drift](drift.png) | Per-source differences distinguish column order changes from a broken contract. |
| [Land the first drop](ledger.png) | 1,200 input = 1,198 accepted + 2 rejected, with counts and input digests for each source. |
| [Investigate rejections](rejections.png) | Logical records 37 and 14 in sources 04 and 09. The invalid values themselves are not exposed. |
| [Stop on a structural fault](fault.png) | A renamed header in source 07 prevents any verified delivery. The failed entry remains queryable. |
| [Verify the corrected replay](corrected.png) | A new drop restores the header and fixes both row errors: 1,200 accepted, zero rejected. The downloaded Parquet file matched its receipt. |
| [Compare two deliveries](compare.png) | The difference is +2 accepted and −2 rejected, isolated to two source files. |
| [Review a version change](contract-diff.png) | The saved version changes units from integer to text without changing the identifier or column order. |

**Capture details.** Chrome 158.0.8127.38, 1,440 × 900 desktop viewport. No off-origin requests or unhandled browser exceptions during the scripted walkthrough. The recording is silent; nine captioned chapters are available in the player. Video SHA-256: `b1768e46cfb8820f719fc8f298996d1421fb5ef0788aec617dc5a475e6edd26e`.
