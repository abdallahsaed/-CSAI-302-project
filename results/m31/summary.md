# M3.1 Benchmark Summary

## Environment

- OS: `Windows-11-10.0.26300-SP0`
- Python: `3.12.10`
- CPU: `AMD64 Family 25 Model 117 Stepping 2, AuthenticAMD` (count=16)
- Timer: `time.perf_counter`
- Seed: `302`, Warm-up runs: `1`, Measured runs: `5`, Buffer pool: `128` frames (cold per run)
- Plots: `matplotlib not installed; plots skipped`

## Results

| Experiment | Rows | Query | Layout | Access Method | Batch | Matches | Mean ms | Stdev ms | Median ms | P95 ms | Rows/s | Page Reads |
|---|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| scan_method | 1,000 | price_high_0.1pct | row | scalar_scan | 1 | 2 | 1.209 | 0.004 | 1.209 | 1.214 | 827,089 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | row | batch_scan | 16 | 2 | 1.306 | 0.008 | 1.304 | 1.319 | 765,509 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | row | batch_scan | 128 | 2 | 1.248 | 0.005 | 1.246 | 1.256 | 801,141 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | row | batch_scan | 1024 | 2 | 1.568 | 0.703 | 1.254 | 2.826 | 637,723 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | row | batch_scan | 4096 | 2 | 1.252 | 0.010 | 1.250 | 1.268 | 798,709 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | column | scalar_scan | 1 | 2 | 0.738 | 0.009 | 0.742 | 0.746 | 1,355,307 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | column | batch_scan | 16 | 2 | 0.193 | 0.005 | 0.193 | 0.200 | 5,171,166 | 4.0 |
| scan_method | 1,000 | price_high_0.1pct | column | batch_scan | 128 | 2 | 0.106 | 0.003 | 0.105 | 0.109 | 9,457,159 | 4.0 |
| scan_method | 1,000 | price_high_0.1pct | column | batch_scan | 1024 | 2 | 0.093 | 0.002 | 0.092 | 0.094 | 10,778,185 | 4.0 |
| scan_method | 1,000 | price_high_0.1pct | column | batch_scan | 4096 | 2 | 0.091 | 0.001 | 0.091 | 0.092 | 10,993,844 | 4.0 |
| scan_method | 1,000 | price_med_10pct | row | scalar_scan | 1 | 115 | 1.236 | 0.004 | 1.234 | 1.242 | 809,035 | 11.0 |
| scan_method | 1,000 | price_med_10pct | row | batch_scan | 16 | 115 | 1.385 | 0.037 | 1.367 | 1.450 | 722,011 | 11.0 |
| scan_method | 1,000 | price_med_10pct | row | batch_scan | 128 | 115 | 1.307 | 0.048 | 1.288 | 1.393 | 764,959 | 11.0 |
| scan_method | 1,000 | price_med_10pct | row | batch_scan | 1024 | 115 | 1.277 | 0.010 | 1.277 | 1.290 | 783,245 | 11.0 |
| scan_method | 1,000 | price_med_10pct | row | batch_scan | 4096 | 115 | 1.280 | 0.013 | 1.277 | 1.297 | 780,920 | 11.0 |
| scan_method | 1,000 | price_med_10pct | column | scalar_scan | 1 | 115 | 0.761 | 0.015 | 0.761 | 0.785 | 1,313,750 | 11.0 |
| scan_method | 1,000 | price_med_10pct | column | batch_scan | 16 | 115 | 0.254 | 0.024 | 0.244 | 0.296 | 3,939,489 | 4.0 |
| scan_method | 1,000 | price_med_10pct | column | batch_scan | 128 | 115 | 0.136 | 0.003 | 0.136 | 0.138 | 7,381,164 | 4.0 |
| scan_method | 1,000 | price_med_10pct | column | batch_scan | 1024 | 115 | 0.118 | 0.002 | 0.117 | 0.122 | 8,458,806 | 4.0 |
| scan_method | 1,000 | price_med_10pct | column | batch_scan | 4096 | 115 | 0.122 | 0.004 | 0.121 | 0.127 | 8,164,598 | 4.0 |
| scan_method | 1,000 | price_low_50pct | row | scalar_scan | 1 | 506 | 1.293 | 0.016 | 1.291 | 1.319 | 773,288 | 11.0 |
| scan_method | 1,000 | price_low_50pct | row | batch_scan | 16 | 506 | 1.468 | 0.012 | 1.469 | 1.483 | 680,986 | 11.0 |
| scan_method | 1,000 | price_low_50pct | row | batch_scan | 128 | 506 | 1.375 | 0.009 | 1.374 | 1.385 | 727,114 | 11.0 |
| scan_method | 1,000 | price_low_50pct | row | batch_scan | 1024 | 506 | 1.390 | 0.043 | 1.370 | 1.465 | 719,580 | 11.0 |
| scan_method | 1,000 | price_low_50pct | row | batch_scan | 4096 | 506 | 1.354 | 0.007 | 1.355 | 1.361 | 738,509 | 11.0 |
| scan_method | 1,000 | price_low_50pct | column | scalar_scan | 1 | 506 | 0.822 | 0.043 | 0.803 | 0.898 | 1,216,960 | 11.0 |
| scan_method | 1,000 | price_low_50pct | column | batch_scan | 16 | 506 | 0.332 | 0.010 | 0.331 | 0.348 | 3,014,046 | 4.0 |
| scan_method | 1,000 | price_low_50pct | column | batch_scan | 128 | 506 | 0.508 | 0.619 | 0.234 | 1.616 | 1,967,032 | 4.0 |
| scan_method | 1,000 | price_low_50pct | column | batch_scan | 1024 | 506 | 0.203 | 0.004 | 0.203 | 0.208 | 4,921,744 | 4.0 |
| scan_method | 1,000 | price_low_50pct | column | batch_scan | 4096 | 506 | 0.198 | 0.002 | 0.197 | 0.201 | 5,039,814 | 4.0 |
| index_vs_scan | 1,000 | eq_id | row | batch_scan | 1024 | 1 | 1.321 | 0.010 | 1.325 | 1.333 | 756,911 | 11.0 |
| index_vs_scan | 1,000 | range_1pct_id | row | batch_scan | 1024 | 10 | 1.334 | 0.031 | 1.321 | 1.389 | 749,502 | 11.0 |
| index_vs_scan | 1,000 | eq_id | row | index_btree | 1024 | 1 | 0.023 | 0.005 | 0.020 | 0.030 | 44,326,235 | 1.0 |
| index_vs_scan | 1,000 | range_1pct_id | row | index_btree | 1024 | 10 | 0.047 | 0.003 | 0.045 | 0.052 | 21,468,444 | 1.0 |
| index_vs_scan | 1,000 | eq_id | row | index_lsm | 1024 | 1 | 0.066 | 0.007 | 0.063 | 0.077 | 15,101,178 | 1.0 |
| index_vs_scan | 1,000 | range_1pct_id | row | index_lsm | 1024 | 10 | 0.313 | 0.005 | 0.311 | 0.321 | 3,191,218 | 1.0 |
| scan_method | 10,000 | price_high_0.1pct | row | scalar_scan | 1 | 9 | 12.328 | 0.688 | 12.050 | 13.557 | 811,134 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | row | batch_scan | 16 | 9 | 13.428 | 0.711 | 13.132 | 14.695 | 744,707 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | row | batch_scan | 128 | 9 | 12.828 | 0.822 | 12.474 | 14.293 | 779,545 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | row | batch_scan | 1024 | 9 | 12.729 | 0.834 | 12.413 | 14.213 | 785,604 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | row | batch_scan | 4096 | 9 | 12.817 | 0.640 | 12.584 | 13.951 | 780,225 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | column | scalar_scan | 1 | 9 | 7.431 | 0.138 | 7.447 | 7.609 | 1,345,804 | 95.0 |
| scan_method | 10,000 | price_high_0.1pct | column | batch_scan | 16 | 9 | 1.776 | 0.008 | 1.773 | 1.788 | 5,630,440 | 40.0 |
| scan_method | 10,000 | price_high_0.1pct | column | batch_scan | 128 | 9 | 0.995 | 0.009 | 0.991 | 1.012 | 10,049,645 | 40.0 |
| scan_method | 10,000 | price_high_0.1pct | column | batch_scan | 1024 | 9 | 0.887 | 0.025 | 0.880 | 0.931 | 11,269,891 | 40.0 |
| scan_method | 10,000 | price_high_0.1pct | column | batch_scan | 4096 | 9 | 1.210 | 0.722 | 0.886 | 2.501 | 8,263,643 | 40.0 |
| scan_method | 10,000 | price_med_10pct | row | scalar_scan | 1 | 990 | 13.003 | 0.932 | 12.649 | 14.657 | 769,031 | 104.0 |
| scan_method | 10,000 | price_med_10pct | row | batch_scan | 16 | 990 | 14.347 | 0.753 | 13.937 | 15.626 | 697,006 | 104.0 |
| scan_method | 10,000 | price_med_10pct | row | batch_scan | 128 | 990 | 13.046 | 0.042 | 13.052 | 13.093 | 766,547 | 104.0 |
| scan_method | 10,000 | price_med_10pct | row | batch_scan | 1024 | 990 | 13.318 | 0.805 | 13.046 | 14.748 | 750,894 | 104.0 |
| scan_method | 10,000 | price_med_10pct | row | batch_scan | 4096 | 990 | 12.916 | 0.143 | 12.900 | 13.100 | 774,234 | 104.0 |
| scan_method | 10,000 | price_med_10pct | column | scalar_scan | 1 | 990 | 8.232 | 1.121 | 7.774 | 10.225 | 1,214,848 | 95.0 |
| scan_method | 10,000 | price_med_10pct | column | batch_scan | 16 | 990 | 2.322 | 0.036 | 2.305 | 2.385 | 4,307,300 | 40.0 |
| scan_method | 10,000 | price_med_10pct | column | batch_scan | 128 | 990 | 1.298 | 0.025 | 1.286 | 1.340 | 7,700,956 | 40.0 |
| scan_method | 10,000 | price_med_10pct | column | batch_scan | 1024 | 990 | 1.225 | 0.067 | 1.218 | 1.326 | 8,162,332 | 40.0 |
| scan_method | 10,000 | price_med_10pct | column | batch_scan | 4096 | 990 | 1.153 | 0.014 | 1.147 | 1.177 | 8,672,576 | 40.0 |
| scan_method | 10,000 | price_low_50pct | row | scalar_scan | 1 | 4,963 | 14.006 | 1.315 | 13.521 | 16.344 | 713,959 | 104.0 |
| scan_method | 10,000 | price_low_50pct | row | batch_scan | 16 | 4,963 | 15.273 | 0.739 | 14.962 | 16.580 | 654,756 | 104.0 |
| scan_method | 10,000 | price_low_50pct | row | batch_scan | 128 | 4,963 | 14.313 | 0.117 | 14.321 | 14.486 | 698,650 | 104.0 |
| scan_method | 10,000 | price_low_50pct | row | batch_scan | 1024 | 4,963 | 14.960 | 1.050 | 14.672 | 16.101 | 668,437 | 104.0 |
| scan_method | 10,000 | price_low_50pct | row | batch_scan | 4096 | 4,963 | 14.474 | 1.168 | 14.105 | 16.545 | 690,899 | 104.0 |
| scan_method | 10,000 | price_low_50pct | column | scalar_scan | 1 | 4,963 | 8.793 | 0.850 | 8.225 | 9.935 | 1,137,248 | 95.0 |
| scan_method | 10,000 | price_low_50pct | column | batch_scan | 16 | 4,963 | 3.718 | 0.710 | 3.421 | 4.985 | 2,689,430 | 40.0 |
| scan_method | 10,000 | price_low_50pct | column | batch_scan | 128 | 4,963 | 2.271 | 0.032 | 2.288 | 2.299 | 4,403,696 | 40.0 |
| scan_method | 10,000 | price_low_50pct | column | batch_scan | 1024 | 4,963 | 2.205 | 0.060 | 2.187 | 2.270 | 4,534,366 | 40.0 |
| scan_method | 10,000 | price_low_50pct | column | batch_scan | 4096 | 4,963 | 2.107 | 0.067 | 2.077 | 2.191 | 4,746,986 | 40.0 |
| index_vs_scan | 10,000 | eq_id | row | batch_scan | 1024 | 1 | 13.935 | 0.783 | 13.600 | 15.311 | 717,601 | 104.0 |
| index_vs_scan | 10,000 | range_1pct_id | row | batch_scan | 1024 | 100 | 14.055 | 0.895 | 13.645 | 15.648 | 711,479 | 104.0 |
| index_vs_scan | 10,000 | eq_id | row | index_btree | 1024 | 1 | 0.020 | 0.003 | 0.019 | 0.025 | 500,500,189 | 1.0 |
| index_vs_scan | 10,000 | range_1pct_id | row | index_btree | 1024 | 100 | 0.292 | 0.006 | 0.292 | 0.300 | 34,272,396 | 2.0 |
| index_vs_scan | 10,000 | eq_id | row | index_lsm | 1024 | 1 | 0.320 | 0.029 | 0.309 | 0.370 | 31,265,633 | 1.0 |
| index_vs_scan | 10,000 | range_1pct_id | row | index_lsm | 1024 | 100 | 29.246 | 1.782 | 29.571 | 31.307 | 341,923 | 2.0 |
| scan_method | 50,000 | price_high_0.1pct | row | scalar_scan | 1 | 47 | 61.980 | 0.849 | 62.472 | 62.732 | 806,718 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | row | batch_scan | 16 | 47 | 68.381 | 1.537 | 68.527 | 70.515 | 731,199 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | row | batch_scan | 128 | 47 | 65.012 | 1.695 | 64.917 | 67.596 | 769,086 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | row | batch_scan | 1024 | 47 | 64.302 | 1.065 | 64.544 | 65.316 | 777,577 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | row | batch_scan | 4096 | 47 | 64.649 | 0.441 | 64.872 | 64.992 | 773,407 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | column | scalar_scan | 1 | 47 | 39.010 | 0.546 | 39.185 | 39.498 | 1,281,732 | 482.0 |
| scan_method | 50,000 | price_high_0.1pct | column | batch_scan | 16 | 47 | 9.329 | 0.211 | 9.241 | 9.613 | 5,359,367 | 196.0 |
| scan_method | 50,000 | price_high_0.1pct | column | batch_scan | 128 | 47 | 5.569 | 0.757 | 5.236 | 6.851 | 8,977,724 | 196.0 |
| scan_method | 50,000 | price_high_0.1pct | column | batch_scan | 1024 | 47 | 4.471 | 0.089 | 4.428 | 4.600 | 11,183,781 | 196.0 |
| scan_method | 50,000 | price_high_0.1pct | column | batch_scan | 4096 | 47 | 4.382 | 0.079 | 4.366 | 4.464 | 11,409,430 | 196.0 |
| scan_method | 50,000 | price_med_10pct | row | scalar_scan | 1 | 4,970 | 65.066 | 1.323 | 65.115 | 66.884 | 768,454 | 531.0 |
| scan_method | 50,000 | price_med_10pct | row | batch_scan | 16 | 4,970 | 71.111 | 0.942 | 71.492 | 72.257 | 703,122 | 531.0 |
| scan_method | 50,000 | price_med_10pct | row | batch_scan | 128 | 4,970 | 68.057 | 1.296 | 68.040 | 69.947 | 734,675 | 531.0 |
| scan_method | 50,000 | price_med_10pct | row | batch_scan | 1024 | 4,970 | 68.655 | 2.290 | 68.460 | 70.960 | 728,278 | 531.0 |
| scan_method | 50,000 | price_med_10pct | row | batch_scan | 4096 | 4,970 | 72.010 | 1.244 | 71.459 | 74.047 | 694,348 | 531.0 |
| scan_method | 50,000 | price_med_10pct | column | scalar_scan | 1 | 4,970 | 41.287 | 1.346 | 41.196 | 43.013 | 1,211,023 | 482.0 |
| scan_method | 50,000 | price_med_10pct | column | batch_scan | 16 | 4,970 | 12.202 | 0.373 | 12.257 | 12.721 | 4,097,689 | 196.0 |
| scan_method | 50,000 | price_med_10pct | column | batch_scan | 128 | 4,970 | 7.232 | 0.876 | 6.833 | 8.785 | 6,914,099 | 196.0 |
| scan_method | 50,000 | price_med_10pct | column | batch_scan | 1024 | 4,970 | 7.170 | 1.419 | 6.267 | 9.280 | 6,973,812 | 196.0 |
| scan_method | 50,000 | price_med_10pct | column | batch_scan | 4096 | 4,970 | 6.181 | 0.167 | 6.223 | 6.407 | 8,089,856 | 196.0 |
| scan_method | 50,000 | price_low_50pct | row | scalar_scan | 1 | 24,928 | 68.644 | 1.431 | 68.366 | 70.591 | 728,401 | 531.0 |
| scan_method | 50,000 | price_low_50pct | row | batch_scan | 16 | 24,928 | 79.905 | 2.887 | 79.452 | 83.696 | 625,742 | 531.0 |
| scan_method | 50,000 | price_low_50pct | row | batch_scan | 128 | 24,928 | 74.494 | 1.343 | 74.595 | 75.989 | 671,195 | 531.0 |
| scan_method | 50,000 | price_low_50pct | row | batch_scan | 1024 | 24,928 | 77.817 | 4.619 | 78.289 | 82.329 | 642,533 | 531.0 |
| scan_method | 50,000 | price_low_50pct | row | batch_scan | 4096 | 24,928 | 75.736 | 1.872 | 74.720 | 78.464 | 660,190 | 531.0 |
| scan_method | 50,000 | price_low_50pct | column | scalar_scan | 1 | 24,928 | 44.928 | 2.025 | 44.862 | 47.047 | 1,112,883 | 482.0 |
| scan_method | 50,000 | price_low_50pct | column | batch_scan | 16 | 24,928 | 19.663 | 1.897 | 18.873 | 22.001 | 2,542,914 | 196.0 |
| scan_method | 50,000 | price_low_50pct | column | batch_scan | 128 | 24,928 | 13.714 | 0.837 | 13.640 | 15.081 | 3,645,840 | 196.0 |
| scan_method | 50,000 | price_low_50pct | column | batch_scan | 1024 | 24,928 | 12.728 | 0.627 | 12.759 | 13.616 | 3,928,267 | 196.0 |
| scan_method | 50,000 | price_low_50pct | column | batch_scan | 4096 | 24,928 | 13.472 | 2.540 | 12.295 | 17.991 | 3,711,319 | 196.0 |
| index_vs_scan | 50,000 | eq_id | row | batch_scan | 1024 | 1 | 68.572 | 0.940 | 68.911 | 69.485 | 729,164 | 531.0 |
| index_vs_scan | 50,000 | range_1pct_id | row | batch_scan | 1024 | 500 | 69.014 | 0.556 | 68.848 | 69.846 | 724,490 | 531.0 |
| index_vs_scan | 50,000 | eq_id | row | index_btree | 1024 | 1 | 0.023 | 0.005 | 0.021 | 0.030 | 2,216,311,764 | 1.0 |
| index_vs_scan | 50,000 | range_1pct_id | row | index_btree | 1024 | 500 | 1.359 | 0.032 | 1.349 | 1.411 | 36,803,675 | 7.0 |
| index_vs_scan | 50,000 | eq_id | row | index_lsm | 1024 | 1 | 5.820 | 0.334 | 5.945 | 6.167 | 8,590,652 | 1.0 |
| index_vs_scan | 50,000 | range_1pct_id | row | index_lsm | 1024 | 500 | 1347.478 | 226.114 | 1188.239 | 1612.754 | 37,106 | 7.0 |
