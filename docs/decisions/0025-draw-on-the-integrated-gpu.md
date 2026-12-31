# 0025 · Our windows draw on the integrated GPU

Date: 2026-12-31 · Status: accepted

**Context.** On a laptop with an integrated and an NVIDIA GPU, GTK 4 opens both drivers to draw one window. Measured with an empty window:
337 ms and 117 MB, against 207 ms and 35 MB with the Intel driver alone. It also keeps NVIDIA handles open in every resident program.

**Decision.** `config/desktop/gpu.py` limits Vulkan and EGL to the integrated GPU's driver while the app's first window gets its surface, then puts the
environment back, so programs started from the launcher or a panel still see every GPU. swaync, swayosd and hyprpaper are started through the same file.
It does nothing unless the machine has both an NVIDIA GPU and an Intel or AMD one.

**Consequences.** `gpu.py` has to be installed with the configs that call it (`install-panels.sh`, `phase8b-hyprland-polish.sh`). Not used for programs
that need the NVIDIA GPU, nor for Hyprland, which drives external screens through it. `tests/test_gpu.py` covers the choice of driver.
