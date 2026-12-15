Place your MP3 alarm/notification sounds in this directory.

Supported format: MP3 (44.1/32/24/22.05/16/12/11.025/8 kHz; mono or stereo;
16-bit sample size is recommended by the LaMetric API).

Files are sorted alphabetically. The first file is used on the first day the
application runs; the next calendar day advances to the next file. After the
last file, rotation starts again at the first file. The selection is persisted
in data/runtime_state.json.

The MP3 is served by this container over HTTP on port 8000. The LaMetric must
be able to reach NAS_HOST:8000 on your LAN.
