# Run the same parameter study serially and in parallel

Run a parameter study serially and with worker processes, checking numerical agreement alongside the timing comparison.

Run launch.sh (macOS/Linux) or launch.cmd (Windows), then run all notebook cells.
Inputs are relative to this folder; bundled data: 0 bytes (<10 MB).
The final cell saves ../readouts/parallel_parameter_scan.html and numerical NPZ/JSON outside the bundle.
Package versions use full Git commit SHAs in environment.yml. First launch needs Git/internet.
