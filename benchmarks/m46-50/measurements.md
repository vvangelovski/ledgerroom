# Maintenance and Procurement

Medians across eleven runs. Brackets show the second and tenth sorted runs. Latencies in milliseconds. See the [protocol](README.md) for units and guarantees.

## Maintenance writes

| Adapter | SQL/action | Serial/s | Parallel/s | p50 | p95 | p99 | Read-ms | Bytes/action |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| plain | 3.00 | 658.98 | 1331 [1267, 1368] | 1.48 | 1.87 | 2.81 | 0.34 | 0.00 |
| pg | 3.00 | 652.69 | 1326 [1249, 1347] | 1.42 | 1.85 | 2.95 | 0.35 | 224.00 |
| simple | 4.00 | 476.31 | 958 [930, 981] | 1.99 | 2.63 | 4.12 | 0.35 | 256.00 |
| es | 7.00 | 429.00 | 755 [712, 782] | 2.25 | 2.82 | 3.47 | 0.42 | 384.00 |
| ledger | 4.00 | 475.01 | 1090 [1042, 1128] | 2.02 | 2.53 | 4.10 | 0.41 | 496.00 |
| plain_prepared | 3.00 | 692.01 | 1330 [1280, 1380] | 1.37 | 1.76 | 2.36 | 0.34 | 0.00 |
| pg_prepared | 3.00 | 684.26 | 1329 [1282, 1376] | 1.37 | 1.77 | 2.38 | 0.34 | 224.00 |
| simple_prepared | 4.00 | 524.65 | 958 [917, 976] | 1.83 | 2.32 | 2.94 | 0.33 | 256.00 |
| es_prepared | 7.00 | 476.13 | 769 [743, 829] | 2.02 | 2.61 | 3.89 | 0.38 | 384.00 |
| ledger_prepared | 4.00 | 541.66 | 1113 [1050, 1168] | 1.74 | 2.39 | 3.83 | 0.37 | 496.00 |
| b1 | 8.75 | 321.32 | 612 [504, 649] | 3.03 | 3.87 | 4.65 | 0.44 | 496.00 |
| b2 | 6.00 | 419.77 | 932 [910, 953] | 2.32 | 2.87 | 3.63 | 0.42 | 496.00 |
| b3 | 4.00 | 478.43 | 1097 [1068, 1101] | 2.02 | 2.60 | 3.84 | 0.43 | 496.00 |

## Maintenance delivery

| Adapter | Produce1/s | Produce4/s | Drain1/s | Drain4/s | Finish1-p50 | Finish1-p95 | Finish1-p99 | Finish4-p50 | Finish4-p95 | Finish4-p99 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| plain | 349.86 | 621.05 | 746.18 | 1664 [1573, 1759] | 90.97 | 162.24 | 169.19 | 45.43 | 72.26 | 74.72 |
| pg | 381.95 | 611.85 | 703.56 | 1697 [1563, 1752] | 100.69 | 173.31 | 179.31 | 44.69 | 71.01 | 73.71 |
| simple | 262.89 | 473.68 | 691.39 | 1657 [1511, 1817] | 107.18 | 176.67 | 182.83 | 43.91 | 72.57 | 75.11 |
| es | 274.13 | 459.95 | 773.24 | 1723 [1528, 1837] | 84.56 | 156.85 | 163.12 | 43.79 | 70.11 | 72.64 |
| ledger | 307.14 | 500.43 | 368.96 | 872 [835, 889] | 205.69 | 334.72 | 343.66 | 96.59 | 140.66 | 143.54 |
| prefetch | 367.83 | 447.23 | 1479.25 | 2310 [1993, 2391] | 53.00 | 82.79 | 84.46 | 38.15 | 52.43 | 53.62 |
| batch | 350.01 | 496.98 | 1512.16 | 2330 [2018, 2404] | 55.27 | 81.45 | 82.97 | 36.68 | 52.40 | 53.23 |
| plain_prepared | 415.80 | 625.33 | 786.71 | 1740 [1642, 1918] | 92.64 | 154.72 | 160.45 | 43.16 | 68.60 | 71.67 |
| pg_prepared | 382.15 | 611.59 | 757.70 | 1694 [1514, 1818] | 93.43 | 162.04 | 167.04 | 45.58 | 71.11 | 73.76 |
| simple_prepared | 343.92 | 495.71 | 842.97 | 1690 [1508, 1915] | 84.10 | 143.96 | 149.58 | 45.87 | 72.21 | 74.45 |
| es_prepared | 273.69 | 482.37 | 867.30 | 1776 [1661, 1851] | 81.95 | 140.49 | 145.64 | 42.69 | 67.59 | 70.18 |
| ledger_prepared | 394.12 | 563.63 | 514.19 | 938 [896, 987] | 158.96 | 239.53 | 246.44 | 94.09 | 131.08 | 133.97 |
| prefetch_prepared | 391.03 | 572.48 | 1758.67 | 2325 [1955, 2421] | 44.69 | 70.04 | 71.49 | 37.78 | 52.88 | 53.58 |
| batch_prepared | 354.89 | 590.30 | 1385.90 | 2261 [1698, 2340] | 58.72 | 88.74 | 90.44 | 38.84 | 54.48 | 55.29 |
| b1 | 244.15 | 291.42 | 201.13 | 429 [409, 448] | 344.18 | 604.55 | 627.85 | 164.40 | 279.78 | 290.00 |
| b2 | 277.17 | 430.02 | 375.35 | 871 [776, 909] | 202.01 | 329.28 | 337.58 | 98.42 | 140.92 | 144.52 |
| b3 | 335.33 | 490.78 | 379.23 | 850 [814, 907] | 206.69 | 325.05 | 334.16 | 96.88 | 143.42 | 147.23 |
| b2batch | 279.50 | 419.23 | 1686.11 | 2167 [1928, 2215] | 45.46 | 72.00 | 73.53 | 40.42 | 56.72 | 57.48 |
| b3batch | 336.71 | 492.03 | 1390.29 | 2174 [1689, 2291] | 56.86 | 87.46 | 89.73 | 39.61 | 56.04 | 56.95 |

Paired four-worker comparisons by round.

| Metric | Candidate | Reference | Median-ratio | Wins/11 |
|---|---:|---:|---:|---:|
| parallel | ledger | b3 | 1.005 | 7 |
| parallel | ledger | plain | 0.819 | 0 |
| parallel | ledger | pg | 0.828 | 0 |
| parallel | ledger | simple | 1.118 | 11 |
| parallel | ledger | es | 1.444 | 11 |
| parallel | ledger_prepared | b3 | 1.018 | 8 |
| parallel | ledger_prepared | plain_prepared | 0.820 | 1 |
| parallel | ledger_prepared | pg_prepared | 0.854 | 0 |
| parallel | ledger_prepared | simple_prepared | 1.171 | 11 |
| parallel | ledger_prepared | es_prepared | 1.430 | 11 |
| drain4 | ledger | b3 | 1.006 | 8 |
| drain4 | ledger | plain | 0.531 | 0 |
| drain4 | ledger | pg | 0.519 | 0 |
| drain4 | ledger | simple | 0.531 | 0 |
| drain4 | ledger | es | 0.488 | 0 |
| drain4 | prefetch | b3 | 2.696 | 11 |
| drain4 | prefetch | plain | 1.370 | 11 |
| drain4 | prefetch | pg | 1.363 | 11 |
| drain4 | prefetch | simple | 1.355 | 11 |
| drain4 | prefetch | es | 1.307 | 11 |
| drain4 | batch | b3batch | 1.072 | 9 |
| drain4 | batch | plain | 1.380 | 10 |
| drain4 | batch | pg | 1.415 | 10 |
| drain4 | batch | simple | 1.339 | 10 |
| drain4 | batch | es | 1.390 | 10 |
| drain4 | ledger_prepared | b3 | 1.095 | 10 |
| drain4 | ledger_prepared | plain_prepared | 0.551 | 0 |
| drain4 | ledger_prepared | pg_prepared | 0.550 | 0 |
| drain4 | ledger_prepared | simple_prepared | 0.555 | 0 |
| drain4 | ledger_prepared | es_prepared | 0.539 | 0 |
| drain4 | prefetch_prepared | b3 | 2.689 | 11 |
| drain4 | prefetch_prepared | plain_prepared | 1.311 | 10 |
| drain4 | prefetch_prepared | pg_prepared | 1.364 | 10 |
| drain4 | prefetch_prepared | simple_prepared | 1.353 | 10 |
| drain4 | prefetch_prepared | es_prepared | 1.324 | 10 |
| drain4 | batch_prepared | b3batch | 1.047 | 8 |
| drain4 | batch_prepared | plain_prepared | 1.294 | 10 |
| drain4 | batch_prepared | pg_prepared | 1.297 | 10 |
| drain4 | batch_prepared | simple_prepared | 1.302 | 10 |
| drain4 | batch_prepared | es_prepared | 1.265 | 9 |

## Procurement writes

| Adapter | SQL/action | Serial/s | Parallel/s | p50 | p95 | p99 | Read-ms | Bytes/action |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| plain | 4.50 | 439.74 | 877 [844, 900] | 2.17 | 2.75 | 3.79 | 0.35 | 0.00 |
| pg | 4.50 | 461.85 | 858 [816, 887] | 2.08 | 2.68 | 3.18 | 0.35 | 448.00 |
| simple | 5.50 | 331.00 | 672 [660, 711] | 2.97 | 3.61 | 4.84 | 0.36 | 448.00 |
| es | 8.50 | 352.86 | 643 [564, 664] | 2.77 | 3.38 | 4.30 | 0.41 | 672.00 |
| ledger | 5.50 | 348.32 | 763 [738, 767] | 2.78 | 3.43 | 4.48 | 0.44 | 896.00 |
| plain_prepared | 4.50 | 520.99 | 900 [875, 922] | 1.83 | 2.34 | 3.11 | 0.32 | 0.00 |
| pg_prepared | 4.50 | 488.62 | 877 [819, 898] | 1.99 | 2.55 | 3.11 | 0.34 | 448.00 |
| simple_prepared | 5.50 | 393.07 | 697 [513, 719] | 2.53 | 3.15 | 3.89 | 0.33 | 448.00 |
| es_prepared | 8.50 | 383.68 | 639 [581, 650] | 2.53 | 3.10 | 4.02 | 0.38 | 672.00 |
| ledger_prepared | 5.50 | 414.47 | 761 [671, 788] | 2.34 | 2.99 | 4.05 | 0.39 | 896.00 |
| b1 | 10.50 | 264.33 | 478 [467, 493] | 3.73 | 4.60 | 5.86 | 0.45 | 896.00 |
| b2 | 7.50 | 310.18 | 680 [653, 707] | 3.17 | 3.89 | 4.88 | 0.45 | 896.00 |
| b3 | 5.50 | 348.21 | 762 [745, 779] | 2.80 | 3.50 | 4.25 | 0.44 | 896.00 |

## Procurement delivery

| Adapter | Produce1/s | Produce4/s | Drain1/s | Drain4/s | Finish1-p50 | Finish1-p95 | Finish1-p99 | Finish4-p50 | Finish4-p95 | Finish4-p99 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| plain | 185.15 | 492.29 | 670.71 | 1582 [1510, 1616] | 74.89 | 136.13 | 140.78 | 37.05 | 57.10 | 58.81 |
| pg | 230.64 | 459.89 | 657.42 | 1532 [1260, 1618] | 85.39 | 138.95 | 143.95 | 37.00 | 59.17 | 60.65 |
| simple | 98.16 | 368.56 | 633.01 | 1588 [1515, 1678] | 88.75 | 144.87 | 149.53 | 37.05 | 56.94 | 58.42 |
| es | 182.51 | 371.67 | 763.05 | 1555 [1451, 1707] | 65.64 | 118.82 | 123.53 | 37.20 | 57.89 | 60.05 |
| ledger | 153.99 | 340.02 | 301.15 | 1029 [894, 1065] | 210.43 | 308.94 | 316.01 | 60.59 | 88.84 | 91.16 |
| prefetch | 149.09 | 364.56 | 1190.37 | 2071 [1332, 2294] | 51.65 | 76.90 | 78.40 | 31.34 | 43.20 | 44.52 |
| batch | 141.08 | 337.62 | 1339.54 | 2033 [1971, 2192] | 43.90 | 67.98 | 69.34 | 32.47 | 44.68 | 45.57 |
| plain_prepared | 312.18 | 535.93 | 746.22 | 1658 [1548, 1700] | 74.79 | 123.78 | 127.18 | 36.68 | 54.72 | 56.42 |
| pg_prepared | 360.48 | 515.08 | 846.76 | 1684 [1605, 1730] | 61.18 | 107.13 | 111.38 | 35.99 | 53.35 | 55.09 |
| simple_prepared | 126.91 | 401.17 | 729.94 | 1647 [1462, 1691] | 81.64 | 126.34 | 129.91 | 36.20 | 54.72 | 56.42 |
| es_prepared | 234.99 | 400.13 | 775.56 | 1599 [1459, 1696] | 70.81 | 118.11 | 121.91 | 37.89 | 56.53 | 58.30 |
| ledger_prepared | 282.86 | 476.17 | 532.64 | 1182 [1147, 1205] | 105.43 | 172.91 | 178.08 | 54.99 | 78.21 | 80.11 |
| prefetch_prepared | 179.97 | 464.98 | 1204.38 | 2117 [1895, 2405] | 55.60 | 76.30 | 77.91 | 30.93 | 42.69 | 43.75 |
| batch_prepared | 245.64 | 465.82 | 1260.44 | 2136 [1921, 2274] | 53.75 | 73.67 | 74.76 | 31.19 | 42.67 | 43.20 |
| b1 | 246.02 | 291.57 | 223.32 | 458 [438, 464] | 225.67 | 406.84 | 422.52 | 116.35 | 197.11 | 204.27 |
| b2 | 165.58 | 349.32 | 381.47 | 1012 [955, 1061] | 153.37 | 239.24 | 248.30 | 62.09 | 90.48 | 92.51 |
| b3 | 219.95 | 388.80 | 409.55 | 1019 [886, 1056] | 126.23 | 224.17 | 231.31 | 61.67 | 90.02 | 91.95 |
| b2batch | 213.76 | 352.77 | 1246.51 | 2131 [1989, 2183] | 48.35 | 73.54 | 74.85 | 31.57 | 42.62 | 43.22 |
| b3batch | 123.74 | 393.21 | 933.52 | 2156 [1841, 2289] | 69.83 | 99.20 | 100.74 | 30.22 | 42.42 | 43.09 |

Paired four-worker comparisons by round.

| Metric | Candidate | Reference | Median-ratio | Wins/11 |
|---|---:|---:|---:|---:|
| parallel | ledger | b3 | 0.991 | 4 |
| parallel | ledger | plain | 0.866 | 0 |
| parallel | ledger | pg | 0.874 | 0 |
| parallel | ledger | simple | 1.128 | 11 |
| parallel | ledger | es | 1.178 | 11 |
| parallel | ledger_prepared | b3 | 0.999 | 5 |
| parallel | ledger_prepared | plain_prepared | 0.862 | 1 |
| parallel | ledger_prepared | pg_prepared | 0.871 | 0 |
| parallel | ledger_prepared | simple_prepared | 1.104 | 9 |
| parallel | ledger_prepared | es_prepared | 1.219 | 11 |
| drain4 | ledger | b3 | 0.998 | 5 |
| drain4 | ledger | plain | 0.652 | 0 |
| drain4 | ledger | pg | 0.655 | 1 |
| drain4 | ledger | simple | 0.642 | 0 |
| drain4 | ledger | es | 0.624 | 0 |
| drain4 | prefetch | b3 | 2.053 | 11 |
| drain4 | prefetch | plain | 1.296 | 8 |
| drain4 | prefetch | pg | 1.295 | 9 |
| drain4 | prefetch | simple | 1.304 | 8 |
| drain4 | prefetch | es | 1.276 | 10 |
| drain4 | batch | b3batch | 0.929 | 3 |
| drain4 | batch | plain | 1.293 | 10 |
| drain4 | batch | pg | 1.364 | 10 |
| drain4 | batch | simple | 1.321 | 10 |
| drain4 | batch | es | 1.284 | 11 |
| drain4 | ledger_prepared | b3 | 1.160 | 11 |
| drain4 | ledger_prepared | plain_prepared | 0.713 | 0 |
| drain4 | ledger_prepared | pg_prepared | 0.711 | 0 |
| drain4 | ledger_prepared | simple_prepared | 0.718 | 0 |
| drain4 | ledger_prepared | es_prepared | 0.758 | 0 |
| drain4 | prefetch_prepared | b3 | 2.175 | 11 |
| drain4 | prefetch_prepared | plain_prepared | 1.264 | 11 |
| drain4 | prefetch_prepared | pg_prepared | 1.309 | 11 |
| drain4 | prefetch_prepared | simple_prepared | 1.352 | 11 |
| drain4 | prefetch_prepared | es_prepared | 1.381 | 11 |
| drain4 | batch_prepared | b3batch | 0.991 | 5 |
| drain4 | batch_prepared | plain_prepared | 1.300 | 10 |
| drain4 | batch_prepared | pg_prepared | 1.265 | 10 |
| drain4 | batch_prepared | simple_prepared | 1.312 | 11 |
| drain4 | batch_prepared | es_prepared | 1.379 | 11 |

## Replay and import

| Method | Events/s | Fold-s | Resume-s |
|---|---:|---:|---:|
| b3 | 127662.2703 | 0.8473 | 0.0020 |
| b4 | 135833.2615 | 0.8047 | 0.0018 |
| one | 2210.0261 | — | — |
| bulk | 39330.7233 | — | — |

The development soak verified 28,704 events over 3601.0 seconds. Cycle p95 was 100.88 ms. The restart test recovered 100 effects.
