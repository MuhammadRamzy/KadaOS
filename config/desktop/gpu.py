#!/usr/bin/env python3
"""Draw our windows on the integrated GPU. On a laptop with a second NVIDIA GPU, GTK loads both drivers just to draw text: slower start
(337 → 207 ms), three times the memory (117 → 35 MB) and it wakes the NVIDIA chip.

  in an app:   gpu.integrated(app)     before app.run(); programs the app starts still see every GPU
  a command:   gpu.py CMD [ARG…]       run CMD this way (it and everything it starts)

Does nothing on machines without that pair of GPUs."""
import glob, os, sys
from pathlib import Path

EGL = "/usr/share/glvnd/egl_vendor.d/50_mesa.json"
ICD = {"0x8086": "intel_icd", "0x1002": "radeon_icd"}


def env(drm=Path("/sys/class/drm"), icds="/usr/share/vulkan/icd.d", egl=EGL):
    """The variables that keep a program on the integrated GPU, or {}."""
    vendors = set()
    for f in drm.glob("renderD*/device/vendor"):
        try: vendors.add(f.read_text().strip())
        except OSError: pass
    mine = next((ICD[v] for v in ICD if v in vendors), None)
    found = sorted(glob.glob(f"{icds}/{mine}*.json")) if mine and "0x10de" in vendors else []
    return {"VK_DRIVER_FILES": ":".join(found), "__EGL_VENDOR_LIBRARY_FILENAMES": egl} if found and os.path.exists(egl) else {}


def integrated(app):
    """GTK reads the variables when its first window gets a surface: do that at startup with a window nobody sees, then put them back."""
    def startup(_app):
        extra = {k: v for k, v in env().items() if k not in os.environ}
        if not extra or os.environ.get("GDK_BACKEND") == "broadway": return
        from gi.repository import Gtk
        os.environ.update(extra)
        try: app._gpu_window = Gtk.Window(); app._gpu_window.realize()      # kept: GTK drops the driver with its last window
        finally:
            for k in extra: del os.environ[k]
    app.connect("startup", startup)
    return app


if __name__ == "__main__":
    if len(sys.argv) < 2: print(__doc__); sys.exit(2)
    os.execvpe(sys.argv[1], sys.argv[1:], {**env(), **os.environ})
