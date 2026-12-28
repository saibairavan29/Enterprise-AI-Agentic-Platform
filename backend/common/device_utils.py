import logging
import time
import threading
from typing import Dict, Any, Optional, Tuple

logger = logging.getLogger('enterprise')

_MODEL_CACHE_LOCK = threading.Lock()
_SHARED_ST_MODELS: Dict[Tuple[str, bool], Any] = {}


def resolve_embedding_device(force_cpu: bool = False) -> Tuple[str, Dict[str, Any]]:
    """
    Resolve the compute device for SentenceTransformer embedding models.
    Returns (device_str, metadata_dict). Never silently hides CUDA errors.
    """
    info: Dict[str, Any] = {
        "cuda_available": False,
        "selected_device": "cpu",
        "gpu_name": None,
        "cuda_version": None,
        "free_vram_mb": None,
        "fallback_reason": None,
    }
    if force_cpu:
        info["fallback_reason"] = "force_cpu=True requested by caller"
        logger.info("Embedding device resolved: cpu (force_cpu=True).")
        return "cpu", info

    try:
        import torch
        info["cuda_version"] = getattr(torch.version, "cuda", None)
        if torch.cuda.is_available():
            gpu_name = torch.cuda.get_device_name(0)
            free_vram_mb = None
            try:
                free_bytes, _ = torch.cuda.mem_get_info(0)
                free_vram_mb = round(free_bytes / (1024 * 1024), 1)
            except Exception:
                pass
            info.update({
                "cuda_available": True,
                "selected_device": "cuda",
                "gpu_name": gpu_name,
                "free_vram_mb": free_vram_mb,
            })
            logger.info(
                f"Embedding device resolved: cuda | GPU: {gpu_name} | "
                f"CUDA: {info['cuda_version']} | Free VRAM: {free_vram_mb} MB"
            )
            return "cuda", info

        reason = f"torch.cuda.is_available() is False (torch={torch.__version__}, cuda_build={info['cuda_version']})"
        info["fallback_reason"] = reason
        logger.warning(f"CUDA unavailable for embeddings; falling back to CPU. Reason: {reason}")
        return "cpu", info
    except Exception as exc:
        info["fallback_reason"] = str(exc)
        logger.warning(f"CUDA device check failed ({exc}); falling back to CPU.")
        return "cpu", info


def _load_st_with_local_cache(model_name: str, device: str):
    from sentence_transformers import SentenceTransformer
    try:
        return SentenceTransformer(model_name, device=device, local_files_only=True)
    except Exception:
        return SentenceTransformer(model_name, device=device)


def get_shared_sentence_transformer(
    model_name: str,
    batch_size: int = 32,
    force_cpu: bool = False,
) -> Tuple[Any, Dict[str, Any]]:
    """
    Thread-safe loader returning a shared SentenceTransformer instance for `model_name`.
    Attempts CUDA when available and falls back explicitly to CPU on CUDA errors.
    """
    cache_key = (model_name, bool(force_cpu))
    with _MODEL_CACHE_LOCK:
        cached = _SHARED_ST_MODELS.get(cache_key)
        if cached is not None:
            model, meta = cached
            return model, meta

        t0 = time.perf_counter()
        device, dev_info = resolve_embedding_device(force_cpu=force_cpu)
        model = None
        fallback_reason = dev_info.get("fallback_reason")

        if device == "cuda":
            try:
                model = _load_st_with_local_cache(model_name, "cuda")
            except Exception as cuda_exc:
                fallback_reason = f"CUDA load failed for {model_name}: {cuda_exc}"
                logger.warning(f"{fallback_reason}. Falling back explicitly to CPU.")
                device = "cpu"
                dev_info["selected_device"] = "cpu"
                dev_info["fallback_reason"] = fallback_reason

        if model is None:
            model = _load_st_with_local_cache(model_name, "cpu")
            device = "cpu"

        init_sec = round(time.perf_counter() - t0, 3)
        actual_device = str(getattr(model, "device", device))
        meta = {
            **dev_info,
            "model_name": model_name,
            "actual_device": actual_device,
            "init_duration_sec": init_sec,
            "batch_size": batch_size,
            "fallback_reason": fallback_reason,
        }
        logger.info(
            f"SentenceTransformer ready | model={model_name} | device={actual_device} | "
            f"init={init_sec}s | batch_size={batch_size}"
        )
        _SHARED_ST_MODELS[cache_key] = (model, meta)
        return model, meta


def encode_in_bounded_batches(
    model: Any,
    texts: list,
    batch_size: int = 32,
    normalize_embeddings: bool = True,
    convert_to_numpy: bool = True,
):
    """
    Encode texts in bounded batches, falling back to smaller batch or CPU if CUDA OOM occurs.
    """
    import numpy as np
    if not texts:
        return np.empty((0, 384), dtype="float32") if convert_to_numpy else []

    eff_batch = max(1, int(batch_size or 32))
    try:
        return model.encode(
            texts,
            batch_size=eff_batch,
            normalize_embeddings=normalize_embeddings,
            convert_to_numpy=convert_to_numpy,
            show_progress_bar=False,
        )
    except RuntimeError as exc:
        if "out of memory" in str(exc).lower() and str(getattr(model, "device", "")).startswith("cuda"):
            logger.warning(
                f"CUDA OOM during encode (batch_size={eff_batch}); retrying with batch_size=8 and empty_cache()."
            )
            try:
                import torch
                torch.cuda.empty_cache()
                return model.encode(
                    texts,
                    batch_size=min(8, eff_batch),
                    normalize_embeddings=normalize_embeddings,
                    convert_to_numpy=convert_to_numpy,
                    show_progress_bar=False,
                )
            except RuntimeError as exc2:
                if "out of memory" not in str(exc2).lower():
                    raise
                logger.warning(f"CUDA retry failed ({exc2}); moving model to CPU for safe completion.")
                model.to("cpu")
                with _MODEL_CACHE_LOCK:
                    for _k, (cached_m, cached_meta) in _SHARED_ST_MODELS.items():
                        if cached_m is model:
                            cached_meta["actual_device"] = "cpu"
                            cached_meta["selected_device"] = "cpu"
                            cached_meta["fallback_reason"] = f"CUDA OOM fallback to CPU: {exc2}"
                return model.encode(
                    texts,
                    batch_size=eff_batch,
                    normalize_embeddings=normalize_embeddings,
                    convert_to_numpy=convert_to_numpy,
                    show_progress_bar=False,
                )
        raise
