"""Сравнение размеров индекса в отдельных процессах, без сетевых LLM."""
import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path
from time import perf_counter


def peak_mib():
    if sys.platform == "win32":
        import ctypes as c

        class Counters(c.Structure):
            _fields_ = [("cb", c.c_uint32), ("faults", c.c_uint32), ("peak", c.c_size_t),
                        ("rest", c.c_size_t * 7)]

        counters = Counters()
        counters.cb = c.sizeof(counters)
        if not c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(-1), c.byref(counters), counters.cb):
            raise c.WinError()
        return round(counters.peak / 1048576, 1)
    import resource
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1048576 if sys.platform == "darwin" else 1024), 1)


def measure(n, onnx):
    from radar.regulation import LocalHashEmbedder, LocalOnnxEmbedder, RegulationStore
    from evaluation.evaluate import ROOT

    questions = [q["text"] for q in json.loads((ROOT / "evaluation/dataset.json").read_bytes()) if q["clauses"]]
    md = "\n\n".join(f"## {i // 100 + 1}.{i % 100 + 1} Операция {i}\n{questions[i % len(questions)]} Код операции {i}."
                       for i in range(n))
    engine = LocalOnnxEmbedder() if onnx else LocalHashEmbedder()
    store = RegulationStore.in_memory(embedder=engine)
    start = perf_counter()
    version = store.upload_markdown(md, version="benchmark")
    index_ms = round(1000 * (perf_counter() - start), 2)
    if len(version.clauses) != n:
        raise ValueError("Число проиндексированных пунктов не совпало")
    store.search(questions[0])
    samples = []
    for q in questions * 3:
        start = perf_counter()
        hits = store.search(q, top_k=5)
        samples.append(1000 * (perf_counter() - start))
        if len(hits) != 5:
            raise ValueError("Ожидалось 5 кандидатов")
    return dict(clauses=n, embedder=engine.model_name, index_ms=index_ms, queries=len(samples),
                median_ms=round(statistics.median(samples), 3), p95_ms=round(sorted(samples)[int(0.95 * len(samples) + 0.999999) - 1], 3),
                peak_process_mib=peak_mib())


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--onnx", action="store_true")
    cli.add_argument("--size", type=int, choices=[100, 500, 1000])
    args = cli.parse_args()
    if args.size:
        print(json.dumps(measure(args.size, args.onnx)))
    else:
        rows = []
        for n in (100, 500, 1000):
            cmd = [sys.executable, "-m", "evaluation.benchmark", "--size", str(n)]
            if args.onnx:
                cmd.append("--onnx")
            rows.append(json.loads(subprocess.check_output(cmd).splitlines()[-1]))
            print(rows[-1], flush=True)
        path = Path("data/local/evaluation/benchmark.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, indent=2), encoding="utf8")
