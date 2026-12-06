# Store and query a molecular conformer archive

Generate conformer ensembles for real activated-alkene candidates, compare native NPZ and memory-mapped .nptar storage, and inspect selective reads, allocation, timings and record integrity.

Run `sh launch.sh` (macOS/Linux) or `launch.cmd` (Windows), then run all cells of `demo.ipynb`.

The HTML readout and numerical exports are written to the sibling `readouts` directory. Generated calculations and archives are written to the sibling `results` directory.

Bundled input data: 16,304 bytes. Package versions are pinned by full Git commit SHA.

Expected runtime: about 101 seconds on one CPU core (Linux x86-64), including imports and readout generation. Environment setup and model downloads are excluded.
