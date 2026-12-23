# Curve-radius accuracy on synthetic roads

Median error of the **safe speed** AageMod computes (km/h; + means we say the curve is safer than it is, which is the dangerous direction). 30 random traces per cell.

## Vertex noise 0.0 m

| True radius | safe speed | 5 m | 10 m | 20 m | 40 m | 80 m vertex spacing |
|---|---|---|---|---|---|---|
| 25 m | 26 km/h | +4 | +4 | +4 | +9 | +9 |
| 40 m | 33 km/h | -2 | -6 | -0 | -0 | +11 |
| 60 m | 41 km/h | -2 | -2 | -0 | -0 | +14 |
| 100 m | 53 km/h | -0 | -4 | -0 | -0 | -1 |
| 200 m | 75 km/h | -1 | -3 | -0 | -0 | -0 |
| 400 m | 106 km/h | -0 | -4 | -8 | -19 | -0 |

## Vertex noise 1.0 m

| True radius | safe speed | 5 m | 10 m | 20 m | 40 m | 80 m vertex spacing |
|---|---|---|---|---|---|---|
| 25 m | 26 km/h | +2 | +3 | +3 | +8 | +9 |
| 40 m | 33 km/h | -2 | -2 | -0 | +2 | +11 |
| 60 m | 41 km/h | -4 | -3 | -4 | -1 | +14 |
| 100 m | 53 km/h | -7 | -5 | -6 | -2 | -1 |
| 200 m | 75 km/h | -25 | -8 | -6 | -5 | +0 |
| 400 m | 106 km/h | -60 | -20 | -12 | -19 | -3 |

## Vertex noise 2.0 m

| True radius | safe speed | 5 m | 10 m | 20 m | 40 m | 80 m vertex spacing |
|---|---|---|---|---|---|---|
| 25 m | 26 km/h | -4 | +1 | +3 | +7 | +9 |
| 40 m | 33 km/h | -20 | -3 | -1 | +2 | +10 |
| 60 m | 41 km/h | -30 | -8 | -5 | -1 | +11 |
| 100 m | 53 km/h | -43 | -20 | -9 | -4 | -0 |
| 200 m | 75 km/h | -66 | -56 | -20 | -11 | +2 |
| 400 m | 106 km/h | -97 | -89 | -46 | -22 | -8 |
