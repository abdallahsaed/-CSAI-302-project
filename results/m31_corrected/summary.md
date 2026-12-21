# M3.1.1 Corrected Benchmark Summary

## Environment & Methodology

- OS: `Windows-11-10.0.26300-SP0`
- Python: `3.12.10` (default recursion limit: `1000`)
- CPU: `AMD64 Family 25 Model 117 Stepping 2, AuthenticAMD` (count=16)
- Timer: `time.perf_counter`
- Seed: `302`, Warm-up runs: `1`, Measured runs: `5`, Buffer pool: `128` frames (cold per query run)
- Lifecycle: Normal `Database` create → populate → `create_index()` → `checkpoint()` → `close()` → reopen → verify → benchmark → `close()` (no workarounds).
- Index residency note: Indexes are in-memory after Database reopen; page_reads count MiniDB DiskManager reads (cold buffer pool per query run).
- Generated SVG charts (8): `C:\Users\pc\Downloads\-CSAI-302-project-main\-CSAI-302-project-main\results\m31_corrected\charts`

## Index Lifecycle Scaling

| Rows | Index | Build ms | Checkpoint ms | Restart ms | Snapshot B | Allocated B | Pages |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | btree | 2.142 | 3.761 | 15.862 | 14,228 | 16,384 | 4 |
| 1,000 | lsm | 1.691 | 4.342 | 15.129 | 13,249 | 16,384 | 4 |
| 10,000 | btree | 17.141 | 13.380 | 16.828 | 144,782 | 147,456 | 36 |
| 10,000 | lsm | 17.266 | 7.099 | 15.936 | 130,278 | 131,072 | 32 |
| 50,000 | btree | 106.305 | 55.949 | 54.189 | 753,469 | 757,760 | 185 |
| 50,000 | lsm | 95.009 | 23.443 | 24.858 | 677,628 | 679,936 | 166 |

## Query Results

| Experiment | Rows | Query | Layout | Access Method | Batch | Matches | Mean ms | Stdev ms | Median ms | P95 ms | Rows/s | Page Reads |
|---|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| scan_method | 1,000 | price_high_0.1pct | row | scalar_scan | 1 | 2 | 1.259 | 0.192 | 1.164 | 1.590 | 794,370 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | row | scalar_projected_scan | 1 | 2 | 1.208 | 0.004 | 1.209 | 1.213 | 827,678 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | row | batch_scan | 16 | 2 | 1.309 | 0.007 | 1.310 | 1.319 | 764,082 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | row | batch_scan | 128 | 2 | 1.240 | 0.004 | 1.241 | 1.244 | 806,478 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | row | batch_scan | 1024 | 2 | 1.271 | 0.056 | 1.244 | 1.369 | 786,732 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | row | batch_scan | 4096 | 2 | 1.234 | 0.006 | 1.233 | 1.242 | 810,281 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | column | scalar_scan | 1 | 2 | 0.715 | 0.007 | 0.711 | 0.722 | 1,399,580 | 11.0 |
| scan_method | 1,000 | price_high_0.1pct | column | scalar_projected_scan | 1 | 2 | 0.161 | 0.002 | 0.161 | 0.164 | 6,207,325 | 4.0 |
| scan_method | 1,000 | price_high_0.1pct | column | batch_scan | 16 | 2 | 0.190 | 0.004 | 0.189 | 0.195 | 5,259,282 | 4.0 |
| scan_method | 1,000 | price_high_0.1pct | column | batch_scan | 128 | 2 | 0.107 | 0.003 | 0.107 | 0.110 | 9,349,290 | 4.0 |
| scan_method | 1,000 | price_high_0.1pct | column | batch_scan | 1024 | 2 | 0.093 | 0.002 | 0.093 | 0.097 | 10,761,945 | 4.0 |
| scan_method | 1,000 | price_high_0.1pct | column | batch_scan | 4096 | 2 | 0.091 | 0.001 | 0.091 | 0.091 | 11,025,359 | 4.0 |
| scan_method | 1,000 | price_med_10pct | row | scalar_scan | 1 | 115 | 1.168 | 0.008 | 1.168 | 1.180 | 856,135 | 11.0 |
| scan_method | 1,000 | price_med_10pct | row | scalar_projected_scan | 1 | 115 | 1.215 | 0.004 | 1.214 | 1.222 | 822,937 | 11.0 |
| scan_method | 1,000 | price_med_10pct | row | batch_scan | 16 | 115 | 1.429 | 0.168 | 1.353 | 1.728 | 699,878 | 11.0 |
| scan_method | 1,000 | price_med_10pct | row | batch_scan | 128 | 115 | 1.280 | 0.008 | 1.277 | 1.293 | 781,067 | 11.0 |
| scan_method | 1,000 | price_med_10pct | row | batch_scan | 1024 | 115 | 1.259 | 0.009 | 1.257 | 1.272 | 794,231 | 11.0 |
| scan_method | 1,000 | price_med_10pct | row | batch_scan | 4096 | 115 | 1.265 | 0.019 | 1.253 | 1.294 | 790,651 | 11.0 |
| scan_method | 1,000 | price_med_10pct | column | scalar_scan | 1 | 115 | 0.739 | 0.011 | 0.740 | 0.755 | 1,352,484 | 11.0 |
| scan_method | 1,000 | price_med_10pct | column | scalar_projected_scan | 1 | 115 | 0.177 | 0.004 | 0.175 | 0.183 | 5,654,190 | 4.0 |
| scan_method | 1,000 | price_med_10pct | column | batch_scan | 16 | 115 | 0.237 | 0.004 | 0.236 | 0.243 | 4,212,300 | 4.0 |
| scan_method | 1,000 | price_med_10pct | column | batch_scan | 128 | 115 | 0.133 | 0.005 | 0.130 | 0.138 | 7,541,478 | 4.0 |
| scan_method | 1,000 | price_med_10pct | column | batch_scan | 1024 | 115 | 0.120 | 0.003 | 0.119 | 0.123 | 8,347,246 | 4.0 |
| scan_method | 1,000 | price_med_10pct | column | batch_scan | 4096 | 115 | 0.117 | 0.004 | 0.115 | 0.123 | 8,566,044 | 4.0 |
| scan_method | 1,000 | price_low_50pct | row | scalar_scan | 1 | 506 | 1.266 | 0.040 | 1.248 | 1.336 | 790,102 | 11.0 |
| scan_method | 1,000 | price_low_50pct | row | scalar_projected_scan | 1 | 506 | 1.333 | 0.080 | 1.303 | 1.468 | 750,030 | 11.0 |
| scan_method | 1,000 | price_low_50pct | row | batch_scan | 16 | 506 | 1.447 | 0.004 | 1.446 | 1.451 | 691,123 | 11.0 |
| scan_method | 1,000 | price_low_50pct | row | batch_scan | 128 | 506 | 1.388 | 0.028 | 1.375 | 1.433 | 720,658 | 11.0 |
| scan_method | 1,000 | price_low_50pct | row | batch_scan | 1024 | 506 | 1.684 | 0.712 | 1.365 | 2.958 | 593,881 | 11.0 |
| scan_method | 1,000 | price_low_50pct | row | batch_scan | 4096 | 506 | 1.390 | 0.045 | 1.376 | 1.464 | 719,652 | 11.0 |
| scan_method | 1,000 | price_low_50pct | column | scalar_scan | 1 | 506 | 0.788 | 0.009 | 0.783 | 0.802 | 1,268,810 | 11.0 |
| scan_method | 1,000 | price_low_50pct | column | scalar_projected_scan | 1 | 506 | 0.220 | 0.004 | 0.218 | 0.226 | 4,552,905 | 4.0 |
| scan_method | 1,000 | price_low_50pct | column | batch_scan | 16 | 506 | 0.338 | 0.012 | 0.335 | 0.358 | 2,955,607 | 4.0 |
| scan_method | 1,000 | price_low_50pct | column | batch_scan | 128 | 506 | 0.227 | 0.007 | 0.224 | 0.236 | 4,400,246 | 4.0 |
| scan_method | 1,000 | price_low_50pct | column | batch_scan | 1024 | 506 | 0.210 | 0.005 | 0.211 | 0.218 | 4,764,174 | 4.0 |
| scan_method | 1,000 | price_low_50pct | column | batch_scan | 4096 | 506 | 0.201 | 0.003 | 0.200 | 0.206 | 4,986,039 | 4.0 |
| index_vs_scan | 1,000 | eq_id | row | batch_scan | 1024 | 1 | 1.336 | 0.028 | 1.322 | 1.369 | 748,593 | 11.0 |
| index_vs_scan | 1,000 | range_1pct_id | row | batch_scan | 1024 | 10 | 1.325 | 0.013 | 1.322 | 1.347 | 754,785 | 11.0 |
| index_vs_scan | 1,000 | eq_id | row | index_btree | 1024 | 1 | 0.020 | 0.002 | 0.019 | 0.024 | 50,100,199 | 1.0 |
| index_vs_scan | 1,000 | range_1pct_id | row | index_btree | 1024 | 10 | 0.043 | 0.001 | 0.043 | 0.045 | 23,116,041 | 1.0 |
| index_vs_scan | 1,000 | eq_id | row | index_lsm | 1024 | 1 | 0.053 | 0.009 | 0.051 | 0.064 | 18,960,938 | 1.0 |
| index_vs_scan | 1,000 | range_1pct_id | row | index_lsm | 1024 | 10 | 0.319 | 0.005 | 0.318 | 0.327 | 3,135,582 | 1.0 |
| scan_method | 10,000 | price_high_0.1pct | row | scalar_scan | 1 | 9 | 11.636 | 0.076 | 11.625 | 11.715 | 859,366 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | row | scalar_projected_scan | 1 | 9 | 12.409 | 0.749 | 12.058 | 13.729 | 805,889 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | row | batch_scan | 16 | 9 | 13.192 | 0.756 | 12.875 | 14.543 | 758,048 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | row | batch_scan | 128 | 9 | 12.393 | 0.115 | 12.353 | 12.595 | 806,936 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | row | batch_scan | 1024 | 9 | 12.471 | 0.151 | 12.446 | 12.701 | 801,835 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | row | batch_scan | 4096 | 9 | 13.213 | 0.987 | 12.626 | 14.499 | 756,838 | 104.0 |
| scan_method | 10,000 | price_high_0.1pct | column | scalar_scan | 1 | 9 | 7.107 | 0.056 | 7.092 | 7.167 | 1,407,024 | 95.0 |
| scan_method | 10,000 | price_high_0.1pct | column | scalar_projected_scan | 1 | 9 | 1.574 | 0.008 | 1.575 | 1.584 | 6,352,110 | 40.0 |
| scan_method | 10,000 | price_high_0.1pct | column | batch_scan | 16 | 9 | 2.094 | 0.709 | 1.783 | 3.361 | 4,776,051 | 40.0 |
| scan_method | 10,000 | price_high_0.1pct | column | batch_scan | 128 | 9 | 0.972 | 0.005 | 0.971 | 0.979 | 10,285,526 | 40.0 |
| scan_method | 10,000 | price_high_0.1pct | column | batch_scan | 1024 | 9 | 0.892 | 0.046 | 0.878 | 0.973 | 11,212,271 | 40.0 |
| scan_method | 10,000 | price_high_0.1pct | column | batch_scan | 4096 | 9 | 0.907 | 0.065 | 0.872 | 0.997 | 11,025,115 | 40.0 |
| scan_method | 10,000 | price_med_10pct | row | scalar_scan | 1 | 990 | 12.221 | 0.758 | 11.908 | 13.575 | 818,292 | 104.0 |
| scan_method | 10,000 | price_med_10pct | row | scalar_projected_scan | 1 | 990 | 12.672 | 0.771 | 12.360 | 14.042 | 789,116 | 104.0 |
| scan_method | 10,000 | price_med_10pct | row | batch_scan | 16 | 990 | 14.116 | 0.815 | 13.781 | 15.566 | 708,396 | 104.0 |
| scan_method | 10,000 | price_med_10pct | row | batch_scan | 128 | 990 | 13.253 | 0.757 | 12.905 | 14.604 | 754,546 | 104.0 |
| scan_method | 10,000 | price_med_10pct | row | batch_scan | 1024 | 990 | 13.171 | 0.687 | 12.887 | 14.395 | 759,217 | 104.0 |
| scan_method | 10,000 | price_med_10pct | row | batch_scan | 4096 | 990 | 13.670 | 1.102 | 13.041 | 14.931 | 731,532 | 104.0 |
| scan_method | 10,000 | price_med_10pct | column | scalar_scan | 1 | 990 | 7.438 | 0.068 | 7.438 | 7.532 | 1,344,516 | 95.0 |
| scan_method | 10,000 | price_med_10pct | column | scalar_projected_scan | 1 | 990 | 1.739 | 0.004 | 1.739 | 1.744 | 5,750,762 | 40.0 |
| scan_method | 10,000 | price_med_10pct | column | batch_scan | 16 | 990 | 2.616 | 0.693 | 2.317 | 3.855 | 3,822,805 | 40.0 |
| scan_method | 10,000 | price_med_10pct | column | batch_scan | 128 | 990 | 1.318 | 0.033 | 1.306 | 1.374 | 7,585,527 | 40.0 |
| scan_method | 10,000 | price_med_10pct | column | batch_scan | 1024 | 990 | 1.584 | 0.843 | 1.191 | 3.088 | 6,314,646 | 40.0 |
| scan_method | 10,000 | price_med_10pct | column | batch_scan | 4096 | 990 | 1.168 | 0.027 | 1.162 | 1.213 | 8,561,204 | 40.0 |
| scan_method | 10,000 | price_low_50pct | row | scalar_scan | 1 | 4,963 | 12.988 | 0.747 | 12.598 | 14.253 | 769,956 | 104.0 |
| scan_method | 10,000 | price_low_50pct | row | scalar_projected_scan | 1 | 4,963 | 13.371 | 0.789 | 13.002 | 14.774 | 747,867 | 104.0 |
| scan_method | 10,000 | price_low_50pct | row | batch_scan | 16 | 4,963 | 15.179 | 0.742 | 14.914 | 16.478 | 658,814 | 104.0 |
| scan_method | 10,000 | price_low_50pct | row | batch_scan | 128 | 4,963 | 14.594 | 0.795 | 14.215 | 15.952 | 685,198 | 104.0 |
| scan_method | 10,000 | price_low_50pct | row | batch_scan | 1024 | 4,963 | 14.788 | 1.127 | 14.100 | 16.436 | 676,209 | 104.0 |
| scan_method | 10,000 | price_low_50pct | row | batch_scan | 4096 | 4,963 | 13.896 | 0.182 | 13.826 | 14.135 | 719,658 | 104.0 |
| scan_method | 10,000 | price_low_50pct | column | scalar_scan | 1 | 4,963 | 8.550 | 0.637 | 8.276 | 9.625 | 1,169,632 | 95.0 |
| scan_method | 10,000 | price_low_50pct | column | scalar_projected_scan | 1 | 4,963 | 2.224 | 0.014 | 2.223 | 2.242 | 4,496,929 | 40.0 |
| scan_method | 10,000 | price_low_50pct | column | batch_scan | 16 | 4,963 | 3.592 | 0.740 | 3.265 | 4.914 | 2,783,825 | 40.0 |
| scan_method | 10,000 | price_low_50pct | column | batch_scan | 128 | 4,963 | 2.263 | 0.057 | 2.230 | 2.335 | 4,418,210 | 40.0 |
| scan_method | 10,000 | price_low_50pct | column | batch_scan | 1024 | 4,963 | 2.216 | 0.105 | 2.173 | 2.371 | 4,511,699 | 40.0 |
| scan_method | 10,000 | price_low_50pct | column | batch_scan | 4096 | 4,963 | 2.118 | 0.028 | 2.117 | 2.155 | 4,720,633 | 40.0 |
| index_vs_scan | 10,000 | eq_id | row | batch_scan | 1024 | 1 | 13.296 | 0.094 | 13.277 | 13.420 | 752,136 | 104.0 |
| index_vs_scan | 10,000 | range_1pct_id | row | batch_scan | 1024 | 100 | 13.646 | 0.362 | 13.668 | 14.092 | 732,823 | 104.0 |
| index_vs_scan | 10,000 | eq_id | row | index_btree | 1024 | 1 | 0.023 | 0.003 | 0.021 | 0.027 | 442,869,849 | 1.0 |
| index_vs_scan | 10,000 | range_1pct_id | row | index_btree | 1024 | 100 | 0.283 | 0.004 | 0.282 | 0.290 | 35,368,184 | 2.0 |
| index_vs_scan | 10,000 | eq_id | row | index_lsm | 1024 | 1 | 0.276 | 0.005 | 0.276 | 0.285 | 36,210,891 | 1.0 |
| index_vs_scan | 10,000 | range_1pct_id | row | index_lsm | 1024 | 100 | 26.737 | 1.145 | 26.019 | 28.317 | 374,010 | 2.0 |
| scan_method | 50,000 | price_high_0.1pct | row | scalar_scan | 1 | 47 | 60.113 | 1.173 | 60.720 | 61.278 | 831,761 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | row | scalar_projected_scan | 1 | 47 | 62.315 | 1.295 | 61.873 | 64.401 | 802,371 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | row | batch_scan | 16 | 47 | 68.040 | 0.718 | 68.187 | 68.745 | 734,866 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | row | batch_scan | 128 | 47 | 64.037 | 1.059 | 63.435 | 65.284 | 780,802 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | row | batch_scan | 1024 | 47 | 64.541 | 1.359 | 64.260 | 66.252 | 774,697 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | row | batch_scan | 4096 | 47 | 64.755 | 0.899 | 64.796 | 65.674 | 772,136 | 531.0 |
| scan_method | 50,000 | price_high_0.1pct | column | scalar_scan | 1 | 47 | 37.184 | 0.904 | 37.112 | 38.242 | 1,344,670 | 482.0 |
| scan_method | 50,000 | price_high_0.1pct | column | scalar_projected_scan | 1 | 47 | 8.475 | 0.742 | 8.218 | 9.786 | 5,899,496 | 196.0 |
| scan_method | 50,000 | price_high_0.1pct | column | batch_scan | 16 | 47 | 9.095 | 0.091 | 9.130 | 9.177 | 5,497,321 | 196.0 |
| scan_method | 50,000 | price_high_0.1pct | column | batch_scan | 128 | 47 | 4.935 | 0.076 | 4.910 | 5.055 | 10,130,850 | 196.0 |
| scan_method | 50,000 | price_high_0.1pct | column | batch_scan | 1024 | 47 | 4.755 | 0.717 | 4.449 | 6.032 | 10,516,088 | 196.0 |
| scan_method | 50,000 | price_high_0.1pct | column | batch_scan | 4096 | 47 | 4.643 | 0.077 | 4.618 | 4.749 | 10,769,781 | 196.0 |
| scan_method | 50,000 | price_med_10pct | row | scalar_scan | 1 | 4,970 | 61.485 | 0.905 | 61.183 | 62.561 | 813,206 | 531.0 |
| scan_method | 50,000 | price_med_10pct | row | scalar_projected_scan | 1 | 4,970 | 64.394 | 0.676 | 64.200 | 65.501 | 776,473 | 531.0 |
| scan_method | 50,000 | price_med_10pct | row | batch_scan | 16 | 4,970 | 72.498 | 2.079 | 72.680 | 75.155 | 689,672 | 531.0 |
| scan_method | 50,000 | price_med_10pct | row | batch_scan | 128 | 4,970 | 68.279 | 1.523 | 68.336 | 69.784 | 732,290 | 531.0 |
| scan_method | 50,000 | price_med_10pct | row | batch_scan | 1024 | 4,970 | 69.394 | 2.046 | 69.447 | 72.570 | 720,524 | 531.0 |
| scan_method | 50,000 | price_med_10pct | row | batch_scan | 4096 | 4,970 | 68.288 | 1.992 | 67.638 | 70.774 | 732,193 | 531.0 |
| scan_method | 50,000 | price_med_10pct | column | scalar_scan | 1 | 4,970 | 40.355 | 1.021 | 40.030 | 41.675 | 1,239,017 | 482.0 |
| scan_method | 50,000 | price_med_10pct | column | scalar_projected_scan | 1 | 4,970 | 9.826 | 1.468 | 9.068 | 12.407 | 5,088,696 | 196.0 |
| scan_method | 50,000 | price_med_10pct | column | batch_scan | 16 | 4,970 | 11.772 | 0.399 | 11.589 | 12.382 | 4,247,258 | 196.0 |
| scan_method | 50,000 | price_med_10pct | column | batch_scan | 128 | 4,970 | 7.071 | 0.914 | 6.857 | 8.656 | 7,071,436 | 196.0 |
| scan_method | 50,000 | price_med_10pct | column | batch_scan | 1024 | 4,970 | 6.463 | 0.198 | 6.515 | 6.663 | 7,736,944 | 196.0 |
| scan_method | 50,000 | price_med_10pct | column | batch_scan | 4096 | 4,970 | 6.147 | 0.162 | 6.060 | 6.344 | 8,134,234 | 196.0 |
| scan_method | 50,000 | price_low_50pct | row | scalar_scan | 1 | 24,928 | 68.896 | 2.309 | 67.893 | 71.796 | 725,731 | 531.0 |
| scan_method | 50,000 | price_low_50pct | row | scalar_projected_scan | 1 | 24,928 | 70.471 | 1.491 | 71.484 | 71.625 | 709,511 | 531.0 |
| scan_method | 50,000 | price_low_50pct | row | batch_scan | 16 | 24,928 | 84.275 | 2.891 | 84.095 | 88.562 | 593,292 | 531.0 |
| scan_method | 50,000 | price_low_50pct | row | batch_scan | 128 | 24,928 | 76.426 | 2.786 | 75.545 | 80.006 | 654,224 | 531.0 |
| scan_method | 50,000 | price_low_50pct | row | batch_scan | 1024 | 24,928 | 78.774 | 2.150 | 79.414 | 80.411 | 634,726 | 531.0 |
| scan_method | 50,000 | price_low_50pct | row | batch_scan | 4096 | 24,928 | 82.038 | 8.048 | 79.900 | 95.969 | 609,476 | 531.0 |
| scan_method | 50,000 | price_low_50pct | column | scalar_scan | 1 | 24,928 | 47.028 | 1.542 | 47.172 | 48.863 | 1,063,205 | 482.0 |
| scan_method | 50,000 | price_low_50pct | column | scalar_projected_scan | 1 | 24,928 | 13.073 | 0.906 | 12.955 | 14.268 | 3,824,636 | 196.0 |
| scan_method | 50,000 | price_low_50pct | column | batch_scan | 16 | 24,928 | 19.914 | 5.019 | 17.664 | 28.865 | 2,510,771 | 196.0 |
| scan_method | 50,000 | price_low_50pct | column | batch_scan | 128 | 24,928 | 14.744 | 2.093 | 14.457 | 17.944 | 3,391,297 | 196.0 |
| scan_method | 50,000 | price_low_50pct | column | batch_scan | 1024 | 24,928 | 13.289 | 1.673 | 12.652 | 16.174 | 3,762,641 | 196.0 |
| scan_method | 50,000 | price_low_50pct | column | batch_scan | 4096 | 24,928 | 13.509 | 2.293 | 12.799 | 17.497 | 3,701,088 | 196.0 |
| index_vs_scan | 50,000 | eq_id | row | batch_scan | 1024 | 1 | 68.333 | 0.480 | 68.370 | 68.944 | 731,714 | 531.0 |
| index_vs_scan | 50,000 | range_1pct_id | row | batch_scan | 1024 | 500 | 69.663 | 1.205 | 70.367 | 70.644 | 717,745 | 531.0 |
| index_vs_scan | 50,000 | eq_id | row | index_btree | 1024 | 1 | 0.022 | 0.004 | 0.020 | 0.029 | 2,258,355,939 | 1.0 |
| index_vs_scan | 50,000 | range_1pct_id | row | index_btree | 1024 | 500 | 1.388 | 0.115 | 1.342 | 1.593 | 36,029,804 | 7.0 |
| index_vs_scan | 50,000 | eq_id | row | index_lsm | 1024 | 1 | 1.570 | 0.360 | 1.401 | 2.188 | 31,850,380 | 1.0 |
| index_vs_scan | 50,000 | range_1pct_id | row | index_lsm | 1024 | 500 | 992.662 | 163.314 | 1046.044 | 1196.491 | 50,370 | 7.0 |
