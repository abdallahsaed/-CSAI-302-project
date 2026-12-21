import csv
from collections import defaultdict


def correct():
    groups = defaultdict(list)
    keys = "experiment dataset_size query selectivity layout access_method batch_size".split()
    with open("results/m31_corrected/m31_raw_runs.csv") as f:
        for r in csv.DictReader(f):
            groups[tuple(r[k] for k in keys)].append(r)
    with open("results/advanced/m31_rates.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(keys + ["queries_s", "output_rows_s"])
        for k, rows in groups.items():
            secs = sum(float(r["time_ms"]) for r in rows) / 1000
            w.writerow(
                [*k, len(rows) / secs, sum(int(r["result_count"]) for r in rows) / secs]
            )


if __name__ == "__main__":
    correct()
