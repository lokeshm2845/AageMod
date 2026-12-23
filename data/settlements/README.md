# Add villages the map is missing

Rural OpenStreetMap often misses the villages a highway runs through. A district can add its own list
(for example Census 2011 village points, or the gram panchayat list) as `data/settlements/<corridor id>.csv`:

```csv
name,lat,lon,kind,source
Example village,20.1234,84.4321,village,Census 2011
```

`kind` is one of `village`, `hamlet`, `town`, `school`, `health`, `activity`. Re-run
`python -m aagemod audit configs/<corridor id>.json` and the new stretches appear as hotspots with
their own fix packages. (No file ships for the two case-study corridors: we did not want to put
unverified locations in the results.)
