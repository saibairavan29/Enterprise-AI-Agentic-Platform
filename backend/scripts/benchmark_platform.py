"""
Reproducible Windows-native Performance, Memory & GPU Benchmark Suite
for Enterprise AI Agentic Intelligence Platform.

Usage:
    .\\.venv\\Scripts\\python.exe -u backend\\scripts\\benchmark_platform.py
"""
import os
import sys
import time
import ctypes
import threading
import subprocess
from ctypes import wintypes

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BACKEND_DIR = os.path.join(REPO_ROOT, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


_GetProcessMemoryInfo = ctypes.windll.psapi.GetProcessMemoryInfo
_GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS_EX), wintypes.DWORD]
_GetProcessMemoryInfo.restype = wintypes.BOOL
_GetCurrentProcess = ctypes.windll.kernel32.GetCurrentProcess
_GetCurrentProcess.restype = wintypes.HANDLE


def get_win_mem_mb():
    pmc = PROCESS_MEMORY_COUNTERS_EX()
    pmc.cb = ctypes.sizeof(pmc)
    if _GetProcessMemoryInfo(_GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
        return (
            round(pmc.WorkingSetSize / (1024 * 1024), 1),
            round(pmc.PrivateUsage / (1024 * 1024), 1),
            round(pmc.PeakWorkingSetSize / (1024 * 1024), 1),
        )
    return 0.0, 0.0, 0.0


def get_gpu_vram_nums():
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        first_line = out.splitlines()[0].strip() if out else ""
        if not first_line:
            return None, None, None
        util, used, total = [int(x.strip()) for x in first_line.split(",")]
        return util, used, total
    except Exception:
        return None, None, None


class GPUSampler:
    """Samples GPU utilization and VRAM continuously during an operation."""
    def __init__(self, interval=0.15):
        self.interval = interval
        self.stop_evt = threading.Event()
        self.max_util = 0
        self.max_vram = 0
        self.total_vram = 6141
        self._thread = None

    def __enter__(self):
        u, v, t = get_gpu_vram_nums()
        if u is not None:
            self.max_util = u
            self.max_vram = v
            self.total_vram = t
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self):
        while not self.stop_evt.is_set():
            u, v, t = get_gpu_vram_nums()
            if u is not None:
                self.max_util = max(self.max_util, u)
                self.max_vram = max(self.max_vram, v)
                self.total_vram = t
            self.stop_evt.wait(self.interval)

    def __exit__(self, *args):
        self.stop_evt.set()
        if self._thread:
            self._thread.join(timeout=1.0)

    def summary(self):
        return f"sys-wide peak={self.max_util}% | {self.max_vram}/{self.total_vram} MiB"


def cp(label, t0, gpu_str=None):
    dt = time.perf_counter() - t0
    ws, priv, peak_ws = get_win_mem_mb()
    if gpu_str is None:
        u, v, tot = get_gpu_vram_nums()
        gpu_str = f"{u}% | {v}/{tot} MiB" if u is not None else "N/A"
    print(
        f"[{label:42s}] dt={dt:6.2f}s | WS={ws:7.1f}MB | "
        f"Priv={priv:7.1f}MB | CumPeakWS={peak_ws:7.1f}MB | GPU({gpu_str})",
        flush=True,
    )
    return time.perf_counter()


def main():
    import torch, sentence_transformers, faiss, numpy, sklearn, xgboost, shap, django
    print(
        f"[ENV] python={sys.version.split()[0]} | django={django.__version__} | "
        f"torch={torch.__version__} (cuda={torch.cuda.is_available()}) | "
        f"st={sentence_transformers.__version__} | faiss={getattr(faiss, '__version__', 'installed')} | "
        f"numpy={numpy.__version__} | sklearn={sklearn.__version__} | "
        f"xgboost={xgboost.__version__} | shap={shap.__version__}",
        flush=True,
    )
    t = cp("1. Python baseline", time.perf_counter())

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "enterprise_platform.settings")
    django.setup()
    t = cp("2. Django setup() + apps", t)

    from knowledge_assistant.rag_service import SemanticRAGService
    rag = SemanticRAGService()
    with GPUSampler() as gs:
        rag.initialize_embeddings()
    bge_dev = getattr(getattr(rag, "model", None), "device", "unknown")
    t = cp(f"3a. RAG cold/init ({rag.index.ntotal} chunks, {bge_dev})", t, gs.summary())

    t_warm = time.perf_counter()
    rag.initialize_embeddings()
    t = cp(f"3b. RAG warm re-init ({rag.index.ntotal} chunks)", t_warm)

    with GPUSampler() as gs:
        rag.search_vector_store("enterprise data quality", top_k=5)
    t = cp("4. RAG vector search", t, gs.summary())

    from knowledge_conflict.detection.embeddings.embedding_registry import EmbeddingModelRegistry
    minilm = EmbeddingModelRegistry.get_model("MiniLMEmbedding")
    with GPUSampler() as gs:
        minilm.get_embedding("warmup conflict detection sentence")
    t = cp("5. EKCD MiniLM init + embed", t, gs.summary())

    from ingestion.parsers.excel_parser import ExcelParser
    from ingestion.parsers.csv_parser import CSVParser
    xl_path = os.path.join(REPO_ROOT, "Testing", "TestFiles", "employee_data.xlsx")
    if os.path.exists(xl_path):
        ExcelParser().parse(xl_path)
        t = cp("6. ExcelParser (streaming)", t)
    else:
        print(f"[6. ExcelParser SKIPPED - MISSING FIXTURE] {xl_path}", flush=True)
        t = time.perf_counter()

    ibm_hr = os.getenv("IBM_HR_DATASET_PATH", r"D:\Final year project\Dataset Final\Datasets\HR\IBM_HR_Analytics\IBM HR.csv")
    if os.path.exists(ibm_hr):
        CSVParser().parse(ibm_hr)
        t = cp("7. CSVParser (IBM HR 1470)", t)
    else:
        print(f"[7. CSVParser SKIPPED - MISSING FIXTURE] {ibm_hr}", flush=True)
        t = time.perf_counter()

    from policy_simulator.views import _get_simulator
    sim = _get_simulator()
    with GPUSampler() as gs:
        sim.simulate_scenario({"OverTime": "No"})
    t = cp("8a. PolicySim 1st simulate() [cold+LLM]", t, gs.summary())

    with GPUSampler() as gs:
        sim.simulate_scenario({"OverTime": "No", "WorkLifeBalance": 4})
    t = cp("8b. PolicySim 2nd simulate() [cached+LLM]", t, gs.summary())

    from edqi.calculators.quality_score import QualityScoreCalculator
    QualityScoreCalculator.calculate_score_with_traceability(
        {"completeness": 90.0, "validity": 95.0, "consistency": 88.0, "uniqueness": 92.0, "timeliness": 85.0},
        file_category="tabular",
    )
    t = cp("9. EDQI score calc", t)

    from types import SimpleNamespace
    from knowledge_conflict.candidates.strategies import UniversalCrossCheckStrategy
    strat = UniversalCrossCheckStrategy()
    for n_recs in [100, 1000, 5000]:
        t_ek = time.perf_counter()
        recs = [
            SimpleNamespace(
                id=i,
                canonical_data={"employee_id": f"E{i}", "department": f"Dept{i%5}", "salary": 50000 + i * 100},
                additional_fields={},
            )
            for i in range(n_recs)
        ]
        segs = [
            {
                "segment_id": f"rec-{i}-full",
                "text": f"Employee E{i} in Dept{i%5} salary {50000+i*100}",
                "metadata": {"record_id": i, "document_id": f"doc-{i%3}"},
            }
            for i in range(n_recs)
        ]
        pairs = strat.generate_pairs([], recs, segs)
        t = cp(f"10. EKCD UniversalCross ({n_recs}->{len(pairs)})", t_ek)

    # EKCD cross-batch correctness check: rec 0 (doc-0) vs rec 350 (doc-1) with batch_size=300
    cross_segs = [
        {
            "segment_id": f"rec-{i}-full",
            "text": f"Employee E{i} in Dept{i%5} salary {50000+i*100}",
            "metadata": {"record_id": i, "document_id": "doc-0" if i < 300 else "doc-1"},
        }
        for i in range(400)
    ]
    cross_pairs = strat.generate_pairs(
        [], [], cross_segs, include_documents=False, include_records=True,
        record_offset=0, record_batch_size=300,
    )
    has_cross = any(
        {p["source_segment_id"], p["target_segment_id"]} == {"rec-0-full", "rec-350-full"}
        for p in cross_pairs
    )
    assert has_cross, "EKCD cross-batch check failed: record 0 not paired with record 350!"
    print(f"[11. EKCD Cross-Batch Check PASSED] batch0_pairs={len(cross_pairs)} (includes (0, 350))", flush=True)


if __name__ == "__main__":
    main()
