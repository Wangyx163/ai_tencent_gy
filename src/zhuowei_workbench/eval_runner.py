"""Offline/Live regression evaluator against crawled dataset (公益图文素材集/sample_01~10)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from .model_client import OfflineDeterministicModelClient
from .pipeline import WorkbenchService
from .prompt_isolation import PromptGuardrailStore
from .store import WorkbenchStore


def _parse_expected_position(pos_str: str) -> int:
    m = re.search(r"(\d+)", pos_str or "")
    return int(m.group(1)) if m else 1


def run_dataset_evaluation(
    *,
    dataset_root: str | Path,
    configs_dir: str | Path,
    work_dir: str | Path,
    limit: int = 10,
    live: bool = False,
) -> dict[str, Any]:
    """Blind-test image-text alignment on sample_01..10 by stripping original image tags."""

    root = Path(dataset_root)
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    db_path = work / "eval.sqlite3"
    if db_path.exists():
        db_path.unlink()

    store = WorkbenchStore(db_path)
    model_client = None if live else OfflineDeterministicModelClient(
        PromptGuardrailStore(Path(configs_dir) / "prompt_guardrails.json")
    )
    service = WorkbenchService(
        store=store,
        configs_dir=configs_dir,
        storage_dir=work / "storage",
        model_client=model_client,
    )

    sample_dirs = sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith("sample_"))[:limit]
    per_sample: list[dict[str, Any]] = []
    total_images = 0
    within_tolerance = 0
    exact_matches = 0
    total_ms = 0

    try:
        for sdir in sample_dirs:
            meta = json.loads((sdir / "meta.json").read_text(encoding="utf-8"))
            raw_md = sdir / "raw_text.md"
            img_files = sorted((sdir / "images").glob("*"))

            # Pass hints WITHOUT original paragraph position to blind-test semantic alignment
            labels = {
                im["file"]: im.get("caption", "")
                for im in meta.get("images", [])
            }

            t0 = time.perf_counter()
            proj = service.create_project(name=meta.get("title", sdir.name), input_mode="confirmed")
            service.ingest_from_files_or_text(
                proj.project_id,
                markdown_path=raw_md,
                raw_title=meta.get("title", sdir.name),
                extra_image_paths=img_files,
                micro_labels=labels,
            )
            canonical_ver = service.build_canonical_article(proj.project_id)
            drafts = service.generate_channel_drafts(proj.project_id, channels=["website", "wechat", "xiaohongshu"])
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            total_ms += elapsed_ms

            placements = canonical_ver.payload.get("placements", [])
            assigned_map = {pl["filename"]: int(pl["paragraph_id"].split("_")[-1]) for pl in placements}
            raw_para_count = max(1, len(proj.raw_paragraphs or [1]))
            canon_para_count = max(1, len(canonical_ver.payload.get("paragraphs", [])))

            sample_exact = 0
            sample_tol = 0
            expected_list = meta.get("images", [])
            for im_meta in expected_list:
                fname = im_meta["file"]
                raw_pos = _parse_expected_position(im_meta.get("paragraph_position", ""))
                # Scale raw paragraph index proportionally to canonical paragraph count
                scaled_expected = max(1, min(canon_para_count, round(raw_pos * canon_para_count / raw_para_count)))
                pred_pos = assigned_map.get(fname, 1)
                if pred_pos == scaled_expected:
                    sample_exact += 1
                if abs(pred_pos - scaled_expected) <= 2:
                    sample_tol += 1

            total_images += len(expected_list)
            exact_matches += sample_exact
            within_tolerance += sample_tol
            per_sample.append(
                {
                    "sample_id": sdir.name,
                    "title": meta.get("title", ""),
                    "image_count": len(expected_list),
                    "exact_matches": sample_exact,
                    "within_2_paragraphs": sample_tol,
                    "elapsed_ms": elapsed_ms,
                    "channels_generated": list(drafts.keys()),
                }
            )
    finally:
        store.close()

    return {
        "samples_evaluated": len(per_sample),
        "total_images": total_images,
        "exact_match_rate": round(exact_matches / max(1, total_images), 3),
        "within_tolerance_rate": round(within_tolerance / max(1, total_images), 3),
        "total_elapsed_ms": total_ms,
        "avg_elapsed_ms": round(total_ms / max(1, len(per_sample)), 1),
        "samples": per_sample,
    }
