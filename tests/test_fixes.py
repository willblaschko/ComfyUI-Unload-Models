"""Tests for issue #4 (nodes skipped by ComfyUI's cache) and issue #2 (download_to_file never awaited).

Runs without ComfyUI or torch: both are stubbed. Run: python3 -m pytest tests/
"""
import asyncio
import importlib.util
import math
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Stubs for the modules the nodes import at load time.
comfy = types.ModuleType("comfy")
mm = types.ModuleType("comfy.model_management")
mm.calls = []
mm.unload_all_models = lambda: mm.calls.append("unload_all_models")
mm.soft_empty_cache = lambda force=False: mm.calls.append("soft_empty_cache")
mm.loaded_models = lambda: []
mm.free_memory = lambda *a, **k: mm.calls.append("free_memory")
mm.get_torch_device = lambda: "cpu"
comfy.model_management = mm
sys.modules.setdefault("comfy", comfy)
sys.modules.setdefault("comfy.model_management", mm)
torch = types.ModuleType("torch")
torch.cuda = types.SimpleNamespace(empty_cache=lambda: None, ipc_collect=lambda: None)
sys.modules.setdefault("torch", torch)


def load(rel):
    spec = importlib.util.spec_from_file_location(rel.replace("/", "_")[:-3], os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


NODES = [("py/unload_all_models.py", "UnloadAllModels"), ("py/unload_one_model.py", "UnloadOneModel"),
         ("py/delete_any_object.py", "DeleteAnyObject")]


def test_every_node_reports_changed_so_comfyui_never_serves_it_from_cache():
    # ComfyUI puts IS_CHANGED's value in the node's cache signature; NaN never equals itself, so the signature never
    # matches and the node runs on every queue, even when its input (e.g. LoadImage's output) is unchanged (#4).
    for rel, name in NODES:
        cls = load(rel).NODE_CLASS_MAPPINGS[name]
        assert hasattr(cls, "IS_CHANGED"), f"{name} has no IS_CHANGED"
        v = cls.IS_CHANGED(value="same input", model=None, object=None)
        assert isinstance(v, float) and math.isnan(v), f"{name}.IS_CHANGED returned {v!r}"
        assert v != cls.IS_CHANGED(value="same input"), f"{name}: two calls compare equal, so the cache would hit"


def test_download_to_file_writes_the_downloaded_bytes(tmp_path):
    # download_to_file called the async download() without await, so nothing was written (#2).
    sys.modules.setdefault("aiohttp", types.ModuleType("aiohttp"))
    sys.modules.setdefault("tqdm", types.SimpleNamespace(tqdm=None))
    sys.modules.setdefault("server", types.SimpleNamespace(PromptServer=type("PromptServer", (), {})))
    pysssss = load("pysssss.py")

    async def fake_download(url, stream, update_callback=None, session=None):
        stream.write(b"payload from " + url.encode())

    pysssss.download = fake_download
    dest = tmp_path / "out.bin"
    asyncio.run(pysssss.download_to_file("http://example.invalid/f", str(dest), is_ext_subpath=False))
    assert dest.read_bytes() == b"payload from http://example.invalid/f"
