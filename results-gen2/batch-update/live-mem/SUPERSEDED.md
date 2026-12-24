# Not usable

The live-heap runs in this directory read the heap in a thread that slept 200 ms between two readings. Batches shorter than
that were often not read at all while the structures were live, which shows as peaks near zero, or below zero, for
EHAUSM-2020. The counts of patterns and nodes are right; the heap values are not.

`results-gen2/live-mem/` (plan `scripts/plans/live-heap.json`, analysis `analysis/analyze_live_heap.py`) replaces them.
