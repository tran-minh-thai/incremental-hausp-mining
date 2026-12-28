# Superseded

No number of the paper uses these runs. The list of objects read from the input file stayed in memory through the whole batch, and
the heap was reported as one value per batch. `results-gen2/added-cells/live-mem/` measures the same cells with that list emptied
once the structures are built, and gives the build phase and the rest of the batch separately.
