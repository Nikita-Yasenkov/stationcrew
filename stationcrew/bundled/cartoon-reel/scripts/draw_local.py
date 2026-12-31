# /// script
# requires-python = "==3.12.*"
# dependencies = [
#     "accelerate==1.16.0",
#     "diffusers==0.44.0",
#     "huggingface-hub==2.9.0",
#     "pillow==13.0.0",
#     "safetensors==0.8.0",
#     "torch==2.16.0",
#     "torchvision==0.29.2",
#     "transformers==5.27.1",
# ]
# [[tool.uv.index]]
# name = "pytorch"
# url = "https://download.pytorch.org/whl/cu132"
# explicit = true
# [tool.uv.sources]
# torch = { index = "pytorch" }
# torchvision = { index = "pytorch" }
# ///
"""Draws pictures with FLUX.3 image klein on this computer's NVIDIA card. Only reel.mjs starts it, with `uv run --script`.

It reads one line of JSON from its input, the task, and answers with a line of JSON for each thing it has finished.
"""

import gc
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path


def tell(**what):
    print(json.dumps(what), flush=True)


def leave_with_parent():
    """The input stays open for as long as reel.mjs runs. When it is stopped, the card must not stay busy."""
    while os.read(0, 1024):
        pass
    os._exit(1)


def check(task):
    import diffusers  # noqa: F401 - only whether it is there
    import torch
    import transformers  # noqa: F401

    tell(ready=torch.cuda.is_available())


def download(task):
    from huggingface_hub import hf_hub_download

    cache = Path(task["cache"])
    cache.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(cache).free / 1e9
    if free < task["size"] + 2:
        return tell(problem=f"Only {free:.0f} GB are free where the model goes, {cache}. It needs {task['size'] + 2:.0f} GB.")
    for name in task["files"]:
        hf_hub_download(task["repo"], name, revision=task["revision"], cache_dir=cache)
        tell(got=name)


def weights(file):
    """The file's numbers on the card in the half precision the model runs in. It is packed as 8-bit numbers with a scale for each row."""
    import torch
    from safetensors import safe_open

    found = {}
    with safe_open(file, framework="pt", device="cuda") as packed:
        for name in packed.keys():
            if name.endswith("._weight_scale"):
                continue
            numbers = packed.get_tensor(name)
            if name.endswith("._weight_qdata"):
                name = name.removesuffix("_weight_qdata")
                numbers = numbers.to(torch.float32) * packed.get_tensor(name + "_weight_scale")
                name += "weight"
            found[name] = numbers.to(torch.bfloat16)
    return found


def fill(model, file):
    model.load_state_dict(weights(file), assign=True)
    return model.to("cuda").eval().requires_grad_(False)


def in_panels(picture):
    """Whether the scene was drawn several times, one above the other: then a sharp edge runs across nearly the whole width.

    In the pictures this was measured with, such an edge took at least 70% of the width, and in good ones no line took more than 55%.
    """
    import numpy

    rows = numpy.asarray(picture.convert("L"), dtype=numpy.int16)
    edge = (abs(rows[2:] - rows[:-2]) > 10).mean(axis=1)
    margin = len(rows) // 10
    return bool(edge[margin:-margin].max() > 0.63)


def draw(task):
    import torch
    from accelerate import init_empty_weights
    from diffusers import AutoencoderKLFlux2, Flux3Transformer2DModel
    from diffusers.modular_pipelines.flux3.encoders import Flux3TextEncoderStep
    from diffusers.modular_pipelines.flux3.modular_blocks_flux3_distilled import Flux3DistilledAutoBlocks
    from PIL import Image
    from transformers import AutoConfig, AutoProcessor, Qwen3VLForConditionalGeneration

    home, jobs = Path(task["home"]), task["jobs"]

    # The two halves don't fit on the card together, so all the texts are read first.
    with init_empty_weights(include_buffers=False):
        reader = Qwen3VLForConditionalGeneration(AutoConfig.from_pretrained(home / "text_encoder"))
    reader = fill(reader, home / "flux-3-image-klein-text_encoder-FP8.safetensors")
    words = AutoProcessor.from_pretrained(home / "text_encoder")
    with torch.no_grad():
        texts = [Flux3TextEncoderStep._get_qwen3_vl_prompt_embeds(reader, words, job["prompt"], device=torch.device("cuda")).cpu() for job in jobs]
    del reader
    gc.collect()
    torch.cuda.empty_cache()

    with init_empty_weights(include_buffers=False):
        painter = Flux3Transformer2DModel.from_config(Flux3Transformer2DModel.load_config(home / "transformer"))
    painter = fill(painter, home / "flux-3-image-klein-FP8.safetensors")
    blocks = Flux3DistilledAutoBlocks()
    blocks.sub_blocks.pop("prompt_upsampler")  # another model of 19 GB, which rewrites the prompt
    blocks.sub_blocks.pop("text_encoder")
    pipe = blocks.init_pipeline()
    pipe.update_components(transformer=painter, vae=AutoencoderKLFlux2.from_pretrained(home / "vae", torch_dtype=torch.float32).to("cuda"))
    pipe.set_progress_bar_config(disable=True)

    for n, (job, text) in enumerate(zip(jobs, texts)):
        start = time.time()
        references = [Image.open(file).convert("RGB") for file in job["references"]]
        for reference in references:
            reference.thumbnail((640, 640), Image.LANCZOS)  # At 1024 the characters look no better, and it takes twice as long.
        for tries in range(1, 4):
            picture = pipe(
                prompt_embeds=text.to("cuda"), **({"image": references} if references else {}), width=job["width"], height=job["height"],
                generator=torch.Generator("cpu").manual_seed(job["seed"] + tries - 1), output="images",
            )[0]
            panels = job["scene"] and in_panels(picture)
            if not panels:
                break
        file = Path(job["file"])
        file.parent.mkdir(parents=True, exist_ok=True)
        part = file.with_name(file.name + ".part")
        picture.save(part, "JPEG", quality=95)
        part.replace(file)
        tell(drawn=n, seconds=round(time.time() - start), tries=tries, panels=panels)


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    task = json.loads(sys.stdin.readline())
    threading.Thread(target=leave_with_parent, daemon=True).start()
    {"check": check, "download": download, "draw": draw}[task["do"]](task)
