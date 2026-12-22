# Liminal Studio backlog

Both items are deferred. No implementation order or release date has been set.

## Linux desktop support

Keep one native Qt application for Windows and Linux. Preserve the current Windows setup, saved profiles and voice workflow.

- Add Linux setup, launch scripts and automated tests. Start with Ubuntu and Linux Mint.
- Isolate platform-specific paths, process management, desktop shortcuts, fonts and audio handling.
- Verify Whisper, Piper, playback interruption, Ollama discovery and agent tools on Linux.
- Test sandbox boundaries, review and merge behavior, screen capture on Wayland and X11, and OCR.

## Local image generation

Add an optional ComfyUI connection alongside Ollama. Keep generation accessible through voice and chat without requiring a browser.

- Start with a local text-to-image workflow and model selection. Use the existing per-agent tool permissions and approval controls.
- Show progress and previews in chat. Save generated assets in the requesting agent’s sandbox for review and merge.
- Coordinate GPU use across agents and engines. Revisit manual server controls and model unloading as part of this work.
- Consider image editing, inpainting, upscaling and game asset workflows after basic generation works.
